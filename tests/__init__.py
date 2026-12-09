"""A SQL-backed fixture for exercising the public command dispatcher."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import seed
from domain.seed import ASK, BOOK, GAUGE
from runtime.dispatch import invoke
from runtime.errors import BusinessError


class DepotCase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "depot.db"
        seed(self.db)

    def call(self, name, body=None, role="admin"):
        return invoke(name, body or {}, role, self.db)

    def blocks(self, command, body, code, role="admin"):
        with self.assertRaises(BusinessError) as failure:
            self.call(command, body, role)
        self.assertEqual(code, failure.exception.code)

    def suggest(self, **changes):
        return self.call("recommend-pack", {**ASK, **changes}, "viewer")

    def hold(self, **changes):
        return self.call("hold-pack", {**BOOK, **changes}, "operator")

    def collect(self, **changes):
        return self.call("collect-pack", {
            "ticket": BOOK["ticket"], "scanned_unit": "UNIT-A-0001",
            "signed_slip": "COLLECT-01", **changes,
        }, "operator")

    def remeasure(self, **changes):
        return self.call("gauge-interface", {**GAUGE, "gauge_ticket": "G-222", "previous": 1, **changes})
