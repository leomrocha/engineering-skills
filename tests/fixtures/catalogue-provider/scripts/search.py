"""Rank catalogue records of the test provider for one part designation."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=10)
    parser.add_argument('query')
    args = parser.parse_args()
    query = args.query.strip().lower()
    records = json.loads((args.data / 'catalogue.json').read_text())
    rows = []
    for record in records:
        designation = record['designation'].lower()
        if query in designation:
            rows.append({'id': record['id'], 'name': record['name'],
                         'attributes': record['attributes'], 'exact': designation == query})
    rows.sort(key=lambda row: (not row['exact'], row['id']))
    print(json.dumps(rows[:args.limit]))


if __name__ == '__main__':
    main()
