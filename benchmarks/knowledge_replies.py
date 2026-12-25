"""Ask the knowledge server as an agent client does, and compare its replies with the expected ones.

    uv run --offline --no-sync python -B benchmarks/knowledge_replies.py [--source DIRECTORY]

A copy of the package files and invented records stand in a disposable folder, and the script starts `kb/resources.py mcp` there.
The cases: a compact search without an exact source list, the general rules beside compact references, a change of the package
files while the server runs, and a request with too many nested lists. `--source` selects another source tree. Exit code 0 means
that every case gives the expected reply.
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

ROOT = Path(__file__).resolve().parents[1]
FILES = ('kb/*.py', 'kb/*.json', 'kb/*.sql', 'harness/**/*.py', 'contracts/*.json')
RULES = 60


def knowledge_base(path, schema):
    with closing(sqlite3.connect(path)) as db:
        for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
            db.executescript((schema / name).read_text(encoding='utf-8'))
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','Example','Rules for tanks')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','1','example','urn:example')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','1')")
        db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                   "VALUES('t','s','requirement','Item T-9 has an outlet valve.','','','active','example')")
        db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator) VALUES('p','s','t','1')")
        db.executemany("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) VALUES(?,1,'case',?,'Close the inlet.','p')",
                       ((f'rule-{n}', f'An outlet valve has the state {n}.') for n in range(RULES)))
        db.commit()


class Server:
    """One server process. A reply None means that the server closed the connection."""

    def __init__(self, folder):
        env = {name: value for name, value in os.environ.items() if not name.startswith('ENGINEERING_')}
        env.update(HOME=str(folder), XDG_CACHE_HOME=str(folder / 'cache'), XDG_CONFIG_HOME=str(folder / 'settings'))
        self.process = subprocess.Popen([sys.executable, '-B', folder / 'package/kb/resources.py', 'mcp', '--config', folder / 'catalog.json'],
                                        cwd=folder / 'project', env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        self.send('initialize', id=0, params=dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='demo', version='1')))
        self.write(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized', params={})))

    def write(self, line):
        try:
            print(line, file=self.process.stdin, flush=True)
        except BrokenPipeError:
            pass

    def read(self):
        line = self.process.stdout.readline()
        return json.loads(line) if line else None

    def send(self, method, id=1, params=None):
        self.write(json.dumps(dict(jsonrpc='2.0', id=id, method=method, params=params or {})))
        return self.read()

    def call(self, name, **args):
        reply = self.send('tools/call', params=dict(name=name, arguments=args))
        if reply is None:
            return None
        text = reply['result']['content'][0]['text']
        return dict(refused=text) if reply['result']['isError'] else json.loads(text)

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        self.process.wait(timeout=60)
        self.process.stdout.close()


def selection(server, **scope):
    reply = server.call('search_kbs', term='T-9', detail='references', page_size=5, **scope)
    following = reply.get('next_call')
    answer = following and server.call(following['tool'], **following['arguments'])
    return bool(answer and answer.get('matches')), reply.get('reason', 'no reason, no next call')


def rules(server):
    reply = server.call('search_kbs', term='T-9', detail='references', sources=['store'])
    part = reply['related_rules']
    shown, total, seen = len(part['rules']), part['page']['total'], [row['id'] for row in part['rules']]
    while 'next_call' in part['page']:
        part = server.call(part['page']['next_call']['tool'], **part['page']['next_call']['arguments'])['related_rules']
        seen += [row['id'] for row in part['rules']]
    return shown == 10 and len(seen) == len(set(seen)) == total, f'{shown} of {total} rules first, {len(seen)} after the named calls'


def full(server):
    part = server.call('search_kbs', term='T-9', sources=['store'])['related_rules']
    return len(part['rules']) == 50, f"{len(part['rules'])} of {part['page']['total']} rules"


def nested(server):
    server.write('{"jsonrpc":"2.0","id":2,"method":"tools/call","params":' + '[' * 60000 + ']' * 60000 + '}')
    reply = server.read()
    return bool(reply and 'error' in reply and server.send('ping')), reply['error']['message'] if reply else 'connection closed'


def replaced(server, package):
    for name in ('catalog_search.py', 'settings.py'):
        (package / 'kb' / name).write_text('later = True\n')
    reply = server.call('list_kbs', detail='references')
    return bool(reply and reply.get('aliases')), 'the loaded modules answer' if reply else 'connection closed'


def absent(server, package):
    package.rename(package.with_name('moved'))
    reply = server.call('list_kbs', detail='references')
    package.with_name('moved').rename(package)
    again = reply and server.call('list_kbs', detail='references')
    text = reply.get('refused', 'an answer') if reply else 'connection closed'
    return bool(again and again.get('aliases') and 'package files' in text), text


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--source', type=Path, default=ROOT, help='source tree of the server, default this checkout')
    source = parser.parse_args().source.resolve()
    cases = (('search without sources', lambda server, _: selection(server)), ('search with an empty list', lambda server, _: selection(server, sources=[])),
             ('search with a repeated name', lambda server, _: selection(server, sources=['store', 'store'])),
             ('general rules beside references', lambda server, _: rules(server)), ('general rules of the full reply', lambda server, _: full(server)),
             ('nested request', lambda server, _: nested(server)), ('replaced modules', replaced), ('absent package folder', absent))
    correct = 0
    with tempfile.TemporaryDirectory() as place:
        for number, (name, case) in enumerate(cases):
            folder = Path(place).resolve() / str(number)
            package = folder / 'package'
            for pattern in FILES:
                for path in source.glob(pattern):
                    target = package / path.relative_to(source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(path, target)
            (folder / 'project').mkdir()
            knowledge_base(folder / 'store.sqlite3', source / 'kb')
            (folder / 'catalog.json').write_text(json.dumps({'store': 'store.sqlite3'}))
            server = Server(folder)
            try:
                passed, text = case(server, package)
            finally:
                server.close()
            correct += passed
            print(f"{'correct' if passed else 'WRONG  '} {name}: {text[:300]}")
    print(f'{correct} of {len(cases)} cases correct')
    return 0 if correct == len(cases) else 1


if __name__ == '__main__':
    raise SystemExit(main())
