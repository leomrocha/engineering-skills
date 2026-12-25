"""Search invented records through the knowledge server, and compare each reply with the expected one.

    uv run --offline --no-sync python -B benchmarks/search_replies.py [--source DIRECTORY]

A copy of the package files and invented knowledge bases stand in a disposable folder, and the script starts
`kb/resources.py mcp` there. The cases: the first full search beside a second larger file, the text of each
reference, a request with typing errors, the records that depend on a passage, and the refusals of an unknown record kind and
of an absent package file. `--source` selects another source tree. Exit code 0 means that every case gives the expected reply.
"""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

from knowledge_replies import FILES, ROOT, Server, knowledge_base

TEXTS = {'budget': 'The error budget policy names the owner of each release.', 'travel': 'The travel policy needs an approval.',
         'valve': 'Close the relief valve before the pump starts.', 'error': 'An error stops the import.', 'team': 'The budget of the team is fixed.'}
MORE_ROWS = 1_000_000


def records(path, texts):
    with closing(sqlite3.connect(path)) as db:
        db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES(?,'s','requirement',?,'','','active','example')", texts)
        db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                   "VALUES('fact','tank','hasPart','valve','entity','asserted','p')")
        db.commit()


def first_full(server):
    """The search names the small file only. The larger file gets its check in the first call that needs it."""
    started = time.monotonic()
    reply = server.call('search_kbs', term='relief valve', sources=['store'])
    first = time.monotonic() - started
    server.call('list_kbs')
    second = time.monotonic() - started - first
    return bool(reply.get('matches')) and first < second, f'{first:.2f} s for the first search of one file, then {second:.2f} s for list_kbs of both files'


def excerpt(server):
    reply = server.call('search_kbs', term='relief valve', sources=['store'], detail='references', kinds=['statement'])
    text = reply['matches'][0].get('excerpt', 'no text')
    return text == TEXTS['valve'], text


def typing_errors(server):
    reply = server.call('search_kbs', term='eror budgte policy', sources=['store'], mode='auto', detail='references')
    corrected = reply['sources'][0].get('corrected', {}).get('words')
    first = reply['matches'][0]['id'] if reply.get('matches') else 'no match'
    return first == 'budget' and corrected == dict(eror='error', budgte='budget'), f'first match {first}, corrected words {corrected}'


def dependents(server):
    reply = server.call('impact', kb='store', kind='passage', id='p')
    found = [row['id'] for row in reply['result']['dependents']] if 'result' in reply else reply.get('refused')
    return isinstance(found, list) and 'fact' in found, f'records that depend on the passage: {found}'


def unknown_kind(server):
    text = server.call('search_kbs', term='valve', sources=['store'], kinds=['pump']).get('refused', 'an answer')
    return "kinds holds 'pump'" in text and 'accepted values' in text, text


def absent_file(server):
    (server.folder / 'package/kb/mcp-catalog.json').unlink()
    text = server.call('list_kbs').get('refused', 'an answer')
    return 'the package file kb/mcp-catalog.json is absent' in text and str(server.folder) not in text, text.replace(str(server.folder), 'HOST FOLDER')


CASES = {'first full search': first_full, 'text of a reference': excerpt, 'two typing errors': typing_errors,
         'dependents of a passage': dependents, 'unknown record kind': unknown_kind, 'absent package file': absent_file}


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
        for name, texts in (('store', TEXTS.items()), ('larger', ((f'x{n}', f'Row {n} of a larger file.') for n in range(MORE_ROWS)))):
            knowledge_base(folder / f'{name}.sqlite3', source / 'kb')
            records(folder / f'{name}.sqlite3', texts)
        subprocess.run([sys.executable, '-B', folder / 'package/kb/search_index.py', 'build', '--db', folder / 'store.sqlite3'], check=True,
                       env={**os.environ, 'XDG_CACHE_HOME': str(folder / 'cache')}, stdout=subprocess.DEVNULL)
        (folder / 'catalog.json').write_text('{"store": "store.sqlite3", "larger": "larger.sqlite3"}')
        for name, case in CASES.items():
            server = Server(folder)
            server.folder = folder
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
