-- Offline-only acquisition and extracted evidence index. Server processes open this database read-only.
CREATE TABLE IF NOT EXISTS discovery_source (
  source_id TEXT NOT NULL,
  edition_id TEXT NOT NULL,
  source_sha256 TEXT CHECK(source_sha256 IS NULL OR length(source_sha256)=64),
  source_kind TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  discovery_status TEXT NOT NULL,
  text_status TEXT NOT NULL,
  ocr_status TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  PRIMARY KEY(source_id, edition_id)
);

CREATE TABLE IF NOT EXISTS discovery_record (
  discovery_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  edition_id TEXT NOT NULL,
  source_sha256 TEXT CHECK((source_sha256 IS NOT NULL AND length(source_sha256)=64)
    OR (source_sha256 IS NULL AND discovery_status='failed' AND text_status='metadata_only' AND content='')),
  kind TEXT NOT NULL DEFAULT 'discovery' CHECK(kind='discovery'),
  source_kind TEXT NOT NULL,
  locator TEXT NOT NULL,
  page_number INTEGER,
  row_locator TEXT,
  language TEXT NOT NULL DEFAULT '',
  language_candidate TEXT NOT NULL DEFAULT '',
  language_reviewed TEXT NOT NULL DEFAULT '',
  language_declared TEXT NOT NULL DEFAULT '',
  language_status TEXT NOT NULL DEFAULT 'undetermined',
  title TEXT NOT NULL DEFAULT '',
  source_title TEXT NOT NULL DEFAULT '',
  metadata_text TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL DEFAULT '',
  ngram_text TEXT NOT NULL DEFAULT '',
  discovery_status TEXT NOT NULL,
  text_status TEXT NOT NULL,
  ocr_status TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(source_id,edition_id) REFERENCES discovery_source(source_id,edition_id) ON DELETE CASCADE,
  UNIQUE(source_id,edition_id,locator)
);

CREATE INDEX IF NOT EXISTS discovery_record_source_idx
  ON discovery_record(source_id,edition_id,page_number,locator);
CREATE INDEX IF NOT EXISTS discovery_record_status_idx
  ON discovery_record(discovery_status,source_kind,language);

CREATE VIRTUAL TABLE IF NOT EXISTS discovery_fts USING fts5(
  title, metadata_text, content, ngram_text, source_id UNINDEXED, edition_id UNINDEXED,
  content='discovery_record', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS discovery_record_ai AFTER INSERT ON discovery_record BEGIN
  INSERT INTO discovery_fts(rowid,title,metadata_text,content,ngram_text,source_id,edition_id)
  VALUES(new.rowid,new.title,new.metadata_text,new.content,new.ngram_text,new.source_id,new.edition_id);
END;
CREATE TRIGGER IF NOT EXISTS discovery_record_ad AFTER DELETE ON discovery_record BEGIN
  INSERT INTO discovery_fts(discovery_fts,rowid,title,metadata_text,content,ngram_text,source_id,edition_id)
  VALUES('delete',old.rowid,old.title,old.metadata_text,old.content,old.ngram_text,old.source_id,old.edition_id);
END;
CREATE TRIGGER IF NOT EXISTS discovery_record_au AFTER UPDATE ON discovery_record BEGIN
  INSERT INTO discovery_fts(discovery_fts,rowid,title,metadata_text,content,ngram_text,source_id,edition_id)
  VALUES('delete',old.rowid,old.title,old.metadata_text,old.content,old.ngram_text,old.source_id,old.edition_id);
  INSERT INTO discovery_fts(rowid,title,metadata_text,content,ngram_text,source_id,edition_id)
  VALUES(new.rowid,new.title,new.metadata_text,new.content,new.ngram_text,new.source_id,new.edition_id);
END;
