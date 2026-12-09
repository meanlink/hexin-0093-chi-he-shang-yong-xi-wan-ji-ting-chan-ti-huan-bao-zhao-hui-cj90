"""Serial receiving scans, clean stock lookup and atomic depot pick lifecycle."""
from hashlib import sha256
import json

from domain.assurance import lot_record, recall_for
from domain.machine import reference, reject
from runtime.errors import BusinessError


def parse_unit(entry):
    if not isinstance(entry, dict):
        return None, "row_type"
    try:
        return tuple(reference(entry.get(key), key) for key in ("unit", "depot", "bay")), None
    except BusinessError:
        return None, "bad_serial_or_location"


def receive(conn, body, role):
    lot = reference(body.get("lot"), "lot")
    docket = reference(body.get("docket"), "docket")
    scans = body.get("scans")
    if not isinstance(scans, list) or not 1 <= len(scans) <= 500:
        reject("Supply 1..500 receiving scans")
    fingerprint = sha256(json.dumps(scans, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    old = conn.execute("SELECT * FROM receiving_scans WHERE docket=?", (docket,)).fetchone()
    if old is not None:
        if (old["lot"], old["fingerprint"]) != (lot, fingerprint):
            reject("Receiving docket is attached to a different load", "docket_reuse", 409)
        return scan_report(conn, body, role)
    quality = lot_record(conn, lot)
    if quality["state"] == "recalled" or recall_for(conn, quality["sku"]):
        reject("Recalled lot is rejected at intake", "terminal_recall", 409)
    seen, accepted, issues = {}, [], []
    for line, scan in enumerate(scans, 1):
        values, failure = parse_unit(scan)
        if failure:
            issues.append({"line": line, "reason": failure})
            continue
        serial, depot, bay = values
        existing = conn.execute("SELECT lot,depot,bay FROM pack_units WHERE unit=?", (serial,)).fetchone()
        if serial in seen or existing is not None:
            first_location = tuple(existing) if existing is not None else seen[serial]
            condition = first_location != (lot, depot, bay)
            issues.append({"line": line, "unit": serial,
                           "reason": "conflicting_serial" if condition else "duplicate"})
            continue
        seen[serial] = (lot, depot, bay)
        accepted.append((serial, lot, depot, bay, docket))
    conn.execute("INSERT INTO receiving_scans VALUES(?,?,?,?,?)",
                 (docket, lot, fingerprint, len(accepted), json.dumps(issues)))
    conn.executemany("INSERT INTO pack_units VALUES(?,?,?,?,?)", accepted)
    return scan_report(conn, body, role)


def scan_report(conn, body, role):
    docket = reference(body.get("docket"), "docket")
    summary = conn.execute("SELECT * FROM receiving_scans WHERE docket=?", (docket,)).fetchone()
    if summary is None:
        reject("Receiving docket is not known", "unknown_docket", 404)
    return {"docket": docket, "lot": summary["lot"], "accepted": summary["applied"],
            "issues": json.loads(summary["issues"])}


def available(conn, sku, depot):
    return conn.execute("""
        SELECT u.unit,u.lot,u.depot,u.bay,l.revision AS lot_revision
        FROM pack_units u JOIN lot_controls l ON u.lot=l.lot
        WHERE l.sku=? AND l.state='approved' AND u.depot=?
          AND NOT EXISTS(SELECT 1 FROM pick_tickets t WHERE t.unit=u.unit AND t.state!='released')
          AND NOT EXISTS(SELECT 1 FROM sku_recalls r WHERE r.sku=l.sku)
        ORDER BY u.lot,u.bay,u.unit
    """, (sku, depot)).fetchall()


def shelf(conn, body, role):
    lot = reference(body.get("lot"), "lot")
    quality = lot_record(conn, lot)
    units = conn.execute("""
        SELECT u.unit,u.depot,u.bay,COALESCE(t.state,'open') AS stock_state
        FROM pack_units AS u LEFT JOIN pick_tickets AS t ON t.unit=u.unit AND t.state!='released'
        WHERE u.lot=? ORDER BY u.depot,u.bay,u.unit
    """, (lot,))
    return {"lot": lot, "quality": quality["state"], "quality_revision": quality["revision"],
            "sku_recalled": bool(recall_for(conn, quality["sku"])),
            "units": [dict(row) for row in units]}


def ticket_row(conn, ticket):
    row = conn.execute("""
        SELECT t.*,u.lot,u.depot,u.bay,l.sku
        FROM pick_tickets AS t JOIN pack_units AS u ON t.unit=u.unit
        JOIN lot_controls AS l ON u.lot=l.lot WHERE t.ticket=?
    """, (ticket,)).fetchone()
    if row is None:
        reject("Pick ticket not found", "unknown_ticket", 404)
    return row


def hold(conn, ticket, shortlist, unit, cert_revision):
    conn.execute("INSERT INTO pick_tickets VALUES(?,?,?,?,?,'held',NULL)",
                 (ticket, shortlist, unit["unit"], unit["lot_revision"], cert_revision))
    return dict(ticket_row(conn, ticket))


def resolve(conn, ticket, state, witness):
    current = ticket_row(conn, ticket)
    if current["state"] == state and current["witness"] == witness:
        return dict(current)
    changed = conn.execute(
        "UPDATE pick_tickets SET state=?, witness=? WHERE ticket=? AND state='held'",
        (state, witness, ticket),
    ).rowcount
    if not changed:
        reject("Only a held unit can be picked or released", "terminal_pick", 409)
    return dict(ticket_row(conn, ticket))


def release(conn, body, role):
    ticket = reference(body.get("ticket"), "ticket")
    witness = reference(body.get("release_sheet"), "release_sheet")
    return resolve(conn, ticket, "released", witness)


def note(conn, body, role):
    ticket = reference(body.get("ticket"), "ticket")
    return dict(ticket_row(conn, ticket))
