CREATE TABLE certificates(
    sku TEXT NOT NULL REFERENCES pack_definitions(sku),
    revision INTEGER NOT NULL CHECK(revision > 0),
    certificate TEXT UNIQUE NOT NULL,
    valid_from INTEGER NOT NULL,
    valid_before INTEGER NOT NULL CHECK(valid_before > valid_from),
    PRIMARY KEY(sku,revision)
);
CREATE TABLE lot_controls(
    lot TEXT PRIMARY KEY,
    sku TEXT NOT NULL REFERENCES pack_definitions(sku),
    seal TEXT UNIQUE NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('approved','quarantined','recalled')),
    revision INTEGER NOT NULL CHECK(revision > 0)
);
CREATE TABLE lot_decisions(
    lot TEXT NOT NULL REFERENCES lot_controls(lot),
    revision INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('approved','quarantined','recalled')),
    evidence TEXT UNIQUE NOT NULL,
    PRIMARY KEY(lot,revision)
);
CREATE TABLE sku_recalls(
    sku TEXT PRIMARY KEY REFERENCES pack_definitions(sku),
    bulletin TEXT UNIQUE NOT NULL,
    reason TEXT NOT NULL
);
