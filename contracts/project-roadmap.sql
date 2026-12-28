PRAGMA foreign_keys = ON;

CREATE TABLE roadmap_sources (
    path TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY (path, digest)
);

CREATE TABLE roadmap_revisions (
    id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    kind TEXT NOT NULL CHECK (kind IN ('objective','feature','milestone','blocker','priority','change','progress')),
    declaration TEXT NOT NULL CHECK (declaration IN ('structured','current_claim','proposal','criterion')),
    label TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('proposed','planned','blocked','reported','active','withdrawn','superseded')),
    source_path TEXT NOT NULL,
    source_digest TEXT NOT NULL,
    source_commit TEXT,
    start_line INTEGER NOT NULL CHECK (start_line > 0),
    end_line INTEGER NOT NULL CHECK (end_line >= start_line),
    digest TEXT NOT NULL,
    PRIMARY KEY (id, revision),
    FOREIGN KEY (source_path, source_digest) REFERENCES roadmap_sources(path, digest)
);

CREATE INDEX roadmap_kind ON roadmap_revisions(kind, id, revision);

CREATE TABLE roadmap_relationships (
    owner_id TEXT NOT NULL,
    owner_revision INTEGER NOT NULL,
    relation TEXT NOT NULL CHECK (relation IN ('dependency','supersedes','acceptance_criterion','comparison','implementation','verification','observed_use','decision','rationale','runtime_result','progress')),
    target_owner TEXT NOT NULL CHECK (target_owner IN ('roadmap','inventory','journal')),
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_revision TEXT NOT NULL,
    target_digest TEXT NOT NULL,
    PRIMARY KEY (owner_id, owner_revision, relation, target_owner, target_kind, target_id, target_revision),
    FOREIGN KEY (owner_id, owner_revision) REFERENCES roadmap_revisions(id, revision)
);

CREATE INDEX roadmap_target ON roadmap_relationships(target_owner, target_id, target_revision);

CREATE TABLE roadmap_coherence (
    id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (id, revision),
    FOREIGN KEY (id, revision) REFERENCES roadmap_revisions(id, revision)
);
