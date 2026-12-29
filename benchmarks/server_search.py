"""Compare the replies of an SQLite file with the replies of the same collection on a PostgreSQL server.

  python -B benchmarks/server_search.py [--more N] [--report FILE] [--earlier FILE]
  python -B benchmarks/server_search.py --file FILE --questions FILE --profile NAME [--collection NAME] [--report FILE] [--earlier FILE]

benchmarks/cases/storage/questions.json holds three invented collections (software, mechanical, electrical) and 36 questions, each with
the record that answers it. The script writes a temporary folder only. ENG_SK_TEST_POSTGRES (HOST:PORT) and
ENG_SK_TEST_POSTGRES_PASSWORD_FILE name a disposable server; the script makes one database and two roles there and removes them.
Without these variables it asks the questions to the files only. It reads no live knowledge base and no project setting.

With --file, the script asks the questions of a real knowledge base to its file and to its collection on an existing server. It reads both, and writes a
temporary folder only. --questions is a JSON list, an object of lists or an object with the key questions; each item has question. An item with
expected_source_id and expected_page searches the pages with its query. --profile names a server profile of this user (postgresql.json).

--report writes the result of each question: equal reply, equal order, outcome and seconds of both stores, and the rank of the right record. --earlier
compares with the report of an earlier run and lists each question that got better or worse. A question that got worse, a reply that became incomplete,
and in the invented collections a reply that differs, give exit code 1. A time gives no exit code.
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
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'kb'), str(ROOT / 'tests/software-engineering')]
import postgres_fixture as fixture  # noqa: E402
from run_search_questions import rank_of  # noqa: E402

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
EXACT = {'statement_source', 'passage_source', 'fact_record', 'get', 'media_record', 'discovery_record'}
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
    file, server = plain(file), plain(server)
    return file, same_scores(file, server)


# How much two equal scores can differ. similarity has 6 digits, and numpy and pgvector add the products of two vectors in another order. A server
# refuses a page with the character NUL, so its counts of the pages, and with them the relevance of each page, differ from those of the file.
SCORES = dict(similarity=1.5e-6, relevance=1e-4)


def same_scores(file, server):
    """The reply of the server with the scores of the file where the two differ by less than SCORES."""
    if isinstance(file, dict) and isinstance(server, dict):
        near = lambda key, value: isinstance(value, float) and isinstance(file.get(key), float) and abs(file[key] - value) < SCORES[key]
        return {key: file[key] if key in SCORES and near(key, value) else same_scores(file.get(key), value) for key, value in server.items()}
    if isinstance(file, list) and isinstance(server, list) and len(file) == len(server):
        return [same_scores(*pair) for pair in zip(file, server)]
    return server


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


def real_questions(path):
    """[(title, tool arguments, rank function or None)] of a question file."""
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    value = value.get('questions', value) if isinstance(value, dict) else value
    rows = [row for part in (value.values() if isinstance(value, dict) else [value]) for row in (part if isinstance(part, list) else [part])]
    found = []
    for row in rows:
        if isinstance(row, dict) and 'expected_page' in row:
            found.append((row['query'], dict(term=row['query'], kinds=['discovery'], page_size=20, time_limit=0),
                          lambda reply, row=row: rank_of([match['record'] for match in reply['matches']], row)))
        elif isinstance(row, dict) and isinstance(row.get('question'), str):
            found.append((row['question'], dict(term=row['question'], page_size=20, time_limit=0), None))
    return found


def report_of(titles, calls, ranks, stores):
    """{title: the result of a question}. A further question with the same title gets its number after the title. stores: {name: (replies, seconds)}."""
    report, asked = {}, {}
    for number, (title, (tool, _), rank) in enumerate(zip(titles, calls, ranks)):
        row = {}
        for name, (replies, times) in stores.items():
            reply = replies[number]
            row[name] = dict(outcome='refused' if isinstance(reply, str) else reply.get('outcome', 'complete'), seconds=round(times[number], 4))
            if rank and not isinstance(reply, str):
                row[name]['rank'] = rank(reply)
        if len(stores) == 2:
            one, other = (replies[number] for replies, _ in stores.values())
            pair = compared(tool, one, other)
            ids = [[(match['kind'], match['id'], match.get('revision')) for match in reply['matches']] if isinstance(reply, dict) and 'matches' in reply else reply for reply in pair]
            row.update(equal=pair[0] == pair[1], order=ids[0] == ids[1])
        asked[title] = asked.get(title, 0) + 1
        report[title if asked[title] == 1 else f'{title} ({asked[title]})'] = row
    return report


def changed(before, now):
    """(better, worse): the questions whose result differs from an earlier report, with the values that differ."""
    better, worse = [], []
    for title, row in now.items():
        old = before.get(title)
        if old is None:
            continue
        for name, a, b in ((name, old.get(name), row.get(name)) for name in ('equal', 'order')):
            if None not in (a, b) and a != b:
                (better if b else worse).append(f'{title}: {name} {a}, now {b}')
        for store in ('file', 'server'):
            a, b = old.get(store, {}), row.get(store, {})
            first, second = (value.get('outcome', '').startswith('complete') for value in (a, b))
            if a and b and first != second:
                (better if second else worse).append(f"{title}: {store} {a['outcome']}, now {b['outcome']}")
            if 'rank' in a and 'rank' in b and a['rank'] != b['rank']:
                last = lambda rank: rank or sys.maxsize
                (better if last(b['rank']) < last(a['rank']) else worse).append(f"{title}: {store} rank {a['rank']}, now {b['rank']}")
    return better, worse


def told(args, report):
    """Print the counts of a report, write it, and compare it with the earlier one. True when a question got worse."""
    for name in ('file', 'server'):
        rows = [row[name] for row in report.values() if name in row]
        if not rows:
            continue
        ranks = [row['rank'] for row in rows if 'rank' in row]
        seconds = [row['seconds'] for row in rows]
        print(f'{name}: {len(rows)} questions, {sum(row["outcome"].startswith("complete") for row in rows)} complete; median {statistics.median(seconds) * 1000:.0f} ms, '
              f'longest {max(seconds) * 1000:.0f} ms' + (f'; the right record is first in {ranks.count(1)} of {len(ranks)} questions, in the first 3 in '
                                                         f'{sum(n is not None and n <= 3 for n in ranks)}' if ranks else ''))
    pairs = [row for row in report.values() if 'equal' in row]
    if pairs:
        print(f'equal order: {sum(row["order"] for row in pairs)} of {len(pairs)}; equal replies without the keys of the store: {sum(row["equal"] for row in pairs)}')
    for title, row in report.items():
        if not row.get('equal', True):
            print('different: ' + title + ('' if row['order'] else ' (another order)'))
        for name in ('file', 'server'):
            if row.get(name, {}).get('outcome') == 'refused':
                print(f'refused by {name}: {title}')
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    if not args.earlier:
        return False
    earlier = json.loads(args.earlier.read_text(encoding='utf-8'))
    for name, one, other in (('the earlier report', earlier, report), ('this report', report, earlier)):
        for title in one.keys() - other.keys():
            print(f'only {name} holds the question, so no comparison exists: {title}')
    better, worse = changed(earlier, report)
    for name, rows in (('better', better), ('worse', worse)):
        print(f'{name} than the earlier run: {len(rows)}')
        for row in rows:
            print('  ' + row)
    return bool(worse)


def real(args):
    """The questions of a real knowledge base, to its file and to its collection on an existing server."""
    collection, asked = args.collection or args.file.resolve().parent.name, real_questions(args.questions)
    alias = f'real-{collection}'        # a project catalogue gives no alias of the package again
    settings = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'engineering-skills/postgresql.json'
    with tempfile.TemporaryDirectory() as folder:
        place = Place.__new__(Place)
        place.folder, place.server, place.project = None, None, fixture.Project(folder)
        done = place.project.run('kb/search_index.py', 'build', '--db', str(args.file.resolve()), **DRIVER)
        if done.returncode:
            raise RuntimeError(done.stderr)
        place.project.catalog.write_text(json.dumps({alias: str(args.file.resolve())}))
        place.project.profiles(**json.loads(settings.read_text(encoding='utf-8'))['profiles'])
        calls, stores = [('search_kbs', dict(given, sources=[alias])) for _, given, _ in asked], {}
        for name, route in (('file', dict(route='sqlite')), ('server', dict(route='postgresql', profile=args.profile, collection=collection))):
            place.project.storage(collections={alias: route})
            stores[name] = place.ask(calls)
        for name, (replies, _) in stores.items():
            if args.replies:
                (args.replies / f'{collection}-{name}.json').write_text(json.dumps(replies, ensure_ascii=False), encoding='utf-8')
    return 1 if told(args, report_of([title for title, *_ in asked], calls, [rank for *_, rank in asked], stores)) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--more', type=int, default=0, help='further invented statements and passages of each collection; default 0')
    parser.add_argument('--file', type=Path, help='the file of a real knowledge base')
    parser.add_argument('--questions', type=Path, help='the questions of this knowledge base')
    parser.add_argument('--profile', help='the server profile that reads the collection')
    parser.add_argument('--collection', help='the name of the collection; default: the folder of the file')
    parser.add_argument('--report', type=Path, help='write the result of each question to this file')
    parser.add_argument('--earlier', type=Path, help='compare with this report of an earlier run')
    parser.add_argument('--replies', type=Path, help='with --file: write the replies of both stores to this folder')
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if args.file or args.questions or args.profile:
        if not (args.file and args.questions and args.profile):
            parser.error('--file, --questions and --profile go together')
        return real(args)
    reason = fixture.server_reason()
    place = Place(args.more, server=not reason)
    try:
        further = CALLS + exact_reads(place.files[SE], SE)
        calls = questions() + [(name, given) for _, name, given in further]
        stores = dict(file=place.ask(calls))
        if not reason:
            place.move()
            stores['server'] = place.ask(calls)
        titles = [f'{alias}: {text}' for alias, text, _ in QUESTIONS] + [title for title, *_ in further]
        ranks = [lambda reply, key=key: place_of(reply, key) for *_, key in QUESTIONS] + [None] * len(further)
        report = report_of(titles, calls, ranks, stores)
        worse = told(args, report)
        if reason:
            print('no server: ' + reason)
        return 1 if worse or not all(row.get('equal', True) and 'refused' not in [row.get(name, {}).get('outcome') for name in stores] for row in report.values()) else 0
    finally:
        place.close()


if __name__ == '__main__':
    sys.exit(main())
