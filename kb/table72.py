"""Look up a row and product in the ECSS-E-ST-10C Rev.1 Table 7-2 address index."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('requirement')
    parser.add_argument('product')
    args = parser.parse_args()
    path = Path(__file__).parent / 'rework/continuation/table72-addresses.jsonl'
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            if row['requirement'] == args.requirement and row['product'] == args.product:
                print(json.dumps(row, sort_keys=True))
                return
    parser.exit(1, 'No indexed address for this exact requirement and product.\n')


if __name__ == '__main__':
    main()
