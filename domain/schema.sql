CREATE TABLE machines(
    serial TEXT PRIMARY KEY,
    family TEXT NOT NULL,
    site TEXT NOT NULL,
    asset_tag TEXT UNIQUE NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0 CHECK(revision >= 0),
    retired TEXT UNIQUE
);
CREATE TABLE interfaces(
    serial TEXT NOT NULL REFERENCES machines(serial),
    revision INTEGER NOT NULL CHECK(revision > 0),
    mount TEXT NOT NULL CHECK(mount IN ('flange','bayonet','thread')),
    voltage INTEGER NOT NULL CHECK(voltage BETWEEN 90 AND 500),
    bore_mm INTEGER NOT NULL CHECK(bore_mm BETWEEN 8 AND 80),
    proof TEXT UNIQUE NOT NULL,
    PRIMARY KEY(serial,revision)
);
CREATE TABLE pack_definitions(
    sku TEXT PRIMARY KEY,
    family TEXT NOT NULL,
    mount TEXT NOT NULL CHECK(mount IN ('flange','bayonet','thread')),
    voltage INTEGER NOT NULL CHECK(voltage BETWEEN 90 AND 500),
    min_bore INTEGER NOT NULL CHECK(min_bore BETWEEN 8 AND 80),
    max_bore INTEGER NOT NULL CHECK(max_bore BETWEEN min_bore AND 80),
    description TEXT NOT NULL
);
CREATE TABLE catalogue_head(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    generation INTEGER NOT NULL CHECK(generation >= 0)
);
INSERT INTO catalogue_head VALUES(1,0);
CREATE TABLE cross_refs(
    kind TEXT NOT NULL CHECK(kind IN ('name','symptom','successor')),
    phrase TEXT NOT NULL,
    sku TEXT NOT NULL REFERENCES pack_definitions(sku),
    source TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation > 0),
    PRIMARY KEY(kind,phrase,sku)
);
CREATE TABLE import_reports(
    bulletin TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    generation INTEGER NOT NULL,
    rejected TEXT NOT NULL,
    added INTEGER NOT NULL CHECK(added >= 0)
);
