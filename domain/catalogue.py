"""A parts catalogue with separately attributable nomenclature and field bulletins."""
from collections import defaultdict
from hashlib import sha256
import json
import re
from unicodedata import normalize

from domain.machine import Interface, message, number, reference, reject

KINDS = ("name", "symptom", "successor")
MAX_BULLETIN_ROWS = 500


def generation(conn):
    return conn.execute("SELECT generation FROM catalogue_head WHERE singleton=1").fetchone()[0]


def bump(conn):
    conn.execute("UPDATE catalogue_head SET generation=generation+1 WHERE singleton=1")
    return generation(conn)


def lookup(conn, sku):
    row = conn.execute("SELECT * FROM pack_definitions WHERE sku=?", (sku,)).fetchone()
    if row is None:
        reject("Pack SKU is not registered", "unknown_pack", 404)
    return row


def register(conn, body, role):
    sku = reference(body.get("sku"), "sku")
    family = reference(body.get("family"), "family")
    description = message(body.get("description"), "description")
    range_min = number(body.get("min_bore"), "min_bore", 8, 80)
    range_max = number(body.get("max_bore"), "max_bore", range_min, 80)
    gauges = Interface.from_body({**body, "bore_mm": range_min})
    params = (sku, family, gauges.mount, gauges.voltage, range_min, range_max, description)
    changed = conn.execute(
        "INSERT INTO pack_definitions VALUES(?,?,?,?,?,?,?) ON CONFLICT(sku) DO NOTHING", params,
    ).rowcount
    observed = lookup(conn, sku)
    if tuple(observed) != params:
        reject("A changed fitting requires a new pack SKU", "immutable_sku", 409)
    version = bump(conn) if changed else generation(conn)
    return {"pack": dict(observed), "catalogue_generation": version}


def words(value):
    cleaned = normalize("NFKC", value).casefold()
    return tuple(re.findall(r"[^\W_]+", cleaned, flags=re.UNICODE))


def normalized(value):
    return " ".join(words(value))


def parse_line(conn, row):
    if not isinstance(row, dict):
        return None, "row_type"
    kind = row.get("kind")
    if kind not in KINDS:
        return None, "cross_ref_kind"
    phrase = row.get("phrase")
    if not isinstance(phrase, str) or len(phrase) > 96 or not normalized(phrase):
        return None, "empty_phrase"
    sku = row.get("sku")
    if not isinstance(sku, str) or conn.execute(
        "SELECT 1 FROM pack_definitions WHERE sku=?", (sku,),
    ).fetchone() is None:
        return None, "unknown_pack"
    if kind == "successor" and normalized(sku) == normalized(phrase):
        return None, "self_successor"
    return (kind, normalized(phrase), sku), None


def import_bulletin(conn, body, role):
    bulletin = reference(body.get("bulletin"), "bulletin")
    rows = body.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BULLETIN_ROWS:
        reject(f"Supply 1..{MAX_BULLETIN_ROWS} bulletin rows")
    fingerprint = sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    stored = conn.execute("SELECT * FROM import_reports WHERE bulletin=?", (bulletin,)).fetchone()
    if stored:
        if fingerprint != stored["fingerprint"]:
            reject("Bulletin reference already has different content", "bulletin_reuse", 409)
        return bulletin_report(conn, body, role)

    existing = {
        tuple(row) for row in conn.execute("SELECT kind,phrase,sku FROM cross_refs")
    }
    accepted, rejected = [], []
    for line_number, row in enumerate(rows, 1):
        result, failure = parse_line(conn, row)
        if result in existing:
            failure = "duplicate"
        if failure:
            rejected.append({"line": line_number, "reason": failure})
            continue
        existing.add(result)
        accepted.append(result)

    version = bump(conn) if accepted else generation(conn)
    conn.executemany(
        "INSERT INTO cross_refs VALUES(?,?,?,?,?)",
        [(*entry, bulletin, version) for entry in accepted],
    )
    conn.execute("INSERT INTO import_reports VALUES(?,?,?,?,?)",
                 (bulletin, fingerprint, version, json.dumps(rejected), len(accepted)))
    return bulletin_report(conn, body, role)


def bulletin_report(conn, body, role):
    bulletin = reference(body.get("bulletin"), "bulletin")
    row = conn.execute("SELECT * FROM import_reports WHERE bulletin=?", (bulletin,)).fetchone()
    if row is None:
        reject("Bulletin does not exist", "unknown_bulletin", 404)
    return {"bulletin": bulletin, "catalogue_generation": row["generation"],
            "added": row["added"], "rejected": json.loads(row["rejected"])}


def lane_candidates(conn, symptom, old_sku):
    query = set(words(symptom))
    lanes = defaultdict(dict)
    old_part = normalized(old_sku) if old_sku else ""
    for sku, description in conn.execute("SELECT sku,description FROM pack_definitions"):
        if old_part and old_part == normalized(sku):
            lanes["identity"][sku] = 3.0
        match = query.intersection(words(description))
        if match:
            lanes["nomenclature"][sku] = len(match) / len(query)

    for kind, phrase, sku in conn.execute("SELECT kind,phrase,sku FROM cross_refs"):
        if kind == "successor":
            if old_part == phrase:
                lanes["identity"][sku] = max(2.0, lanes["identity"].get(sku, 0.0))
            continue
        tokens = set(phrase.split())
        if not (match := tokens & query):
            continue
        lane = "nomenclature" if kind == "name" else "field"
        value = len(match) / len(tokens | query)
        lanes[lane][sku] = max(lanes[lane].get(sku, 0.0), value)
    return {key: sorted(lane.items(), key=lambda item: (-item[1], item[0])) for key, lane in lanes.items()}


def pack_note(conn, body, role):
    sku = reference(body.get("sku"), "sku")
    return {
        "pack": dict(lookup(conn, sku)),
        "catalogue_generation": generation(conn),
        "references": [dict(row) for row in conn.execute(
            "SELECT kind,phrase,source,generation FROM cross_refs WHERE sku=? ORDER BY kind,phrase",
            (sku,),
        )],
    }
