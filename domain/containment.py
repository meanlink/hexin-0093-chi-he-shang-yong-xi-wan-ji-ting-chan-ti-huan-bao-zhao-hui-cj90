"""Trace recalled units that already left the depot without rewriting pick history."""
from domain import assurance, inventory
from domain.machine import message, number, reference, reject


def ruling(conn, pick):
    recall = assurance.recall_for(conn, pick["sku"])
    if recall is not None:
        return recall["bulletin"], recall["reason"]
    lot = assurance.lot_record(conn, pick["lot"])
    if lot["state"] == "recalled":
        finding = conn.execute("SELECT evidence FROM lot_decisions WHERE lot=? AND revision=?",
                               (pick["lot"], lot["revision"])).fetchone()
        return finding["evidence"], "Lot recalled by depot inspection"
    return None


def affected(conn, body, role):
    sku = reference(body.get("sku"), "sku")
    rows = conn.execute("""
        SELECT t.ticket,t.unit,t.state,l.lot,l.sku,m.site,a.state AS field_state
        FROM pick_tickets t
        JOIN pack_units u ON u.unit=t.unit
        JOIN lot_controls l ON l.lot=u.lot
        JOIN shortlists s ON s.shortlist=t.shortlist
        JOIN machines m ON s.serial=m.serial
        LEFT JOIN field_advisories a ON a.ticket=t.ticket
        WHERE l.sku=? AND t.state IN ('held','collected')
        ORDER BY t.state,t.ticket
    """, (sku,))
    result = []
    for row in rows:
        warning = ruling(conn, row)
        if warning is None:
            continue
        disposition = row["field_state"] or ("requires_contact" if row["state"] == "collected" else "cancel_hold")
        result.append({**dict(row), "disposition": disposition, "bulletin": warning[0]})
    return {"sku": sku, "affected": result}


def advisory_row(conn, ticket):
    row = conn.execute("SELECT * FROM field_advisories WHERE ticket=?", (ticket,)).fetchone()
    if row is None:
        reject("No field advisory on this pick", "unknown_advisory", 404)
    return row


def open_notice(conn, body, role):
    ticket = reference(body.get("ticket"), "ticket")
    transmitted = reference(body.get("transmission"), "transmission")
    current = inventory.ticket_row(conn, ticket)
    if current["state"] != "collected":
        reject("Only a collected unit requires field contact", "stock_still_on_site", 409)
    warning = ruling(conn, current)
    if warning is None:
        reject("Quarantine alone does not create a recall advisory", "no_recall", 409)
    bulletin, reason = warning
    conn.execute("INSERT INTO field_advisories VALUES(?,?,?,?,'open') ON CONFLICT(ticket) DO NOTHING",
                 (ticket, bulletin, transmitted, reason))
    row = advisory_row(conn, ticket)
    if row["opened_by"] != transmitted:
        reject("A field advisory has already been transmitted", "already_notified", 409)
    return report(conn, body, role)


def confirm(conn, body, role):
    ticket = reference(body.get("ticket"), "ticket")
    receipt = reference(body.get("receipt"), "receipt")
    expected = number(body.get("previous"), "previous", 0, 100_000)
    detail = message(body.get("detail"), "detail")
    action = body.get("action")
    if action not in ("isolated", "escalated"):
        reject("Use isolated for secured stock or escalated for an active installation")
    advisory = advisory_row(conn, ticket)
    earlier = conn.execute("SELECT * FROM field_responses WHERE receipt=?", (receipt,)).fetchone()
    if earlier:
        if tuple(earlier) == (ticket, expected + 1, receipt, action, detail):
            return report(conn, body, role)
        reject("Field receipt is already attached to another response", "receipt_reuse", 409)
    revision = conn.execute("SELECT COALESCE(MAX(revision),0) FROM field_responses WHERE ticket=?", (ticket,)).fetchone()[0]
    if revision != expected:
        reject("Field reply changed since review", "stale_field_reply", 409)
    if advisory["state"] == "isolated" or advisory["state"] == action:
        reject("Field disposition cannot take this transition", "unchanged_field_state", 409)
    conn.execute("INSERT INTO field_responses VALUES(?,?,?,?,?)",
                 (ticket, revision + 1, receipt, action, detail))
    conn.execute("UPDATE field_advisories SET state=? WHERE ticket=?", (action, ticket))
    return report(conn, body, role)


def report(conn, body, role):
    ticket = reference(body.get("ticket"), "ticket")
    advisory = advisory_row(conn, ticket)
    responses = conn.execute("SELECT * FROM field_responses WHERE ticket=? ORDER BY revision", (ticket,))
    return {"notice": dict(advisory), "field_history": [dict(row) for row in responses]}
