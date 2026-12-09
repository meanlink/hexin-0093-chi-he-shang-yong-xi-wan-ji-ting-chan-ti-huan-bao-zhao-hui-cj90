"""Fuse search evidence, then issue and confirm serialized depot picks."""
import json
import time

from domain import assurance, catalogue, inventory, machine


LANE_WEIGHTS = {"identity": 3.0, "nomenclature": 1.25, "field": 1.5}
MIN_REQUEST_TIME = 1
MAX_REQUEST_TIME = 4_000_000_000


def reciprocal_ranks(lanes):
    combined = {}
    for lane, candidates in lanes.items():
        for rank, (sku, _) in enumerate(candidates, 1):
            combined.setdefault(sku, {})[lane] = rank
    results = []
    for sku, evidence in combined.items():
        rank_score = sum(LANE_WEIGHTS[lane] / (15 + rank) for lane, rank in evidence.items())
        results.append((sku, rank_score, evidence))
    return sorted(results, key=lambda item: (-item[1], item[0]))


def screen(conn, sku, asset, readings, fit_time, depot):
    product = catalogue.lookup(conn, sku)
    failures = machine.fit(product, asset, readings)
    hazard, approved = assurance.eligibility(conn, sku, fit_time)
    if hazard:
        failures.append(hazard)
    stock = inventory.available(conn, sku, depot)
    if not stock:
        failures.append("no_approved_stock")
    return failures, approved, stock


def recommend(conn, body, role):
    short = machine.reference(body.get("shortlist"), "shortlist")
    serial = machine.reference(body.get("serial"), "serial")
    depot = machine.reference(body.get("depot"), "depot")
    symptom = machine.message(body.get("symptom"), "symptom")
    if not catalogue.words(symptom):
        machine.reject("Supply searchable symptom text")
    previous = body.get("old_sku", "")
    if previous != "":
        previous = machine.reference(previous, "old_sku")
    stamp = machine.number(body.get("fit_time"), "fit_time", MIN_REQUEST_TIME, MAX_REQUEST_TIME)
    asset, readings = machine.current(conn, serial)
    generation = catalogue.generation(conn)
    if conn.execute("SELECT 1 FROM shortlists WHERE shortlist=?", (short,)).fetchone():
        machine.reject("Use a new shortlist reference for a new calculation", "duplicate_shortlist", 409)
    conn.execute("INSERT INTO shortlists VALUES(?,?,?,?,?,?,?,?)",
                 (short, serial, readings["revision"], generation, stamp, depot, symptom, previous))
    matches, rejected = [], []
    for sku, score, evidence in reciprocal_ranks(catalogue.lane_candidates(conn, symptom, previous)):
        failures, cert, stock = screen(conn, sku, asset, readings, stamp, depot)
        if failures:
            rejected.append({"sku": sku, "reasons": failures})
            continue
        matches.append({"sku": sku, "score": round(score, 8), "lanes": evidence,
                        "available": len(stock), "certificate": cert["certificate"]})
        conn.execute(
            "INSERT INTO shortlisted_packs VALUES(?,?,?,?,?)",
            (short, sku, cert["revision"], score, json.dumps(evidence, sort_keys=True)),
        )
    return {"shortlist": short, "serial": serial, "machine_revision": readings["revision"],
            "catalogue_generation": generation, "recommendations": matches, "excluded": rejected,
            "status": "ready" if matches else "review_required"}


def shortlist(conn, short):
    row = conn.execute("SELECT * FROM shortlists WHERE shortlist=?", (short,)).fetchone()
    if row is None:
        machine.reject("The shortlist is not known", "unknown_shortlist", 404)
    return row


def ensure_current(conn, saved):
    asset, readings = machine.current(conn, saved["serial"])
    if readings["revision"] != saved["revision"]:
        machine.reject("Machine interface changed since screening", "stale_measurement", 409)
    if catalogue.generation(conn) != saved["catalogue_generation"]:
        machine.reject("Parts catalogue changed since screening", "stale_catalogue", 409)
    return asset, readings


def reserve(conn, body, role):
    ticket = machine.reference(body.get("ticket"), "ticket")
    short = machine.reference(body.get("shortlist"), "shortlist")
    sku = machine.reference(body.get("sku"), "sku")
    saved = shortlist(conn, short)
    asset, readings = ensure_current(conn, saved)
    selected = conn.execute(
        "SELECT * FROM shortlisted_packs WHERE shortlist=? AND sku=?", (short, sku),
    ).fetchone()
    if selected is None:
        machine.reject("Pack was not eligible in this shortlist", "not_shortlisted", 409)
    failures, current_cert, units = screen(conn, sku, asset, readings, saved["fit_time"], saved["depot"])
    if "sku_recalled" in failures:
        machine.reject("A safety bulletin cancelled fulfillment", "terminal_recall", 409)
    if failures:
        machine.reject(f"Pack is no longer eligible ({', '.join(failures)})", "ineligible_pack", 409)
    if selected["cert_revision"] != current_cert["revision"]:
        machine.reject("Certificate changed since screening", "stale_certificate", 409)
    if conn.execute("SELECT 1 FROM pick_tickets WHERE ticket=?", (ticket,)).fetchone():
        machine.reject("This pick ticket already exists", "duplicate_ticket", 409)
    if conn.execute("SELECT 1 FROM pick_tickets WHERE shortlist=? AND state!='released'", (short,)).fetchone():
        machine.reject("Shortlist already has an active pick", "active_pick", 409)
    pick = inventory.hold(conn, ticket, short, units[0], current_cert["revision"])
    pick.update({"machine_revision": readings["revision"], "catalogue_generation": saved["catalogue_generation"],
                 "certificate": current_cert["certificate"], "scheduled_fit_time": saved["fit_time"]})
    return pick


def collect(conn, body, role):
    ticket = machine.reference(body.get("ticket"), "ticket")
    scanned = machine.reference(body.get("scanned_unit"), "scanned_unit")
    signoff = machine.reference(body.get("signed_slip"), "signed_slip")
    pick = inventory.ticket_row(conn, ticket)
    if scanned != pick["unit"]:
        machine.reject("Pallet scan is not the held physical unit", "wrong_unit", 409)
    if pick["state"] == "collected" and pick["witness"] == signoff:
        return dict(pick)
    if pick["state"] != "held":
        machine.reject("Ticket is no longer held", "terminal_pick", 409)
    saved = shortlist(conn, pick["shortlist"])
    asset, readings = ensure_current(conn, saved)
    actual_fit = max(saved["fit_time"], int(time.time()))
    reason, cert = assurance.eligibility(conn, pick["sku"], actual_fit)
    if reason:
        machine.reject(f"Pickup blocked by {reason}", reason, 409)
    if cert["revision"] != pick["cert_revision"]:
        machine.reject("Package certificate changed after the hold", "stale_certificate", 409)
    lot = assurance.lot_record(conn, pick["lot"])
    if lot["state"] != "approved" or lot["revision"] != pick["lot_revision"]:
        machine.reject("Lot approval changed after the hold", "stale_lot", 409)
    if machine.fit(catalogue.lookup(conn, pick["sku"]), asset, readings):
        machine.reject("Physical interface no longer compatible", "fit_changed", 409)
    return inventory.resolve(conn, ticket, "collected", signoff)


def history(conn, body, role):
    short = machine.reference(body.get("shortlist"), "shortlist")
    saved = shortlist(conn, short)
    serial = machine.read_machine(conn, saved["serial"])
    history_rows = conn.execute("""
        SELECT sku,score,cert_revision,lanes FROM shortlisted_packs
        WHERE shortlist=? ORDER BY score DESC,sku
    """, (short,))
    historical = [{**dict(row), "lanes": json.loads(row["lanes"])} for row in history_rows]
    tickets = [dict(row) for row in conn.execute(
        "SELECT ticket,unit,state FROM pick_tickets WHERE shortlist=? ORDER BY ticket", (short,),
    )]
    return {"selection": dict(saved), "historical_packs": historical, "tickets": tickets,
            "machine_unchanged": not serial["retired"] and serial["revision"] == saved["revision"],
            "catalogue_unchanged": catalogue.generation(conn) == saved["catalogue_generation"]}
