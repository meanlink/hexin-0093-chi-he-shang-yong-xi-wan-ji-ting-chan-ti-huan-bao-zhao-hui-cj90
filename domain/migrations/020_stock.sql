CREATE TABLE receiving_scans(
    docket TEXT PRIMARY KEY,
    lot TEXT NOT NULL REFERENCES lot_controls(lot),
    fingerprint TEXT NOT NULL,
    applied INTEGER NOT NULL CHECK(applied >= 0),
    issues TEXT NOT NULL
);
CREATE TABLE pack_units(
    unit TEXT PRIMARY KEY,
    lot TEXT NOT NULL REFERENCES lot_controls(lot),
    depot TEXT NOT NULL,
    bay TEXT NOT NULL,
    docket TEXT NOT NULL REFERENCES receiving_scans(docket)
);
CREATE INDEX stock_by_product ON pack_units(lot,depot,bay);
CREATE TABLE shortlists(
    shortlist TEXT PRIMARY KEY,
    serial TEXT NOT NULL,
    revision INTEGER NOT NULL,
    catalogue_generation INTEGER NOT NULL,
    fit_time INTEGER NOT NULL,
    depot TEXT NOT NULL,
    symptom TEXT NOT NULL,
    old_sku TEXT NOT NULL,
    FOREIGN KEY(serial,revision) REFERENCES interfaces(serial,revision)
);
CREATE TABLE shortlisted_packs(
    shortlist TEXT NOT NULL REFERENCES shortlists(shortlist),
    sku TEXT NOT NULL REFERENCES pack_definitions(sku),
    cert_revision INTEGER NOT NULL CHECK(cert_revision > 0),
    score REAL NOT NULL,
    lanes TEXT NOT NULL,
    PRIMARY KEY(shortlist,sku)
);
CREATE TABLE pick_tickets(
    ticket TEXT PRIMARY KEY,
    shortlist TEXT NOT NULL REFERENCES shortlists(shortlist),
    unit TEXT NOT NULL REFERENCES pack_units(unit),
    lot_revision INTEGER NOT NULL,
    cert_revision INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('held','released','collected')),
    witness TEXT UNIQUE,
    CHECK((state='held' AND witness IS NULL) OR (state!='held' AND witness IS NOT NULL))
);
CREATE UNIQUE INDEX held_or_collected ON pick_tickets(unit) WHERE state IN ('held','collected');
CREATE UNIQUE INDEX one_active_pick_per_shortlist ON pick_tickets(shortlist) WHERE state IN ('held','collected');
