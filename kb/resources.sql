PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS resource_revision (
 resource_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0), kind TEXT NOT NULL,
 title TEXT NOT NULL, scope TEXT NOT NULL, goal TEXT NOT NULL,
 statement_id TEXT NOT NULL REFERENCES source_statement, stage TEXT, prerequisites TEXT, exceptions TEXT,
 stop_condition TEXT, output TEXT, acceptance TEXT, content_sha256 TEXT NOT NULL, _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision)
);
CREATE TABLE IF NOT EXISTS resource_dates (
 resource_id TEXT, revision INTEGER, created_at TEXT, encoded_at TEXT, revised_at TEXT, reviewed_at TEXT,
 verified_at TEXT, applicable_from TEXT, applicable_until TEXT, _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS publication_dates (
 edition_id TEXT PRIMARY KEY REFERENCES document_edition, written_date TEXT, publication_date TEXT,
 revision_date TEXT, effective_date TEXT, _created_at TEXT, _last_updated_at TEXT
);
CREATE TABLE IF NOT EXISTS protocol_step (
 resource_id TEXT, revision INTEGER, position INTEGER, step_id TEXT NOT NULL, action TEXT NOT NULL,
 required_input TEXT NOT NULL, criterion TEXT NOT NULL, applicability TEXT,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,position), UNIQUE(resource_id,revision,step_id),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS resource_checklist (
 resource_id TEXT, revision INTEGER, _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS checklist_item (
 resource_id TEXT, revision INTEGER, position INTEGER, item_id TEXT NOT NULL, action TEXT NOT NULL,
 required_input TEXT NOT NULL, criterion TEXT NOT NULL, applicability TEXT, step_id TEXT,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,position), UNIQUE(resource_id,revision,item_id),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_checklist,
 FOREIGN KEY(resource_id,revision,step_id) REFERENCES protocol_step(resource_id,revision,step_id)
);
CREATE TABLE IF NOT EXISTS reasoning_comparison (
 resource_id TEXT, revision INTEGER, position INTEGER, field TEXT NOT NULL, input_type TEXT NOT NULL,
 operator TEXT NOT NULL, expected_text TEXT, expected_number REAL, expected_boolean INTEGER, unit TEXT, limit_field TEXT,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,position), FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS protocol_branch (
 resource_id TEXT, revision INTEGER, outcome TEXT, action TEXT NOT NULL, _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,outcome),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS resource_detail (
 resource_id TEXT, revision INTEGER, property_name TEXT, property_value TEXT NOT NULL,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,property_name), FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS resource_link (
 resource_id TEXT, revision INTEGER, relation TEXT, target_id TEXT,target_revision INTEGER,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision,relation,target_id,target_revision),
 FOREIGN KEY(resource_id,revision) REFERENCES resource_revision,
 FOREIGN KEY(target_id,target_revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS resource_rule (
 resource_id TEXT, revision INTEGER, rule_id TEXT, rule_version INTEGER,
 _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(resource_id,revision), FOREIGN KEY(resource_id,revision) REFERENCES resource_revision,
 FOREIGN KEY(rule_id,rule_version) REFERENCES rule_version
);
CREATE TABLE IF NOT EXISTS resource_snapshot (
 snapshot_id TEXT PRIMARY KEY,parent_id TEXT REFERENCES resource_snapshot,base_sha256 TEXT NOT NULL,
 input_sha256 TEXT NOT NULL,reviewer TEXT NOT NULL,reviewed_at TEXT NOT NULL,
 rights_basis TEXT NOT NULL,review_sha256 TEXT NOT NULL,_created_at TEXT,_last_updated_at TEXT
);
CREATE TABLE IF NOT EXISTS snapshot_member (
 snapshot_id TEXT REFERENCES resource_snapshot,resource_id TEXT,revision INTEGER,
 _created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(snapshot_id,resource_id),FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS resource_calculation (
 resource_id TEXT,revision INTEGER,operation TEXT NOT NULL,output_field TEXT NOT NULL,output_unit TEXT NOT NULL,
 scale_factor REAL NOT NULL,_created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(resource_id,revision),FOREIGN KEY(resource_id,revision) REFERENCES resource_revision
);
CREATE TABLE IF NOT EXISTS calculation_input (
 resource_id TEXT,revision INTEGER,position INTEGER,field TEXT NOT NULL,unit TEXT,
 _created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(resource_id,revision,position),FOREIGN KEY(resource_id,revision) REFERENCES resource_calculation
);
CREATE VIEW IF NOT EXISTS material_specification AS SELECT r.resource_id,r.revision,r.scope,r.goal,
 max(CASE WHEN d.property_name IN ('family','material_family') THEN d.property_value END) AS family,
 max(CASE WHEN d.property_name IN ('grade') THEN d.property_value END) AS grade,
 max(CASE WHEN d.property_name IN ('condition') THEN d.property_value END) AS condition,
 max(CASE WHEN d.property_name IN ('property_name','property') THEN d.property_value END) AS property_name,
 max(CASE WHEN d.property_name IN ('property_value','value') THEN d.property_value END) AS property_value,
 max(CASE WHEN d.property_name IN ('unit','units') THEN d.property_value END) AS unit,
 max(CASE WHEN d.property_name IN ('value_kind') THEN d.property_value END) AS value_kind,
 max(CASE WHEN d.property_name IN ('test_method') THEN d.property_value END) AS test_method,
 max(CASE WHEN d.property_name IN ('operating_conditions','conditions') THEN d.property_value END) AS operating_conditions
 FROM resource_revision r LEFT JOIN resource_detail d USING(resource_id,revision) WHERE kind='material' GROUP BY r.resource_id,r.revision;
CREATE VIEW IF NOT EXISTS component_specification AS SELECT r.resource_id,r.revision,r.scope,r.goal,
 max(CASE WHEN d.property_name IN ('component_type') THEN d.property_value END) AS component_type,
 max(CASE WHEN d.property_name IN ('part_number','manufacturer_part_number') THEN d.property_value END) AS part_number,
 max(CASE WHEN d.property_name IN ('manufacturer') THEN d.property_value END) AS manufacturer,
 max(CASE WHEN d.property_name IN ('datasheet_revision') THEN d.property_value END) AS datasheet_revision,
 max(CASE WHEN d.property_name IN ('interfaces','interface') THEN d.property_value END) AS interfaces,
 max(CASE WHEN d.property_name IN ('dimensions') THEN d.property_value END) AS dimensions,
 max(CASE WHEN d.property_name IN ('ratings','rating') THEN d.property_value END) AS ratings,
 max(CASE WHEN d.property_name IN ('constraints') THEN d.property_value END) AS constraints,
 max(CASE WHEN d.property_name IN ('compatibility') THEN d.property_value END) AS compatibility
 FROM resource_revision r LEFT JOIN resource_detail d USING(resource_id,revision) WHERE kind='component' GROUP BY r.resource_id,r.revision;
CREATE VIEW IF NOT EXISTS tool_specification AS SELECT r.resource_id,r.revision,r.scope,r.goal,
 max(CASE WHEN d.property_name IN ('capability','capabilities') THEN d.property_value END) AS capability,
 max(CASE WHEN d.property_name IN ('required_inputs','input') THEN d.property_value END) AS required_inputs,
 max(CASE WHEN d.property_name IN ('outputs','output') THEN d.property_value END) AS outputs,
 max(CASE WHEN d.property_name IN ('units','unit') THEN d.property_value END) AS units,
 max(CASE WHEN d.property_name IN ('limits','source_limit') THEN d.property_value END) AS limits,
 max(CASE WHEN d.property_name IN ('tool_version','version') THEN d.property_value END) AS tool_version,
 max(CASE WHEN d.property_name IN ('manual') THEN d.property_value END) AS manual,
 max(CASE WHEN d.property_name IN ('usage_example','example') THEN d.property_value END) AS usage_example
 FROM resource_revision r LEFT JOIN resource_detail d USING(resource_id,revision) WHERE kind='tool' GROUP BY r.resource_id,r.revision;
CREATE VIEW IF NOT EXISTS tolerance_specification AS SELECT r.resource_id,r.revision,r.scope,r.goal,
 max(CASE WHEN d.property_name IN ('quantity') THEN d.property_value END) AS quantity,
 max(CASE WHEN d.property_name IN ('nominal','nominal_value') THEN d.property_value END) AS nominal_value,
 max(CASE WHEN d.property_name IN ('lower_limit','lower') THEN d.property_value END) AS lower_limit,
 max(CASE WHEN d.property_name IN ('upper_limit','upper') THEN d.property_value END) AS upper_limit,
 max(CASE WHEN d.property_name IN ('unit','units') THEN d.property_value END) AS unit,
 max(CASE WHEN d.property_name IN ('inspection_method') THEN d.property_value END) AS inspection_method,
 max(CASE WHEN d.property_name IN ('purpose') THEN d.property_value END) AS purpose,
 max(CASE WHEN d.property_name IN ('tolerance_kind','value_kind') THEN d.property_value END) AS tolerance_kind,
 max(CASE WHEN d.property_name IN ('exceptions') THEN d.property_value END) AS exceptions
 FROM resource_revision r LEFT JOIN resource_detail d USING(resource_id,revision) WHERE kind='tolerance' GROUP BY r.resource_id,r.revision;
CREATE TABLE IF NOT EXISTS snapshot_export_seal (
 snapshot_id TEXT PRIMARY KEY REFERENCES resource_snapshot, canonical_rows_sha256 TEXT NOT NULL, _created_at TEXT, _last_updated_at TEXT
);
CREATE TABLE IF NOT EXISTS step_comparison (
 resource_id TEXT,revision INTEGER,step_id TEXT,comparison_position INTEGER,
 _created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(resource_id,revision,step_id,comparison_position),
 FOREIGN KEY(resource_id,revision,step_id) REFERENCES protocol_step(resource_id,revision,step_id),
 FOREIGN KEY(resource_id,revision,comparison_position) REFERENCES reasoning_comparison(resource_id,revision,position)
);
