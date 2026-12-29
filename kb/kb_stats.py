"""Statistics of the knowledge bases of the authorized scope: eng_sk kb-stats, and collect() for the benchmark.

The command reads. It starts no model, no import and no index build, and it writes only its own output folder.
kb/kb_stats_readers.py holds the definition of each count. docs/kb-stats.md describes the options and the result.
"""
import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import resource
import sqlite3
import stat
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

from checks import check_warning, record_stop
from collection_store import Attempt, Storage, StoreFault
from catalog_search import file_token
import kb_stats_readers as readers
import mcp_catalog
import one_database
from external_sources import registered_sources
from harness import local_models
from project_catalog import authorized_private, locator, project_binding, read_project_data
from resource_store import parse_json

FORMAT = 'kb-stats'
VERSION = 1
OK, USAGE, INCOMPLETE, INTERRUPTED = 0, 2, 3, 130
OUTPUT = Path('_local') / 'benchmarks' / 'kb-stats'
FILE = 'statistics.json'
SMALL_GROUP = 5


def scope_of(project=None, config=None, data_root=None):
    """The catalog files of one authorized scope: options, then the bound launcher, then a project, then the checkout."""
    # A folder with a storage setting is a project, also without data.json and without an option for it.
    own = Path.cwd().resolve()
    if project is not None or not os.path.lexists(own / '.engineering-skills' / 'storage.json'):
        own = None
    if config is not None or data_root is not None:
        config, data_root = mcp_catalog.launch_paths(config, data_root)
        return dict(source='options', project=project or own, config=config, data_root=data_root)
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if binding and project is None:
        config, data_root = mcp_catalog.launch_paths(None, None)
        return dict(source='bound project', project=Path(binding).resolve().parent.parent, config=config, data_root=data_root)
    named = project is not None
    project = Path(project or Path.cwd()).resolve()
    spec = read_project_data(project_binding(project))
    if spec or named:
        return dict(source='project', project=project,
                    config=project / spec['catalog'] if 'catalog' in spec else None,
                    data_root=(project / spec['data_root']) if 'data_root' in spec else None)
    config, data_root = mcp_catalog.launch_paths(None, None)
    return dict(source='checkout', project=own, config=config, data_root=data_root)


def inventory(scope, db=None):
    """Each advertised name with its path and group. The list also holds missing, refused and external entries.

    In a project with a storage setting, each entry of db (None: each one) holds the copy that answers. An entry of a server
    collection also holds its observation, so no connection stays open during the read of the files."""
    storage = Storage(scope['project'])
    canonical, paths, _, discoveries, data = mcp_catalog.catalog_metadata(
        scope['config'], scope['data_root'], project=scope['project'], storage=storage)
    if storage.needs_list(db, paths):
        storage.list_all(paths)
    entries = []
    for alias, path in paths.items():
        copy, store = observed(storage, alias, path) if storage and (db is None or alias in db) else (None, None)
        if copy is not None and (copy.server is not None or copy.fault is not None):
            entries.append(dict(alias=alias, group='server' if alias not in canonical else 'canonical', path=None, file=path,
                                copy=copy, code='no_copy', store=store))
            continue
        path = copy.path if copy is not None else path
        _, group, error = discoveries.get(alias, (None, 'canonical' if alias in canonical else 'configured', None))
        code = None
        if path is None:
            code = 'missing'
        elif error:
            code = 'adapter' if 'adapter' in error else 'missing' if 'unavailable' in error else 'refused'
        entries.append(dict(alias=alias, group=group, path=path, copy=copy, code=code or readers.regular(path)))
    if scope['project'] is not None and data.get('providers'):
        for name, item in registered_sources(scope['project'], data['providers']).items():
            entries.append(dict(alias=name, group='external', path=item['path'],
                                code=readers.regular(item['path']) or 'adapter'))
    return entries


def observed(storage, alias, path):
    """(copy, observation of a server collection or None). A line that ends during the counts starts them again."""
    storage.attempt = Attempt()
    while True:
        copy, store = storage.resolve(alias, path), None
        if copy.server is not None:
            with closing(copy.server):
                store = server_store(copy)
        following = storage.attempt.next()
        if following is None:
            return copy, store
        storage.attempt = following


def file_copy(entry, store):
    """The key copy of a file row. store is the observation of the file, or None for a file without one."""
    copy = entry['copy']
    code = entry['code'] or (store or {}).get('reason')
    if entry['code'] is not None or store is not None and not store['revision']:
        copy.refuse(readers.REASONS.get(code, code), {'missing': 'absent', 'unreadable': 'permission', 'denied': 'permission'}.get(code, 'schema'))
    try:
        return copy.public(file_token(copy.path) if copy.name else None)
    except OSError:
        return copy.public()


class ServerCounts(readers.Reader):
    """A server collection as the reader of kb_stats_readers.read_metric."""

    def __init__(self, server):
        self.db, self.as_of = server.copy(), None
        self.types = dict.fromkeys(server.fields, 'table')

    def rows(self, sql, values=None):
        return self.db.execute(sql, values or {}).fetchall()


# The counts of the pages, the media and the resources name one of these tables only.
SERVER_COUNTS = re.compile(r'\{(?:discovery|media|resource)_\w+\}')


def further_counts(server):
    """The counts of the pages, the media and the resources of a server collection. A count without its table is absent."""
    found, reader = {}, ServerCounts(server)
    for item in readers.METRICS:
        if SERVER_COUNTS.search(item.relation):
            try:
                found[item.id] = readers.read_metric(reader, item, 'exact', False)
            except (readers.StoreError, sqlite3.Error):
                continue
    return found


def server_store(copy):
    """The observation of a server collection: six row counts, the counts of the pages, the media and the resources, and the reason server_copy for
    each other count."""
    started = time.monotonic()
    revision = copy.server.token
    metrics = {name: readers.unavailable('server_copy', revision) for name in readers.definitions()}
    reason = 'server_copy'
    try:
        metrics.update({name: dict(value=value, status='exact', revision=revision) for name, value in copy.server.counts().items()})
        metrics.update({name: dict(record, revision=revision) for name, record in further_counts(copy.server).items()})
    except StoreFault as fault:
        copy.refuse(fault, fault.cause)
        reason = 'no_copy'
    return dict(state='partial', reason=reason, consistent=reason == 'server_copy', observed_at=readers.utc(time.time()),
                revision=revision, schema=None, schema_state=None, layers=list(copy.server.layers), tools=copy.server.tools, layers_error=None,
                identity={}, metrics=metrics, indexes={}, proof={}, ratios=readers.ratios(metrics), seconds=round(time.monotonic() - started, 3))


def leftover_files(known):
    """Each file of the user cache whose name belongs to no path of known: dict(path, bytes, folder).

    known: the first 24 characters of the SHA-256 of the resolved path of each database. The name of a file starts with them.
    A symbolic link counts with the bytes of its target."""
    found = []
    for name in ('kb-search', 'kb-vectors', 'kb-checks'):
        folder = local_models.cache_folder() / name
        for item in sorted(folder.iterdir()) if folder.is_dir() else []:
            try:
                if item.name[:24] not in known and stat.S_ISREG(item.stat().st_mode):
                    found.append(dict(path=item, bytes=item.stat().st_size, folder=name))
            except OSError:
                continue
    return found


def index_leftovers(paths):
    """Index files of the user cache whose name belongs to no store of the scope. The name starts with a digest of a path."""
    rows = leftover_files({local_models.vector_index_path(path).stem for path in paths})
    sizes = {name: [row['bytes'] for row in rows if row['folder'] == name and row['path'].suffix == '.sqlite3']
             for name in ('kb-search', 'kb-vectors')}
    return {name: dict(files=len(found), bytes=sum(found)) for name, found in sizes.items()}


def usage():
    row = resource.getrusage(resource.RUSAGE_SELF)
    return dict(user=row.ru_utime, system=row.ru_stime,
                peak=row.ru_maxrss * (1 if sys.platform == 'darwin' else 1024), read_blocks=row.ru_inblock)


def collect(*, mode='fast', db=None, paths=(), project=None, config=None, data_root=None, as_of=None, seconds=None,
            digest=False, progress=None):
    """Observe the stores of the scope and return one inventory. The function writes no file.

    db: aliases to observe; None selects each alias. paths: files outside the catalog, which replace the catalog when db
    is None. as_of: the date of the validity counts; without it these counts have the reason no_date_in_question, and the counts of the
    recorded start and end dates stay. seconds: a time budget for each store. digest: SHA-256 of each store before and
    after the observation.
    The caller holds no open connection to these stores (see kb_stats_readers).
    """
    if mode not in ('fast', 'exact'):
        raise ValueError('mode is fast or exact')
    as_of = date.fromisoformat(as_of).isoformat() if as_of is not None else None
    started, before = time.monotonic(), usage()
    explicit = [dict(alias=f'path-{number}', group='explicit', path=Path(path).expanduser().resolve())
                for number, path in enumerate(paths, 1)]
    for entry in explicit:
        entry['code'] = readers.regular(entry['path'])
    scope, entries = None, []
    if db or not explicit:
        scope = scope_of(project, config, data_root)
        entries = inventory(scope, db)
    names = {entry['alias'] for entry in entries}
    unknown = sorted(set(db or ()) - names)
    selected = [entry for entry in entries if db is None or entry['alias'] in db] + explicit
    if unknown and not selected:
        raise ValueError('unknown alias: ' + ', '.join(unknown))
    check_warning(not unknown, 'unknown alias: ' + ', '.join(unknown))

    collections, stores, identities, digests = [], {}, {}, {}
    interrupted = False
    for entry in selected:
        path, code = entry['path'], entry['code']
        row = dict(alias=entry['alias'], group=entry['group'], enabled=code not in ('adapter', 'refused', 'not_regular'),
                   state='unavailable', reason=code, store=None,
                   location=None if path is None else locator(scope['project'], path)
                   if scope and scope['project'] else str(path))
        collections.append(row)
        copy = entry.get('copy')
        if entry.get('store'):
            key = f'store-{len(stores) + 1}'
            stores[key] = dict(entry['store'], aliases=[entry['alias']])
            row.update(state='partial', reason=stores[key]['reason'], store=key, copy=copy.public())
            continue
        if code is not None:
            if copy is not None:
                row['copy'] = copy.public() if copy.fault is not None else file_copy(entry, None)
            continue
        try:
            info = os.stat(path)
        except OSError:
            row['reason'] = 'missing'
            continue
        identity = info.st_dev, info.st_ino
        if identity in identities:
            store = stores[identities[identity]]
            store['aliases'].append(entry['alias'])
            row.update(state=store['state'], reason=store['reason'], store=identities[identity], **(
                {'copy': file_copy(entry, store)} if copy is not None else {}))
            continue
        key = f'store-{len(stores) + 1}'
        identities[identity] = key
        private = False
        if scope and scope['project'] is not None:
            try:
                private = authorized_private(scope['project'], path)
            except (OSError, ValueError):
                pass
        if progress:
            progress(entry['alias'], None)
        if interrupted:
            store = dict(state='partial', reason='interrupted', metrics={}, ratios={}, indexes={}, proof={}, schema=None)
        else:
            try:
                store = readers.observe(path, mode=mode, as_of=as_of, digest=digest, private=private,
                                        deadline=None if seconds is None else time.monotonic() + seconds,
                                        progress=progress and (lambda name, alias=entry['alias']: progress(alias, name)))
                digests[key] = store.pop('originals')
            except KeyboardInterrupt:
                interrupted = True
                store = dict(state='partial', reason='interrupted', metrics={}, ratios={}, indexes={}, proof={}, schema=None)
        store['aliases'] = [entry['alias']]
        stores[key] = store
        row.update(state=store['state'], reason=store['reason'], store=key, **({'copy': file_copy(entry, store)} if copy is not None else {}))

    after = usage()
    observed = list(stores.values())
    result = dict(
        format=FORMAT, version=VERSION, mode=mode, as_of=as_of, generated_at=datetime.now(timezone.utc).isoformat(),
        engine=dict(python=sys.version.split()[0], sqlite=sqlite3.sqlite_version),
        scope=dict(source=scope['source'] if scope else 'explicit paths', selected=sorted(db) if db else None,
                   advertised=len(entries), interrupted=interrupted),
        collections=collections, stores=stores, totals=totals(collections, observed), overlap=overlap(stores, digests),
        index_leftovers=index_leftovers([path for path in (entry['path'] or entry.get('file') for entry in entries + explicit) if path is not None]),
        definitions=readers.definitions(),
        reasons={**readers.REASONS, **readers.COPY_REASONS} if any('copy' in row for row in collections) else readers.REASONS,
        cost=dict(seconds=round(time.monotonic() - started, 3), user_seconds=round(after['user'] - before['user'], 3),
                  system_seconds=round(after['system'] - before['system'], 3), process_peak_bytes=after['peak'],
                  process_peak_before_bytes=before['peak'], block_reads=after['read_blocks'] - before['read_blocks'],
                  cache_effect='The operating system keeps the pages that the tool read. Take a cold-cache measurement '
                               'before the statistics.'))
    result['state'] = 'complete' if all(row['state'] == 'complete' for row in collections) else 'partial'
    return result


def totals(collections, stores):
    """Counts that can add up: names, physical files and bytes. Records of different stores can overlap."""
    def add(name):
        values = [store['metrics'][name]['value'] for store in stores
                  if store['metrics'].get(name, {}).get('value') is not None]
        return dict(value=sum(values), stores=len(values)) if values else dict(value=None, stores=0)
    return dict(names=len(collections), names_without_store=sum(row['store'] is None for row in collections),
                physical_stores=len(stores), complete_stores=sum(store['state'] == 'complete' for store in stores),
                names_that_share_a_store=sum(len(store['aliases']) - 1 for store in stores),
                main_bytes=add('main_bytes'), journal_bytes=add('journal_bytes'), word_index_bytes=add('word_index_bytes'),
                vector_index_bytes=add('vector_index_bytes'),
                records=dict(value=None, reason='The stores can hold the same record. The tool adds no records of two stores.'))


def overlap(stores, digests):
    """Originals that several stores share, by the SHA-256 of the source bytes."""
    known = {key: values for key, values in digests.items() if values is not None}
    if not known:
        return dict(status='unavailable', reason='needs_exact' if not any(
            store.get('schema') for store in stores.values()) or digests else 'no_relation')
    different = set().union(*known.values())
    count = sum(len(values) for values in known.values())
    shared = sum(sum(item in values for values in known.values()) > 1 for item in different) if len(known) > 1 else 0
    without = []
    for key in known:
        metrics = stores[key]['metrics']
        pair = metrics['editions'].get('value'), metrics['editions_with_original_digest'].get('value')
        if None not in pair:
            without.append(pair[0] - pair[1])
    return dict(status='exact', stores=len(known), sum_of_store_counts=count, distinct_originals=len(different),
                originals_in_several_stores=shared, editions_without_digest=sum(without),
                unresolved='An edition without a digest can be a copy of an edition of another store.')


def load(value):
    """Read a saved inventory: a file, its folder, or a folder name under the default output folder."""
    for path in (Path(value).expanduser(), OUTPUT / value):
        if path.is_dir():
            path = path / FILE
        if path.is_file():
            result = parse_json(path.read_text(encoding='utf-8'))
            if not isinstance(result, dict) or result.get('format') != FORMAT:
                raise ValueError(f'{value} holds no kb-stats inventory')
            if result.get('version') != VERSION:
                raise ValueError(f'{value} has the version {result.get("version")}, this program reads version {VERSION}')
            return result
    raise ValueError(f'no saved inventory: {value}')


def compare(left, right):
    """Net changes from one saved inventory to another. A changed definition or status gives no difference."""
    def by_alias(result):
        return {row['alias']: (row, result['stores'].get(row['store'])) for row in result['collections']}
    old, new = by_alias(left), by_alias(right)
    changed_definitions = sorted(name for name in left['definitions'].keys() | right['definitions'].keys()
                                 if left['definitions'].get(name) != right['definitions'].get(name))
    same_scope = left['scope'].get('selected') == right['scope'].get('selected') and \
        left['scope']['source'] == right['scope']['source']
    result = dict(format='kb-stats-comparison', version=VERSION,
                  left={key: left[key] for key in ('generated_at', 'mode', 'as_of', 'state')},
                  right={key: right[key] for key in ('generated_at', 'mode', 'as_of', 'state')},
                  comparable_scope=same_scope, comparable_as_of=left['as_of'] == right['as_of'],
                  change_kind='net', change_note='An inventory holds counts, no record keys. A difference is a net change: '
                  'it hides an addition that a removal of the same count offsets.',
                  changed_definitions=changed_definitions, added=sorted(new.keys() - old.keys()),
                  removed=sorted(old.keys() - new.keys()), collections={})
    for alias in sorted(old.keys() & new.keys()):
        (row_a, a), (row_b, b) = old[alias], new[alias]
        item = dict(state=[row_a['state'], row_b['state']], reason=[row_a['reason'], row_b['reason']])
        result['collections'][alias] = item
        if a is None or b is None or not a['metrics'] or not b['metrics']:
            item['comparable'] = False
            continue
        item.update(comparable=True, same_revision=a.get('revision') == b.get('revision'), changes=[], groups=[],
                    coverage=[], incomparable=[], unchanged=0, schema=schema_change(a.get('schema'), b.get('schema')),
                    indexes={name: [a['indexes'].get(name, {}).get('state'), b['indexes'].get(name, {}).get('state')]
                             for name in ('word', 'vector')})
        for name in sorted(a['metrics'].keys() | b['metrics'].keys()):
            before, after = a['metrics'].get(name), b['metrics'].get(name)
            if before is None or after is None or name in changed_definitions:
                item['incomparable'].append(dict(metric=name, reason='the definition changed'))
            elif before['status'] != after['status']:
                item['incomparable'].append(dict(metric=name, reason=f"{before['status']} against {after['status']}"))
            elif before['status'] == 'unavailable':
                continue
            elif 'rows' in before:
                x, y = ({row['key']: row['value'] for row in value['rows']} for value in (before, after))
                rows = [dict(key=key, before=x.get(key), after=y.get(key), change=(y.get(key) or 0) - (x.get(key) or 0),
                             kind='added group' if key not in x else 'removed group' if key not in y else 'changed')
                        for key in sorted(x.keys() | y.keys(), key=str) if x.get(key) != y.get(key)]
                if rows:
                    item['groups'].append(dict(metric=name, status=before['status'], rows=rows))
                else:
                    item['unchanged'] += 1
            elif before['value'] != after['value']:
                change = None if None in (before['value'], after['value']) else after['value'] - before['value']
                item['changes'].append(dict(
                    metric=name, before=before['value'], after=after['value'], change=change, status=before['status'],
                    percent=100 * change / before['value'] if change is not None and before['value'] else None))
            else:
                item['unchanged'] += 1
        for name in sorted(a['ratios'].keys() & b['ratios'].keys()):
            if any(a['ratios'][name].get(key) != b['ratios'][name].get(key) for key in ('numerator', 'denominator', 'scope')):
                item['incomparable'].append(dict(metric=name, reason='the definition of the ratio changed'))
                continue
            x, y = a['ratios'][name]['value'], b['ratios'][name]['value']
            if None not in (x, y) and x != y:
                item['coverage'].append(dict(ratio=name, before=x, after=y, percentage_points=100 * (y - x)))
    return result


def schema_change(old, new):
    if old is None or new is None:
        return dict(status='unavailable')
    columns = {name: dict(added=sorted(set(new[name]) - set(old[name])), removed=sorted(set(old[name]) - set(new[name])))
               for name in sorted(old.keys() & new.keys()) if set(old[name]) != set(new[name])}
    removed = sorted(old.keys() - new.keys())
    return dict(status='removed parts' if removed or any(row['removed'] for row in columns.values()) else
                'added parts' if new.keys() - old.keys() or columns else 'equal',
                added_tables=sorted(new.keys() - old.keys()), removed_tables=removed, columns=columns)


# The public result copies these names and nothing else. A new count stays private until a line here names it.
PUBLIC_COUNTS = frozenset('''
documents editions documents_with_several_editions editions_with_publication_date editions_with_url sections passages
original_digests editions_with_original_digest acquisition_receipts editions_with_rights extracted_editions
discovery_sources discovery_pages discovery_rows media_with_license figures cited_passages cited_statements
entities concepts meanings definitions definition_statements lexical_forms terms aliases statement_aliases statements facts
relations relation_types rules rule_identities rule_versions rule_premises rule_exceptions proofs proof_links
resource_revisions resources procedures procedure_steps checklists checklist_items calculations resource_snapshots
reviewed_decisions form_decisions competency_questions
editions_with_passage stale_facts facts_with_start_date facts_with_end_date facts_without_dates
superseded_editions resources_reviewed facts_with_evidence unsupported_facts
meanings_with_passage unsupported_meanings passages_without_locator passages_with_digest cited_passages_without_summary
entities_without_meaning marked_meanings duplicate_passages duplicate_statements duplicate_documents
originals_of_several_editions facts_with_unknown_subject contradicting_statements contradicting_resources
constraint_violations run_inconsistencies open_review_gaps vocabulary_gaps occurrences occurrences_without_meaning
undecided_candidates
tables internal_tables indexes views main_bytes journal_bytes page_size pages free_pages
word_index_bytes word_index_terms vector_index_bytes vector_texts
source_tables formulas accessible_originals missing_originals original_bytes
'''.split())
# Groups whose keys come from a fixed list of the schema or of the program.
PUBLIC_GROUPS = frozenset('''
entities_by_kind entities_by_status meaning_forms_by_type statements_by_kind facts_by_origin facts_by_validity
rules_by_kind rules_by_status resources_by_kind discovery_sources_by_kind discovery_sources_by_status
discovery_records_by_status discovery_records_by_text_status discovery_records_by_ocr_status media_by_type
media_segments_by_type occurrence_reviews_by_state physical_bytes eligible_records store_full_text_records
word_index_records vector_parts vector_records embeddings missing_embeddings embedding_bytes
'''.split())
PUBLIC_KEY = re.compile(r'[a-z][a-z0-9_-]{0,39}\Z')


def database_copies(*, folders=(), paths=(), project=None, config=None, data_root=None):
    """Each second file and each second name of a live database (one_database.copies). The live files are the files of the
    scope and paths. folders: the folders of the search; the default is the project or the checkout."""
    scope = scope_of(project, config, data_root)
    live = [entry['path'] for entry in inventory(scope) if entry['path'] is not None and entry['code'] is None and entry['group'] != 'external']
    for path in map(Path, paths):
        if not path.is_file():
            raise ValueError(f'{path}: no such file')
    for folder in map(Path, folders):
        if not folder.is_dir():
            raise ValueError(f'{folder}: no such folder')
    return one_database.copies([*live, *paths], folders or [scope['project'] or scope['data_root'] or ROOT], lambda count, place: print(
        f'kb-stats: {count} files read, now in {place}', file=sys.stderr, flush=True))


def copies_text(result):
    lines = [f"{result['total']} copies of {len(result['live'])} live databases. The command removes nothing."]
    lines += [f"- live: `{row['path']}`, {size(row['size_bytes'])}" for row in result['live']]
    words = dict(equal_content='equal content', other_content='other content', second_name='second name')
    lines += [f"- copy: `{row['path']}`, {size(row['size_bytes'])}, {words[row['relation']]} of `{row['live']}`" for row in result['copies']]
    lines += [f"- not checked: `{row['path']}`: {row['reason']}" for row in result['not_checked']]
    return '\n'.join(lines)


def public_projection(result, *, small_group=SMALL_GROUP):
    """Copy the approved fields of the canonical collections. The result counts what it leaves out and names none of it."""
    canonical = set(mcp_catalog.read_config(mcp_catalog.CANONICAL_FILE))
    left_out = dict(collections=0, counts=0, groups=0, small_groups=0)
    collections = {}
    for row in result['collections']:
        if row['alias'] not in canonical or row['group'] != 'canonical':
            left_out['collections'] += 1
            continue
        store = result['stores'].get(row['store'])
        item = collections[row['alias']] = dict(
            state=row['state'], reason=row['reason'] if row['reason'] in {**readers.REASONS, **readers.COPY_REASONS} else None)
        if store is None or not store['metrics']:
            continue
        item.update({key: store.get(key) for key in ('consistent', 'observed_at', 'revision', 'schema_state')})
        item['identity'] = {key: store['identity'].get(key) for key in ('user_version', 'journal_mode')}
        item['layers'] = [name for name in store['layers'] if PUBLIC_KEY.match(name)]
        item['store_unchanged'] = store['proof'].get('unchanged')
        item['indexes'] = {name: dict(state=index.get('state'), built_at=index.get('built_at'), sets=[
            dict(model=part['model'], size=part['size'], state=part['state']) for part in index.get('sets', [])])
            for name, index in store['indexes'].items() if name in ('word', 'vector')}
        item['counts'], item['groups'] = {}, {}
        for name, record in store['metrics'].items():
            if name in PUBLIC_COUNTS and 'rows' not in record:
                item['counts'][name] = {key: record[key] for key in ('value', 'status', 'reason') if key in record}
            elif name in PUBLIC_GROUPS:
                rows, small = [], 0
                for group in record.get('rows', []):
                    key = str(group['key'])
                    if name in ('embeddings', 'missing_embeddings', 'embedding_bytes'):
                        model, _, size = key.rpartition(':')
                        key = f"{model.partition('@')[0]}:{size}"
                        allowed = PUBLIC_KEY.match(model.partition('@')[0]) and size.isdigit()
                    else:
                        allowed = PUBLIC_KEY.match(key)
                    # 0 describes no record. A count from 1 to the limit can describe a single source.
                    if not allowed or 0 < group['value'] < small_group:
                        small += 1
                    else:
                        rows.append(dict(key=key, value=group['value']))
                left_out['small_groups'] += small
                item['groups'][name] = dict(status=record['status'], reason=record.get('reason'), rows=rows,
                                            suppressed_groups=small)
            else:
                left_out['groups' if 'rows' in record else 'counts'] += 1
        item['ratios'] = {name: {key: value[key] for key in ('value', 'numerator', 'denominator', 'numerator_value',
                                                            'denominator_value', 'status')}
                          for name, value in store['ratios'].items() if name in readers.RATIOS}
    known = PUBLIC_COUNTS | PUBLIC_GROUPS
    return dict(format='kb-stats-public', version=VERSION, mode=result['mode'], as_of=result['as_of'],
                generated_at=result['generated_at'], engine=dict(result['engine']), collections=collections,
                suppressed=left_out, small_group_limit=small_group,
                definitions={name: value for name, value in readers.definitions().items() if name in known},
                cost={key: result['cost'][key] for key in ('seconds', 'user_seconds', 'system_seconds', 'process_peak_bytes')})


def cell(value):
    return str(value).replace('\\', '\\\\').replace('|', '\\|').replace('\n', ' ').replace('\r', ' ')


def shown(value):
    return 'unavailable' if value is None else f'{value:,}' if isinstance(value, (int, float)) else cell(value)


def size(value):
    if value is None:
        return 'unavailable'
    return f'{value:,} B ({value / 2**20:,.1f} MiB)'


def dated_facts(result):
    """The sentence about the recorded validity dates of the facts of each store."""
    names = ('facts_with_start_date', 'facts_with_end_date', 'facts_without_dates')
    rows = []
    for store in result['stores'].values():
        counts = [store['metrics'].get(name, {}).get('value') for name in names]
        if None not in counts:
            rows.append(f"{cell(', '.join(store['aliases']))}: {counts[0]:,} facts have a start date, {counts[1]:,} have an end "
                        f'date, {counts[2]:,} have no date.')
    return ' '.join(rows) or ('No store gives the counts of the facts with a start date, with an end date and without dates' +
                              ('.' if result['mode'] == 'exact' else ': these counts belong to --mode exact.'))


def markdown(result):
    """The readable summary. statistics.json holds the long groups in full."""
    if result['format'] == 'kb-stats-comparison':
        return comparison_markdown(result)
    total = result['totals']
    lines = ['# Knowledge base statistics', '',
             f"- Mode: {result['mode']}. As-of date: {result['as_of'] or 'none'}. Observation: {result['generated_at']}.",
             *([] if result['as_of'] else ['- The request gives no date, so the result counts no valid, future or ended facts. '
                                           + dated_facts(result) + ' (NO_DATE_IN_QUESTION)']),
             f"- State: {result['state']}. {total['names']} names, {total['physical_stores']} physical stores, "
             f"{total['complete_stores']} complete.",
             f"- Database files: {size(total['main_bytes']['value'])}. Word indexes: {size(total['word_index_bytes']['value'])}. "
             f"Vector indexes: {size(total['vector_index_bytes']['value'])}.",
             f"- Cost: {result['cost']['seconds']} s elapsed, {result['cost']['user_seconds']} s user CPU, "
             f"{result['cost']['system_seconds']} s system CPU, process peak memory "
             f"{size(result['cost']['process_peak_bytes'])}.",
             '- A large knowledge base does not prove correct answers.',
             *[f"- {cell(row['alias'])}: copy {row['copy']['name'] or 'none'}, revision {cell(row['copy']['revision'])}. {cell(row['copy']['reason'])}"
               for row in result['collections'] if 'copy' in row], '', '## Collections', '',
             '| Collection | Group | State | Reason | Store | Schema | Unchanged | Seconds |', '|---|---|---|---|---|---|---|---|']
    for row in result['collections']:
        store = result['stores'].get(row['store'], {})
        lines.append('| ' + ' | '.join(cell(value) for value in (
            row['alias'], row['group'], row['state'], result['reasons'].get(row['reason'], row['reason'] or ''),
            row['store'] or '', store.get('schema_state') or '', store.get('proof', {}).get('unchanged', ''),
            store.get('seconds', ''))) + ' |')
    shared = result['overlap']
    lines += ['', '## Overlap', '']
    if shared['status'] == 'exact':
        lines.append(f"{shared['stores']} stores record digests of originals. The store counts add up to "
                     f"{shared['sum_of_store_counts']:,}, and {shared['distinct_originals']:,} originals differ. "
                     f"{shared['originals_in_several_stores']:,} originals occur in several stores. "
                     f"{shared['editions_without_digest']:,} editions have no digest, so their overlap is unknown.")
    else:
        lines.append(f"Unavailable: {result['reasons'][shared['reason']]}.")
    for key, store in result['stores'].items():
        lines += ['', f"## {cell(', '.join(store['aliases']))}", '']
        if not store['metrics']:
            lines.append(f"Unavailable: {result['reasons'][store['reason']]}.")
            continue
        lines.append(f"Revision `{store['revision']}`, layers: {cell(', '.join(store['layers']) or 'none')}. "
                     + ' '.join(f"{name.capitalize()} index: {index['state']}." for name, index in store['indexes'].items()))
        for group, title in readers.GROUPS.items():
            names = [name for name, value in result['definitions'].items() if value['group'] == group]
            present = [name for name in names if store['metrics'][name]['status'] != 'unavailable']
            if present:
                lines += ['', f'### {title}', '', '| Count | Value | Status |', '|---|---:|---|']
            for name in present:
                record = store['metrics'][name]
                if 'rows' not in record:
                    lines.append(f"| {name} | {shown(record['value'])} | {record['status']} |")
                elif len(record['rows']) > 30:
                    lines.append(f"| {name} | {len(record['rows']):,} groups in `{FILE}` | {record['status']} |")
                else:
                    text = ', '.join(f"{'(empty)' if row['key'] in (None, '') else row['key']}: {row['value']:,}"
                                     for row in record['rows'])
                    lines.append(f"| {name} | {cell(text) or '0 groups'} | {record['status']} |")
        lines += ['', '### Coverage ratios', '', '| Ratio | Numerator | Denominator | Value |', '|---|---:|---:|---:|']
        for name, row in store['ratios'].items():
            lines.append(f"| {name} | {shown(row['numerator_value'])} | {shown(row['denominator_value'])} | "
                         + ('unavailable' if row['value'] is None else f"{100 * row['value']:.2f} %") + ' |')
        absent = {}
        for name, record in store['metrics'].items():
            if record['status'] == 'unavailable':
                absent.setdefault(record['reason'], []).append(name)
        for reason, names in sorted(absent.items()):
            lines += ['', f"Unavailable, {result['reasons'][reason]}: {', '.join(names)}."]
    lines += ['', '## Definitions', '', '| Count | Definition | Relation | Filter | Distinct key |', '|---|---|---|---|---|']
    for name, row in result['definitions'].items():
        lines.append('| ' + ' | '.join(cell(value) for value in (
            name, row['definition'], row['relation'] or 'none', row['filter'] or 'none', row['distinct_key'] or 'none')) + ' |')
    return '\n'.join(lines) + '\n'


def comparison_markdown(result):
    lines = ['# Change of the knowledge base statistics', '',
             f"- From {result['left']['generated_at']} ({result['left']['mode']}) to {result['right']['generated_at']} "
             f"({result['right']['mode']}).", f"- {result['change_note']}"]
    if not result['comparable_scope']:
        lines.append('- The two inventories have different scopes.')
    if not result['comparable_as_of']:
        lines.append(f"- The as-of dates differ ({result['left']['as_of'] or 'none'} and {result['right']['as_of'] or 'none'}), "
                     'so the validity counts can differ without a change of the store.')
    if result['changed_definitions']:
        lines.append('- Changed definitions: ' + ', '.join(result['changed_definitions']) + '.')
    for title, names in (('Added collections', result['added']), ('Removed collections', result['removed'])):
        if names:
            lines.append(f"- {title}: {cell(', '.join(names))}.")
    for alias, item in result['collections'].items():
        lines += ['', f'## {cell(alias)}', '']
        if not item['comparable']:
            lines.append(f"No comparison: the states are {item['state'][0]} and {item['state'][1]}.")
            continue
        index = ', '.join(f'{name} index {row[0]} to {row[1]}' for name, row in item['indexes'].items() if row[0] != row[1])
        lines.append(f"Equal revision: {'yes' if item['same_revision'] else 'no'}. Schema: {item['schema']['status']}. "
                     f"Unchanged counts: {item['unchanged']}. Counts without a comparison: {len(item['incomparable'])}."
                     + (f' Index drift: {index}.' if index else ''))
        if item['changes'] or item['groups']:
            lines += ['', '| Count | Before | After | Net change | Percent |', '|---|---:|---:|---:|---:|']
        for row in item['changes']:
            percent = 'undefined' if row['percent'] is None else f"{row['percent']:+.2f} %"
            lines.append(f"| {row['metric']} | {shown(row['before'])} | {shown(row['after'])} | "
                         f"{'unavailable' if row['change'] is None else format(row['change'], '+,')} | {percent} |")
        for group in item['groups']:
            for row in group['rows']:
                before, after = (0 if row[name] is None else row[name] for name in ('before', 'after'))
                lines.append(f"| {group['metric']}: {cell(row['key'])} | {before:,} | {after:,} | {row['change']:+,} | "
                             f"{row['kind']} |")
        if item['coverage']:
            lines += ['', '| Ratio | Before | After | Percentage points |', '|---|---:|---:|---:|']
            for row in item['coverage']:
                lines.append(f"| {row['ratio']} | {100 * row['before']:.2f} % | {100 * row['after']:.2f} % | "
                             f"{row['percentage_points']:+.2f} |")
    return '\n'.join(lines) + '\n'


def collections_csv(result):
    """One row for each collection and count, groups included."""
    target = io.StringIO()
    writer = csv.writer(target, lineterminator='\n')
    writer.writerow(('collection', 'store', 'count', 'group', 'value', 'status', 'reason', 'revision'))
    for row in result['collections']:
        for name, record in result['stores'].get(row['store'], {}).get('metrics', {}).items():
            tail = record['status'], record.get('reason'), record.get('revision')
            for key, value in ([(part['key'], part['value']) for part in record['rows']] if 'rows' in record
                               else [(None, record['value'])]):
                writer.writerow((row['alias'], row['store'], name, key, value, *tail))
    return target.getvalue()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=False) + '\n'


def save(result, output):
    """Write a new folder. An earlier inventory stays unchanged."""
    output = Path(output).expanduser()
    output.mkdir(parents=True, exist_ok=True)
    kind = 'comparison' if result['format'] == 'kb-stats-comparison' else result['mode']
    stem = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + kind
    for number in range(1, 1000):
        folder = output / (stem if number == 1 else f'{stem}-{number}')
        try:
            folder.mkdir(mode=0o700)
            break
        except FileExistsError:
            continue
    else:
        raise OSError(f'no free folder name in {output}')
    files = {'summary.md': markdown(result)}
    if kind != 'comparison':
        files.update({'collections.csv': collections_csv(result), 'public.json': encoded(public_projection(result))})
    files['comparison.json' if kind == 'comparison' else FILE] = encoded(result)
    for name, text in files.items():
        with open(folder / name, 'x', encoding='utf-8', newline='') as target:
            os.chmod(target.fileno(), 0o600)
            target.write(text)
    with open(folder / 'checksums.sha256', 'x', encoding='utf-8') as target:
        for name in sorted(files):
            target.write(f"{hashlib.sha256(files[name].encode()).hexdigest()}  {name}\n")
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser(prog='eng_sk kb-stats', description='Read-only statistics of the knowledge bases.')
    parser.add_argument('--db', action='append', metavar='ALIAS', help='observe one collection; repeat it for several')
    parser.add_argument('--path', action='extend', nargs='+', default=[], metavar='FILE',
                        help='observe a store outside the catalog; with --copies: a further live database')
    parser.add_argument('--copies', action='store_true',
                        help='list each second file and each second name of a live database, with its size and its relation; removes nothing')
    parser.add_argument('--in', dest='folders', action='extend', nargs='+', default=[], metavar='DIR',
                        help='with --copies: a folder of the search (default: the project or the checkout)')
    parser.add_argument('--compare', nargs=2, metavar=('A', 'B'), help='compare two saved inventories; opens no store')
    parser.add_argument('--mode', choices=('fast', 'exact'), default='fast',
                        help='fast: storage, schema, row counts, index states; exact: every count')
    parser.add_argument('--output', type=Path, default=OUTPUT, metavar='DIR',
                        help=f'folder of the dated result folder (default {OUTPUT})')
    parser.add_argument('--no-save', action='store_true', help='write no file')
    parser.add_argument('--json', action='store_true', help='print the complete result as JSON')
    parser.add_argument('--project', type=Path, metavar='DIR', help='project whose data.json gives the scope')
    parser.add_argument('--config', type=Path, metavar='FILE', help='catalog file of more knowledge bases')
    parser.add_argument('--data-root', type=Path, metavar='DIR', help='checkout that holds the canonical knowledge bases')
    parser.add_argument('--as-of', metavar='DATE', help='date for the validity counts; without it the result gives the recorded dates only')
    parser.add_argument('--seconds', type=float, metavar='N', help='time budget for each store; the result names what is left')
    parser.add_argument('--digest', action='store_true', help='SHA-256 of each store before and after; reads each file twice')
    args = parser.parse_args(argv)
    if args.compare and (args.db or args.path):
        parser.error('--compare reads saved inventories; it takes no --db and no --path')
    if args.folders and not args.copies:
        parser.error('--in belongs to --copies')
    if args.copies and (args.compare or args.db):
        parser.error('--copies takes --in, --path, --project, --config, --data-root and --json')
    if args.copies:
        try:
            result = database_copies(folders=args.folders, paths=args.path, project=args.project, config=args.config, data_root=args.data_root)
        except (ValueError, OSError) as error:
            record_stop(error)
            print(f'kb-stats: {error}', file=sys.stderr)
            return USAGE
        sys.stdout.write((json.dumps(result, ensure_ascii=False, indent=2) if args.json else copies_text(result)) + '\n')
        return OK
    if args.seconds is not None and not args.seconds > 0:
        parser.error('--seconds needs a number above 0')
    try:
        if args.compare:
            result = compare(*(load(value) for value in args.compare))
            code = OK
        else:
            def progress(alias, name):
                if name is None:
                    print(f'kb-stats: {alias}', file=sys.stderr, flush=True)
            result = collect(mode=args.mode, db=args.db, paths=args.path, project=args.project, config=args.config,
                             data_root=args.data_root, as_of=args.as_of, seconds=args.seconds, digest=args.digest,
                             progress=progress)
            requested = args.db or args.path
            open_rows = [row for row in result['collections'] if row['state'] != 'complete'
                         and (requested or row['store'] is not None)]
            code = INTERRUPTED if result['scope']['interrupted'] else INCOMPLETE if open_rows else OK
        folder = None if args.no_save else save(result, args.output)
    except (ValueError, OSError) as error:
        record_stop(error)
        print(f'kb-stats: {error}', file=sys.stderr)
        return USAGE
    except KeyboardInterrupt:
        return INTERRUPTED
    sys.stdout.write(encoded(result) if args.json else markdown(result).partition('\n## Definitions\n')[0] + '\n')
    if folder is not None:
        print(f'kb-stats: {folder.resolve()}', file=sys.stderr)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
