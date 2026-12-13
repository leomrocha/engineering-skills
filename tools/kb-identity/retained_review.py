"""Reconcile retained candidate ledger entries with their archive group owners."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from preflight import hash_file, json_bytes


DECISIONS = {
    'hold-citation-or-assertion-origin': 'hold-assertion-and-proof-variant',
    'hold-domain-label-history': 'retain-current-domain-hold-alternative',
    'hold-same-key-variant': 'hold-typed-key-conflict',
    'preserve-historical-evidence-without-activation': 'retain-history-without-activation',
    'preserve-provenance-variant-pending-lineage': 'hold-provenance-role-or-edition-conflict',
    'review-candidate-addition-and-dependencies': 'distinct-candidate-hold-admission',
    'review-new-provenance-and-dependencies': 'distinct-provenance-hold-source-admission',
    'single-lime-namespace-proposal': 'one-namespace-proposal-retain-all-origin-groups',
}


def summarize(rows, inventory):
    expected = {key for key, item in inventory['input_groups'].items()
                if any(counts[0] or counts[1] for counts in item.get('differences', {}).values())}
    groups = defaultdict(Counter)
    statuses = Counter()
    group_records, records = set(), set()
    for row in rows:
        member = tuple(sorted(row['groups'].split(',')))
        disposition = DECISIONS[row['disposition']]
        if len(member) != len(set(member)) or not set(member) <= expected:
            raise ValueError('entry references duplicate or unknown archive groups')
        key = (row['canonical_target'], row['table'], row['stable_key_digest_96bit'], row['shared_value_digest_96bit'])
        if key in records:
            raise ValueError('duplicate typed key/value entry in retained difference ledger')
        records.add(key)
        statuses[row['status'], disposition] += 1
        for group in member:
            if (group, key) in group_records:
                raise ValueError('same key/value counted twice within one archive group')
            group_records.add((group, key))
            groups[group][row['status'], disposition] += 1
    if set(groups) != expected:
        raise ValueError('retained difference ledger does not cover every observed difference group')
    encode = lambda counts: [[state, action, count] for (state, action), count in sorted(counts.items())]
    return {'groups': {group: encode(counts) for group, counts in sorted(groups.items())},
            'known_difference_groups': len(expected), 'distinct_reported_key_values': len(records),
            'additional_group_memberships_for_identical_values': len(group_records) - len(records),
            'group_memberships': len(group_records), 'dispositions': encode(statuses), 'admitted_new_records': 0}


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('inventory', 'ledger', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--ledger-sha256', required=True)
    args = parser.parse_args()
    if hash_file(args.ledger) != args.ledger_sha256:
        raise ValueError('retained difference ledger digest mismatch')
    with args.ledger.open() as stream:
        result = summarize(csv.DictReader(stream, delimiter='\t'), json.loads(args.inventory.read_text()))
    result.update(ledger_sha256=args.ledger_sha256, inventory_sha256=hash_file(args.inventory))
    with args.output.open('xb') as out:
        out.write(json_bytes(result) + b'\n')


if __name__ == '__main__':
    main()
