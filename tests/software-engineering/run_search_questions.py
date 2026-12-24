"""Run the page search questions of search_questions.json on one knowledge base file, read-only.

For each question the script sends the search text to search_discoveries of kb/discovery.py. The status is PASS when an
accepted page has a rank from 1 to max_rank. The accepted pages are the expected page of the expected source and the pages
of also_accepted: each of these pages defines or explains the term. equal_file_source_ids names the sources with the same
file: the search gives one row for them. The exit code is 1 when a question has the status FAIL.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'kb'))
from discovery import search_discoveries


def rank_of(rows, question):
    """Rank of the first row with an accepted page of an accepted source, or None."""
    pairs = {(source, question['expected_page']) for source in
             [question['expected_source_id'], *question['equal_file_source_ids']]}
    pairs.update((source, page) for source, page in question.get('also_accepted', []))
    for rank, row in enumerate(rows, 1):
        sources = {row['source_id'], *row.get('other_source_ids', [])}
        if any((source, row['page_number']) in pairs for source in sources):
            return rank
    return None


def run(db, questions):
    results = []
    for question in questions:
        rows, state = search_discoveries(db, {'query': question['query'], 'page_size': 20})
        rank = rank_of(rows, question)
        passed = state['outcome'] == 'complete' and rank is not None and rank <= question['max_rank']
        results.append({'id': question['id'], 'query': question['query'], 'status': 'PASS' if passed else 'FAIL',
                        'rank': rank, 'count': state['count'], 'outcome': state['outcome'],
                        'expected': [question['expected_source_id'], question['expected_page']],
                        'also_accepted': question.get('also_accepted', []),
                        'first_rows': [[row['source_id'], row['page_number']] for row in rows[:question['max_rank']]]})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, help='knowledge base file; the script opens it read-only')
    parser.add_argument('--questions', default=str(HERE/'search_questions.json'))
    args = parser.parse_args(argv)
    questions = json.loads(Path(args.questions).read_text(encoding='utf-8'))
    db = sqlite3.connect(Path(args.db).resolve().as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        results = run(db, questions)
    finally:
        db.close()
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0 if all(result['status'] == 'PASS' for result in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
