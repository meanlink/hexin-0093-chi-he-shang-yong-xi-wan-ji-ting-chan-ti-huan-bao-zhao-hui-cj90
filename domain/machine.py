"""Machine intake and versioned readings from a repair depot."""
from dataclasses import dataclass
import re

from runtime.errors import BusinessError


def reject(detail, code="invalid_input", status=400):
    raise BusinessError(detail, status, code=code)


def reference(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{1,31}", value):
        reject(f"{name} needs 2–32 uppercase letters, digits or separators")
    return value


def number(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        reject(f"{name} needs an integer in {low}..{high}")
    return value


def message(value, name, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        reject(f"{name} needs non-blank text no longer than {limit} characters")
    return value.strip()


@dataclass(frozen=True)
class Interface:
    mount: str
    voltage: int
    bore_mm: int

    @classmethod
    def from_body(cls, body):
        mount = body.get("mount")
        if mount not in ("flange", "bayonet", "thread"):
            reject("Unknown fitting type")
        return cls(
            mount,
            number(body.get("voltage"), "voltage", 90, 500),
            number(body.get("bore_mm"), "bore_mm", 8, 80),
        )

    def params(self):
        return self.mount, self.voltage, self.bore_mm


def upsert_machine(conn, body, role):
    serial = reference(body.get("serial"), "serial")
    family = reference(body.get("family"), "family")
    site = reference(body.get("site"), "site")
    asset_tag = reference(body.get("asset_tag"), "asset_tag")
    conn.execute(
        "INSERT INTO machines(serial, family, site, asset_tag) VALUES(?,?,?,?) "
        "ON CONFLICT(serial) DO NOTHING",
        (serial, family, site, asset_tag),
    )
    row = read_machine(conn, serial)
    if (row["family"], row["site"], row["asset_tag"]) != (family, site, asset_tag):
        reject("The serial is already registered to a different asset", "serial_binding", 409)
    return dict(row)


def read_machine(conn, serial):
    row = conn.execute("SELECT * FROM machines WHERE serial=?", (serial,)).fetchone()
    if row is None:
        reject("Machine serial is not registered", "unknown_machine", 404)
    return row


def current(conn, serial):
    machine = read_machine(conn, serial)
    revision = machine["revision"]
    if machine["retired"]:
        reject("Machine is decommissioned", "retired_machine", 409)
    if revision == 0:
        reject("A witnessed interface measurement is required", "unmeasured", 409)
    measurement = conn.execute(
        "SELECT * FROM interfaces WHERE serial=? AND revision=?", (serial, revision),
    ).fetchone()
    if measurement is None:
        reject("Current gauge reading is missing", "unmeasured", 409)
    return machine, measurement


def measure(conn, body, role):
    serial = reference(body.get("serial"), "serial")
    expected = number(body.get("previous"), "previous", 0, 100_000)
    proof = reference(body.get("gauge_ticket"), "gauge_ticket")
    observed = Interface.from_body(body)
    machine = read_machine(conn, serial)
    if machine["retired"]:
        reject("Decommissioned equipment cannot be remeasured", "retired_machine", 409)
    existing = conn.execute("SELECT * FROM interfaces WHERE proof=?", (proof,)).fetchone()
    if existing:
        fingerprint = existing["mount"], existing["voltage"], existing["bore_mm"]
        if (existing["serial"], existing["revision"], fingerprint) == (serial, expected + 1, observed.params()):
            return dict(existing)
        reject("Gauge ticket already used for a different observation", "gauge_reuse", 409)
    if machine["revision"] != expected:
        reject("Machine already has a newer gauge reading", "stale_measurement", 409)
    conn.execute(
        "INSERT INTO interfaces VALUES(?,?,?,?,?,?)",
        (serial, expected + 1, *observed.params(), proof),
    )
    conn.execute("UPDATE machines SET revision=? WHERE serial=?", (expected + 1, serial))
    return dict(current(conn, serial)[1])


def decommission(conn, body, role):
    serial = reference(body.get("serial"), "serial")
    ref = reference(body.get("decommission_sheet"), "decommission_sheet")
    row = read_machine(conn, serial)
    if row["retired"] is not None and row["retired"] != ref:
        reject("Machine already retired under a different sheet", "already_retired", 409)
    conn.execute("UPDATE machines SET retired=? WHERE serial=?", (ref, serial))
    return {"serial": serial, "decommission_sheet": ref, "revision": row["revision"]}


def inspect_machine(conn, body, role):
    serial = reference(body.get("serial"), "serial")
    readings = conn.execute(
        "SELECT * FROM interfaces WHERE serial=? ORDER BY revision", (serial,),
    )
    return {"machine": dict(read_machine(conn, serial)), "interfaces": [dict(row) for row in readings]}


def fit(pack, machine, reading):
    failures = []
    if pack["family"] not in ("ANY", machine["family"]):
        failures.append("machine_family")
    if pack["mount"] != reading["mount"]:
        failures.append("fitting")
    if pack["voltage"] != reading["voltage"]:
        failures.append("voltage")
    if not pack["min_bore"] <= reading["bore_mm"] <= pack["max_bore"]:
        failures.append("bore")
    return failures
