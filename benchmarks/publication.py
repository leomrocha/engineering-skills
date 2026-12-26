"""Publish selected records of an invented project to a PostgreSQL server, activate them in a second project, and refresh a local variant.

  python -B benchmarks/publication.py [--facts N]

The script writes a temporary folder only. ENG_SK_TEST_POSTGRES (HOST:PORT) and ENG_SK_TEST_POSTGRES_PASSWORD_FILE name a disposable
server, and the script makes one database and two roles there and removes them. Without these variables it shows the release of a new
collection. No live knowledge base and no project setting is read.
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
import ontology  # noqa: E402
import publication  # noqa: E402
from collection_move import KB, more_facts  # noqa: E402

RULE = dict(rule_id='rule:retry', version=1, kind='case', condition='A request fails.', action='Wait 1 s before the retry.', passage_id='psg-retry')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--facts', type=int, default=100, help='invented facts of the release; default 100')
    args = parser.parse_args()
    reason = fixture.server_reason()
    with tempfile.TemporaryDirectory() as folder:
        sender, receiver = (fixture.Project(Path(folder) / name) for name in ('sender', 'receiver'))
        for project in (sender, receiver):
            fixture.knowledge_base(project.complete, 'software', fixture.SOFTWARE)
        with closing(ontology.open_db(sender.complete, 'load')) as db:
            ontology.RecordLoader(db).load(dict(rules=[RULE]))
        more_facts(sender.complete, args.facts)
        selection = sender.home / 'selection.json'
        selection.write_text(json.dumps(dict(publish=dict(rules=['rule:retry'], facts=[f'made-{number:09d}' for number in range(args.facts)]))))
        if reason:
            print(f'Without a server: {reason}. Release of a new collection:')
            with closing(sqlite3.connect(sender.complete.as_uri() + '?mode=ro', uri=True)) as db:
                release = publication.Release(db, None, publication.read_selection(selection), project=sender.root)
                for item in list(release.items.values())[:2]:
                    print(json.dumps({name: release.row(item)[name] for name in ('member', 'action', 'state', 'evidence', 'withheld')}, ensure_ascii=False))
                print(f'members {len(release.items)}; held {len(release.held_items)}')
            return

        def step(title, project, profile, *words, show=()):
            clock = time.perf_counter()
            done = project.run('kb/publication.py', *words, '--kb', KB, '--profile', profile, '--collection', 'team', *project.places(),
                               PYTHONPATH=os.environ.get('PYTHONPATH', ''))
            if done.returncode == 2:
                raise SystemExit(done.stderr)
            reply = json.loads(done.stdout)
            print(f'{title}: {time.perf_counter() - clock:.2f} s; ' + '; '.join(
                f'{name} {len(reply[name]) if isinstance(reply[name], list) else json.dumps(reply[name])}' for name in show), flush=True)
            return reply

        server = fixture.Server()
        try:
            writer, reader = server.writer(), server.role('reader')
            sender.profiles(team=server.profile(sender.home, writer), readers=server.profile(sender.home, reader))
            receiver.profiles(readers=server.profile(receiver.home, reader))
            publish = ('publish', str(selection), '--audience', 'readers')
            seen = step('Preview', sender, 'team', *publish, show=('status', 'members', 'prerequisites', 'revision'))
            done = step('Publish', sender, 'team', *publish, '--release', seen['release'], '--save', show=('status', 'revision'))
            step('Repeat the same call', sender, 'team', *publish, '--release', seen['release'], '--save', show=('settled', 'revision'))
            step('List the publications', receiver, 'readers', 'received', show=('publications',))
            step('Refresh the variant', receiver, 'readers', 'refresh', '--save', show=('status', 'applied', 'inactive_candidates', 'competing'))
            step('Activate the rule', receiver, 'readers', 'activate', '--publication', done['publication_id'], '--save', show=('status', 'activated'))
            step('Refresh again', receiver, 'readers', 'refresh', '--save', show=('status', 'applied', 'inactive_candidates', 'competing'))
        finally:
            server.close()


if __name__ == '__main__':
    main()
