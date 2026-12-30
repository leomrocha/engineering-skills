"""Construction suite: new small databases from invented records, seeded faults, refused records, repeats and an interrupted build."""
from contextlib import closing
import json
import random
import shutil
import subprocess
import sys
import time

from harness.benchmark.model import Comparison, Failure, Observation, Variant
from harness.benchmark.suite import ROOT, Suite
from harness.benchmark.suites import _knowledge as kb
from kb.database import open_database

SPACE = 'https://example.invalid/x#'
# Fault: (check of kb/ontology.py, list of that check). The fault always concerns the class or the property number 5.
FAULTS = {'class-without-parent': ('structure', 'class_without_superclass'), 'property-without-domain': ('structure', 'property_without_domain'),
          'property-without-range': ('structure', 'property_without_range'), 'shared-label': ('structure', 'shared_canonical_label'),
          'class-without-definition': ('closure', 'entity_without_definition'), 'class-without-label': ('closure', 'meaning_without_label'),
          'fact-with-unknown-term': ('closure', 'fact_unknown_term'), 'class-cycle': ('structure', '')}


def records(count, fault=''):
    """count classes in a tree, count // 10 properties, a meaning and a label for each class, and the facts between them."""
    from test_reasoner import PASSAGE

    names, links = [f'C{n:05d}' for n in range(count)], [f'p{n:05d}' for n in range(max(6, count // 10))]
    parents = {n: (n - 1) // 3 for n in range(1, count) if not (fault == 'class-without-parent' and n == 5)}
    if fault == 'class-cycle':
        parents[1] = 5
    facts = [('x:C00000', 'rdfs:subClassOf', 'owl:Thing')] + [
        (f'x:{names[n]}', 'rdfs:subClassOf', f'x:{names[parent]}') for n, parent in parents.items()]
    for n, name in enumerate(links):
        if not (fault == 'property-without-domain' and n == 5):
            facts.append((f'x:{name}', 'rdfs:domain', f'x:{names[n % count]}'))
        if not (fault == 'property-without-range' and n == 5):
            facts.append((f'x:{name}', 'rdfs:range', f'x:{names[(n + 1) % count]}'))
    facts += [('x:C00005', 'x:p00001', 'x:Absent')] * (fault == 'fact-with-unknown-term')
    labels = {n: 'part six' if fault == 'shared-label' and n in (5, 6) else f'part {n}' for n in range(count)}
    texts = {n for n in range(count) if not (fault == 'class-without-definition' and n == 5)}
    return dict(
        namespaces={'x': SPACE}, domains=[dict(domain_id='dom:x', label='Invented domain')],
        entities=[dict(entity_id=f'x:{name}', iri=SPACE + name, kind='class') for name in names]
        + [dict(entity_id=f'x:{name}', iri=SPACE + name, kind='object_property') for name in links],
        meanings=[dict(meaning_id=f'mng:{names[n]}', entity_id=f'x:{names[n]}', domain_id='dom:x', definition=f'Invented part with number {n}.',
                       authority='domain_passage', passage_id=PASSAGE) for n in sorted(texts)]
        + [dict(meaning_id=f'mng:{name}', entity_id=f'x:{name}', domain_id='dom:x', definition=f'Invented relation with number {n}.',
                authority='domain_passage', passage_id=PASSAGE) for n, name in enumerate(links)],
        forms=[dict(meaning_id=f'mng:{names[n]}', written_form=labels[n], language='en', form_type='canonical', passage_id=PASSAGE)
               for n in sorted(texts) if not (fault == 'class-without-label' and n == 5)]
        + [dict(meaning_id=f'mng:{name}', written_form=f'relation {n}', language='en', form_type='canonical', passage_id=PASSAGE)
           for n, name in enumerate(links)],
        facts=[dict(triple=list(row), passage_id=PASSAGE) for row in facts])


def wanted_rows(data):
    """Content that the database must hold, from the records alone."""
    return sorted([['entity', row['entity_id'], row['kind']] for row in data['entities']]
                  + [['meaning', row['meaning_id'], row['definition']] for row in data['meanings']]
                  + [['form', row['meaning_id'], row['written_form']] for row in data['forms']]
                  + [['fact', *row['triple']] for row in data['facts']])


def stored_rows(path, recover=False):
    """Content of the database of this attempt. After a stopped process the first reader needs write access: SQLite restores
    the file from its journal."""
    with closing(open_database(path) if recover else kb.readonly(path)) as db:
        return sorted(
            [['entity', *row] for row in db.execute("SELECT entity_id,kind FROM kb_entity WHERE entity_id LIKE 'x:%'")]
            + [['meaning', *row] for row in db.execute("SELECT meaning_id,definition FROM kb_meaning WHERE meaning_id LIKE 'mng:%'")]
            + [['form', *row] for row in db.execute("SELECT meaning_id,written_form FROM kb_meaning_form JOIN kb_lexical_form USING(form_id) "
                                                  "WHERE meaning_id LIKE 'mng:%'")]
            + [['fact', *row] for row in db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='asserted' AND subject LIKE 'x:%'")])


def ancestors(data):
    """Pairs (class, every class above it), from the records alone."""
    parent = {row['triple'][0]: row['triple'][2] for row in data['facts'] if row['triple'][1] == 'rdfs:subClassOf'}
    pairs = set()
    for name in parent:
        above, seen = parent.get(name), set()
        while above and above not in seen:
            seen.add(above)
            if above.startswith('x:'):
                pairs.add((name, above))
            above = parent.get(above)
    return pairs


class Construction(Suite):
    id = 'construction'
    title = 'Construction of a knowledge base'
    question = 'Does a build store each record, refuse a wrong record, report a seeded fault and give the same content again?'
    variants = (Variant('batch', 'One transaction', 'load FILE: all records or none.', dict(mode='batch', order='as given')),
                Variant('per-record', 'Record by record', 'load FILE --per-record: a wrong record goes to a log.', dict(mode='per-record', order='as given')),
                Variant('shuffled', 'Other record order', 'load FILE with each list in a random order.', dict(mode='batch', order='random')))
    comparisons = (
        Comparison('record-by-record-against-one-transaction', 'What does the record mode cost, and does it store the same content?',
                   'batch', 'per-record', ['outcome.correct_answers', 'construction.records_per_second', 'construction.bytes'], ['mode']),
        Comparison('record-order', 'Does the order of the records change the content?', 'batch', 'shuffled',
                   ['outcome.correct_answers', 'construction.records_per_second'], ['order']))
    metrics = (
        kb.metric('construction.absent_rows', 'Absent rows', 'How many input records does the database lack?', 'rows', 'count', 'lower',
                  'input rows that the database does not hold'),
        kb.metric('construction.other_rows', 'Rows without an input record', 'How many stored rows have no input record?', 'rows', 'count',
                  'lower', 'stored rows that the input does not hold'),
        kb.metric('construction.detected_faults', 'Detected faults', 'Does a check name the seeded fault?', 'share (0 to 1)', 'rate', 'higher',
                  'detected faults / seeded faults', 'detected faults', 'seeded faults'),
        kb.metric('construction.false_alarms', 'False alarms', 'How many defects of the clean records does a check report?', 'defects',
                  'count', 'lower', 'reported defects of the clean build'),
        kb.metric('construction.answered_questions', 'Answered questions', 'Does the class tree answer each question about a parent?',
                  'share (0 to 1)', 'rate', 'higher', 'correct pairs / pairs of both sets', 'correct pairs', 'pairs of the known tree or of the result'),
        kb.metric('construction.records_per_second', 'Loaded records', 'How many records does one second load?', 'records/s', 'score', 'higher',
                  'records / seconds of the load process'),
        kb.metric('construction.bytes', 'Database size', 'How large is the database file?', 'bytes', 'size', 'lower', 'size of the file after the load'))
    repetitions = {'standard': 3, 'full': 5}
    warmups = {'standard': 0, 'full': 0}

    def cases(self, profile):
        def add(ident, title, kind, count, expected, reason, profiles=kb.FIXED, **more):
            rows.append(kb.case(ident, title, 'Find a lost record, a false record, a hidden refusal or an undetected fault.',
                                'Build a new database from the records and give its content or its defects.',
                                dict(kind=kind, count=count, **more), expected,
                                'The stored rows equal the input records. A check names the seeded fault and no other entity. A refusal and an '
                                'interruption leave no partial content.', reason, profiles=profiles, size=dict(classes=count), timeout_s=900,
                                task_group=kind))
        rows = []
        add('build-50', 'Build with 50 classes', 'build', 50, dict(complete=True), 'Check of the installation and smallest build.', kb.ALL)
        if profile == 'quick':
            return rows
        add('build-1000', 'Build with 1000 classes', 'build', 1000, dict(complete=True), 'A larger build shows the cost of one record.')
        add('build-10000', 'Build with 10000 classes', 'build', 10000, dict(complete=True), 'A cost that grows faster than the records appears here.', kb.FULL)
        add('repeat-load', 'Second load of the same records', 'repeat', 200, dict(complete=True), 'A repeat must change nothing.')
        add('wrong-record', 'One wrong record among good records', 'refusal', 200, dict(refused=1),
            'One transaction stores nothing. The record mode stores the others and names the wrong one.')
        add('interrupted-build', 'Build process that stops in the middle', 'interruption', 3000, dict(complete=True),
            'A stopped process must leave no partial content, and the next load must complete the build.')
        add('class-tree', 'Questions about the class tree', 'questions', 200, dict(complete=True),
            'The reasoner must answer which classes stand above a class.')
        add('clean', 'Checks of a clean build', 'fault', 60, dict(check='', name=''), 'A check that reports a clean record has no value.')
        for name, (check, item) in FAULTS.items():
            add(f'fault-{name}', f'Seeded fault: {name.replace("-", " ")}', 'fault', 60, dict(check=check, name=item),
                'A build with a known fault measures what the checks find.' + ('' if item else ' The present checks have no list for this fault.'),
                fault=name)
        return rows

    def variants_of(self, case):
        names = {'build': ('batch', 'per-record', 'shuffled'), 'refusal': ('batch', 'per-record')}.get(case.input['kind'], ('batch',))
        return [row for row in self.variants if row.id in names]

    def prepare(self, ctx, case):
        kb.paths()
        from test_reasoner import new_kb

        new_kb(ctx.shared)
        data = records(case.input['count'], case.input.get('fault', ''))
        if case.input['kind'] == 'refusal':
            data['entities'].insert(100, dict(entity_id='x:Wrong', iri=SPACE + 'Wrong', kind='no-such-kind'))
        (ctx.shared / 'records.json').write_text(json.dumps(data), encoding='utf-8')
        for rows in data.values():
            if isinstance(rows, list):
                random.Random(7).shuffle(rows)
        (ctx.shared / 'shuffled.json').write_text(json.dumps(data), encoding='utf-8')

    def run(self, ctx, case, variant, state):
        kind = case.input['kind']
        folder = ctx.folder / f'build-{ctx.phase}'
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        path = folder / 'kb.sqlite3'
        for name in ('kb.sqlite3', 'checks.json'):
            shutil.copyfile(ctx.shared / name, folder / name)      # the empty database of this case
        source, log = ctx.shared / ('shuffled.json' if variant.id == 'shuffled' else 'records.json'), folder / 'errors.log'

        def tool(*args):
            return ctx.launch([sys.executable, '-B', ROOT / 'kb/ontology.py', '--db', path, *args], timeout=600)

        def load():
            with ctx.time('load'):
                started = time.perf_counter()
                done = tool('load', source, *(['--per-record', '--error-log', log] if variant.id == 'per-record' else []))
                return done, time.perf_counter() - started
        killed = None
        if kind == 'interruption':
            process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(path), 'load', str(source)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            journal, end = folder / 'kb.sqlite3-journal', time.monotonic() + 60
            while process.poll() is None and not journal.exists() and time.monotonic() < end:
                time.sleep(0.002)
            process.kill()
            process.wait()
            killed = dict(exit_code=process.returncode, rows=len(stored_rows(path, recover=True)))
        done, seconds = load()
        output = dict(exit_code=done.returncode, message=(done.stderr or '')[-300:].replace(str(ctx.shared), '').replace(str(folder), ''), killed=killed)
        if kind == 'repeat':
            before = stored_rows(path)
            again, _ = load()
            output.update(second_exit_code=again.returncode, second_same=stored_rows(path) == before)
        if kind == 'refusal':
            text = log.read_text(encoding='utf-8') if log.exists() else done.stdout + done.stderr
            output['names_the_record'] = 'x:Wrong' in text or 'no-such-kind' in text
        if kind == 'questions':
            output['reason_exit_code'] = tool('reason').returncode
            with closing(kb.readonly(path)) as db:
                output['pairs'] = [list(row) for row in db.execute(
                    "SELECT subject,object FROM kb_fact WHERE predicate='rdfs:subClassOf' AND subject LIKE 'x:%' AND object LIKE 'x:%' AND subject<>object ORDER BY 1,2")]
        if kind == 'fault':
            output['defects'] = {}
            for check in ('structure', 'closure'):
                with ctx.time('check'):
                    tool(check, '--defects', folder / f'{check}.json')
                lists = json.loads((folder / f'{check}.json').read_text(encoding='utf-8'))['lists']
                output['defects'].update({f'{check}.{name}': rows for name, rows in lists.items() if rows})
        ctx.observe('construction.bytes', path.stat().st_size, method='size of the file')
        count = sum(len(rows) for rows in json.loads(source.read_text(encoding='utf-8')).values())
        ctx.observe('construction.records_per_second', count / seconds, state='computed', method='records / seconds')
        output['rows'] = stored_rows(path)
        return output

    def score(self, ctx, case, variant, output):
        kb.paths()
        kind, data = case.input['kind'], records(case.input['count'], case.input.get('fault', ''))
        wanted, stored = {tuple(row) for row in wanted_rows(data)}, {tuple(row) for row in output['rows']}
        if kind == 'refusal' and variant.id == 'batch':
            return kb.verdict([('content after a refusal', not stored, 0, len(stored)), ('exit code', output['exit_code'] != 0, 'not 0', output['exit_code']),
                               ('message with the wrong record', output['names_the_record'], True, output['message'])],
                              partial=True)
        rows = [Observation('construction.absent_rows', len(wanted - stored)), Observation('construction.other_rows', len(stored - wanted))]
        checks = [('stored rows', stored == wanted, len(wanted), dict(absent=sorted(wanted - stored)[:5], other=sorted(stored - wanted)[:5]))]
        if kind == 'refusal':
            checks.append(('log with the wrong record', output['names_the_record'], True, False))
        else:
            checks.append(('exit code', output['exit_code'] == 0, 0, [output['exit_code'], output['message']]))
        if kind == 'repeat':
            checks += [('second load', output['second_exit_code'] == 0 and output['second_same'], 'same content', output['second_exit_code'])]
        if kind == 'interruption':
            checks += [('content after the stop', output['killed']['rows'] in (0, len(wanted)), [0, len(wanted)], output['killed'])]
        if kind == 'questions':
            known, found = ancestors(data), {tuple(row) for row in output['pairs']}
            rows.append(kb.rate('construction.answered_questions', len(known & found), len(known | found)))
            checks.append(('classes above each class', known == found, sorted(known - found)[:5], sorted(found - known)[:5]))
        if kind != 'fault':
            return kb.verdict(checks, rows)
        defects, name = output['defects'], case.expected['name']
        if not case.input.get('fault'):
            count = sum(map(len, defects.values()))
            rows.append(Observation('construction.false_alarms', count))
            return kb.verdict([*checks, ('defects of a clean build', not count, {}, defects)], rows)
        named = json.dumps(defects.get(f'{case.expected["check"]}.{name}', []) if name else defects)
        found = any(token in named for token in ('x:C00005', 'x:p00005', 'mng:C00005', 'x:Absent', 'part six'))
        rows.append(kb.rate('construction.detected_faults', int(found), 1))
        score = kb.verdict(checks, rows)
        if not found:
            score.passed, score.outcome = False, 'wrong'
            score.failures.append(Failure('missing-evidence', 'No check of the build names the seeded fault.', 'The fault stays in the knowledge base.',
                                          'medium', expected=case.input['fault'], observed=defects))
        return score


SUITES = [Construction()]
