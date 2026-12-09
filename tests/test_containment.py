from unittest.mock import patch

from domain.seed import ASK, BOOK, PACK
from tests import DepotCase


class ContainmentTests(DepotCase):
    def shipped_unit(self):
        self.suggest()
        self.hold()
        with patch("domain.picking.time.time", return_value=ASK["fit_time"]):
            self.collect()

    def recall(self):
        return self.call("recall-pack", {"sku": PACK["sku"], "bulletin": "RG-51", "reason": "detached bushing"})

    def test_recalled_pick_remains_traced_to_end_customer(self):
        self.shipped_unit()
        self.recall()
        impacted = self.call("recall-impact", {"sku": PACK["sku"]}, "operator")
        self.assertEqual(impacted["affected"][0]["site"], "CAMPUS-E")
        self.assertEqual(impacted["affected"][0]["disposition"], "requires_contact")
        self.assertEqual(impacted["affected"][0]["bulletin"], "RG-51")

    def test_warehouse_hold_requires_cancellation_not_field_contact(self):
        self.suggest()
        self.hold()
        self.recall()
        self.assertEqual(self.call("recall-impact", {"sku": PACK["sku"]})["affected"][0]["disposition"],
                         "cancel_hold")
        self.blocks("send-field-advisory", {"ticket": BOOK["ticket"], "transmission": "MSG-15"},
                    "stock_still_on_site")

    def test_lot_approval_cannot_be_used_for_unrelated_field_notice(self):
        self.shipped_unit()
        self.blocks("send-field-advisory", {"ticket": BOOK["ticket"], "transmission": "MSG-15"}, "no_recall")

    def test_escalated_installation_can_be_isolated_once_with_new_witness(self):
        self.shipped_unit()
        self.recall()
        self.call("send-field-advisory", {"ticket": BOOK["ticket"], "transmission": "MSG-15"})
        response = {"ticket": BOOK["ticket"], "receipt": "RETURN-28", "previous": 0,
                    "detail": "Workshop confirms installed pump", "action": "escalated"}
        self.call("confirm-field-response", response, "operator")
        closed = {**response, "receipt": "RETURN-29", "previous": 1,
                  "detail": "Campus isolated pump", "action": "isolated"}
        current = self.call("confirm-field-response", closed, "operator")
        self.assertEqual([row["state"] for row in current["field_history"]], ["escalated", "isolated"])
        self.blocks("confirm-field-response", {**response, "receipt": "RETURN-30", "previous": 2},
                    "unchanged_field_state", "operator")
