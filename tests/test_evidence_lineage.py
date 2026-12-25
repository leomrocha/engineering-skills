"""Kinds of a statement and the original publication behind it, in the plan, the report and the answer for a goal.

Every record is invented, and every command runs in a fresh process with its own project folder."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb'), str(ROOT / 'tests')]
import lineage
from harness import operations, reporting
from harness.decisions import produce_characteristic_delivery, weigh
from test_consult import rule
from test_consult_fresh import kb, record
from test_ontology import AS_OF


def run(command, folder, text=None):
    env = dict(os.environ, HOME=folder, XDG_STATE_HOME=folder + '/state', XDG_CONFIG_HOME=folder + '/config')
    env.pop('ENGINEERING_SKILLS_BINDING', None)
    done = subprocess.run([sys.executable, '-B', *map(str, command)], cwd=folder, env=env, input=text, capture_output=True,
                          text=True, timeout=90)
    return done


def eng_sk(action, value):
    with tempfile.TemporaryDirectory() as folder:
        done = run([ROOT / 'scripts/eng_sk.py', action], str(Path(folder).resolve()), json.dumps(value))
    if not done.stdout.startswith('{'):
        raise AssertionError(done.stdout + done.stderr)
    return json.loads(done.stdout)


def groups(*sources, links=()):
    return [(row['members'], row['uncertain']) for row in lineage.originals(sources, links)]


def book(title='Seal handbook', issuer='Seal institute', **more):
    return dict(dict(title=title, issuer=issuer), **more)


class OriginalTests(unittest.TestCase):
    def test_records_of_one_publication_form_one_group(self):
        for reason, first, other in (
                ('same record', dict(kb='rig', kind='drawing', id='D-7', revision='R1'), dict(kb='rig', kind='drawing', id='D-7', revision='R2')),
                ('same record', dict(kb='rig', kind='passage', id='p-1', provision_pin=dict(kind='statement', id='s-1')),
                 dict(kb='rig', kind='statement', id='s-1')),
                ('same document_id', dict(document_id='doc:1', title='Old name'), dict(document_id='doc:1', title='New name')),
                ('same sha256', dict(sha256='A' * 64), dict(sha256='a' * 64)),
                ('same title and issuer', book(edition='1'), book('SEAL  Handbook, 2nd edition', 'Seal Institute')),
                ('same title and issuer', book(), book(issuer='Pump press; Seal institute')),
                ('same title and author', dict(title='Seals', author='A. Writer', issuer='X'), dict(title='Seals', author='A. Writer', issuer='Y')),
                ('derived from the same original', dict(id='original'), book('Dichtungen', 'Verlag', derived_from='original')),
                ('derived from the same original', book(), book('Joints', 'Editeur', derived_from=['Seal handbook (first edition)'])),
                ('derived from the same original', dict(id='a', derived_from='Lost report'), dict(id='b', derived_from=['lost report']))):
            for pair in ([first, other], [other, first]):
                with self.subTest(reason=reason, pair=pair):
                    row, = lineage.originals(pair)
                    self.assertEqual((row['members'], row['uncertain'], reason in row['reasons']), ([0, 1], False, True))

    def test_records_without_a_shared_original_stay_separate(self):
        for first, other in ((book(), book(issuer='Pump institute')), (book(), book('Pump handbook')),
                             (dict(kb='a', kind='drawing', id='D-7'), dict(kb='b', kind='drawing', id='D-7')),
                             (dict(digest='a' * 64), dict(digest='a' * 64)), (dict(edition_id='A'), dict(edition_id='A')),
                             (dict(locator='p. 4'), dict(locator='p. 4')), ({}, {}), (None, 'text'), (dict(title=''), dict(title=4)),
                             (dict(id='a', derived_from='x'), dict(id='b', derived_from='y'))):
            with self.subTest(first=first, other=other):
                self.assertEqual(groups(first, other), [([0], False), ([1], False)])

    def test_a_chain_of_links_and_the_order_of_the_records(self):
        one, two, three, alone = book(document_id='d1'), book(sha256='f' * 64), dict(sha256='f' * 64, id='copy'), dict(id='other')
        self.assertEqual(groups(one, alone, two, three), [([0, 2, 3], False), ([1], False)])
        self.assertEqual(groups(three, two, alone, one), [([0, 1, 3], False), ([2], False)])
        self.assertEqual(groups(dict(id='a'), dict(id='b'), links=[(0, 1, 'stated')]), [([0, 1], False)])
        self.assertEqual(groups(), [])

    def test_an_absent_issuer_leaves_the_identity_open_and_counts_once(self):
        for other in (dict(title='Seal handbook'), book(issuer='unknown'), dict(title='Seal handbook', author='A. Writer')):
            self.assertEqual(groups(book(), other), [([0, 1], True)])
        x, y, bare = book(issuer='X'), book(issuer='Y'), dict(title='Seal handbook')
        for order in ((x, y, bare), (bare, x, y), (x, bare, y)):  # the bare record joins no two different publications
            self.assertEqual(len(lineage.originals(order)), 2)

    def test_a_record_with_two_originals_joins_no_two_originals(self):
        a, b, review = dict(id='a'), dict(id='b'), dict(id='review', derived_from=['a', 'b'])
        for order in ((a, b, review), (review, a, b), (b, review, a)):
            self.assertEqual(len(lineage.originals(order)), 2)

    def test_edition_marks_of_a_title(self):
        for title in ('Seal handbook (Second Edition)', 'Seal handbook, 2nd ed.', 'Seal handbook Rev. B', 'Seal handbook version 4.0',
                      'Seal handbook - revised edition', 'Seal handbook (2nd ed., 2019)', 'Seal handbook, 2nd Edn',
                      'Seal handbook (2019 edition)', 'Seal handbook, 2nd revised edition', 'Seal handbook 2/e',
                      'Seal handbook, edition II', 'Seal handbook, twenty-first edition', 'Seal handbook, 2. Auflage',
                      'Seal handbook, 2., überarbeitete und erweiterte Auflage', 'Seal handbook, 2e édition',
                      'Seal handbook (2ª edición)', 'Seal handbook, seconda edizione', 'Seal handbook, 2-е издание',
                      'Seal handbook 第2版', 'Seal handbook（第二版）'):
            self.assertEqual(lineage.title_key(title, exact=True), 'seal handbook', title)
            self.assertEqual(groups(book(), book(title)), [([0, 1], False)], title)
        for title in ('Critical editions', 'Version 4.0', 'Henry V', 'Vitamin C', 'Annual report 2019'):
            self.assertEqual(lineage.title_key(title), title.casefold())
        self.assertEqual(lineage.title_key('ISO 9001:2015'), 'iso 9001')
        for one, other in (('Tolerances, part 1, 2nd edition', 'Tolerances, part 2, 2nd edition'),
                           ('Tolerances, part 1. Revised edition', 'Tolerances, part 2. Revised edition'),
                           ('Steel, volume 1 student edition', 'Steel, volume 2 student edition')):
            self.assertEqual(len(groups(book(one), book(other))), 2)

    def test_an_end_that_can_be_a_part_of_the_name_counts_once_and_stays_open(self):
        for one, other in (('Repair of the V6', 'Repair of the V8'), ('Seal handbook', 'Seal handbook v2'),
                           ('Seal handbook', 'Seal handbook (2024)'), ('IEEE 802.3-2018', 'IEEE 802.3-2022'),
                           ('Seal handbook', 'Seal handbook, student edition'), ('Seal handbook', 'Seal handbook, issue 4')):
            for pair in ((one, other), (other, one)):
                self.assertEqual(groups(*map(book, pair)), [([0, 1], True)], pair)
            self.assertEqual(groups(book(one), book('Joints', 'Press', derived_from=other)), [([0, 1], True)])
        self.assertEqual(groups(book('Repair of the V6'), book('Repair of the V6')), [([0, 1], False)])

    def test_one_title_with_another_identity_counts_once_and_stays_open(self):
        for one, other in ((dict(document_id='REG-317'), dict(document_id='TIM-555')), (dict(edition='run 9'), dict(edition='run 10')),
                           (dict(kind='datasheet', id='REG-317'), dict(kind='datasheet', id='TIM-555'))):
            for pair in ((one, other), (other, one)):
                self.assertEqual(groups(*(book(**fields) for fields in pair)), [([0, 1], True)], pair)
        one, other = dict(document_id='d1', sha256='f' * 64), dict(document_id='d2', sha256='F' * 64)
        self.assertEqual(groups(book(**one), book(**other)), [([0, 1], False)])  # the same file ends the doubt
        for order in ((one, {}, dict(document_id='d3')), ({}, one, dict(document_id='d3')), (one, dict(document_id='d3'), {})):
            self.assertEqual(groups(*(book(**fields) for fields in order)), [([0, 1, 2], True)])
        for one, other in ((dict(id='b1', edition='1'), dict(id='b2', edition='2')), (dict(kind='passage', id='p1'), dict(kind='passage', id='p2'))):
            self.assertEqual(groups(book(**one), book(**other)), [([0, 1], False)])

    def test_a_long_title_takes_no_long_time(self):
        started = time.process_time()
        for title in ('a' + '(' * 50000 + 'x', 'a ' * 50000 + '(2nd ed', 'a' + ' ' + '1' * 50000):
            lineage.title_key(title)
        self.assertLess(time.process_time() - started, 2)
        self.assertEqual(lineage.title_key('long ' * 5000 + 'title, 2nd edition'), 'long ' * 5000 + 'title')

    def test_kinds(self):
        for text, name in (('Owner-decision', 'owner_decision'), ('owner decision', 'owner_decision'), ('source-claim', 'source'),
                           ('MEASUREMENT', 'measurement'), ('estimate', None), (None, None), (['effect'], None)):
            self.assertEqual(lineage.kind(text), name)
        self.assertLess(lineage.NO_SOURCE, lineage.KINDS.keys())


class PlanTests(unittest.TestCase):
    def support(self, *claims, **fields):
        question = dict(id='seal', question_type='value', options=[dict(id='a', statement='4 bar')], claims=[
            dict(dict(id=f'c{i}', option_id='a', side='for', evidence_id=f'e{i}', text='4 bar'), **claim) for i, claim in enumerate(claims, 1)], **fields)
        return weigh(question)['support'][0]

    def test_command_counts_editions_once_and_an_assumption_never(self):
        question = dict(id='seal', question_type='value', options=[dict(id='a', statement='4 bar'), dict(id='b', statement='6 bar')], claims=[
            dict(id='c1', option_id='a', side='for', evidence_id='hb-1', text='4 bar', origin='quotation', source=book(edition='1', locator='Table 3')),
            dict(id='c2', option_id='a', side='for', evidence_id='hb-2', text='4 bar', origin='quotation', source=book(edition='2', locator='Table 4')),
            dict(id='c3', option_id='a', side='for', evidence_id='rig', text='4 bar', origin='measurement'),
            dict(id='c4', option_id='b', side='for', evidence_id='guess', text='6 bar', origin='assumption')])
        first, other = eng_sk('plan', dict(question=question))['weighing']['support']
        self.assertEqual((first['independent_sources'], other['independent_sources']), (2, 0))
        self.assertEqual(first['kinds'], dict(quotation=['c1', 'c2'], measurement=['c3']))
        self.assertEqual(first['repeated'], [dict(evidence_ids=['hb-1', 'hb-2'], reasons=['same title and issuer'], uncertain=False)])
        self.assertEqual((first['lineage_unknown'], other['kinds'], other['lineage_unknown']), (['rig'], dict(assumption=['c4']), []))

    def test_claims_without_the_new_fields_count_by_evidence(self):
        row = self.support({}, {}, dict(evidence_id='e1'))
        self.assertEqual((row['independent_sources'], row['kinds'], row['repeated'], row['lineage_unknown']),
                         (2, dict(unstated=['c1', 'c2', 'c3']), [], ['e1', 'e2']))

    def test_one_evidence_id_is_one_source_with_two_publications(self):
        self.assertEqual(self.support(dict(evidence_id='x', source=book()), dict(evidence_id='x', source=book('Pump study')))['independent_sources'], 1)

    def test_each_kind_that_is_no_source_counts_zero(self):
        for origin in sorted(lineage.NO_SOURCE):
            self.assertEqual(self.support(dict(origin=origin, source=book()))['independent_sources'], 0, origin)
        for origin in ('observation', 'measurement', 'effect', 'source', 'quotation', 'paraphrase', 'translation', 'site log'):
            row = self.support(dict(origin=origin))
            self.assertEqual((row['independent_sources'], row['kinds']), (1, {origin: ['c1']}))

    def test_an_assumed_reason_selects_no_cause(self):
        question = dict(question_type='cause', options=[dict(id='wear', statement='The seal is worn')])
        claim = dict(id='c', option_id='wear', side='for', evidence_id='e', text='worn')
        for origin, selected in (('assumption', None), ('inference', None), ('observation', 'wear')):
            self.assertEqual(weigh(dict(question, claims=[dict(claim, origin=origin)]))['recommendation']['option_id'], selected)

    def test_command_accepts_a_source_and_an_origin_in_another_form(self):
        forms = [dict(source='Seal handbook, Table 3'), dict(source=['Seal handbook']), dict(origin=['log']), dict(origin=' ')]
        claims = [dict(dict(id=f'c{i}', option_id='a', side='for', evidence_id=f'e{i}', text='4 bar'), **form) for i, form in enumerate(forms, 1)]
        reply = eng_sk('plan', dict(question=dict(id='seal', question_type='value', options=[dict(id='a', statement='4 bar')], claims=claims)))
        row, = reply['weighing']['support']
        self.assertEqual(reply['question']['claims'], claims)
        self.assertEqual((row['independent_sources'], row['lineage_unknown']), (4, ['e1', 'e2', 'e3', 'e4']))
        self.assertEqual((row['kinds'], row['kind_unknown']), ({'unstated': ['c1', 'c2', 'c4'], '["log"]': ['c3']}, ['c3']))

    def test_an_unknown_kind_counts_and_has_a_notice(self):
        row = self.support(dict(origin='assumed'), dict(origin='hypothèse'), dict(origin='measurement'), {})
        self.assertEqual((row['independent_sources'], row['kind_unknown']), (4, ['c1', 'c2']))


class ReportTests(unittest.TestCase):
    ROW = dict(id='f1', subject='Seal', function='Hold pressure.', scope='installed pump', scope_role='target', verdict='UNKNOWN',
               evidence_status='incomplete', action='Measure the pressure.', identity='seal-1', conditions='oil, 60 C')

    def markdown(self, *evidence, **fields):
        rows = [dict(dict(source='S1', title='Pump study', locator='p. 4', revision='1', claim='It leaks'), **item) for item in evidence]
        return reporting.report(dict(request_id='r', original_request='Report the seal.', sections=[],
                                     delivery=[dict(self.ROW, evidence=rows, **fields)]))['markdown']

    def test_command_reports_one_original_for_two_revisions(self):
        pins = [dict(kb='rig', kind='drawing', id='D-7', revision=r, edition_id='D-7-' + r, locator='Detail 2') for r in ('R1', 'R2')]
        pins.append(dict(pins[0], id='D-9'))
        reply = eng_sk('report', dict(
            request_id='r1', original_request='Which clearance applies?', sections=[],
            questions=[dict(id='Q1', question='Which clearance applies?', evidence_requirement='e1')],
            required_evidence=[dict(id='e1', status='PASS', provisions=[dict(claim='3 mm', pin=pin) for pin in pins])]))
        row, = reply['question_results']
        self.assertEqual((row['corroboration'], len(row['supporting_pins'])), (2, 3))
        self.assertEqual(row['repeated_sources'], [dict(pins=[0, 1], reasons=['same record'], uncertain=False)])

    def test_pins_without_a_publication_have_a_notice(self):
        def result(*publications):
            rows = [dict(claim='3 mm', pin=dict(kb='rig', kind='statement', id=f's-{i}', edition_id=f'ed-{i}', locator='Table 3'), **more)
                    for i, more in enumerate(publications)]
            (row,), _ = reporting.answers_from_evidence([dict(id='q', question='Which gap?', evidence_requirement='e')],
                                                        [dict(id='e', status='PASS', provisions=rows)])
            return row['corroboration'], row.get('lineage_unknown'), [group['pins'] for group in row.get('repeated_sources', [])]
        handbook = dict(publication=dict(book(), document_id='doc:1'))
        self.assertEqual(result({}, {}), (2, [0, 1], []))
        self.assertEqual(result(handbook, {}), (2, [1], []))
        self.assertEqual(result(handbook, handbook), (1, None, [[0, 1]]))
        self.assertEqual(result(handbook, dict(publication=dict(book('Pump study'), document_id='doc:2'))), (2, None, []))

    def test_two_editions_that_the_harness_reads_are_one_source(self):
        records = {ident: dict(statement_id=ident, edition_id=edition, locator='Table 3', statement_text='The gap is 3 mm.',
                               status='active', document_id=document, title=title, issuer='Seal institute')
                   for ident, edition, document, title in (('s-1', 'ed-1', 'doc:1', 'Seal handbook'), ('s-2', 'ed-2', 'doc:1', 'Seal handbook'),
                                                           ('s-3', 'ed-3', 'doc:2', 'Pump study'))}

        def read(ident):
            return dict(operations.read_provision(
                lambda _, tool, args: dict(kb='rig', source_revision='r1', result=records[args['id']]),
                dict(kb='rig', kind='statement', id=ident, revision='r1', source_revision='r1'), dict(kb='rig', kind='statement'), 'r1'),
                claim='3 mm')

        def count(*idents):
            (row,), _ = reporting.answers_from_evidence([dict(id='q', question='Which gap?', evidence_requirement='e')],
                                                        [dict(id='e', status='PASS', provisions=[read(ident) for ident in idents])])
            return row['corroboration'], 'lineage_unknown' in row
        self.assertEqual(count('s-1', 's-2'), (1, False))
        self.assertEqual(count('s-1', 's-2', 's-3'), (2, False))
        self.assertNotIn('publication', read('s-1')['pin'])

    def test_numeric_comparison_reads_the_publication_of_a_pin(self):
        def compare(*publications):
            return reporting.compare_investigation_claims([dict(
                id=f'c{i}', value=3, unit='mm', quantity='gap', applicability=dict(scope='s', conditions='c'),
                source=dict(kb='rig', kind='statement', id=f's{i}', revision='1', locator='p. 1', **more))
                for i, more in enumerate(publications)])['disposition']
        row = compare({}, {})
        self.assertEqual((row['independent_source_count'], row['lineage_unknown']), (2, ['c0', 'c1']))
        row = compare(*[dict(publication=dict(document_id='doc:1'))] * 2)
        self.assertEqual((row['independent_source_count'], 'lineage_unknown' in row), (1, False))

    def test_numeric_comparison_counts_originals(self):
        def compare(*sources):
            return reporting.compare_investigation_claims([dict(
                id=f'c{i}', value=3, unit='mm', quantity='gap', applicability=dict(scope='s', conditions='c'),
                source=dict(dict(kind='book', id=f'b{i}', revision='1', locator='p. 1'), **source)) for i, source in enumerate(sources)])['disposition']
        self.assertEqual(compare(book(), book(issuer='Other'))['independent_source_count'], 2)
        self.assertNotIn('repeated_sources', compare(dict(id='x'), dict(id='x')))
        row = compare(book(), book(edition='2'), {})
        self.assertEqual((row['independent_source_count'], row['repeated_sources']),
                         (2, [dict(claim_ids=['c0', 'c1'], reasons=['same title and issuer'], uncertain=False)]))
        self.assertTrue(compare(book(), dict(title='Seal handbook'))['repeated_sources'][0]['uncertain'])

    def test_command_labels_each_kind(self):
        names = [*lineage.KINDS, 'estimate']
        rows = [dict(source='S1', title='Pump study', locator='p. 4', revision='1', claim='text ' + name, origin=name) for name in names]
        text = eng_sk('report', dict(request_id='r2', original_request='Report the seal.', sections=[],
                                     delivery=[dict(self.ROW, evidence=rows)]))['markdown']
        for name, label in {**lineage.KINDS, 'estimate': 'Unclassified (estimate)'}.items():
            claim = '“text quotation”' if name == 'quotation' else 'text ' + name
            self.assertIn(f'**{label}.** {claim}.', text)

    def test_labels_without_an_origin_stay(self):
        for fields, label in (({}, 'Origin not stated'), (dict(use='comparison'), 'Origin not stated'), (dict(use='method_only'), 'Method only'),
                              (dict(use='method_only', origin='owner-decision'), 'Owner decision for method only')):
            self.assertIn(f'**{label}.** It leaks.', self.markdown(fields))

    def test_wording_and_scope_of_a_statement_stay_visible(self):
        text = self.markdown(dict(origin='paraphrase', quotation='Leakage past 4 bar.', applicability=dict(scope='bench rig', conditions='Oil,  60 C')))
        self.assertIn('It leaks. Original wording: “Leakage past 4 bar.” Scope of this statement: bench rig. [Pump', text)
        self.assertNotIn('Conditions of this statement', text)
        text = self.markdown(dict(quotation='It leaks', applicability=dict(scope='installed pump', conditions=dict(fluid='water'))))
        self.assertNotIn('Original wording', text)
        self.assertIn('Conditions of this statement: fluid: water.', text)

    def test_a_repeated_finding_text_keeps_its_scope(self):
        plain, scoped = (self.markdown(item, observation='It leaks') for item in ({}, dict(applicability=dict(scope='bench rig'))))
        self.assertNotIn('**Origin not stated.**', plain)
        self.assertIn('**Origin not stated.** It leaks. Scope of this statement: bench rig.', scoped)

    def test_bibliography_names_an_earlier_entry_with_the_same_original(self):
        def sources(*items):
            rows = [dict(self.ROW, evidence=[dict(dict(locator='p. 4', claim='It leaks'), **item) for item in items])]
            return reporting._bibliography(rows, [])
        self.assertIn('Same original as source 1.', sources(dict(book(edition='1'), source='S1'), dict(book(edition='2'), source='S2')))
        self.assertIn('Possibly the same original as source 1.', sources(dict(book(), source='S1'), dict(source='S2', title='Seal handbook')))
        self.assertIn('Same original as source 1.', sources(dict(source='rig:drawing:D-7', revision='R1'), dict(source='rig:drawing:D-7', revision='R2')))
        for other in (dict(book('Pump study'), source='S2'), dict(book('Pump study'), source='S1')):
            self.assertNotIn('original as source', sources(dict(book(), source='S1'), other))

    def test_rationale_has_its_label(self):
        text = self.markdown({}, technique='Lap the face', rationale='The face is scored')
        self.assertIn('Lap the face.\n\n**Rationale.** The face is scored.', text)

    def test_the_producer_keeps_issuer_wording_and_origin_of_the_document(self):
        claim = dict(id='c1', value=3, unit='mm', quantity='gap', applicability=dict(scope='s', conditions='c'), quotation='3 mm +0/-0',
                     origin='quotation', source=dict(book(), kb='rig', kind='book', id='b1', revision='1', locator='p. 1',
                                                     document_id='doc:1', derived_from='doc:0'))
        row = {key: value for key, value in self.ROW.items() if key != 'evidence'}
        item, = produce_characteristic_delivery(dict(claims=[claim]), dict(characteristics=[dict(row, claim_ids=['c1'])]))[0]['evidence']
        self.assertEqual([item[key] for key in ('issuer', 'quotation', 'document_id', 'derived_from')],
                         ['Seal institute', '3 mm +0/-0', 'doc:1', 'doc:0'])

    def test_typed_views_accept_each_kind(self):
        for name in ('assumption', 'inference', 'rationale', 'recommendation', 'effect'):
            self.assertIn(name, reporting.COMMON_FIELDS['claim_type'])


class AnswerTests(unittest.TestCase):
    GOAL = ['ex:p', 'ex:needs', 'ex:Repair']

    def answer(self, *options, titles=('Seal handbook', 'Seal handbook'), successor=False, goal=None):
        """The reply of ontology.py for a fact of the document 1 and a rule of the document 2."""
        db = kb([record('ex:p', 'ex:shows', 'ex:Leak')], [rule('leak', [['?x', 'ex:shows', 'ex:Leak'], ['?x', 'ex:has', 'ex:Seal']],
                                                              ['?x', 'ex:needs', 'ex:Repair'])], run=False)
        db.execute('PRAGMA foreign_keys=OFF')
        for n, title in enumerate(titles, 1):
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES(?,'Seal institute',?)", (f'doc:{n}', title))
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,'manual','https://example.org')",
                       (f'ed:{n}', f'doc:{n}', str(n)))
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,'Chapter 3')", (f'sec:{n}', f'ed:{n}'))
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator,summary) VALUES(?,?,?,'Table 3','Leak table')",
                       (f'psg:{n}', f'sec:{n}', 'st:1' if n == 1 else None))
        db.execute("""INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition)
                      VALUES('st:1','sec:1','reported_result','The seal leaks above 4 bar','bench rig','water only','active','manual')""")
        if successor:
            db.execute("INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES('ed:1','ed:2')")
        db.execute("UPDATE kb_fact SET passage_id='psg:1' WHERE predicate='ex:shows'")
        db.execute("UPDATE kb_inference_rule SET passage_id='psg:2' WHERE rule_id='kb:leak'")
        db.commit()
        with tempfile.TemporaryDirectory() as folder:
            path, case = Path(folder) / 'case.sqlite3', Path(folder) / 'case.json'
            db.execute('VACUUM INTO ?', (str(path),))
            case.write_text(json.dumps([dict(id='o1', triple=['ex:p', 'ex:has', 'ex:Seal'], origin='inspection', evidence_id='i-1')]))
            done = run([ROOT / 'kb/ontology.py', '--db', path, '--as-of', AS_OF, 'answer', *(goal or self.GOAL), '--observations', case, *options], folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_each_passage_names_its_publication_statement_and_scope(self):
        reply = self.answer()
        self.assertEqual(reply['sources'], {
            'psg:1': dict(title='Seal handbook', issuer='Seal institute', edition='1', edition_id='ed:1', document_id='doc:1',
                          locator='Table 3', section_locator='Chapter 3', statement='The seal leaks above 4 bar',
                          statement_kind='reported_result', scope='bench rig', limits='water only', summary='Leak table'),
            'psg:2': dict(title='Seal handbook', issuer='Seal institute', edition='2', edition_id='ed:2', document_id='doc:2',
                          locator='Table 3', section_locator='Chapter 3', summary='Leak table')})
        self.assertEqual((reply['status'], reply['source_documents'], reply['original_documents']), ('holds', 2, 1))
        seen, = [row['observed'] for row in reply['facts'].values() if 'observed' in row]
        self.assertEqual(seen, [dict(id='o1', origin='inspection', evidence_id='i-1')])

    def test_two_publications_count_twice_and_a_successor_edition_once(self):
        titles = ('Seal handbook', 'Guide to joints')
        self.assertEqual(self.answer(titles=titles)['original_documents'], 2)
        self.assertEqual(self.answer(titles=titles, successor=True)['original_documents'], 1)

    def test_a_goal_that_does_not_hold_names_the_publication_of_its_rule(self):
        reply = self.answer(goal=['ex:q', 'ex:needs', 'ex:Repair'])
        self.assertEqual((reply['status'], reply['original_documents'], reply['source_documents']), ('does_not_hold', 0, 0))
        self.assertEqual({row['passage_id'] for row in reply['why_not']}, {'psg:2'})
        self.assertEqual(reply['sources']['psg:2']['title'], 'Seal handbook')

    def test_the_text_form_names_the_publication(self):
        self.assertIn('  source psg:1: Seal handbook, edition: 1, Chapter 3, Table 3', self.answer('--text')['text'].splitlines())


if __name__ == '__main__':
    unittest.main()
