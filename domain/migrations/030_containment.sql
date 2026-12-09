CREATE TABLE field_advisories(
    ticket TEXT PRIMARY KEY REFERENCES pick_tickets(ticket),
    bulletin TEXT NOT NULL,
    opened_by TEXT NOT NULL UNIQUE,
    reason TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('open','isolated','escalated'))
);
CREATE TABLE field_responses(
    ticket TEXT NOT NULL REFERENCES field_advisories(ticket),
    revision INTEGER NOT NULL CHECK(revision > 0),
    receipt TEXT UNIQUE NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('isolated','escalated')),
    detail TEXT NOT NULL,
    PRIMARY KEY(ticket,revision)
);
