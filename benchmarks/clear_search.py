"""Show what a search reply says first, with invented records of two knowledge bases.

    uv run --offline --no-sync python -B benchmarks/clear_search.py [--source DIRECTORY]

A copy of the package files and the records stand in a disposable folder, and the script starts `kb/resources.py mcp` there.
The cases: a correct word that the searched source lacks, the record that the request names, the place that related rules
take, a search without a match, a request whose words no record holds together, and a list of facts without a limit.
`--source` selects another source tree. Exit code 0 means that every case gives the expected reply.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from empty_search import build
from knowledge_replies import FILES, ROOT, Server

PAGES = 60
STATEMENTS = [('value', 'The value of the order stands in the report.'), ('budget', 'The error budget policy names the owner of each release.'),
              ('long', 'The policy of the team and the error of a budget stand in another part. An error budget policy can need this part.')]
RULE = 'The team follows the error budget policy and stops each release until the service meets its objective again. ' * 8


def size(value):
    return len(json.dumps(value, ensure_ascii=False))


def absent_word(server):
    reply = server.call('search_kbs', term='valve', sources=['office'], detail='references')
    row = (reply.get('absent_words') or [{}])[0]
    return not reply['matches'] and row.get('suggestion', {}).get('word') == 'value', row.get('text', f"no statement; {len(reply['matches'])} matches of another word")


def named_record(server):
    first = [server.call('search_kbs', term=term, sources=['office'], detail='references')['matches'][0]['id'] for term in ('error budget', 'toil')]
    return first == ['budget-name', 'toil-name'], f'first records: {first}'


def room(server):
    reply = server.call('search_kbs', term='error budget policy', sources=['office'], detail='references', page_size=10)
    rules, share = reply['related_rules'], round(100 * size(reply['matches']) / size(reply))
    following = rules.get('complete_call')
    complete = server.call(following['tool'], **following['arguments'])['related_rules']['rules'] if following else []
    return bool(complete and complete[0]['action'] == RULE) and size(reply['matches']) > size(rules), \
        f"{size(reply)} characters; the matches take {share} %, {len(rules['rules'])} rules take {round(100 * size(rules) / size(reply))} %"


def causes(server):
    reply = server.call('search_kbs', term='xqzvwk', sources=['office'], detail='references')
    row = next(row for row in reply['recovery']['causes'] if row['cause'] == 'extraction-failed')
    following = row.get('next_call')
    if not following:
        return False, f"{size(reply)} characters with {len(row['documents'])} documents"
    later = server.call(following['tool'], **following['arguments'])
    found = next(row for row in later['recovery']['causes'] if row['cause'] == 'extraction-failed')['documents']
    return row['count'] == len(found) == PAGES, f"{size(reply)} characters; {row['count']} documents without text, and the named call lists {len(found)}"


def coverage(server):
    reply = server.call('search_kbs', term='how does a crane driver report the error of a hydraulic pump', sources=['office'], detail='references')
    part = reply.get('word_coverage')
    return bool(part and part['held'] < part['asked']), part['text'] if part else f"no statement beside {len(reply['matches'])} matches"


def facts(server):
    reply = server.call('facts', kb='plant')
    page = reply['page']
    following = page.get('next_call')
    rest = server.call(following['tool'], **following['arguments']) if following else dict(result=[])
    return bool(following) and len(reply['result']) + len(rest['result']) == page['total'], \
        f"{len(reply['result'])} of {page['total']} facts, and {len(rest['result'])} after the named call"


CASES = {'a word that the source lacks': absent_word, 'the record that the request names': named_record, 'room for the matches': room,
         'a search without a match': causes, 'words that no record holds together': coverage, 'a list without a limit': facts}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--source', type=Path, default=ROOT, help='source tree of the server, default this checkout')
    source = parser.parse_args().source.resolve()
    correct = 0
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        (folder / 'project').mkdir()
        for path in (path for pattern in FILES for path in source.glob(pattern)):
            target = folder / 'package' / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        fact = lambda ident, subject, predicate, value: (ident, subject, predicate, value, None, None)
        build(folder / 'office.sqlite3', source=source, statements=STATEMENTS, entities=[('x:ErrorBudget', [('error budget', 'en')]), ('x:Toil', [('toil', 'en')])],
              facts=[fact('budget-name', 'x:ErrorBudget', 'hasNote', 'the permitted time without service'), fact('toil-name', 'x:Toil', 'hasNote', 'manual work that returns'),
                     fact('repeat', 'toil toil', 'hasNote', 'toil toil'), fact('again', 'error budget error budget', 'hasNote', 'error budget error budget'),
                     *(fact(f'a{n}', f'part {n}', 'hasNote', f'the error budget and the policy of the service {n}') for n in range(8))],
              documents=[(f'd{n}', f'Document {n}', f'{n:064x}', 'complete', 'failed', 'failed') for n in range(PAGES)])
        with closing(sqlite3.connect(folder / 'office.sqlite3')) as db:
            db.executemany("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) VALUES(?,1,'case',?,?,'P0')",
                           [(f'rule-{n}', f'A service of the kind {n} exhausts its error budget.', RULE) for n in range(20)])
            db.commit()
        build(folder / 'plant.sqlite3', source=source, statements=[('close', 'Close the relief valve before the pump starts.')],
              facts=[fact(f'f{n:04}', f'pump {n}', 'hasPart', 'valve') for n in range(1200)])
        for name in ('office', 'plant'):
            subprocess.run([sys.executable, '-B', folder / 'package/kb/search_index.py', 'build', '--db', folder / f'{name}.sqlite3'], check=True,
                           env={**os.environ, 'XDG_CACHE_HOME': str(folder / 'cache')}, stdout=subprocess.DEVNULL)
        (folder / 'catalog.json').write_text('{"office": "office.sqlite3", "plant": "plant.sqlite3"}')
        for name, case in CASES.items():
            server = Server(folder)
            try:
                passed, text = case(server)
            finally:
                server.close()
            correct += passed
            print(f"{'expected' if passed else 'WRONG':9}{name}: {text}")
    print(f'{correct} of {len(CASES)} replies are the expected ones')
    return correct != len(CASES)


if __name__ == '__main__':
    raise SystemExit(main())
