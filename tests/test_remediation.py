"""Recall remediation: executable replacement allocation under scarce packs."""
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import seed
from domain.commands import OPERATIONS
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import connect

FIT_TIME = 1_802_760_000
SITE_COUNTS = (("CAMPUS-E", 210), ("CAMPUS-W", 80), ("CAMPUS-N", 60), ("CAMPUS-S", 50))


def run(conn, name, body, role="admin"):
    return OPERATIONS[name][0](conn, body, role)


class RemediationCase(unittest.TestCase):
    """A 400-machine fleet: every machine holds a recalled pack, 18 replacements exist."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "fleet.db"
        seed(self.db)
        with connect(self.db) as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._build(conn)
            conn.commit()

    def _build(self, conn):
        # Recalled legacy SKU and a qualified replacement, identical fitting envelope.
        for sku in ("OLD-PUMP", "NEW-PUMP"):
            conn.execute(
                "INSERT INTO pack_definitions VALUES(?,?,?,?,?,?,?)",
                (sku, "BLUEFIN", "flange", 230, 31, 36, "circulation pressure chamber"),
            )
            conn.execute(
                "INSERT INTO certificates VALUES(?,?,?,?,?)",
                (sku, 1, f"CERT-{sku}", 1_790_000_000, 1_820_000_000),
            )
        # One recalled lot with one serialized unit per machine (400 units).
        conn.execute("INSERT INTO lot_controls VALUES(?,?,?, 'recalled', 2)",
                     ("LOT-OLD", "OLD-PUMP", "SEAL-OLD"))
        conn.execute("INSERT INTO lot_decisions VALUES(?,?,?,?)",
                     ("LOT-OLD", 2, "recalled", "QA-OLD-RECALL"))
        conn.execute("INSERT INTO sku_recalls VALUES(?,?,?)",
                     ("OLD-PUMP", "BULLETIN-400", "detached bushing"))
        # Two approved replacement lots with 9 units each: exactly 18 qualified packs.
        for lot in ("LOT-NEW-1", "LOT-NEW-2"):
            conn.execute("INSERT INTO lot_controls VALUES(?,?,?, 'approved', 2)",
                         (lot, "NEW-PUMP", f"SEAL-{lot}"))
            conn.execute("INSERT INTO lot_decisions VALUES(?,?,?,?)",
                         (lot, 2, "approved", f"QA-{lot}"))
        machines, interfaces, old_units, new_units = [], [], [], []
        serials, asset = [], 1000
        for site, count in SITE_COUNTS:
            for index in range(1, count + 1):
                serial = f"DW-{site[-1]}-{index:03d}"
                serials.append(serial)
                machines.append((serial, "BLUEFIN", site, f"TAG-{asset}", 1))
                interfaces.append((serial, 1, "flange", 230, 34, f"G-{asset}"))
                old_units.append((f"OLD-{asset}", "LOT-OLD", "NORTH", "BIN-OLD", "D-OLD"))
                asset += 1
        for index in range(1, 401):
            lot = "LOT-NEW-1" if index <= 200 else "LOT-NEW-2"
            new_units.append((f"NEW-{index:04d}", lot, "NORTH", f"BIN-{index}", "D-NEW"))
        conn.execute("INSERT INTO receiving_scans VALUES(?,?,?,?,?)",
                     ("D-OLD", "LOT-OLD", "fp-old", 400, "[]"))
        conn.execute("INSERT INTO receiving_scans VALUES(?,?,?,?,?)",
                     ("D-NEW", "LOT-NEW-1", "fp-new", 400, "[]"))
        conn.executemany("INSERT INTO machines VALUES(?,?,?,?,?,NULL)", machines)
        conn.executemany("INSERT INTO interfaces VALUES(?,?,?,?,?,?)", interfaces)
        conn.executemany("INSERT INTO pack_units VALUES(?,?,?,?,?)", old_units + new_units)
        # Each recalled machine has a held/collected pick of the recalled SKU, which is
        # what the existing recall-impact list traces.
        shortlists, picks = [], []
        for offset, serial in enumerate(serials):
            short = f"SL-{offset:04d}"
            unit = f"OLD-{1000 + offset}"
            shortlists.append((short, serial, 1, 0, FIT_TIME, "NORTH",
                               "circulation pressure leak", "OLD-PUMP"))
            picks.append((f"TK-{offset:04d}", short, unit, 2, 1,
                          "held" if offset % 2 else "collected",
                          None if offset % 2 else f"SIGN-{offset:04d}"))
        conn.executemany("INSERT INTO shortlists VALUES(?,?,?,?,?,?,?,?)", shortlists)
        conn.executemany("INSERT INTO pick_tickets VALUES(?,?,?,?,?,?,?)", picks)
        self.serials = serials

    def call(self, name, body=None, role="admin", key=None):
        return invoke(name, body or {}, role, self.db, key)

    def plan(self, **changes):
        body = {"plan_id": "PLAN-400", "sku": "OLD-PUMP", "depot": "NORTH",
                "fit_time": FIT_TIME, "preferred_sku": "NEW-PUMP"}
        body.update(changes)
        return self.call("plan-replacement", body, "operator")

    def execute(self, **changes):
        body = {"plan_id": "PLAN-400", "fit_time": FIT_TIME}
        body.update(changes)
        return self.call("execute-replacement", body, "operator")


class PlanBuildTests(RemediationCase):
    def test_plan_covers_all_400_and_caps_at_eighteen_packs(self):
        result = self.plan()
        self.assertEqual(len(result["entries"]), 400)
        self.assertEqual(result["restorable_before_friday"], 18)
        self.assertEqual(result["still_short"], 382)
        self.assertEqual(len({e["chosen_unit"] for e in result["entries"]
                              if e["state"] == "allocated"}), 18)

    def test_east_cafeteria_is_served_first_even_though_it_is_not_first_seed(self):
        result = self.plan()
        allocated = [e for e in result["entries"] if e["state"] == "allocated"]
        self.assertTrue(all(e["site"] == "CAMPUS-E" for e in allocated))
        # Deterministic serial ordering inside the priority tier.
        self.assertEqual([e["serial"] for e in allocated],
                         sorted(e["serial"] for e in allocated))
        reasons = {}
        for entry in result["entries"]:
            if entry["state"] == "short":
                reasons[entry["short_reason"]] = reasons.get(entry["short_reason"], 0) + 1
        self.assertEqual(reasons["pack_cap_reached"], 382)

    def test_eight_trip_cap_groups_one_visit_per_site_and_alternates_teams(self):
        # Abundant stock lets the plan leave the East tier; visits still group one per
        # site and stay inside the eight-trip ceiling, teams alternate in trip order.
        result = self.plan(plan_id="PLAN-TRIPS",
                           priority_sites=["CAMPUS-E", "CAMPUS-W", "CAMPUS-N", "CAMPUS-S"],
                           pack_cap=400, trip_cap=8)
        trips = result["trips"]
        self.assertLessEqual(len(trips), 8)
        self.assertEqual([t["site"] for t in trips],
                         ["CAMPUS-E", "CAMPUS-W", "CAMPUS-N", "CAMPUS-S"])
        self.assertEqual([t["team"] for t in trips],
                         ["TEAM-A", "TEAM-B", "TEAM-A", "TEAM-B"])
        for entry in result["entries"]:
            if entry["state"] == "allocated":
                self.assertIsNotNone(entry["trip_no"])

    def test_trip_cap_shortages_are_recorded_with_a_distinct_reason(self):
        # One site alone needs 210 packs; capping both packs and trips forces the
        # trip-cap reason onto non-East machines that stock would otherwise cover.
        result = self.plan(trip_cap=1, pack_cap=10_000)
        reasons = {e["short_reason"] for e in result["entries"] if e["state"] == "short"}
        self.assertIn("trip_cap_reached", reasons)
        self.assertTrue(all(e["site"] == "CAMPUS-E"
                            for e in result["entries"] if e["state"] == "allocated"))

    def test_no_recall_rejects_planning(self):
        # FX34-A is a registered, non-recalled SKU in the seeded depot.
        with self.assertRaises(BusinessError) as failure:
            self.call("plan-replacement",
                      {"plan_id": "P-NO-RECALL", "sku": "FX34-R", "depot": "NORTH",
                       "fit_time": FIT_TIME}, "operator")
        self.assertEqual(failure.exception.code, "no_recall")

    def test_viewer_can_read_plan_but_not_create_or_execute(self):
        self.plan()
        self.call("replacement-plan", {"plan_id": "PLAN-400"}, "viewer")
        with self.assertRaises(BusinessError) as failure:
            self.call("plan-replacement", {"plan_id": "P2", "sku": "OLD-PUMP",
                                           "depot": "NORTH", "fit_time": FIT_TIME},
                      "viewer")
        self.assertEqual(failure.exception.code, "forbidden")

    def test_reissuing_same_plan_id_never_reshuffles_entries(self):
        first = self.plan()
        second = self.plan(pack_cap=1)  # different caps are ignored on re-issue
        self.assertEqual(
            [(e["seq"], e["serial"], e["state"], e["chosen_unit"]) for e in first["entries"]],
            [(e["seq"], e["serial"], e["state"], e["chosen_unit"]) for e in second["entries"]],
        )
        self.assertEqual(second["pack_cap"], 18)

    def test_zero_caps_record_every_machine_as_short_without_trips(self):
        result = self.plan(plan_id="PLAN-ZERO", pack_cap=0, trip_cap=0)
        self.assertEqual(result["restorable_before_friday"], 0)
        self.assertEqual(result["still_short"], 400)
        self.assertEqual(result["trips"], [])
        self.assertTrue(all(e["short_reason"] == "pack_cap_reached"
                            for e in result["entries"]))


class PlanExecutionTests(RemediationCase):
    def test_execute_holds_distinct_physical_packs_and_is_idempotent(self):
        self.plan()
        first = self.execute()
        self.assertEqual(first["status"], "partial")
        units = [e["chosen_unit"] for e in first["entries"] if e["ticket"]]
        self.assertEqual(len(units), 18)
        self.assertEqual(len(set(units)), 18)
        tickets = [e["ticket"] for e in first["entries"] if e["ticket"]]
        with connect(self.db) as conn:
            rows = conn.execute(
                "SELECT t.state, COUNT(*) FROM pick_tickets t "
                "JOIN replacement_entries e ON e.ticket=t.ticket GROUP BY t.state"
            ).fetchall()
        states = {row[0]: row[1] for row in rows}
        self.assertEqual(states["held"], 18)
        # Re-running the same plan leaves every issued allocation untouched.
        second = self.execute()
        self.assertEqual(
            [e["ticket"] for e in second["entries"] if e["ticket"]], tickets)
        self.assertEqual(second["restorable_before_friday"], 18)

    def test_rerun_does_not_requeue_completed_machines_or_lose_shortages(self):
        self.plan()
        done = self.execute()
        completed = {e["serial"]: e["ticket"] for e in done["entries"] if e["ticket"]}
        shortage_serials = {e["serial"] for e in done["entries"]
                            if e["state"] == "short"}
        again = self.execute()
        self.assertEqual(
            {e["serial"]: e["ticket"] for e in again["entries"] if e["ticket"]},
            completed)
        self.assertEqual({e["serial"] for e in again["entries"]
                          if e["state"] == "short"}, shortage_serials)

    def test_concurrent_two_shift_runs_never_hold_the_same_pack(self):
        self.plan()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: self.execute(), range(2)))
        for result in outcomes:
            held = [e for e in result["entries"] if e["ticket"]]
            self.assertEqual(len({e["chosen_unit"] for e in held}), len(held))
        with connect(self.db) as conn:
            held_units = conn.execute(
                "SELECT DISTINCT t.unit FROM pick_tickets t "
                "JOIN replacement_entries e ON e.ticket=t.ticket "
                "WHERE t.state='held'").fetchall()
        self.assertEqual(len(held_units), 18)

    def test_second_plan_cannot_take_a_machine_or_pack_already_allocated(self):
        self.plan()
        self.execute()
        second = self.plan(plan_id="PLAN-401")
        duplicate = [e for e in second["entries"]
                     if e["short_reason"] == "already_allocated"]
        self.assertEqual(len(duplicate), 18)
        # No new pick tickets appear from the follow-up plan.
        before = self.call("replacement-plan", {"plan_id": "PLAN-400"})
        self.assertEqual(before["restorable_before_friday"], 18)

    def test_quarantine_after_planning_turns_that_row_into_shortage_on_execute(self):
        planned = self.plan()
        victim = next(e for e in planned["entries"] if e["state"] == "allocated")
        with connect(self.db) as conn:
            # Isolate just the one planned unit in a fresh quarantined lot so the other
            # seventeen packs remain available.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO lot_controls VALUES(?,?,?, 'quarantined', 1)",
                         ("LOT-ISOLATE", "NEW-PUMP", "SEAL-ISOLATE"))
            conn.execute("INSERT INTO lot_decisions VALUES(?,?,?,?)",
                         ("LOT-ISOLATE", 1, "quarantined", "LATE-QA"))
            conn.execute("UPDATE pack_units SET lot='LOT-ISOLATE', bay='BIN-Q' "
                         "WHERE unit=?", (victim["chosen_unit"],))
            conn.commit()
        result = self.execute()
        row = next(e for e in result["entries"] if e["serial"] == victim["serial"])
        self.assertEqual(row["state"], "short")
        self.assertEqual(row["short_reason"], "pack_no_longer_available")
        self.assertIsNone(row["ticket"])
        self.assertEqual(result["restorable_before_friday"], 17)

    def test_original_recall_picks_remain_unchanged(self):
        with connect(self.db) as conn:
            before = conn.execute(
                "SELECT ticket,state,witness FROM pick_tickets "
                "WHERE ticket LIKE 'TK-%' ORDER BY ticket").fetchall()
        self.plan()
        self.execute()
        with connect(self.db) as conn:
            after = conn.execute(
                "SELECT ticket,state,witness FROM pick_tickets "
                "WHERE ticket LIKE 'TK-%' ORDER BY ticket").fetchall()
        self.assertEqual(before, after)


class PerformanceTests(RemediationCase):
    def test_four_hundred_machines_planned_and_executed_inside_800ms(self):
        started = time.perf_counter()
        result = self.plan()
        executed = self.execute()
        elapsed = (time.perf_counter() - started) * 1000
        self.assertEqual(len(result["entries"]), 400)
        self.assertEqual(executed["restorable_before_friday"], 18)
        self.assertLess(elapsed, 800, f"remediation took {elapsed:.1f} ms")


if __name__ == "__main__":
    unittest.main()
