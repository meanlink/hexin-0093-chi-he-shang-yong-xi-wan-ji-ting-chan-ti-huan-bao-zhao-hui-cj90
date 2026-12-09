from domain.machine import fit
from domain.seed import ASK, GAUGE, MACHINE, PACK
from tests import DepotCase


class MachineTests(DepotCase):
    def test_asset_intake_retries_keep_gauge_history(self):
        result = self.call("register-machine", MACHINE)
        self.assertEqual(result["revision"], 1)
        history = self.call("machine-card", {"serial": MACHINE["serial"]})
        self.assertEqual(history["interfaces"][0]["proof"], GAUGE["gauge_ticket"])

    def test_machine_serial_cannot_move_without_intake_resolution(self):
        self.blocks("register-machine", {**MACHINE, "site": "OTHER"}, "serial_binding")

    def test_same_ticket_cannot_attest_a_different_measurement(self):
        self.blocks("gauge-interface", {**GAUGE, "bore_mm": 36}, "gauge_reuse")

    def test_gauge_at_stale_previous_revision_rejected(self):
        reading = self.remeasure(bore_mm=32)
        self.assertEqual(reading["revision"], 2)
        self.blocks("gauge-interface", {**GAUGE, "gauge_ticket": "G-333"}, "stale_measurement")

    def test_unmeasured_asset_cannot_search(self):
        serial = "OTHER-17"
        self.call("register-machine", {**MACHINE, "serial": serial, "asset_tag": "BENCH-123"})
        self.blocks("recommend-pack", {**ASK, "serial": serial}, "unmeasured", "viewer")

    def test_retired_machine_cannot_be_remeasured(self):
        self.call("decommission-machine", {"serial": MACHINE["serial"], "decommission_sheet": "DOC-15"})
        self.blocks("gauge-interface", {**GAUGE, "previous": 1, "gauge_ticket": "G-333"}, "retired_machine")

    def test_physical_mismatch_keeps_separate_reasons(self):
        actual = fit(PACK, {"family": "BLUEFIN"}, {**GAUGE, "mount": "thread", "bore_mm": 40})
        self.assertEqual(actual, ["fitting", "bore"])

    def test_numeric_boolean_gauge_is_invalid(self):
        self.blocks("gauge-interface", {**GAUGE, "voltage": True}, "invalid_input")
