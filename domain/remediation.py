"""Recall remediation: plan and hold executable replacement packs for recalled machines.

The plan starts from the existing recall-impact evidence (``containment.affected``).
Qualified replacement packs are scarce, so allocation is deterministic:

* priority sites (the East cafeteria by default) are served first;
* within a tier, machines order by serial so a re-run cannot reshuffle a finished
  machine;
* the ``pack_cap`` (18 packs) and ``trip_cap`` (8 site visits before Friday) bound
  how many machines can be restored, everything else stays on the shortage list.

Execution materializes a real ``pick_tickets`` hold per allocated row using the same
serialized units and lot/certificate fences as the manual ``hold-pack`` flow. The
partial unique indexes in migration 040 plus the existing pick-ticket constraints make
concurrent two-shift re-runs safe: a pack is never held twice and an already executed
machine keeps its original allocation. A re-run with the same ``plan_id`` is a pure
no-op for finished rows, so interruption never re-queues a completed machine or drops a
recorded shortage.
"""
from hashlib import sha256

from domain import assurance, catalogue, containment, inventory, machine
from domain.machine import message, number, reference, reject


DEFAULT_PACK_CAP = 18
DEFAULT_TRIP_CAP = 8
DEFAULT_PRIORITY_SITES = ("CAMPUS-E",)
MAX_SITES = 16


def _digest(*parts):
    return sha256("|".join(parts).encode()).hexdigest().upper()


def _int(body, name, default, low, high):
    if name not in body or body[name] is None:
        return default
    return number(body.get(name), name, low, high)


def _sites(body):
    value = body.get("priority_sites")
    if value is None:
        return list(DEFAULT_PRIORITY_SITES)
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SITES:
        reject(f"priority_sites needs 1..{MAX_SITES} site references")
    sites = [reference(item, "priority_sites") for item in value]
    if len(set(sites)) != len(sites):
        reject("priority_sites cannot list a site twice")
    return sites


def _affected_machines(conn, sku):
    """One row per machine reached by the recall, reusing the impact ruling."""
    impact = containment.affected(conn, {"sku": sku}, "admin")["affected"]
    if not impact:
        return []
    tickets = [row["ticket"] for row in impact]
    placeholders = ",".join("?" for _ in tickets)
    joined = conn.execute(f"""
        SELECT t.ticket, s.shortlist, s.serial, m.site
        FROM pick_tickets t
        JOIN shortlists s ON s.shortlist=t.shortlist
        JOIN machines m ON m.serial=s.serial
        WHERE t.ticket IN ({placeholders})
        ORDER BY m.site, s.serial
    """, tickets).fetchall()
    machines, seen = [], set()
    for pick in joined:
        if pick["serial"] in seen:
            continue
        seen.add(pick["serial"])
        machines.append({"serial": pick["serial"], "site": pick["site"],
                         "origin_ticket": pick["ticket"],
                         "origin_shortlist": pick["shortlist"]})
    return machines


def _stock_pool(conn, depot):
    """All currently available qualified units in the depot, grouped by SKU.

    Reuses ``inventory.available`` so the pool obeys the same lot, recall and
    pick-ticket fences as a manual reservation, and additionally hides units already
    promised by another remediation plan (even before that plan is executed).
    """
    planned = {
        row[0] for row in conn.execute(
            "SELECT chosen_unit FROM replacement_entries "
            "WHERE state='allocated' AND chosen_unit IS NOT NULL",
        )
    }
    pool = {}
    skus = [row[0] for row in conn.execute("""
        SELECT DISTINCT l.sku
        FROM pack_units u JOIN lot_controls l ON l.lot=u.lot
        WHERE l.state='approved' AND u.depot=?
          AND NOT EXISTS(SELECT 1 FROM sku_recalls r WHERE r.sku=l.sku)
    """, (depot,))]
    for sku in skus:
        if assurance.certificate(conn, sku) is None:
            continue
        units = [dict(row) for row in inventory.available(conn, sku, depot)
                 if row["unit"] not in planned]
        if units:
            pool[sku] = units
    return pool


def _eligible_skus(conn, machine_row, reading, fit_time, pool, preferred_sku=None):
    """SKUs that pass every fit/quality gate and still have a free unit."""
    candidates = []
    for sku, units in pool.items():
        if preferred_sku is not None and sku != preferred_sku:
            continue
        product = catalogue.lookup(conn, sku)
        if product["family"] not in ("ANY", machine_row["family"]):
            continue
        hazard, cert = assurance.eligibility(conn, sku, fit_time)
        if hazard:
            continue
        if machine.fit(product, machine_row, reading):
            continue
        candidates.append((sku, cert, units))
    candidates.sort(key=lambda item: item[0])
    return candidates


def _ranked(machines, priority):
    rank = {site: index for index, site in enumerate(priority)}
    return sorted(
        machines,
        key=lambda entry: (0 if entry["site"] in rank else 1,
                           rank.get(entry["site"], len(priority)),
                           entry["serial"]),
    )


def build_plan(conn, body, role):
    plan_id = reference(body.get("plan_id"), "plan_id")
    sku = reference(body.get("sku"), "sku")
    depot = reference(body.get("depot"), "depot")
    fit_time = number(body.get("fit_time"), "fit_time", 1, 4_000_000_000)
    pack_cap = _int(body, "pack_cap", DEFAULT_PACK_CAP, 0, 100_000)
    trip_cap = _int(body, "trip_cap", DEFAULT_TRIP_CAP, 0, 100_000)
    priority = _sites(body)
    preferred_sku = body.get("preferred_sku")
    if preferred_sku is not None:
        preferred_sku = reference(preferred_sku, "preferred_sku")
        catalogue.lookup(conn, preferred_sku)
    recall = assurance.recall_for(conn, sku)
    if recall is None:
        reject("Replacement plans start from an active SKU recall impact list",
               "no_recall", 409)

    existing = conn.execute("SELECT * FROM replacement_plans WHERE plan_id=?",
                            (plan_id,)).fetchone()
    if existing is not None:
        return plan_card(conn, {"plan_id": plan_id}, role)

    machines = _affected_machines(conn, sku)
    if not machines:
        reject("Recall impact list has no traced machines for this SKU",
               "no_impact", 409)
    already = {
        row[0] for row in conn.execute(
            "SELECT serial FROM replacement_entries WHERE state='allocated'",
        )
    }
    pool = _stock_pool(conn, depot)
    consumed = set()
    entries = []
    trips = {}
    allocations = 0
    seq = 0
    for target in _ranked(machines, priority):
        seq += 1
        machine_row = machine.read_machine(conn, target["serial"])
        reading = conn.execute(
            "SELECT * FROM interfaces WHERE serial=? AND revision=?",
            (target["serial"], machine_row["revision"]),
        ).fetchone()
        base = {**target, "seq": seq}

        def shortage(reason):
            entries.append({**base, "state": "short", "short_reason": reason,
                            "chosen_sku": None, "chosen_unit": None,
                            "trip_no": None, "team": None})

        if target["serial"] in already:
            shortage("already_allocated")
            continue
        if machine_row["retired"] or reading is None:
            shortage("machine_not_serviceable")
            continue
        if allocations >= pack_cap:
            shortage("pack_cap_reached")
            continue
        if len(trips) >= trip_cap and target["site"] not in trips:
            shortage("trip_cap_reached")
            continue
        choice = None
        for chosen_sku, cert, units in _eligible_skus(
            conn, machine_row, reading, fit_time, pool, preferred_sku,
        ):
            for unit in units:
                if unit["unit"] in consumed:
                    continue
                choice = (chosen_sku, unit, cert)
                break
            if choice is not None:
                break
        if choice is None:
            shortage("no_qualified_stock")
            continue
        chosen_sku, unit, cert = choice
        consumed.add(unit["unit"])
        if target["site"] not in trips:
            trips[target["site"]] = len(trips) + 1
        trip_no = trips[target["site"]]
        allocations += 1
        entries.append({**base, "state": "allocated", "short_reason": None,
                        "chosen_sku": chosen_sku, "chosen_unit": unit["unit"],
                        "trip_no": trip_no,
                        "team": "TEAM-A" if trip_no % 2 else "TEAM-B"})

    conn.execute(
        "INSERT INTO replacement_plans VALUES(?,?,?,?,?,?,?, 'planned', CURRENT_TIMESTAMP)",
        (plan_id, sku, depot, recall["bulletin"], pack_cap, trip_cap,
         message(",".join(priority), "priority_sites", 200)),
    )
    conn.executemany(
        "INSERT INTO replacement_entries"
        "(plan_id,seq,serial,site,origin_ticket,origin_shortlist,chosen_sku,"
        "chosen_unit,trip_no,team,state,short_reason,shortlist_id,ticket) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(plan_id, entry["seq"], entry["serial"], entry["site"],
          entry["origin_ticket"], entry["origin_shortlist"], entry["chosen_sku"],
          entry["chosen_unit"], entry["trip_no"], entry["team"], entry["state"],
          entry["short_reason"], None, None) for entry in entries],
    )
    return plan_card(conn, {"plan_id": plan_id}, role)


def _shortlist_ref(plan_id, serial):
    return "RP" + _digest(plan_id, serial)[:10]


def _ticket_ref(plan_id, serial):
    return "RT" + _digest(plan_id, serial)[:8]


def execute_plan(conn, body, role):
    plan_id = reference(body.get("plan_id"), "plan_id")
    plan = conn.execute("SELECT * FROM replacement_plans WHERE plan_id=?",
                        (plan_id,)).fetchone()
    if plan is None:
        reject("Replacement plan is not known", "unknown_plan", 404)
    fit_time = number(body.get("fit_time"), "fit_time", 1, 4_000_000_000)
    rows = conn.execute(
        "SELECT * FROM replacement_entries WHERE plan_id=? ORDER BY seq", (plan_id,),
    ).fetchall()

    held = short = 0
    for entry in rows:
        if entry["ticket"] is not None:
            held += 1
            continue
        if entry["state"] != "allocated":
            short += 1
            continue
        machine_row = machine.read_machine(conn, entry["serial"])
        reading = conn.execute(
            "SELECT * FROM interfaces WHERE serial=? AND revision=?",
            (entry["serial"], machine_row["revision"]),
        ).fetchone()
        product = catalogue.lookup(conn, entry["chosen_sku"])
        reason = None
        if machine_row["retired"] or reading is None:
            reason = "machine_not_serviceable"
        elif machine.fit(product, machine_row, reading):
            reason = "fit_changed"
        else:
            hazard, cert = assurance.eligibility(conn, entry["chosen_sku"], fit_time)
            if hazard:
                reason = hazard
            else:
                available = inventory.available(conn, entry["chosen_sku"], plan["depot"])
                unit = next((item for item in available
                             if item["unit"] == entry["chosen_unit"]), None)
                if unit is None:
                    reason = "pack_no_longer_available"
        if reason is not None:
            # A failed late re-check stays on the shortage list; the planned row and
            # every already-issued ticket around it are left untouched.
            conn.execute("""
                UPDATE replacement_entries
                SET state='short', short_reason=?, chosen_sku=NULL, chosen_unit=NULL,
                    trip_no=NULL, team=NULL
                WHERE plan_id=? AND seq=?
            """, (reason, plan_id, entry["seq"]))
            short += 1
            continue

        shortlist_id = _shortlist_ref(plan_id, entry["serial"])
        ticket = _ticket_ref(plan_id, entry["serial"])
        if conn.execute("SELECT 1 FROM shortlists WHERE shortlist=?",
                        (shortlist_id,)).fetchone() is None:
            conn.execute(
                "INSERT INTO shortlists VALUES(?,?,?,?,?,?,?,?)",
                (shortlist_id, entry["serial"], reading["revision"],
                 catalogue.generation(conn), fit_time, plan["depot"],
                 f"recall remediation {plan['bulletin']}", plan["sku"]),
            )
            conn.execute(
                "INSERT INTO shortlisted_packs VALUES(?,?,?,?,?)",
                (shortlist_id, entry["chosen_sku"], cert["revision"], 0.0, "{}"),
            )
        inventory.hold(conn, ticket, shortlist_id, unit, cert["revision"])
        conn.execute("""
            UPDATE replacement_entries
            SET shortlist_id=?, ticket=? WHERE plan_id=? AND seq=?
        """, (shortlist_id, ticket, plan_id, entry["seq"]))
        held += 1

    total = len(rows)
    status = "executed" if held == total else ("partial" if held else "planned")
    conn.execute("UPDATE replacement_plans SET status=? WHERE plan_id=?",
                 (status, plan_id))
    return plan_card(conn, {"plan_id": plan_id}, role)


def plan_card(conn, body, role):
    plan_id = reference(body.get("plan_id"), "plan_id")
    plan = conn.execute("SELECT * FROM replacement_plans WHERE plan_id=?",
                        (plan_id,)).fetchone()
    if plan is None:
        reject("Replacement plan is not known", "unknown_plan", 404)
    entries = [dict(row) for row in conn.execute(
        "SELECT * FROM replacement_entries WHERE plan_id=? ORDER BY seq", (plan_id,),
    )]
    trips = {}
    for entry in entries:
        if entry["trip_no"] is not None:
            trips.setdefault(entry["trip_no"], entry["site"])
    allocated = [entry for entry in entries if entry["state"] == "allocated"]
    shortage = [entry for entry in entries if entry["state"] == "short"]
    return {
        "plan_id": plan_id,
        "sku": plan["sku"],
        "depot": plan["depot"],
        "bulletin": plan["bulletin"],
        "pack_cap": plan["pack_cap"],
        "trip_cap": plan["trip_cap"],
        "priority_sites": plan["priority_sites"].split(","),
        "status": plan["status"],
        "restorable_before_friday": len(allocated),
        "still_short": len(shortage),
        "trips": [{"trip_no": number_, "site": site,
                   "team": "TEAM-A" if number_ % 2 else "TEAM-B"}
                  for number_, site in sorted(trips.items())],
        "entries": entries,
    }
