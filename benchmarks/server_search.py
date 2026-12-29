"""Compare the replies of an SQLite file with the replies of the same collection on a PostgreSQL server.

  python -B benchmarks/server_search.py [--more N]

benchmarks/cases/storage/questions.json holds three invented collections (software, mechanical, electrical) and 36 questions, each with
the record that answers it. The script writes a temporary folder only. ENG_SK_TEST_POSTGRES (HOST:PORT) and
ENG_SK_TEST_POSTGRES_PASSWORD_FILE name a disposable server; the script makes one database and two roles there and removes them.
Without these variables it asks the questions to the files only. It reads no live knowledge base and no project setting.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'kb')]
import postgres_fixture as fixture  # noqa: E402

CASES = json.loads((Path(__file__).with_name('cases') / 'storage/questions.json').read_text(encoding='utf-8'))
ALIASES = dict(software='software-engineering', mechanical='mechanics', electrical='electrics')
SE, ME, EL = ALIASES.values()
DRIVER = dict(PYTHONPATH=os.environ.get('PYTHONPATH', ''))
# Calls of the other tools and modes. (title, tool, arguments)
CALLS = [
    *((f'mode {mode}', 'search_kbs', dict(sources=[EL], term=term, mode=mode)) for mode, term in (
        ('typo', 'snuber'), ('prefix', 'insul'), ('wildcard', 'ferr*'), ('substring', 'sulat'), ('exact', 'relay coil'), ('hybrid', 'why does the relay click'))),
    *((f'filter {name}', 'search_kbs', dict(sources=[SE], term=term, **{name: value})) for name, term, value in (
        ('language', 'job queue', 'en'), ('kinds', 'lease', ['fact']), ('source_id', 'lease', 'doc-software'), ('subject', 'lease', 'x'))),
    ('typing error in mode auto', 'search_kbs', dict(sources=[EL], term='snuber')),
    ('no match', 'search_kbs', dict(sources=[EL], term='zyxwv')),
    ('kind rule', 'search_kbs', dict(sources=[SE], term='slow lookup', kinds=['rule'])),
    ('autocomplete', 'search_autocomplete', dict(sources=[ME], term='cavi')),
    ('meanings', 'meanings', dict(kb=EL, term='bobine')),
    ('facts with proof', 'facts', dict(kb=EL, term='el:F1')),
    ('statements', 'statements', dict(kb=ME, term='seal')),
    ('passages', 'passages', dict(kb=ME, limit=3)),
    ('impact', 'impact', dict(kb=ME, kind='passage', id='psg-seal')),
    ('find_rules', 'find_rules', dict(kb=SE, task='a lookup on a large table is slow')),
    ('answer_goal', 'answer_goal', dict(kb=SE, triple=['se:Queue', 'se:needs', 'se:Notes'])),
    ('consult_case', 'consult_case', dict(kb=ME, observations=[
        dict(id='o1', triple=['me:P9', 'rdf:type', 'me:Pump'], origin='log', evidence_id='log-1'),
        dict(id='o2', triple=['me:P9', 'me:state', 'me:Hot'], origin='log', evidence_id='log-1')])),
]
# An exact read of a server collection holds record_sha256. An exact read of a file holds it with source_revision only.
EXACT = {'statement_source', 'passage_source', 'fact_record'}
# These keys name the store, its revision or its speed, and differ between two equal collections.
STORE_KEYS = {'copy', 'revision', 'source_revision', 'snapshot', 'cache_identity', 'index', 'indexes', 'method', 'elapsed_ms', 'seconds'}


class Server(fixture.Server):
    prefix = 'pg_05'


def plain(reply):
    """A reply without the keys of the store. A number has 12 digits: SQLite can join a product and a sum of bm25 in one step, so the
    last digits of a score depend on the computer of the file."""
    if isinstance(reply, dict):
        return {key: plain(value) for key, value in reply.items()
                if key not in STORE_KEYS or key == 'revision' and not (isinstance(value, str) and len(value) == 64)}
    if isinstance(reply, float):
        return float(f'{reply:.12g}')
    return [plain(value) for value in reply] if isinstance(reply, list) else reply


def compared(tool, file, server):
    """The two replies of one call for the comparison, without the keys of the store and without the known difference of an exact read."""
    if tool in EXACT and isinstance(file, dict) and isinstance(server, dict) and 'record_sha256' not in file:
        server = {key: value for key, value in server.items() if key != 'record_sha256'}
    return plain(file), plain(server)


def exact_reads(path, alias):
    """One exact read of each kind: the first statement, passage and fact of a file. (title, tool, arguments)"""
    with closing(sqlite3.connect(path)) as db:
        return [(f'exact {tool}', tool, dict(kb=alias, id=db.execute(f'SELECT min({key}) FROM {table}').fetchone()[0])) for tool, key, table in (
            ('statement_source', 'statement_id', 'source_statement'), ('passage_source', 'passage_id', 'src_source_passage'), ('fact_record', 'fact_id', 'kb_fact'))]


def make(project, path, subject, more=0):
    """Write the file of one subject with kb/ontology.py, its derived facts, and its word index. more: further invented records."""
    item = CASES[subject]
    path.parent.mkdir(parents=True, exist_ok=True)

    def tool(script, *words):
        done = project.run(script, *map(str, words))
        if done.returncode:
            raise RuntimeError(done.stderr)

    tool('kb/ontology.py', '--db', path, 'init')
    rows = [*item['rows'], *([f'more-{n}', 'definition', f'Invented note {n} of the {CASES[subject]["rows"][n % len(item["rows"])][3]} with the value {n % 97}.',
                              'notes', f'note {n}'] for n in range(more))]
    with closing(sqlite3.connect(path)) as db, db:
        def put(table, **row):
            db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
        put('source_document', document_id=f'doc-{subject}', issuer='Invented', title=item['title'])
        put('document_edition', edition_id=f'ed-{subject}', document_id=f'doc-{subject}', revision='1', publication_type='fixture', url=f'urn:invented:{subject}')
        put('kb_domain', domain_id=subject, label=subject)
        for number, (key, kind, text, scope, summary) in enumerate(rows, 1):
            put('document_section', section_id=f'sec-{key}', edition_id=f'ed-{subject}', locator=f'Section {number}')
            put('source_statement', statement_id=f'st-{key}', section_id=f'sec-{key}', statement_kind=kind, statement_text=text, scope=scope,
                limits='', status='active', acquisition='fixture')
            put('src_source_passage', passage_id=f'psg-{key}', section_id=f'sec-{key}', statement_id=f'st-{key}', ordinal=0, locator=f'page {number}', summary=summary)
    first, broader = 'psg-' + item['rows'][0][0], [['?x', 'rdf:type', '?c'], ['?c', 'rdfs:subClassOf', '?d']]
    rules = [['kb:class', broader, ['?x', 'rdf:type', '?d'], 'A thing has a class with a broader class.', 'It has the broader class too.', item['rows'][0][0]], *item['rules']]
    source = path.with_suffix('.json')
    source.write_text(json.dumps(dict(
        entities=[dict(entity_id=name, kind='class') for name in item['entities']],
        meanings=[dict(meaning_id='m-' + name, entity_id=name, domain_id=subject, definition=f'An invented meaning of {forms[0]}.', definition_kind='textual',
                       authority='domain_passage', passage_id=first) for name, forms in item['entities'].items()],
        forms=[dict(meaning_id='m-' + name, written_form=form, language='en', form_type='synonym', passage_id=first)
               for name, forms in item['entities'].items() for form in forms],
        facts=[dict(triple=row[:3], object_kind=row[3], passage_id='psg-' + row[4]) for row in item['facts']],
        rules=[dict(rule_id=name, version=1, kind='kb', stratum=0, condition=condition, action=action, passage_id='psg-' + key, body=body, head=head, negated=[], exceptions=[])
               for name, body, head, condition, action, key in rules] +
              [dict(rule_id=name, version=1, kind='case', condition=condition, action=action, passage_id='psg-' + key) for name, condition, action, key in item['case']]),
        ensure_ascii=False), encoding='utf-8')
    tool('kb/ontology.py', '--db', path, 'load', source)
    tool('kb/ontology.py', '--db', path, 'reason')
    tool('kb/search_index.py', 'build', '--db', path)
    return path


class Place:
    """A temporary project with three collections in files. move() copies them to the server and selects it."""

    def __init__(self, more=0, server=True):
        self.folder, self.server = tempfile.TemporaryDirectory(), None
        try:
            self.project = project = fixture.Project(self.folder.name)
            self.files = {alias: project.complete if alias == SE else project.root / f'{alias}.sqlite3' for alias in ALIASES.values()}
            for subject, alias in ALIASES.items():
                make(project, self.files[alias], subject, more)
            project.catalog.write_text(json.dumps({alias: f'{alias}.sqlite3' for alias in (ME, EL)}))
            if server:
                self.server = Server()
                self.writer, self.reader = self.server.writer(), self.server.role('reader')
                project.profiles(writer=self.server.profile(project.home, self.writer), reader=self.server.profile(project.home, self.reader))
        except BaseException:
            self.close()
            raise

    def load(self, action, alias, *words):
        done = self.project.run('kb/collection_load.py', action, '--kb', alias, '--profile', 'writer', *self.project.places(), *map(str, words), **DRIVER)
        if done.returncode:
            raise RuntimeError(done.stderr)
        return json.loads(done.stdout)

    def move(self, *aliases):
        for alias in aliases or self.files:
            self.load('stage', alias, '--from', self.files[alias], '--save')
            self.load('switch', alias, '--to', 'postgresql', '--from', self.files[alias], '--reader-profile', 'reader', '--grant', self.reader, '--save')

    def schema(self, alias):
        return self.server.db.execute('SELECT schema_name FROM engineering_skills.kb_collection WHERE collection_id=%s', (alias,)).fetchone()[0]

    def ask(self, calls):
        """The replies of the calls in one server process, and the seconds of each."""
        replies, times = [], []
        with self.project.session(**DRIVER) as call:
            for name, args in calls:
                clock = time.perf_counter()
                replies.append(call(name, **args))
                times.append(time.perf_counter() - clock)
        return replies, times

    def close(self):
        if self.server:
            self.server.close()
        self.folder.cleanup()


QUESTIONS = [(ALIASES[subject], text, key) for subject, item in CASES.items() for text, key in item['questions']]


def questions():
    return [('search_kbs', dict(term=text, sources=[alias], page_size=0)) for alias, text, _ in QUESTIONS]


def place_of(reply, key):
    """The place of the record that answers a question. A statement and its passage have the same key."""
    return next((n for n, row in enumerate(reply['matches'], 1) if row['id'].partition('-')[2] == key), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--more', type=int, default=0, help='further invented statements and passages of each collection; default 0')
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    reason = fixture.server_reason()
    place = Place(args.more, server=not reason)
    try:
        further = CALLS + exact_reads(place.files[SE], SE)
        calls = questions() + [(name, given) for _, name, given in further]
        file, times = place.ask(calls)
        rows = [('file', file, times)]
        if not reason:
            place.move()
            rows.append(('server', *place.ask(calls)))
        for name, replies, times in rows:
            found = [place_of(reply, key) for reply, (_, _, key) in zip(replies, QUESTIONS)]
            print(f'{name}: the right record is first in {found.count(1)} of {len(found)} questions, in the first 3 in '
                  f'{sum(n is not None and n <= 3 for n in found)}; median {statistics.median(times[:len(found)]) * 1000:.0f} ms')
        if reason:
            print('no server: ' + reason)
            return 0
        server = rows[1][1]
        titles = [f'{alias}: {text}' for alias, text, _ in QUESTIONS] + [title for title, *_ in further]
        pairs = [compared(name, one, other) for (name, _), one, other in zip(calls, file, server)]
        different = [title for title, (one, other) in zip(titles, pairs) if one != other]
        refused = [title for title, (_, other) in zip(titles, pairs) if isinstance(other, str)]     # two equal refusals compare no record
        ids = lambda reply: [row['id'] for row in reply['matches']]
        print(f'equal order: {sum(ids(a) == ids(b) for a, b in zip(file, server[:len(QUESTIONS)]))} of {len(QUESTIONS)} questions')
        print(f'equal replies without the keys of the store: {len(calls) - len(different)} of {len(calls)}')
        for title in different:
            print('different: ' + title)
        for title in refused:
            print('refused: ' + title)
        return 1 if different or refused else 0
    finally:
        place.close()


if __name__ == '__main__':
    sys.exit(main())
