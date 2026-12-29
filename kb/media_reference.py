"""Validate and explicitly register metadata references without copying media bytes."""
import argparse
from datetime import datetime
import hashlib
import ipaddress
import json
import math
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_warning, record_stop  # noqa: E402

MEDIA_TYPES = {'image','audio','video','document','drawing','transcript','other'}
SEGMENT_TYPES = {'transcript','caption','chapter','description','page','figure'}
PROVIDERS = {'wikipedia','commons','wikidata','dbpedia','url','other'}
MIME = re.compile(r'^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*(?:\s*;\s*[a-z0-9!#$&^_.+-]+=[^;\s]+)*$',re.I)


def safe_url(value, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value,str) or len(value)>4096 or any(ord(char)<32 for char in value):
        raise ValueError('URL must be a bounded HTTPS URI')
    parsed=urlsplit(value)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('URL must use HTTPS and contain no credentials')
    host=parsed.hostname.rstrip('.').casefold()
    if host in {'localhost','localhost.localdomain'} or host.endswith(('.localhost','.local','.internal')):
        raise ValueError('URL host is local or reserved')
    try:
        address=ipaddress.ip_address(host)
    except ValueError:
        address=None
    if address is not None and not address.is_global:
        raise ValueError('URL host must be globally routable')
    if not re.fullmatch(r'[a-z0-9.-]+',host) or '..' in host:
        raise ValueError('URL host is invalid')
    return value


def safe_relative_path(value, media_root):
    if value is None:
        return None
    if (not isinstance(value,str) or not value or len(value)>1024 or '\\' in value
            or '\x00' in value or value.startswith(('/','~'))):
        raise ValueError('local_path must be a relative POSIX path')
    raw_parts=value.split('/')
    relative=PurePosixPath(value)
    if any(part in ('','.', '..') for part in raw_parts) or ':' in relative.parts[0]:
        raise ValueError('local_path must not contain traversal or drive syntax')
    if media_root is None:
        raise ValueError('local_path requires an explicit media root')
    root=Path(media_root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('media root must be a direct existing directory')
    root=root.resolve(strict=True)
    candidate=root.joinpath(*relative.parts)
    cursor=root
    for part in relative.parts:
        cursor=cursor/part
        if cursor.is_symlink():
            raise ValueError('local_path must not traverse symbolic links')
    if not candidate.resolve(strict=False).is_relative_to(root):
        raise ValueError('local_path escapes the media root')
    return relative.as_posix()


def _iso_datetime(value):
    if not isinstance(value,str) or len(value)>40 or 'T' not in value:
        raise ValueError('observed_at must be an ISO 8601 timestamp')
    try:
        datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError as exc:
        # TODO: the code after this check must handle the missing value
        check_warning(False, 'observed_at must be an ISO 8601 timestamp')
    return value


def _clean(value,name,maximum=4096,optional=True):
    if value is None and optional:
        return None
    if not isinstance(value,str) or len(value)>maximum or '\x00' in value:
        raise ValueError(name+' must be bounded text')
    return value


def _id(prefix,value):
    raw=json.dumps(value,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode()
    return prefix+'-'+hashlib.sha256(raw).hexdigest()[:32]


def normalize(reference,media_root=None):
    required={'provider','record_id','revision','canonical_uri','media_type','mime_type','title',
              'observed_at'}
    allowed=required|{'source_statement_id','media_uri','source_page_uri','language','duration_ms','creator','license_name',
                      'license_uri','attribution','passage_id','local_path','locator','metadata','segments'}
    if not isinstance(reference,dict) or required-reference.keys() or reference.keys()-allowed:
        raise ValueError('media reference has missing or unknown fields')
    if not isinstance(reference.get('segments',[]),list) or len(reference.get('segments',[]))>2000:
        raise ValueError('segments must be a list of at most 2000 entries')
    provider=reference['provider']
    if provider not in PROVIDERS:
        raise ValueError('provider must name wikipedia, commons, wikidata, dbpedia, url or other')
    record_id=_clean(reference['record_id'],'record_id',512,False)
    revision=_clean(reference['revision'],'revision',256,False)
    if not revision.strip():
        raise ValueError('revision must identify the observed revision or release')
    uri=safe_url(reference['canonical_uri'])
    parsed_uri=urlsplit(uri); host=(parsed_uri.hostname or '').casefold(); path=parsed_uri.path
    if provider=='wikipedia' and (not host.endswith('.wikipedia.org') or not path.startswith('/w/index.php')
            or ('oldid',revision) not in parse_qsl(parsed_uri.query)):
        raise ValueError('Wikipedia canonical_uri must be a revision permalink with matching oldid')
    if provider=='commons':
        title=dict(parse_qsl(parsed_uri.query)).get('title','')
        normalize_title=lambda value:unquote(value).replace('_',' ').casefold()
        if (host!='commons.wikimedia.org' or not record_id.startswith('File:') or not revision.isdecimal()
                or ('oldid',revision) not in parse_qsl(parsed_uri.query)
                or normalize_title(title)!=normalize_title(record_id)):
            raise ValueError('Commons canonical_uri must match the named file-page revision')
    if provider=='wikidata' and (host not in {'www.wikidata.org','wikidata.org'} or path.rstrip('/').split('/')[-1]!=record_id
            or not re.fullmatch(r'Q[1-9][0-9]*',record_id)):
        raise ValueError('Wikidata canonical_uri must identify its Q record ID')
    if provider=='dbpedia' and (host not in {'dbpedia.org','www.dbpedia.org'} or not path.startswith('/resource/')
            or unquote(path.removeprefix('/resource/'))!=record_id):
        raise ValueError('DBpedia canonical_uri must identify a resource record')
    media_uri=safe_url(reference.get('media_uri'),optional=True)
    page_uri=safe_url(reference.get('source_page_uri'),optional=True)
    media_type=reference['media_type']
    if media_type not in MEDIA_TYPES:
        raise ValueError('unsupported media_type')
    mime=_clean(reference['mime_type'],'mime_type',127,False)
    if not MIME.fullmatch(mime):
        raise ValueError('mime_type is invalid')
    mime_base=mime.split(';',1)[0].strip().lower()
    compatible={'image':mime_base.startswith('image/'),'audio':mime_base.startswith('audio/'),
                'video':mime_base.startswith('video/'),'document':mime_base=='application/pdf',
                'drawing':mime_base.startswith(('image/','application/pdf')),
                'transcript':mime_base.startswith('text/'),'other':True}
    if not compatible[media_type]:
        # TODO: the code after this check must handle the missing value
        check_warning(False, 'mime_type does not match media_type')
    language=reference.get('language')
    if language is not None and (not isinstance(language,str) or len(language)>63 or
            not re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*',language)):
        raise ValueError('language must be a BCP 47 language tag')
    duration=reference.get('duration_ms')
    if duration is not None and (type(duration) is not int or not 0<=duration<2**63):
        raise ValueError('duration_ms must be a nonnegative integer')
    locator=reference.get('locator',{})
    metadata=reference.get('metadata',{})
    if not isinstance(locator,dict) or not isinstance(metadata,dict):
        raise ValueError('locator and metadata must be objects')
    if len(json.dumps(locator,ensure_ascii=False,allow_nan=False))+len(json.dumps(metadata,ensure_ascii=False,allow_nan=False))>1_000_000:
        raise ValueError('locator and metadata exceed 1 MB')
    if provider=='wikipedia':
        if not record_id.isdecimal() or str(metadata.get('page_id'))!=record_id or not revision.isdecimal():
            raise ValueError('Wikipedia record_id and revision must pin its numeric page and revision IDs')
    if provider=='commons' and (not record_id.startswith('File:') or not revision.isdecimal()):
        raise ValueError('Commons record_id must name a file and revision must be numeric')
    if provider=='wikidata' and not revision.isdecimal():
        raise ValueError('Wikidata revision must be numeric')
    local_path=safe_relative_path(reference.get('local_path'),media_root)
    source_statement_id=_clean(reference.get('source_statement_id'),'source_statement_id',512)
    passage_id=_clean(reference.get('passage_id'),'passage_id',512)
    if not any(value and value.strip() for value in (source_statement_id,passage_id)):
        raise ValueError('source_statement_id or passage_id is required')
    if source_statement_id is not None and not source_statement_id.strip():
        raise ValueError('source_statement_id must identify a stored source record')
    if passage_id is not None and not passage_id.strip():
        raise ValueError('passage_id must identify a stored source passage')
    row={
      'media_reference_id':_id('media',[provider,record_id,revision]),'provider':provider,
      'record_id':record_id,'revision':revision,'canonical_uri':uri,'media_uri':media_uri,
      'source_page_uri':page_uri,'media_type':media_type,'mime_type':mime,'title':_clean(reference['title'],'title',1024,False),
      'language':language,'duration_ms':duration,'creator':_clean(reference.get('creator'),'creator'),
      'license_name':_clean(reference.get('license_name'),'license_name',512),
      'license_uri':safe_url(reference.get('license_uri'),optional=True),
      'attribution':_clean(reference.get('attribution'),'attribution',2048),
      'observed_at':_iso_datetime(reference['observed_at']),
      'source_statement_id':source_statement_id,
      'passage_id':passage_id,
      'local_path':local_path,'locator_json':json.dumps(locator,ensure_ascii=False,sort_keys=True),
      'metadata_json':json.dumps(metadata,ensure_ascii=False,sort_keys=True),
    }
    segments=[]
    for segment in reference.get('segments',[]):
        fields={'segment_type','language','start_ms','end_ms','page_number','region','text','source_locator','attribution'}
        if not isinstance(segment,dict) or segment.keys()-fields or 'segment_type' not in segment or 'text' not in segment:
            raise ValueError('segment has missing or unknown fields')
        kind=segment['segment_type']; text=_clean(segment['text'],'segment text',200000,False)
        if kind not in SEGMENT_TYPES: raise ValueError('unsupported media segment type')
        start,end=segment.get('start_ms'),segment.get('end_ms')
        page=segment.get('page_number')
        if any(v is not None and (type(v) is not int or not 0<=v<2**63) for v in (start,end)) or (start is not None and end is not None and end<start):
            raise ValueError('segment times must be nonnegative milliseconds with end at or after start')
        if page is not None and (type(page) is not int or page<1): raise ValueError('page_number must be a positive integer')
        region=segment.get('region')
        if region is not None:
            if not isinstance(region,dict) or set(region)!={'x','y','width','height','frame_width','frame_height'}:
                raise ValueError('region requires x, y, width, height, frame_width and frame_height')
            vals=[region[k] for k in ('x','y','width','height','frame_width','frame_height')]
            if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1e9 for v in vals): raise ValueError('region coordinates must be finite nonnegative numbers')
            x,y,w,h,fw,fh=vals
            if w<=0 or h<=0 or fw<=0 or fh<=0 or x+w>fw or y+h>fh: raise ValueError('region must fit inside its page or image frame')
        lang=segment.get('language',language)
        if lang is not None and (not isinstance(lang,str) or not re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*',lang)):
            raise ValueError('segment language must be a BCP 47 language tag')
        segments.append({'segment_id':_id('seg',[row['media_reference_id'],kind,lang,start,end,page,segment.get('source_locator'),text]),
          'segment_type':kind,'language':lang,'start_ms':start,'end_ms':end,'page_number':page,
          'region_json':json.dumps(region,sort_keys=True) if region is not None else None,'text':text,
          'source_locator':_clean(segment.get('source_locator'),'source_locator',1024),
          'attribution':_clean(segment.get('attribution'),'segment attribution',2048)})
    row['segments']=segments
    return row


def _schema_statements(script):
    pending=''
    for line in script.splitlines(keepends=True):
        pending+=line
        if sqlite3.complete_statement(pending):
            if pending.strip():
                yield pending.strip()
            pending=''
    if pending.strip():
        raise ValueError('media schema ends with an incomplete SQL statement')


def _migrate_passage_provenance(db,create_sql):
    columns={row[1]:row for row in db.execute('PRAGMA table_info(media_reference)')}
    definition=db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='media_reference'").fetchone()[0]
    normalized=' '.join(definition.casefold().split())
    if (columns.get('source_statement_id') is not None
            and columns['source_statement_id'][3]==0
            and 'check(source_statement_id is not null or passage_id is not null)' in normalized):
        return False
    if db.in_transaction:
        raise ValueError('media schema migration needs a connection without an active transaction')
    objects=db.execute("SELECT type,sql FROM sqlite_schema WHERE tbl_name='media_reference' "
                       "AND type IN ('index','trigger') AND sql IS NOT NULL ORDER BY type,name").fetchall()
    replacement=re.sub(r'(?i)CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+media_reference\b',
                       'CREATE TABLE media_reference_rebuild',create_sql,count=1)
    if replacement==create_sql:
        raise ValueError('media schema lacks the media_reference table definition')
    foreign_keys=db.execute('PRAGMA foreign_keys').fetchone()[0]
    temporary_as_of=False
    try:
        db.execute('SELECT as_of_date()').fetchone()
    except sqlite3.OperationalError as exc:
        if 'no such function: as_of_date' not in str(exc):
            raise
        # SQLite reparses ontology views while renaming the rebuilt table. It
        # resolves this function name but does not execute those view queries.
        # Keep raw writer connections usable for this schema-only operation.
        db.create_function('as_of_date',0,lambda:'0001-01-01',deterministic=True)
        temporary_as_of=True
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        db.execute('BEGIN IMMEDIATE')
        db.execute(replacement)
        old_columns=[row[1] for row in db.execute('PRAGMA table_info(media_reference)')]
        new_columns=[row[1] for row in db.execute('PRAGMA table_info(media_reference_rebuild)')]
        if old_columns!=new_columns:
            raise ValueError('media_reference schema has unrecognized columns; preserve and migrate separately')
        names=','.join('"'+name.replace('"','""')+'"' for name in old_columns)
        db.execute(f'INSERT INTO media_reference_rebuild({names}) SELECT {names} FROM media_reference')
        db.execute('DROP TABLE media_reference')
        db.execute('ALTER TABLE media_reference_rebuild RENAME TO media_reference')
        for _,sql in objects:
            db.execute(sql)
        violations=[row for row in db.execute('PRAGMA foreign_key_check')
                    if row[0] in {'media_reference','media_segment'}]
        if violations:
            raise ValueError('media schema migration would break foreign-key references')
        db.commit()
        return True
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute('PRAGMA foreign_keys='+('ON' if foreign_keys else 'OFF'))
        if temporary_as_of:
            db.create_function('as_of_date',0,None)


def _ensure_schema(db):
    if getattr(db,'server',False):
        if 'media_segment' not in db.tables: db.update_layer((Path(__file__).with_name('media_reference.sql')).read_text())
        return
    script=(Path(__file__).with_name('media_reference.sql')).read_text()
    statements=list(_schema_statements(script))
    create_sql=next((statement for statement in statements
                     if re.match(r'(?is)CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+media_reference\b',statement)),None)
    if create_sql is None:
        raise ValueError('media schema lacks the media_reference table definition')
    for statement in statements:
        db.execute(statement)
    _migrate_passage_provenance(db,create_sql)
    for statement in statements:
        db.execute(statement)


def add_reference(db,reference,media_root=None):
    """Insert a reference and its text locators idempotently; reject identity rewrites."""
    normalized=normalize(reference,media_root)
    _ensure_schema(db)
    if normalized['passage_id'] is not None:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if 'src_source_passage' not in tables or not db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?',(normalized['passage_id'],)).fetchone():
            raise ValueError('passage_id must identify a stored source passage')
    row={key:value for key,value in normalized.items() if key!='segments'}
    current=db.execute('SELECT * FROM media_reference WHERE provider=? AND record_id=? AND revision=?',
                       (row['provider'],row['record_id'],row['revision'])).fetchone()
    columns=tuple(row)
    if current:
        if dict(zip(columns,current))!=row:
            raise ValueError('media identity already exists with different metadata; add a new revision')
    else:
        db.execute('INSERT INTO media_reference('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',tuple(row.values()))
    for segment in normalized['segments']:
        segment_row={**segment,'media_reference_id':row['media_reference_id']}
        columns=tuple(segment_row)
        old=db.execute('SELECT '+','.join(columns)+' FROM media_segment WHERE segment_id=?',(segment['segment_id'],)).fetchone()
        if old:
            if dict(zip(columns,old))!=segment_row:
                raise ValueError('media segment identity conflicts with existing metadata')
        else:
            db.execute('INSERT INTO media_segment('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',tuple(segment_row.values()))
    return {'outcome':'complete_with_results','media_reference_id':row['media_reference_id'],
            'segments':len(normalized['segments']),'idempotent':bool(current)}


def main(argv=None):
    from collection_store import lock_option,require_writer
    from one_database import open_writer
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,required=True,help='Existing SQLite KB file; the command never creates a database')
    parser.add_argument('--media-root',type=Path,help='Explicit root for local relative media references')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('add',help='Add reference-only metadata from one UTF-8 JSON object on stdin')
    lock_option(parser)
    args=parser.parse_args(argv)
    if args.db.is_symlink() or not args.db.is_file() or args.db.resolve()!=args.db.absolute():
        parser.error('--db must name a direct existing file without symlinks')
    require_writer(args.db)
    with open_writer(args.db.resolve(strict=True),args.lock_seconds) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='source_statement'").fetchone() is None:
            parser.error('--db does not contain a common KB source_statement table')
        from resource_store import parse_json
        raw=sys.stdin.read(2_000_001)
        if len(raw)>2_000_000: parser.error('metadata input exceeds 2 MB')
        data=parse_json(raw)
        result=add_reference(db,data,args.media_root)
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,json.JSONDecodeError) as exc:
        record_stop(exc)
        sys.exit(str(exc))
