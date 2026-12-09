"""Permissions for workshop, depot and assurance operations."""
from domain import assurance, catalogue, containment, inventory, machine, picking, remediation

ADMIN = {"admin"}
STAFF = {"admin", "operator"}
ALL = {"admin", "operator", "viewer"}
OPERATIONS = {
    "register-machine": (machine.upsert_machine, STAFF),
    "gauge-interface": (machine.measure, STAFF),
    "decommission-machine": (machine.decommission, ADMIN),
    "machine-card": (machine.inspect_machine, STAFF),
    "register-pack": (catalogue.register, ADMIN),
    "ingest-bulletin": (catalogue.import_bulletin, ADMIN),
    "bulletin-report": (catalogue.bulletin_report, STAFF),
    "pack-card": (catalogue.pack_note, ALL),
    "certify-pack": (assurance.issue_certificate, ADMIN),
    "receive-lot": (assurance.intake, STAFF),
    "dispose-lot": (assurance.inspect_lot, ADMIN),
    "recall-pack": (assurance.recall_sku, ADMIN),
    "quality-history": (assurance.assurance_note, STAFF),
    "recall-impact": (containment.affected, STAFF),
    "plan-replacement": (remediation.build_plan, STAFF),
    "execute-replacement": (remediation.execute_plan, STAFF),
    "replacement-plan": (remediation.plan_card, ALL),
    "send-field-advisory": (containment.open_notice, STAFF),
    "confirm-field-response": (containment.confirm, STAFF),
    "field-advisory": (containment.report, STAFF),
    "receive-serials": (inventory.receive, STAFF),
    "scan-report": (inventory.scan_report, STAFF),
    "shelf-card": (inventory.shelf, STAFF),
    "release-ticket": (inventory.release, STAFF),
    "ticket-card": (inventory.note, STAFF),
    "recommend-pack": (picking.recommend, ALL),
    "hold-pack": (picking.reserve, STAFF),
    "collect-pack": (picking.collect, STAFF),
    "shortlist-history": (picking.history, STAFF),
}

NO_REPLAY = {
    "machine-card", "bulletin-report", "pack-card", "quality-history", "scan-report",
    "shelf-card", "ticket-card", "recommend-pack", "shortlist-history", "hold-pack",
    "field-advisory", "recall-impact", "replacement-plan",
}
