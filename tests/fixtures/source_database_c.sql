-- Fixture C of tests/test_extract_database.py. Invented table names and column names.
-- Rowid table with NULL values in its declared primary key: SQLite accepts them.
CREATE TABLE plimber (plimber_kod TEXT PRIMARY KEY, snoffle TEXT);
INSERT INTO plimber VALUES (NULL, 'yop');
INSERT INTO plimber VALUES (NULL, 'yap');
INSERT INTO plimber VALUES ('m', 'yip');

-- Table without a declared primary key whose columns take each name of the SQLite row number.
CREATE TABLE wubbet (rowid TEXT, _rowid_ TEXT, oid TEXT);
INSERT INTO wubbet VALUES ('a', 'b', 'c');

-- Table with a binary value in its primary key.
CREATE TABLE gronch (gronch_bin BLOB PRIMARY KEY, tazzle INTEGER);
INSERT INTO gronch VALUES (X'0102', 5);
