-- Fixture B of tests/test_extract_database.py. Another schema with invented table names and column names.
CREATE TABLE kwazzle (kwazzle_ref TEXT PRIMARY KEY, dobrin INTEGER, falum TEXT);
INSERT INTO kwazzle VALUES ('k-3', 30, 'hepzo');
INSERT INTO kwazzle VALUES ('k-1', 10, NULL);
INSERT INTO kwazzle VALUES ('k-2', 20, 'jindle');

CREATE TABLE murtap (murtap_x INTEGER, murtap_y INTEGER, vellik REAL, PRIMARY KEY (murtap_y, murtap_x));
INSERT INTO murtap VALUES (1, 1, 0.25);
INSERT INTO murtap VALUES (2, 1, 0.5);

CREATE TABLE snorvel (orpex TEXT, pindrak BLOB);
INSERT INTO snorvel VALUES ('grubble', X'CAFE');
INSERT INTO snorvel VALUES (NULL, X'');
