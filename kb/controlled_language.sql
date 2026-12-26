-- One file holds every snapshot. A row that several snapshots hold stands once, and snapshot_row names the rows of each one.
CREATE TABLE IF NOT EXISTS snapshot(number INTEGER PRIMARY KEY, snapshot TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS snapshot_row(
 number INTEGER NOT NULL REFERENCES snapshot, table_name TEXT NOT NULL, row_id INTEGER NOT NULL,
 PRIMARY KEY(number,table_name,row_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS stored_metadata(row_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, key TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stored_unit(
 row_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, id TEXT NOT NULL, kind TEXT NOT NULL, locator TEXT NOT NULL, parent TEXT,
 payload TEXT NOT NULL CHECK(json_valid(payload)), source_page TEXT NOT NULL CHECK(json_valid(source_page))
);
CREATE TABLE IF NOT EXISTS stored_reference(
 row_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, src TEXT NOT NULL, relation TEXT NOT NULL, target TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stored_term(row_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, label TEXT NOT NULL, id TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS stored_unit_id ON stored_unit(id);
CREATE INDEX IF NOT EXISTS stored_unit_parent ON stored_unit(parent);
CREATE INDEX IF NOT EXISTS stored_term_label ON stored_term(label);
CREATE INDEX IF NOT EXISTS stored_reference_src ON stored_reference(src);
