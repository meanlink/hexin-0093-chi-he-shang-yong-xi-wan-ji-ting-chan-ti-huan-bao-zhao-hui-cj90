from concurrent.futures import ThreadPoolExecutor

from domain.seed import RECEIPT
from tests import DepotCase


class InventoryTests(DepotCase):
    def test_scanner_damage_keeps_accepted_units(self):
        result = self.call("receive-serials", RECEIPT)
        self.assertEqual(result["accepted"], 3)
        self.assertEqual(result["issues"], [
            {"line": 2, "reason": "duplicate", "unit": "UNIT-A-0001"},
            {"line": 3, "reason": "bad_serial_or_location"},
        ])

    def test_same_docket_cannot_be_replayed_with_other_lines(self):
        self.blocks("receive-serials", {**RECEIPT, "scans": RECEIPT["scans"][:1]}, "docket_reuse")

    def test_second_location_for_known_serial_is_quarantined_in_report(self):
        result = self.call("receive-serials", {**RECEIPT, "docket": "R-BAD", "scans": [
            {"unit": "UNIT-A-0001", "depot": "NORTH", "bay": "BIN-12"},
        ]})
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(result["issues"][0]["reason"], "conflicting_serial")

    def test_concurrent_holds_choose_distinct_physical_serials(self):
        self.suggest()
        self.suggest(shortlist="FIND-827")
        claims = [("PICK-T1", "FIND-81"), ("PICK-T2", "FIND-827")]

        def claim(args):
            ticket, shortlist = args
            return self.hold(ticket=ticket, shortlist=shortlist)["unit"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            units = list(pool.map(claim, claims))
        self.assertEqual(set(units), {"UNIT-A-0001", "UNIT-A-0002"})

    def test_release_restores_same_serial_to_available_stock(self):
        self.suggest()
        first = self.hold()["unit"]
        note = self.call("release-ticket", {"ticket": "PICK-04", "release_sheet": "BACK-5"})
        self.assertEqual(note["state"], "released")
        self.assertEqual(first, self.hold(ticket="PICK-05")["unit"])

    def test_other_depot_is_not_used_when_local_shelves_are_empty(self):
        self.suggest()
        self.hold()
        self.suggest(shortlist="FIND-827")
        self.hold(ticket="PICK-05", shortlist="FIND-827")
        rejected = self.suggest(shortlist="OTHER-REQ")
        blocked = {row["sku"]: row["reasons"] for row in rejected["excluded"]}
        self.assertIn("no_approved_stock", blocked["FX34-A"])
        shelf = self.call("shelf-card", {"lot": "LOT-A"})
        remaining = [unit for unit in shelf["units"] if unit["stock_state"] == "open"]
        self.assertEqual([row["depot"] for row in remaining], ["SOUTH"])
