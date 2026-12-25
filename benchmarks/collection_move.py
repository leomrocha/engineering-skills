"""Move an invented knowledge base from a SQLite file to a PostgreSQL server and back, and print the time of each step.

  python -B benchmarks/collection_move.py [--facts N] [--load N]

The script writes a temporary folder only. ENG_SK_TEST_POSTGRES (HOST:PORT) and ENG_SK_TEST_POSTGRES_PASSWORD_FILE name a
disposable server, and the script makes one database and one role there and removes both. Without these variables it shows the
plan of the move and a load into the file. No live knowledge base and no project setting is read.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'kb')]
import postgres_fixture as fixture  # noqa: E402

KB = 'software-engineering'


def more_facts(path, count):
    """Add invented facts to the file."""
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) VALUES(?,?,'states',?,'literal','asserted','psg-pool')",
                       ((f'made-{number:09d}', f'part {number % 997}', f'value {number} of the invented record') for number in range(count)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--facts', type=int, default=1000, help='invented facts of the file; default 1000')
    parser.add_argument('--load', type=int, default=10, help='facts of the direct load; default 10')
    args = parser.parse_args()
    reason = fixture.server_reason()
    with tempfile.TemporaryDirectory() as folder:
        project = fixture.Project(folder)
        fixture.knowledge_base(project.complete, 'software', fixture.SOFTWARE)
        more_facts(project.complete, args.facts)
        records = project.home / 'records.json'
        records.write_text(json.dumps(dict(facts=[dict(triple=[f'new part {n}', 'states', f'new value {n}'], object_kind='literal', passage_id='psg-retry')
                                                  for n in range(args.load)])))
        copy, profile = project.home / 'export.sqlite3', []

        def step(title, *words, show=()):
            clock = time.perf_counter()
            done = project.run('kb/collection_load.py', words[0], '--kb', KB, *profile, *project.places(), *words[1:], PYTHONPATH=os.environ.get('PYTHONPATH', ''))
            if done.returncode == 2:
                raise SystemExit(done.stderr)
            reply = json.loads(done.stdout)
            print(f'{title}: {time.perf_counter() - clock:.2f} s; ' + '; '.join(f'{name} {json.dumps(reply[name])}' for name in show), flush=True)

        if reason:
            print(f'Without a server: {reason}.')
            step('Plan of the copy', 'stage', show=('status', 'refused'))
            step('Load into the file', 'load', str(records), show=('copy', 'loaded'))
            return
        server = fixture.Server()
        try:
            project.profiles(team=server.profile(project.home, server.writer(), statement_seconds=0))
            profile[:] = ['--profile', 'team']
            step('Copy the file to the server', 'stage', '--save', show=('status', 'refused', 'batches'))
            step('Repeat the copy', 'stage', '--save', show=('batches',))
            step('Compare', 'compare', show=('status', 'searches'))
            step('Make the server the writer', 'switch', '--to', 'postgresql', '--save', show=('writer', 'generation'))
            step('Load into the server', 'load', str(records), show=('copy', 'loaded', 'revision'))
            step('Write the present state into a new file', 'export', '--to', str(copy), show=('revision',))
            step('Make the new file the writer', 'switch', '--to', 'sqlite', '--file', str(copy), '--save', show=('writer', 'generation'))
            records.write_text(records.read_text().replace('new part', 'later part'))
            step('Load into the new file', 'load', str(records), show=('copy', 'loaded'))
        finally:
            server.close()


if __name__ == '__main__':
    main()
