from domain.catalogue import normalized
from domain.seed import BULLETIN, PACK
from tests import DepotCase


class CatalogueTests(DepotCase):
    def test_dirty_bulletin_does_not_poison_other_lanes(self):
        report = self.call("bulletin-report", BULLETIN)
        self.assertEqual(report["added"], 6)
        self.assertEqual(report["rejected"], [
            {"line": 2, "reason": "duplicate"}, {"line": 7, "reason": "unknown_pack"},
            {"line": 8, "reason": "empty_phrase"},
        ])

    def test_bulletin_cannot_be_rewritten_under_original_reference(self):
        self.blocks("ingest-bulletin", {**BULLETIN, "rows": BULLETIN["rows"][:1]}, "bulletin_reuse")

    def test_identical_bulletin_retry_does_not_change_generation(self):
        first = self.call("pack-card", {"sku": PACK["sku"]})
        self.call("ingest-bulletin", BULLETIN)
        second = self.call("pack-card", {"sku": PACK["sku"]})
        self.assertEqual(first, second)

    def test_model_needs_new_sku_when_rated_bore_changes(self):
        self.blocks("register-pack", {**PACK, "max_bore": 42}, "immutable_sku")

    def test_nfkc_unifies_depot_label_character_width(self):
        self.assertEqual(normalized("ＣＩＲＣＵＬＡＴＩＯＮ\u00a0Chamber"), "circulation chamber")

    def test_all_invalid_bulletin_keeps_current_generation(self):
        before = self.call("pack-card", {"sku": PACK["sku"]})["catalogue_generation"]
        response = self.call("ingest-bulletin", {"bulletin": "BROKEN-FX", "rows": [
            {"kind": "successor", "phrase": PACK["sku"], "sku": PACK["sku"]}, 49, {"kind": "part"}
        ]})
        self.assertEqual(response["catalogue_generation"], before)
        self.assertEqual([row["reason"] for row in response["rejected"]],
                         ["self_successor", "row_type", "cross_ref_kind"])
