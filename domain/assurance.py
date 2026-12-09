"""Electrical certificates, depot quality decisions and terminal recalls."""
from domain import catalogue
from domain.machine import message, number, reference, reject


def certificate(conn, sku):
    return conn.execute(
        "SELECT * FROM certificates WHERE sku=? ORDER BY revision DESC LIMIT 1", (sku,),
    ).fetchone()


def recall_for(conn, sku):
    return conn.execute("SELECT * FROM sku_recalls WHERE sku=?", (sku,)).fetchone()


def issue_certificate(conn, body, role):
    sku = reference(body.get("sku"), "sku")
    catalogue.lookup(conn, sku)
    if recall_for(conn, sku) is not None:
        reject("A recalled SKU cannot be recertified", "terminal_recall", 409)
    witness = reference(body.get("certificate"), "certificate")
    earliest = number(body.get("valid_from"), "valid_from", 1, 4_000_000_000)
    latest = number(body.get("valid_before"), "valid_before", earliest + 1, 4_000_000_000)
    if latest - earliest > 366 * 86400:
        reject("Certificate validity cannot exceed one year")
    previous = number(body.get("previous"), "previous", 0, 100_000)
    active = certificate(conn, sku)
    existing = conn.execute("SELECT * FROM certificates WHERE certificate=?", (witness,)).fetchone()
    if existing is not None:
        if tuple(existing) == (sku, previous + 1, witness, earliest, latest):
            return dict(existing)
        reject("Certificate already identifies different coverage", "certificate_reuse", 409)
    if previous != (0 if active is None else active["revision"]):
        reject("Certificate was superseded before approval", "stale_certificate", 409)
    if active and earliest < active["valid_from"]:
        reject("Replacement certificate cannot backdate coverage", "backdated_certificate", 409)
    conn.execute("INSERT INTO certificates VALUES(?,?,?,?,?)",
                 (sku, previous + 1, witness, earliest, latest))
    return dict(certificate(conn, sku))


def lot_record(conn, lot):
    row = conn.execute("SELECT * FROM lot_controls WHERE lot=?", (lot,)).fetchone()
    if row is None:
        reject("Lot has no intake seal", "unknown_lot", 404)
    return row


def intake(conn, body, role):
    lot = reference(body.get("lot"), "lot")
    sku = reference(body.get("sku"), "sku")
    seal = reference(body.get("seal"), "seal")
    catalogue.lookup(conn, sku)
    if recall_for(conn, sku):
        reject("Recalled pack cannot be accepted", "terminal_recall", 409)
    exists = conn.execute(
        "INSERT INTO lot_controls VALUES(?,?,?,'quarantined',1) ON CONFLICT(lot) DO NOTHING",
        (lot, sku, seal),
    ).rowcount
    row = lot_record(conn, lot)
    if (row["sku"], row["seal"]) != (sku, seal):
        reject("Lot intake conflicts with the arrival seal", "lot_binding", 409)
    if exists:
        conn.execute("INSERT INTO lot_decisions VALUES(?,1,'quarantined',?)", (lot, seal))
    return dict(row)


def inspect_lot(conn, body, role):
    lot = reference(body.get("lot"), "lot")
    evidence = reference(body.get("inspection"), "inspection")
    target = body.get("decision")
    if target not in ("approved", "quarantined", "recalled"):
        reject("Unknown lot disposition")
    expected = number(body.get("previous"), "previous", 1, 100_000)
    row = lot_record(conn, lot)
    historical = conn.execute("SELECT * FROM lot_decisions WHERE evidence=?", (evidence,)).fetchone()
    if historical is not None:
        if (historical["lot"], historical["state"], historical["revision"]) == (lot, target, expected + 1):
            return {"lot": lot, "state": target, "revision": expected + 1}
        reject("Inspection evidence already recorded", "inspection_reuse", 409)
    if row["state"] == "recalled" or recall_for(conn, row["sku"]):
        reject("Recall is terminal", "terminal_recall", 409)
    if row["revision"] != expected:
        reject("Lot was reinspected during review", "stale_inspection", 409)
    if row["state"] == target:
        reject("There is no disposition change to approve", "unchanged_disposition", 409)
    conn.execute("INSERT INTO lot_decisions VALUES(?,?,?,?)", (lot, expected + 1, target, evidence))
    conn.execute("UPDATE lot_controls SET state=?, revision=? WHERE lot=?", (target, expected + 1, lot))
    return {"lot": lot, "state": target, "revision": expected + 1}


def recall_sku(conn, body, role):
    sku = reference(body.get("sku"), "sku")
    catalogue.lookup(conn, sku)
    bulletin = reference(body.get("bulletin"), "bulletin")
    reason = message(body.get("reason"), "reason")
    conn.execute("INSERT INTO sku_recalls VALUES(?,?,?) ON CONFLICT(sku) DO NOTHING",
                 (sku, bulletin, reason))
    row = recall_for(conn, sku)
    if (row["bulletin"], row["reason"]) != (bulletin, reason):
        reject("An existing recall cannot be replaced", "terminal_recall", 409)
    return dict(row)


def eligibility(conn, sku, fit_time):
    if recall_for(conn, sku):
        return "sku_recalled", None
    active = certificate(conn, sku)
    if active is None:
        return "uncertified", None
    if not active["valid_from"] <= fit_time < active["valid_before"]:
        return "outside_certified_window", active
    return None, active


def assurance_note(conn, body, role):
    lot = reference(body.get("lot"), "lot")
    row = lot_record(conn, lot)
    active, recall = certificate(conn, row["sku"]), recall_for(conn, row["sku"])
    return {"lot": dict(row), "certificate": dict(active) if active is not None else None,
            "recall": dict(recall) if recall is not None else None,
            "decisions": [dict(entry) for entry in conn.execute(
                "SELECT revision,state,evidence FROM lot_decisions WHERE lot=? ORDER BY revision", (lot,),
            )]}
