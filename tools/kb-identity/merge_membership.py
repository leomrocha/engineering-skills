"""Bind the compact retained difference ledger to exact captured source rows."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import base64
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from preflight import checked_groups, column_names, hash_file, json_bytes, projection, rows, token


STAMPS = {'_created_at', '_last_updated_at'}


def audit_sha(value):
    """Same spelling and byte convention as the prior SQLite audit."""
    def sql_scalar(item):
        if not isinstance(item, dict):
            return item
        if set(item) == {'$sqlite_blob_base64'}:
            return base64.b64decode(item['$sqlite_blob_base64'], validate=True).hex()
        if set(item) == {'$sqlite_real'}:
            return float(item['$sqlite_real'])
        raise ValueError('unsupported archive scalar')
    payload = json.dumps([sql_scalar(item) for item in value], ensure_ascii=False,
                         sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def load_cases(ledger):
    result = defaultdict(dict)
    for item in csv.DictReader(ledger, delimiter='\t'):
        fingerprint = (item['stable_key_digest_96bit'], item['shared_value_digest_96bit'])
        for group in item['groups'].split(','):
            scope = (group, item['canonical_target'], item['table'])
            if fingerprint in result[scope]:
                raise ValueError('duplicate group membership in retained ledger')
            result[scope][fingerprint] = (item['status'], item['disposition'])
    return result


def audit_columns(table, canonical):
    source = column_names(table)
    pk = tuple(table['primary_key'])
    if not pk or pk != tuple(canonical['primary_key']):
        raise ValueError('audited table has no shared primary-key contract')
    columns = tuple(c for c in source if c in column_names(canonical) and c not in STAMPS and c not in pk)
    return source, pk, columns


def reconcile(archive, groups, cases, out):
    canonical = {entry['canonical_bytes_for']: {t['table']: t for t in entry['tables']}
                 for entry in groups.values() if entry.get('canonical_bytes_for')}
    cached_inputs = {}
    for (group, owner, table), wanted in cases.items():
        source = {t['table']: t for t in groups[group]['tables']}
        base = canonical[owner][table]
        spec = source[table]
        columns, pk, fields = audit_columns(spec, base)
        cache_key = (spec['member'], columns, pk, fields)
        if cache_key not in cached_inputs:
            cached_inputs[cache_key] = (spec, set())
        cached_inputs[cache_key][1].update(wanted)

    # A shared archive member can represent exact repeated bytes in many groups.
    # Scan each input once and retain every matching raw version.
    found = {}
    for cache_key, (spec, wanted) in sorted(cached_inputs.items()):
        _, columns, pk, fields = cache_key
        select_key, select_values = projection(columns, pk), projection(columns, fields) if fields else lambda _: ()
        key_prefixes = {key for key, _ in wanted}
        matches = defaultdict(list)
        for ordinal, (raw, values) in enumerate(rows(archive, spec), 1):
            full_key = audit_sha(select_key(values))
            if full_key[:24] in key_prefixes:
                full_shared = audit_sha(select_values(values))
                signature = (full_key[:24], full_shared[:24])
                if signature in wanted:
                    matches[signature].append((ordinal, full_key, full_shared, hashlib.sha256(raw).hexdigest()))
        found[cache_key] = matches

    @lru_cache(maxsize=48)
    def canonical_versions(owner, table, requested):
        spec = canonical[owner][table]
        keys = set(requested)
        select = projection(column_names(spec), spec['primary_key'])
        result = {}
        for ordinal, (raw, values) in enumerate(rows(archive, spec), 1):
            key = audit_sha(select(values))
            if key[:24] not in keys:
                continue
            if key[:24] in result:
                raise ValueError('nonunique canonical primary key or audited prefix')
            result[key[:24]] = (ordinal, key, hashlib.sha256(raw).hexdigest())
        return result

    canonical_requests = defaultdict(set)
    for (_, owner, table), cases_for_table in cases.items():
        canonical_requests[owner, table].update(key for key, _ in cases_for_table)
    totals, unresolved = Counter(), Counter()
    for (group, owner, table), wanted in sorted(cases.items()):
        spec = next(t for t in groups[group]['tables'] if t['table'] == table)
        base = canonical[owner][table]
        columns, pk, fields = audit_columns(spec, base)
        previous = canonical_versions(owner, table, tuple(sorted(canonical_requests[owner, table])))
        members = found[spec['member'], columns, pk, fields]
        for signature, (status, disposition) in sorted(wanted.items()):
            exact = members.get(signature, ())
            prior = previous.get(signature[0])
            if len(exact) != 1 or bool(prior) != (status == 'changed'):
                unresolved[group, table] += 1
                continue
            ordinal, full_key, shared_sha, raw_sha = exact[0]
            if prior and prior[1] != full_key:
                raise ValueError('same compact key masks different original full hashes')
            out.write(json_bytes({
                'input_group': group, 'table': table, 'owner': owner, 'member': spec['member'],
                'ordinal': ordinal, 'old_key_sha256': full_key, 'input_value_sha256': raw_sha,
                'shared_value_sha256': shared_sha,
                'input_record_version': token('retained-row-version-1', owner, table, full_key, raw_sha),
                'current_canonical_member': base['member'] if prior else None,
                'current_canonical_ordinal': prior[0] if prior else None,
                'current_canonical_raw_sha256': prior[2] if prior else None,
                'disposition': disposition, 'active_destination': None,
            }) + b'\n')
            totals[status, disposition] += 1
    return {'candidate_memberships_resolved': sum(totals.values()), 'groups': len({g for g, _, _ in cases}),
            'statuses': [[*key, n] for key, n in sorted(totals.items())],
            'unresolved_memberships': [[*key, n] for key, n in sorted(unresolved.items())],
            'canonical_write_ready': False}


def main():
    parser = ArgumentParser(description=__doc__)
    for field in ('inventory', 'archive', 'ledger', 'output', 'summary'):
        parser.add_argument('--' + field, type=Path, required=True)
    for field in ('inventory-sha256', 'archive-sha256', 'ledger-sha256'):
        parser.add_argument('--' + field, required=True)
    args = parser.parse_args()
    for file, digest in ((args.inventory, args.inventory_sha256), (args.archive, args.archive_sha256),
                         (args.ledger, args.ledger_sha256)):
        if hash_file(file) != digest:
            raise ValueError('merge input digest mismatch')
    with args.ledger.open() as stream:
        cases = load_cases(stream)
    with ZipFile(args.archive) as archive, args.output.open('xb') as output:
        summary = reconcile(archive, dict(checked_groups(json.loads(args.inventory.read_bytes()), archive)), cases, output)
    summary['result_sha256'] = hash_file(args.output)
    with args.summary.open('xb') as stream:
        stream.write(json_bytes(summary) + b'\n')


if __name__ == '__main__':
    main()
