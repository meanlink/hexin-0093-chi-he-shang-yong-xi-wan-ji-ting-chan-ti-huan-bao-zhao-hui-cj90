CREATE TABLE replacement_plans(
    plan_id TEXT PRIMARY KEY,
    sku TEXT NOT NULL,
    depot TEXT NOT NULL,
    bulletin TEXT NOT NULL,
    pack_cap INTEGER NOT NULL CHECK(pack_cap BETWEEN 0 AND 100000),
    trip_cap INTEGER NOT NULL CHECK(trip_cap BETWEEN 0 AND 100000),
    priority_sites TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('planned','executed','partial')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE replacement_entries(
    plan_id TEXT NOT NULL REFERENCES replacement_plans(plan_id),
    seq INTEGER NOT NULL CHECK(seq > 0),
    serial TEXT NOT NULL REFERENCES machines(serial),
    site TEXT NOT NULL,
    origin_ticket TEXT,
    origin_shortlist TEXT,
    chosen_sku TEXT,
    chosen_unit TEXT,
    trip_no INTEGER,
    team TEXT,
    state TEXT NOT NULL CHECK(state IN ('allocated','short')),
    short_reason TEXT,
    shortlist_id TEXT,
    ticket TEXT,
    PRIMARY KEY(plan_id,seq)
);
-- A machine keeps its first remediation allocation: later plans cannot take it again.
CREATE UNIQUE INDEX one_replacement_per_machine
    ON replacement_entries(serial) WHERE state='allocated';
-- The physical pack held for a remediation row is unique; a rerun returns the same ticket.
CREATE UNIQUE INDEX one_replacement_ticket ON replacement_entries(ticket) WHERE ticket IS NOT NULL;
CREATE INDEX replacement_entries_by_plan ON replacement_entries(plan_id,seq);
