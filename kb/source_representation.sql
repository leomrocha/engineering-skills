CREATE TABLE IF NOT EXISTS source_representation (
 edition_id TEXT NOT NULL REFERENCES document_edition,
 url TEXT NOT NULL,
 sha256 TEXT NOT NULL CHECK(length(sha256)=64),
 bytes INTEGER NOT NULL CHECK(bytes>0),
 content_type TEXT NOT NULL,
 retrieved TEXT NOT NULL,
 _created_at TEXT,
 _last_updated_at TEXT,
 PRIMARY KEY(edition_id,url,sha256)
)
