"""Record separately identified import observations without reselecting knowledge."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re


EXTRACTION_TABLES = ('src_ingestion_run', 'src_passage_ingestion')
RESOURCE_TABLES = ('resource_date_observation',)
HEX = 'length({0})=64 AND {0} NOT GLOB \'*[^0-9a-f]*\''
DATE_FIELDS = ('created_at', 'encoded_at', 'revised_at', 'reviewed_at', 'verified_at',
               'applicable_from', 'applicable_until')

EXTRACTION_SQL = (
    f"""CREATE TABLE IF NOT EXISTS src_ingestion_run(
        run_id TEXT PRIMARY KEY NOT NULL,
        edition_id TEXT NOT NULL REFERENCES document_edition(edition_id),
        origin_version_sha256 TEXT NOT NULL UNIQUE CHECK({HEX.format('origin_version_sha256')}),
        raw_sha256 TEXT CHECK({HEX.format('raw_sha256')}),
        output_sha256 TEXT NOT NULL CHECK({HEX.format('output_sha256')}),
        tool TEXT NOT NULL, tool_version TEXT NOT NULL, arguments TEXT NOT NULL, heading TEXT,
        recorded_extracted_on TEXT NOT NULL, recorded_verified_on TEXT,
        recorded_span_count INTEGER CHECK(recorded_span_count IS NULL OR recorded_span_count>=0),
        recorded_created_at TEXT, recorded_updated_at TEXT,
        imported_at TEXT NOT NULL,
        verified_on TEXT, verified_format TEXT, span_count INTEGER CHECK(span_count IS NULL OR span_count>=0),
        UNIQUE(edition_id,run_id,output_sha256))""",
    'CREATE UNIQUE INDEX IF NOT EXISTS src_ingestion_passage_section ON src_source_passage(passage_id,section_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS src_ingestion_section_edition ON document_section(section_id,edition_id)',
    f"""CREATE TABLE IF NOT EXISTS src_passage_ingestion(
        passage_id TEXT NOT NULL,section_id TEXT NOT NULL,edition_id TEXT NOT NULL,
        run_id TEXT NOT NULL,output_sha256 TEXT NOT NULL,
        locator TEXT NOT NULL CHECK(length(trim(locator))>0),
        span_sha256 TEXT NOT NULL CHECK({HEX.format('span_sha256')}),
        PRIMARY KEY(passage_id,run_id),
        FOREIGN KEY(passage_id,section_id) REFERENCES src_source_passage(passage_id,section_id),
        FOREIGN KEY(section_id,edition_id) REFERENCES document_section(section_id,edition_id),
        FOREIGN KEY(edition_id,run_id,output_sha256) REFERENCES src_ingestion_run(edition_id,run_id,output_sha256))""",
)
RESOURCE_SQL = (
    f"""CREATE TABLE IF NOT EXISTS resource_date_observation(
        observation_id TEXT PRIMARY KEY NOT NULL,
        resource_id TEXT NOT NULL, revision INTEGER NOT NULL,
        origin_version_sha256 TEXT NOT NULL CHECK({HEX.format('origin_version_sha256')}),
        field TEXT NOT NULL CHECK(field IN {DATE_FIELDS}),
        recorded_value TEXT,imported_at TEXT NOT NULL,
        UNIQUE(resource_id,revision,origin_version_sha256,field),
        FOREIGN KEY(resource_id,revision) REFERENCES resource_revision(resource_id,revision))""",
)


def install(db, *, ontology=False, resources=False, schema='main'):
    """Install inside the caller's transaction. Avoid implicit commits."""
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', schema):
        raise ValueError('unsupported ingestion schema name')
    sql = (EXTRACTION_SQL if ontology else ()) + (RESOURCE_SQL if resources else ())
    for ddl in sql:
        prefix = next(p for p in ('CREATE TABLE IF NOT EXISTS ', 'CREATE UNIQUE INDEX IF NOT EXISTS ')
                      if ddl.startswith(p))
        db.execute(prefix + schema + '.' + ddl[len(prefix):])


def validate_layout(db, names):
    """Allow only these exact new table definitions in a common database."""
    def normalized(sql):
        return ' '.join(sql.replace('IF NOT EXISTS ', '').split())

    expected = {ddl.split()[5].split('(')[0]: normalized(ddl) for ddl in (*EXTRACTION_SQL, *RESOURCE_SQL)
                if ddl.startswith('CREATE TABLE ')}
    for table in sorted(set(expected) & set(names)):
        stored, = db.execute('SELECT sql FROM sqlite_schema WHERE type=? AND name=?',
                             ('table', table)).fetchone()
        if normalized(stored) != expected[table]:
            raise ValueError('unexpected ingestion table definition: ' + table)


def identifier(kind, *values):
    raw = json.dumps((kind, *values), sort_keys=True, separators=(',', ':')).encode()
    return kind + '-' + sha256(raw).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def _append(db, table, key_column, fields, values, imported_at):
    """Exact replay keeps the first import time and rejects a reused origin with different values."""
    sql = f'SELECT {",".join(fields)} FROM {table} WHERE {key_column}=?'
    existing = db.execute(sql, (values[0],)).fetchone()
    if existing is not None:
        if tuple(existing) != values:
            raise ValueError('ingestion origin already has different evidence')
        return
    marks = ','.join('?' for _ in (*values, imported_at))
    db.execute(f'INSERT INTO {table} ({",".join(fields)},imported_at) VALUES({marks})', (*values, imported_at))


def append_extraction(db, origin_version_sha256, record, *, raw_sha256=None, imported_at=None):
    """Preserve a prior extraction's fields with independent new import provenance."""
    run = identifier('extract-run', origin_version_sha256)
    fields = ('run_id','edition_id','origin_version_sha256','raw_sha256','output_sha256','tool','tool_version',
              'arguments','heading','recorded_extracted_on','recorded_verified_on','recorded_span_count',
              'recorded_created_at','recorded_updated_at')
    values = (run, record['edition_id'], origin_version_sha256, raw_sha256, record['text_sha256'],
              record['tool'], record['tool_version'], record['arguments'], record['heading'], record['extracted_on'],
              record['verified_on'], record['span_count'], record.get('_created_at'), record.get('_last_updated_at'))
    _append(db, 'src_ingestion_run', 'run_id', fields, values, imported_at or now())
    return run


def append_date_observation(db, resource_id, revision, origin_version_sha256, field, value, *, imported_at=None):
    """Keep an attributed historical date without changing the selected date or revision."""
    key = identifier('resource-date', resource_id, revision, origin_version_sha256, field)
    fields = ('observation_id','resource_id','revision','origin_version_sha256','field','recorded_value')
    _append(db, 'resource_date_observation', 'observation_id', fields,
            (key, resource_id, revision, origin_version_sha256, field, value), imported_at or now())
    return key


def bind_passage(db, passage, edition, run, output_sha256, locator, span_sha256, output_file, fmt=None):
    match = db.execute("""SELECT p.section_id FROM src_source_passage p JOIN document_section s USING(section_id)
                          WHERE p.passage_id=? AND s.edition_id=? AND p.locator=? AND p.span_sha256=?""",
                       (passage, edition, locator, span_sha256)).fetchone()
    if not match:
        raise ValueError('passage edition, locator or span digest does not match')
    _require_verified_run(db, edition, run, output_sha256)
    if output_discrepancies(db, edition, run):
        raise ValueError('conflicting outputs for the known input and configuration')
    from passages import spans

    file = Path(output_file)
    if sha256(file.read_bytes()).hexdigest() != output_sha256:
        raise ValueError('provided output differs from the selected run')
    heading, verified_format = db.execute(
        'SELECT heading,verified_format FROM src_ingestion_run WHERE run_id=?', (run,)).fetchone()
    if fmt is not None and fmt != verified_format:
        raise ValueError('passage format differs from the verified extraction')
    evidence = spans(file, verified_format, heading)[1]
    exact = [item for item in evidence if item['span_sha256'] == span_sha256
             and locator in (item['locator'], item['key'])]
    if len(exact) != 1 or sha256(file.read_bytes()).hexdigest() != output_sha256:
        raise ValueError('exact passage span is not reproducible in the selected output')
    prior = db.execute("""SELECT edition_id,output_sha256,locator,span_sha256 FROM src_passage_ingestion
                          WHERE passage_id=? AND run_id=?""", (passage, run)).fetchone()
    if prior is not None:
        if tuple(prior) != (edition, output_sha256, locator, span_sha256):
            raise ValueError('passage already has different run evidence')
        return
    db.execute('INSERT INTO src_passage_ingestion VALUES(?,?,?,?,?,?,?)',
               (passage, match[0], edition, run, output_sha256, locator, span_sha256))


def _require_verified_run(db, edition, run, output_sha256):
    row = db.execute("""SELECT span_count,verified_on FROM src_ingestion_run WHERE edition_id=?
                        AND run_id=? AND output_sha256=? AND verified_on IS NOT NULL""",
                     (edition, run, output_sha256)).fetchone()
    if row is None or not row[0]:
        raise ValueError('passage requires an exact verified output for its edition')
    return row


def run_shares(db, edition, run, output_sha256):
    spans, verified = _require_verified_run(db, edition, run, output_sha256)
    mapped = db.execute("""SELECT count(DISTINCT span_sha256) FROM src_passage_ingestion
                           WHERE edition_id=? AND run_id=? AND output_sha256=?""",
                        (edition, run, output_sha256)).fetchone()[0]
    discrepancies = output_discrepancies(db, edition, run)
    return dict(edition_id=edition, run_id=run, output_sha256=output_sha256, verified_on=verified,
                spans=spans, spans_with_passage=mapped, span_share=round(mapped / spans, 4),
                qualification='conflicting-outputs' if discrepancies else 'verified-output',
                conflicting_runs=discrepancies)


def output_discrepancies(db, edition, run):
    """Find different outputs for the same known input and exact extraction configuration."""
    return [row[0] for row in db.execute("""
        SELECT other.run_id FROM src_ingestion_run target JOIN src_ingestion_run other
        ON other.edition_id=target.edition_id AND other.raw_sha256=target.raw_sha256
        AND other.tool=target.tool AND other.tool_version=target.tool_version
        AND other.arguments=target.arguments AND other.heading IS target.heading
        WHERE target.edition_id=? AND target.run_id=? AND other.output_sha256<>target.output_sha256
        ORDER BY other.run_id""", (edition, run))]


def passage_evidence(db, passage):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='src_passage_ingestion'").fetchone():
        return []
    rows = [dict(row) for row in db.execute("""
        SELECT p.edition_id,p.run_id,p.output_sha256,p.locator,p.span_sha256,
               r.raw_sha256,r.imported_at,r.verified_on
        FROM src_passage_ingestion p JOIN src_ingestion_run r
        USING(edition_id,run_id,output_sha256) WHERE p.passage_id=? ORDER BY p.run_id""", (passage,))]
    for row in rows:
        conflicts = output_discrepancies(db, row['edition_id'], row['run_id'])
        if row['verified_on'] is None:
            row['qualification'] = 'unverified-output'
        else:
            row['qualification'] = 'conflicting-outputs' if conflicts else 'verified-output'
    return rows
