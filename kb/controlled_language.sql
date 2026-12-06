PRAGMA foreign_keys=ON;
CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE unit(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, locator TEXT NOT NULL,
 parent TEXT REFERENCES unit DEFERRABLE INITIALLY DEFERRED,
 payload TEXT NOT NULL CHECK(json_valid(payload)), source_page TEXT NOT NULL CHECK(json_valid(source_page))
);
CREATE TABLE reference(
 src TEXT REFERENCES unit, relation TEXT NOT NULL, target TEXT REFERENCES unit,
 PRIMARY KEY(src,relation,target)
);
CREATE TABLE term(label TEXT NOT NULL, id TEXT REFERENCES unit, PRIMARY KEY(label,id));
CREATE INDEX unit_parent ON unit(parent);
