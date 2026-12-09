CREATE TABLE IF NOT EXISTS service_metadata (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS service_events (
    id INTEGER PRIMARY KEY,
    operation TEXT NOT NULL,
    role TEXT NOT NULL,
    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS service_attestations (
    event INTEGER PRIMARY KEY REFERENCES service_events(id),
    digest TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS service_replies (
    operation TEXT NOT NULL,
    role TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY(operation, role, request_key)
);
