CREATE TABLE IF NOT EXISTS media_reference (
 media_reference_id TEXT PRIMARY KEY,
 provider TEXT NOT NULL CHECK(trim(provider)<>''),
 record_id TEXT NOT NULL CHECK(trim(record_id)<>''),
 revision TEXT NOT NULL DEFAULT '',
 canonical_uri TEXT NOT NULL,
 media_uri TEXT,
 source_page_uri TEXT,
 media_type TEXT NOT NULL CHECK(media_type IN ('image','audio','video','document','drawing','transcript','other')),
 mime_type TEXT NOT NULL,
 title TEXT NOT NULL CHECK(trim(title)<>''),
 language TEXT,
 duration_ms INTEGER CHECK(duration_ms IS NULL OR duration_ms>=0),
 creator TEXT,
 license_name TEXT,
 license_uri TEXT,
 attribution TEXT,
 observed_at TEXT NOT NULL,
 source_statement_id TEXT REFERENCES source_statement,
 passage_id TEXT,
 local_path TEXT,
 locator_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(locator_json) AND json_type(locator_json)='object'),
 metadata_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata_json) AND json_type(metadata_json)='object'),
 _created_at TEXT,
 _last_updated_at TEXT,
 UNIQUE(provider,record_id,revision),
 CHECK(source_statement_id IS NOT NULL OR passage_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS media_reference_type_title ON media_reference(media_type,title COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS media_reference_passage ON media_reference(passage_id);
CREATE TABLE IF NOT EXISTS media_segment (
 segment_id TEXT PRIMARY KEY,
 media_reference_id TEXT NOT NULL REFERENCES media_reference ON DELETE CASCADE,
 segment_type TEXT NOT NULL CHECK(segment_type IN ('transcript','caption','chapter','description','page','figure')),
 language TEXT,
 start_ms INTEGER CHECK(start_ms IS NULL OR start_ms>=0),
 end_ms INTEGER CHECK(end_ms IS NULL OR end_ms>=0),
 page_number INTEGER CHECK(page_number IS NULL OR page_number>0),
 region_json TEXT CHECK(region_json IS NULL OR (json_valid(region_json) AND json_type(region_json)='object')),
 text TEXT NOT NULL,
 source_locator TEXT,
 attribution TEXT,
 _created_at TEXT,
 _last_updated_at TEXT,
 CHECK(start_ms IS NULL OR end_ms IS NULL OR end_ms>=start_ms),
 UNIQUE(media_reference_id,segment_type,language,start_ms,end_ms,page_number,source_locator)
);
CREATE INDEX IF NOT EXISTS media_segment_page ON media_segment(media_reference_id,page_number,segment_type);
CREATE INDEX IF NOT EXISTS media_segment_time ON media_segment(media_reference_id,start_ms,end_ms);
