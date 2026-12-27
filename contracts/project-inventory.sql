PRAGMA foreign_keys = ON;

CREATE TABLE graph_records (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    kind TEXT NOT NULL,
    revision TEXT NOT NULL,
    digest TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX graph_records_path ON graph_records(path, kind, id);
CREATE INDEX graph_records_kind ON graph_records(kind, path, id);

CREATE TABLE graph_edges (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL REFERENCES graph_records(id),
    target TEXT REFERENCES graph_records(id),
    relation TEXT NOT NULL,
    disposition TEXT NOT NULL CHECK (disposition IN ('verified','candidate','rejected','unresolved')),
    path TEXT NOT NULL,
    body TEXT NOT NULL,
    CHECK ((disposition = 'unresolved') = (target IS NULL))
);
CREATE INDEX graph_edges_source ON graph_edges(source, id);
CREATE INDEX graph_edges_target ON graph_edges(target, id);
CREATE INDEX graph_edges_path ON graph_edges(path, id);

CREATE TABLE inventory_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE inventory_extractions (
    path TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    producer_pin TEXT NOT NULL,
    body TEXT NOT NULL
);
