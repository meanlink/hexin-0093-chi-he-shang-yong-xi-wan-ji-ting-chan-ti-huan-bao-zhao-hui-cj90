from domain.seed import CERT, PACK
from tests import DepotCase


class AssuranceTests(DepotCase):
    def test_certificate_upper_bound_is_exclusive(self):
        result = self.suggest(fit_time=CERT["valid_before"])
        self.assertTrue(all("outside_certified_window" in row["reasons"] for row in result["excluded"]))
        self.assertEqual(result["status"], "review_required")

    def test_terminal_recall_blocks_recertification_and_reinspection(self):
        self.call("recall-pack", {"sku": PACK["sku"], "bulletin": "BAR-76", "reason": "seal suspected"})
        self.blocks("certify-pack", {**CERT, "sku": PACK["sku"]}, "terminal_recall")
        self.blocks("dispose-lot", {"lot": "LOT-A", "previous": 2, "inspection": "REC-05",
                                   "decision": "approved"}, "terminal_recall")

    def test_receiving_a_lot_never_approves_it(self):
        intake = self.call("receive-lot", {"lot": "LOT-Z", "sku": PACK["sku"], "seal": "SEAL-Z"})
        self.assertEqual((intake["state"], intake["revision"]), ("quarantined", 1))

    def test_stale_inspection_cannot_reverse_quarantine(self):
        self.call("dispose-lot", {"lot": "LOT-A", "previous": 2, "inspection": "REC-15",
                                 "decision": "quarantined"})
        self.blocks("dispose-lot", {"lot": "LOT-A", "previous": 2, "inspection": "AP-15",
                                   "decision": "approved"}, "stale_inspection")

    def test_certificate_rotation_must_not_backdate(self):
        self.blocks("certify-pack", {**CERT, "certificate": "CERT-02", "previous": 1,
                                    "sku": PACK["sku"], "valid_from": CERT["valid_from"] - 1},
                    "backdated_certificate")

    def test_operator_cannot_issue_or_recall(self):
        self.blocks("recall-pack", {"sku": PACK["sku"], "bulletin": "RB-52", "reason": "excess wear"},
                    "forbidden", "operator")
        self.blocks("certify-pack", {**CERT, "sku": PACK["sku"]}, "forbidden", "operator")

    def test_quality_chain_survives_certification_and_recall(self):
        self.call("recall-pack", {"sku": PACK["sku"], "bulletin": "STOP-42", "reason": "broken fitting"})
        report = self.call("quality-history", {"lot": "LOT-A"})
        self.assertEqual([row["state"] for row in report["decisions"]], ["quarantined", "approved"])
        self.assertEqual(report["recall"]["bulletin"], "STOP-42")
        self.assertEqual(report["certificate"]["certificate"], "REG-LOT-A")
