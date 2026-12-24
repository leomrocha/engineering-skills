"""Compare committed SQLite inputs against the actual canonical catalog."""
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
import sqlite3

from comparison_inputs import (CommittedView, Comparison, Destination, Input, PolicyVersion, _read_transaction,
                               affected_references, changed_locators, comparisons)
from graph_gate import CANONICAL
from preflight import hash_file, json_bytes
from row_differences import record_order, row_difference

POLICY = PolicyVersion('sqlite-pk-1', 'typed-key-version-1', 'row-write-time-1', 'sqlite-scalar-1', 'committed-merge-2')
UNIFIED_CANONICAL = {alias: path for alias, path in CANONICAL.items() if alias != 'engineering-resources'}
UNIFIED_CANONICAL['engineering'] = CANONICAL['engineering-resources']
VERSIONED = {'resource_revision': 'revision', 'kb_inference_rule': 'version'}


def direct_path(root, locator):
    if not isinstance(locator, str) or not locator:
        raise ValueError('invalid exact locator')
    path = root / locator
    if not path.is_relative_to(root) or path.relative_to(root).as_posix() != locator or path.resolve() != path:
        raise ValueError('locator must name a direct file under the checkout')
    return path


def no_sidecars(path):
    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError(f'unresolved SQLite sidecar {suffix}: {path.name}')


@dataclass(frozen=True)
class FileState:
    fingerprint: tuple
    view: CommittedView

    def revalidate(self, path, *, rehash=True):
        no_sidecars(path)
        if path.resolve() != path or signature(path) != self.fingerprint:
            raise ValueError('SQLite file identity changed during comparison')
        if rehash and hash_file(path) != self.view.digest:
            raise ValueError('SQLite file contents changed during comparison')
        no_sidecars(path)


def signature(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect_file(path):
    """Admit a rollback-mode SQLite main file only while sidecar absence is verified."""
    no_sidecars(path)
    if not path.is_file():
        raise ValueError('SQLite file unavailable')
    fingerprint = signature(path)
    with path.open('rb') as file:
        header = file.read(20)
    if header[:16] != b'SQLite format 3\0' or header[18:20] != b'\x01\x01':
        raise ValueError('SQLite main file does not declare rollback journaling')
    state = FileState(fingerprint, CommittedView(hash_file(path)))
    state.revalidate(path, rehash=False)
    return state


@contextmanager
def read_committed(path, observed):
    """Read an admitted committed image without creating sidecars or hiding a WAL."""
    observed.revalidate(path, rehash=False)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        with _read_transaction(db):
            db.execute('SELECT name FROM sqlite_schema LIMIT 1').fetchone()
            yield db
    observed.revalidate(path)


def catalog_paths(raw):
    paths = json.loads(raw)
    # An added knowledge base does not change a canonical path. A missing or moved canonical path does.
    if not any(paths.items() >= known.items() for known in (CANONICAL, UNIFIED_CANONICAL)):
        raise ValueError('the active repository catalog differs from canonical paths')
    return paths


def canonical_targets(root):
    return catalog_paths(direct_path(root, 'kb/mcp-catalog.json').read_bytes())


def bindings(root):
    raw = direct_path(root, 'kb/mcp-catalog.json').read_bytes()
    digest = hashlib.sha256(json_bytes([str(root), hashlib.sha256(raw).hexdigest()])).hexdigest()
    return {alias: f'mcp-catalog/v1/{digest}/{alias}/{locator}' for alias, locator in catalog_paths(raw).items()}


def quote(column):
    return '"' + column.replace('"', '""') + '"'


def table_shape(db, table):
    if not db.execute("SELECT 1 FROM pragma_table_list WHERE schema='main' AND name=? AND type='table'", (table,)).fetchone():
        return None
    info = db.execute('SELECT name,type,pk,hidden FROM pragma_table_xinfo(?)', (table,)).fetchall()
    return tuple(info)


def rows(db, table, alias, shape):
    pk = [name for name, _, rank, hidden in sorted(shape, key=lambda col: col[2]) if rank and not hidden]
    if not pk:
        raise ValueError(f'no typed primary key for {table}')
    version = VERSIONED.get(table)
    if version not in pk or len(pk) < 2:
        version = None
    names = [name for name, _, _, _ in shape]
    result = {}
    for row in db.execute('SELECT ' + ','.join(map(quote, names)) + ' FROM ' + quote(table)):
        fields = dict(zip(names, row, strict=True))
        if any(fields[col] is None for col in pk):
            raise ValueError(f'null primary-key component in {table}')
        identity = record_order(alias, table, tuple(fields[col] for col in pk if col != version),
                                (fields[version],) if version else ())
        if identity in result:
            raise ValueError(f'conflicting typed identity in {table}')
        result[identity] = fields
    return result


def compare_table(candidate, target, table, alias, qualified_citations):
    left, right = table_shape(candidate, table), table_shape(target, table)
    if not left or left != right or not any(col[2] for col in left):
        return [{'table': table, 'status': 'unresolved', 'reason': 'shared typed schema unavailable'}]
    incoming, current = rows(candidate, table, alias, left), rows(target, table, alias, right)
    families = {}
    for key in current:
        families.setdefault(key[:3], []).append(key)
    changes = []
    for key, fields in sorted(incoming.items()):
        old = current.get(key)
        changed = ()
        if old is None:
            prior = families.get(key[:3], ())
            version = VERSIONED.get(table)
            if key[3] and prior:
                # A revision is a separate typed row. Admit the classification
                # only when the input retains every exact prior version.
                status = ('revision' if type(fields[version]) is int
                          and all(type(current[p][version]) is int and current[p][version] < fields[version]
                                  and p in incoming and row_difference(fields, current[p], incoming[p])[0] == 'exact repeat'
                                  for p in prior) else 'unresolved')
            else:
                status = 'new typed record'
        else:
            status, changed = row_difference(fields, old, fields)
            status = {'exact repeat': 'exact match', 'processing-only change': 'processing metadata only'}.get(status, status)
            if key in qualified_citations and set(changed) <= {'passage_id', '_created_at', '_last_updated_at'}:
                status = 'verified additional citation'
        changes.append(dict(key=key, status=status, changed=changed))
    return changes


def evidence_artifacts(root, citations):
    """Record the current bytes of each cited input once, including an unavailable input."""
    observed = {}
    for review in citations:
        entries = [review['candidate'], review['target']]
        entries.extend(review.get('selected_proof', {}).get('leaves', {}).values())
        for entry in entries:
            for locator in (entry['raw_source'], entry['output']):
                if locator in observed:
                    continue
                try:
                    observed[locator] = hash_file(direct_path(root, locator))
                except (OSError, ValueError):
                    observed[locator] = None
    return observed


def receipt_key(value):
    return Comparison(**{**value, 'policy': PolicyVersion(**value['policy'])})


def prior_dependencies(previous, work, edges):
    if previous is None:
        return {}, set()
    jobs = {receipt_key(item['comparison']): item for item in previous['jobs']}
    old = (tuple((key, item['locators']) for key, item in jobs.items()),
           tuple(Input(**row) for row in previous['blocked']))
    changed = changed_locators(old, work)
    seeds = {json_bytes(list(item)).decode() for item in changed}
    return jobs, affected_references(seeds, previous['edges'], edges)


def reusable(prior, key, locators, citations, affected, edges):
    if prior is None or prior.get('evidence_holds'):
        return False
    former = {json_bytes([key.database, locator]).decode() for locator in prior['locators']}
    current = {json_bytes([key.database, locator]).decode() for locator in locators}
    records = {json_bytes(row['key']).decode() for row in prior['changes'] if 'key' in row}
    if (former | records) & affected:
        return False
    # A new location for identical bytes can reuse results unless its location
    # has independently scoped citation work or participates in a dependency.
    added = current - former
    cited = {json_bytes([row['database'], row['input']]).decode() for row in citations}
    return not added & (cited | {vertex for edge in edges for vertex in edge})



def run_comparisons(root, manifest, *, previous=None, previous_verified=False):
    """Return a deterministic comparison receipt. Never write a result or an input."""
    from merge_evidence import qualified_citation_keys

    if manifest.get('version') != 1:
        raise ValueError('unsupported comparison manifest version')
    selected = manifest['tables']
    binding = bindings(root)
    canonical = canonical_targets(root)
    targets, observations, paths, views = {}, [], {}, {}
    for alias in sorted(selected):
        path = direct_path(root, canonical[alias])
        targets[alias] = path, inspect_file(path)
    for entry in manifest['inputs']:
        alias, locator = entry['database'], entry['locator']
        if alias not in targets:
            raise ValueError('input has no resolved target binding')
        path = direct_path(root, locator)
        try:
            if locator not in views:
                views[locator] = inspect_file(path)
            observed = views[locator]
            if observed.view.digest != entry['sha256']:
                raise ValueError('committed SQLite digest differs from pinned input')
        except (OSError, ValueError) as error:
            reason = error.strerror if isinstance(error, OSError) else str(error)
            observations.append(Input(alias, locator, None, reason))
            continue
        observations.append(Input(alias, locator, observed.view))
        paths[alias, locator] = path, observed
    destinations = {alias: Destination(binding[alias], state.view) for alias, (_, state) in targets.items()}
    citations = sorted(manifest.get('citations', ()), key=json_bytes)
    artifacts = evidence_artifacts(root, citations)
    selector = hashlib.sha256(json_bytes({'tables': {alias: sorted(set(tables))
                                                      for alias, tables in selected.items()},
                                          'citations': citations, 'artifact_bytes': artifacts})).hexdigest()
    work = comparisons(observations, destinations, replace(POLICY, comparison=f'{POLICY.comparison}/{selector}'))
    edges = {tuple(edge) for edge in manifest.get('edges', ())}
    prior, affected = prior_dependencies(previous, work, edges)
    jobs = []
    reused = 0
    with ExitStack() as opened:
        readers = {alias: opened.enter_context(read_committed(*target)) for alias, target in targets.items()}
        for key, locators in work[0]:
            alias = key.database
            target = readers[alias]
            path, observed = paths[alias, locators[0]]
            # Physical duplicate files share exactly one logical comparison.
            for locator in locators:
                p, state = paths[alias, locator]
                state.revalidate(p, rehash=False)
            if previous_verified and reusable(prior.get(key), key, locators, citations, affected, edges):
                jobs.append({**prior[key], 'locators': locators})
                reused += 1
                continue
            with read_committed(path, observed) as candidate:
                evidence, holds = qualified_citation_keys(candidate, target, alias, citations,
                                                           set(locators), root)
                changes = [item for table in sorted(set(selected[alias]))
                           for item in compare_table(candidate, target, table, alias, evidence)]
            jobs.append(dict(comparison=asdict(key), locators=locators, changes=changes,
                             evidence_holds=holds, qualified_citations=sorted(evidence.values(), key=json_bytes), counts=dict(Counter(row['status'] for row in changes))))
    for path, observed in paths.values():
        observed.revalidate(path)
    if bindings(root) != binding:
        raise ValueError('catalog binding changed during comparison')
    if evidence_artifacts(root, citations) != artifacts:
        raise ValueError('source representation or extraction changed during comparison')
    receipt = dict(version=1, jobs=jobs, blocked=[asdict(item) for item in work[1]],
                   bindings=binding, edges=sorted(edges))
    # Round-trip JSON so counts, tuples and dataclasses use one receipt format.
    receipt = json.loads(json_bytes(receipt))
    if previous is not None:
        receipt['invalidated'] = sorted(affected)
    if previous_verified:
        receipt['reused'] = reused
    return receipt
