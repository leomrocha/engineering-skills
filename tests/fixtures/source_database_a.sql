-- Fixture A of tests/test_extract_database.py. Invented table names and column names.
CREATE TABLE zarvo (zarvo_nim INTEGER PRIMARY KEY, plexa TEXT, quorb REAL, druvel BLOB);
INSERT INTO zarvo VALUES (1, 'kelm', 2.5, X'00FF10');
INSERT INTO zarvo VALUES (2, 'vorn first line
vorn second line', NULL, NULL);

CREATE TABLE "vosk tarn" (tarn_a TEXT, tarn_b INTEGER, flimo TEXT, PRIMARY KEY (tarn_b, tarn_a));
INSERT INTO "vosk tarn" VALUES ('cd', 1, NULL);
INSERT INTO "vosk tarn" VALUES ('ab', 1, 'snerk');

CREATE TABLE brennik (wexo TEXT, yarlo INTEGER);
INSERT INTO brennik VALUES ('plonk', 3);
INSERT INTO brennik VALUES ('grilt', NULL);
INSERT INTO brennik VALUES (NULL, NULL);

CREATE TABLE trumbek (trumbek_kod TEXT PRIMARY KEY, galvo INTEGER) WITHOUT ROWID;
INSERT INTO trumbek VALUES ('b', 2);
INSERT INTO trumbek VALUES ('a', 1);

CREATE TABLE fennor (fennor_n INTEGER PRIMARY KEY AUTOINCREMENT, sulp TEXT);
INSERT INTO fennor (sulp) VALUES ('quib 1');
INSERT INTO fennor (sulp) VALUES ('quib 2');
INSERT INTO fennor (sulp) VALUES ('quib 3');
INSERT INTO fennor (sulp) VALUES ('quib 4');
INSERT INTO fennor (sulp) VALUES ('quib 5');

CREATE VIRTUAL TABLE glimf USING fts5(proddle, wimsy);
INSERT INTO glimf VALUES ('trazz blonk', 'mivver');

CREATE VIEW zarvo_vu AS SELECT zarvo_nim, plexa FROM zarvo;
