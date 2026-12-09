"""Seed the North Quay repair depot and replay an urgent fitting request."""
from domain.commands import OPERATIONS
from domain.machine import reject
from runtime.errors import BusinessError

MACHINE = {"serial": "DW-BLUE-17", "family": "BLUEFIN", "site": "CAMPUS-E", "asset_tag": "BAY-WASH-03"}
GAUGE = {"serial": MACHINE["serial"], "previous": 0, "gauge_ticket": "G-220",
         "mount": "flange", "voltage": 230, "bore_mm": 34}
PACK = {"sku": "FX34-A", "family": "BLUEFIN", "mount": "flange", "voltage": 230,
        "min_bore": 31, "max_bore": 36, "description": "heater circulation pressure chamber"}
CERT = {"certificate": "REG-443", "previous": 0, "valid_from": 1_790_000_000,
        "valid_before": 1_820_000_000}
ASK = {"shortlist": "FIND-81", "serial": MACHINE["serial"], "depot": "NORTH",
       "symptom": "circulation pressure leak", "old_sku": "DISCO-033", "fit_time": 1_802_760_000}
BOOK = {"ticket": "PICK-04", "shortlist": ASK["shortlist"], "sku": PACK["sku"]}
BULLETIN = {"bulletin": "NOV-FX", "rows": [
    {"kind": "name", "sku": "FX34-A", "phrase": "circulation chamber"},
    {"kind": "name", "sku": "FX34-A", "phrase": "  CIRCULATION chamber "},
    {"kind": "symptom", "sku": "FX34-A", "phrase": "circulation pressure leak"},
    {"kind": "successor", "sku": "FX34-A", "phrase": "DISCO-033"},
    {"kind": "symptom", "sku": "FX55-N", "phrase": "circulation pressure"},
    {"kind": "symptom", "sku": "FX34-Q", "phrase": "pressure leak"},
    {"kind": "name", "sku": "FX-MISSING", "phrase": "pressure cartridge"},
    {"kind": "name", "sku": "FX34-A", "phrase": "---"},
    {"kind": "name", "sku": "FX34-R", "phrase": "pressure chamber"},
]}
RECEIPT = {"docket": "R-A1", "lot": "LOT-A", "scans": [
    {"unit": "UNIT-A-0001", "depot": "NORTH", "bay": "BIN-10"},
    {"unit": "UNIT-A-0001", "depot": "NORTH", "bay": "BIN-10"},
    {"unit": "loose sticker", "depot": "NORTH", "bay": "BIN-11"},
    {"unit": "UNIT-A-0020", "depot": "SOUTH", "bay": "BIN-12"},
    {"unit": "UNIT-A-0002", "depot": "NORTH", "bay": "BIN-20"},
]}


def run(conn, name, body, role="admin"):
    command, roles = OPERATIONS[name]
    if role not in roles:
        reject("Command is unavailable to this role", "forbidden", 403)
    return command(conn, body, role)


def seed(conn):
    count = conn.execute("SELECT COUNT(*) FROM machines WHERE serial=?", (MACHINE["serial"],)).fetchone()[0]
    if count == 0:
        run(conn, "register-machine", MACHINE)
        run(conn, "gauge-interface", GAUGE)
        for sku, lot, changes in (
            ("FX34-A", "LOT-A", {}),
            ("FX55-N", "LOT-N", {"voltage": 400}),
            ("FX34-Q", "LOT-Q", {}),
            ("FX34-R", "LOT-R", {}),
        ):
            run(conn, "register-pack", {**PACK, "sku": sku, **changes})
            run(conn, "certify-pack", {**CERT, "sku": sku, "certificate": f"REG-{lot}"})
            run(conn, "receive-lot", {"lot": lot, "sku": sku, "seal": f"SEAL-{lot}"})
            if lot != "LOT-Q":
                run(conn, "dispose-lot", {"lot": lot, "previous": 1, "decision": "approved",
                                         "inspection": f"QA-{lot}"})
            if lot != "LOT-A":
                run(conn, "receive-serials", {"docket": f"R-{lot}", "lot": lot, "scans": [
                    {"unit": f"UNIT-{lot}", "depot": "NORTH", "bay": "BIN-60"},
                ]})
        run(conn, "ingest-bulletin", BULLETIN)
        run(conn, "receive-serials", RECEIPT)
    return {"machine": MACHINE["serial"], "bulletin": BULLETIN["bulletin"], "depot": ASK["depot"]}


def demo(conn):
    dirty = {
        "supplier": run(conn, "bulletin-report", BULLETIN),
        "scanner": run(conn, "scan-report", RECEIPT),
    }
    options = run(conn, "recommend-pack", ASK, "viewer")
    reserved = run(conn, "hold-pack", BOOK, "operator")
    run(conn, "dispose-lot", {"lot": "LOT-A", "previous": 2, "decision": "quarantined",
                            "inspection": "RECHECK-61"})
    caught_failure = None
    try:
        run(conn, "collect-pack", {"ticket": BOOK["ticket"], "scanned_unit": reserved["unit"],
                                  "signed_slip": "SIGNED-61"}, "operator")
    except BusinessError as error:
        caught_failure = error.payload()
    if caught_failure is None or caught_failure["error"] != "stale_lot":
        raise RuntimeError("Quarantined inventory must block pickup")
    released = run(conn, "release-ticket", {"ticket": BOOK["ticket"], "release_sheet": "CANCEL-61"})
    fresh = run(conn, "recommend-pack", {**ASK, "shortlist": "FIND-82"}, "viewer")
    return {"dirty_data": dirty, "initial_search": options, "held": reserved, "pickup_blocked": caught_failure,
            "released": released, "recalculated": fresh}
