from unittest.mock import patch

from domain.seed import ASK, BOOK, CERT, PACK
from tests import DepotCase


class PickingTests(DepotCase):
    def test_fusion_retains_vendor_alias_manifest_and_field_evidence(self):
        result = self.suggest()
        self.assertEqual(result["recommendations"][0]["sku"], "FX34-A")
        self.assertEqual(set(result["recommendations"][0]["lanes"]), {"identity", "nomenclature", "field"})
        denied = {row["sku"]: row["reasons"] for row in result["excluded"]}
        self.assertIn("voltage", denied["FX55-N"])
        self.assertIn("no_approved_stock", denied["FX34-Q"])

    def test_changed_machine_revision_blocks_saved_recommendation(self):
        self.suggest()
        self.remeasure()
        self.blocks("hold-pack", BOOK, "stale_measurement", "operator")

    def test_catalogue_generation_change_requires_new_shortlist(self):
        self.suggest()
        self.call("ingest-bulletin", {"bulletin": "FEB-99", "rows": [
            {"kind": "name", "phrase": "pump core", "sku": PACK["sku"]},
        ]})
        self.blocks("hold-pack", BOOK, "stale_catalogue", "operator")

    def test_recalled_candidate_is_rejected_before_reservation(self):
        self.suggest()
        self.call("recall-pack", {"sku": PACK["sku"], "bulletin": "BAR-81", "reason": "seal suspected"})
        self.blocks("hold-pack", BOOK, "terminal_recall", "operator")

    def test_quarantine_and_reapproval_invalidate_pick_fence(self):
        self.suggest()
        self.hold()
        for revision, decision in ((2, "quarantined"), (3, "approved")):
            self.call("dispose-lot", {"lot": "LOT-A", "previous": revision, "decision": decision,
                                     "inspection": f"SHIFT-{revision}"})
        self.blocks("collect-pack", {"ticket": "PICK-04", "scanned_unit": "UNIT-A-0001",
                                    "signed_slip": "READY-01"}, "stale_lot", "operator")

    def test_certificate_rotation_after_hold_requires_fresh_screening(self):
        self.suggest()
        self.hold()
        self.call("certify-pack", {**CERT, "sku": PACK["sku"], "certificate": "CERT-44", "previous": 1})
        self.blocks("collect-pack", {"ticket": "PICK-04", "scanned_unit": "UNIT-A-0001",
                                    "signed_slip": "READY-01"}, "stale_certificate", "operator")

    def test_collection_checks_actual_clock_for_late_pickup(self):
        self.suggest()
        self.hold()
        with patch("domain.picking.time.time", return_value=CERT["valid_before"]):
            self.blocks("collect-pack", {"ticket": "PICK-04", "scanned_unit": "UNIT-A-0001",
                                        "signed_slip": "READY-01"}, "outside_certified_window", "operator")

    def test_collection_requires_exact_serial_and_preserves_signed_pick(self):
        self.suggest()
        held = self.hold()
        self.blocks("collect-pack", {"ticket": held["ticket"], "scanned_unit": "UNIT-A-0002",
                                    "signed_slip": "READY-03"}, "wrong_unit", "operator")
        with patch("domain.picking.time.time", return_value=ASK["fit_time"]):
            self.assertEqual(self.collect()["state"], "collected")
        self.assertEqual(self.collect()["witness"], "COLLECT-01")
        chosen = self.call("shortlist-history", {"shortlist": ASK["shortlist"]})
        self.assertEqual(chosen["tickets"][0]["unit"], "UNIT-A-0001")

    def test_one_request_cannot_hold_two_packs(self):
        self.suggest()
        self.hold()
        self.blocks("hold-pack", {**BOOK, "ticket": "PICK-SECOND"}, "active_pick", "operator")
