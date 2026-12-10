"""Tests of kb/build.py on a temporary folder with one HTML, one Markdown and one Turtle file, and with one PDF."""
from contextlib import closing
from datetime import date
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import ontology  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_extract import make_pdf  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures'
TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
          '@prefix ex: <http://c.example/> .\n<http://c.example/onto> a owl:Ontology .\n'
          'ex:Pump a owl:Class ; rdfs:label "pump" ; rdfs:comment "A machine that moves a fluid." .\nex:Valve a owl:Class ; rdfs:subClassOf ex:Pump .\n')


def make_sources(base):
    src = Path(base) / 'src'
    src.mkdir()
    (src / 'a.html').write_bytes((FIXTURES / 'extract_fixture.html').read_bytes())
    (src / 'b.md').write_text('# Head\n\nBody text.\n\n## Part\n\nMore text.\n', encoding='utf-8')
    (src / 'c.ttl').write_text(TURTLE, encoding='utf-8')
    listing = Path(base) / 'sources.jsonl'
    acquire.write_source_list(listing, [dict(id='a', path='src/a.html'), dict(id='b', path='src/b.md'),
                                        dict(id='c', path='src/c.ttl')])
    return listing


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.listing = make_sources(self.tmp)
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
        # The checks of the agent steps read the as-of date from the key as_of of the checks.json of the KB folder.
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}))
        self.out = self.tmp / 'out'

    def build(self):
        return build.build(self.db, self.listing, self.out, 3)

    def write_marker(self, step, open_work=None):
        """Write the marker file of step. open_work None: one entry with a reason for each row of the check lists of
        the step (build.check_lists)."""
        if open_work is None:
            open_work = [{'check': qualified.split('.', 1)[1], 'item': build.item_key(qualified.split('.', 1)[1], row),
                          'reason': 'no source passage states the missing part'}
                         for qualified, rows in build.check_lists(self.db, step)['lists'].items() for row in rows]
        (self.out / 'agent-done').mkdir(exist_ok=True)
        (self.out / 'agent-done' / f'{step}.json').write_text(json.dumps({'step': step, 'open_work': open_work}))

    def test_stops_at_the_first_agent_step(self):
        state = self.build()
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery',
                                             'pdf-assemble', 'spans', 'load', 'rdfimport'])
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['next']['inputs']['max_ocr_agents'], 3)
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['next']['step'], 'terms')
        self.assertEqual(state['records']['plan'], {'sequences': {}})
        self.assertEqual(state['short_pdf_pages'], 4)
        self.assertEqual(state['records']['rdfimport'], {'files': ['c']})
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertGreater(db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0], 0)
            self.assertGreater(db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 0)

    def test_second_run_repeats_no_finished_step(self):
        self.build()
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.write_marker('terms')
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        for step in ('meanings', 'facts', 'checks'):
            self.write_marker(step)
            state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertNotIn('next', state)

    def test_each_agent_stop_holds_the_prompt_file_of_its_step(self):
        self.build()
        for step in ('terms', 'meanings', 'facts', 'checks'):
            state = self.build()
            self.assertEqual(state['next']['step'], step)
            self.assertEqual(state['next']['inputs']['prompt'], f'skills/knowledge-curation/agents/{step}.md')
            self.write_marker(step)
        self.assertEqual(self.build()['status'], 'complete')

    def counts(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
                    for t in ('kb_entity', 'kb_meaning', 'kb_fact', 'src_source_passage')}

    def test_build_rejects_a_marker_with_unresolved_items(self):
        self.build()
        before = self.counts()
        self.write_marker('terms', [])
        state = self.build()
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertNotIn('terms', state['finished'])
        self.assertFalse((self.out / 'agent-done' / 'terms.json').exists())
        rejected = self.out / 'agent-done' / 'terms.rejected-1.json'
        self.assertEqual(json.loads(rejected.read_text())['step'], 'terms')
        remaining = state['next']['inputs']['remaining']
        self.assertEqual(remaining['counts'], {'coverage.document_without_recognition': 3,
                                               'coverage.document_without_term_run': 3})
        self.assertEqual(remaining['rejected_marker'], str(rejected))
        result = json.loads(Path(remaining['file']).read_text())
        self.assertFalse(result['accepted'])
        self.assertEqual(sorted(r[0] for r in result['remaining']['coverage.document_without_term_run']),
                         ['doc:a', 'doc:b', 'doc:c'])
        self.assertEqual(sorted(result['remaining_items']['coverage.document_without_term_run']),
                         [['doc:a'], ['doc:b'], ['doc:c']])
        self.assertEqual(self.counts(), before)
        state = self.build()
        self.assertEqual(state['next']['inputs']['remaining']['file'], remaining['file'])
        self.assertEqual(len(state['step_checks']['terms']), 1)

    def test_entry_without_reason_or_passages_covers_no_item(self):
        self.build()
        self.write_marker('terms', [{'check': name, 'item': document}
                                    for name in ('document_without_recognition', 'document_without_term_run')
                                    for document in ('doc:a', 'doc:b', 'doc:c')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['next']['inputs']['remaining']['counts'],
                         {'coverage.document_without_recognition': 3, 'coverage.document_without_term_run': 3})

    def test_entry_for_one_document_leaves_the_other_documents(self):
        self.build()
        self.write_marker('terms', [{'check': 'coverage', 'item': 'doc:a', 'reason': 'no text'}])
        state = self.build()
        self.assertEqual(state['next']['inputs']['remaining']['counts'],
                         {'coverage.document_without_recognition': 2, 'coverage.document_without_term_run': 2})

    def test_restart_then_entries_with_passages_read_accept_the_step(self):
        self.build()
        self.write_marker('terms', [])
        self.assertEqual(self.build()['next']['step'], 'terms')
        self.write_marker('terms', [{'check': name, 'item': document, 'passages': ['psg-1']}
                                    for name in ('document_without_recognition', 'document_without_term_run')
                                    for document in ('doc:a', 'doc:b', 'doc:c')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertNotIn('remaining', state['next']['inputs'])
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        [first, second] = state['step_checks']['terms']
        self.assertEqual((first['accepted'], second['accepted'], second['attempt']), (False, True, 2))
        self.assertEqual(state['records']['terms']['checks'], second['file'])
        self.assertEqual(state['records']['terms']['counts']['coverage.document_without_term_run'], 3)
        self.assertTrue((self.out / 'agent-done' / 'terms.json').is_file())
        self.assertTrue((self.out / 'agent-done' / 'terms.rejected-1.json').is_file())

    def test_build_rejects_a_marker_that_is_no_json(self):
        self.build()
        (self.out / 'agent-done').mkdir()
        (self.out / 'agent-done' / 'terms.json').write_text('not json')
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual((self.out / 'agent-done' / 'terms.rejected-1.json').read_text(), 'not json')

    def test_item_of_a_list_with_a_key_of_two_cells(self):
        checked = {'lists': {'closure.untriaged_candidate': [['doc:a', 'pump', 'pattern', 4, None],
                                                             ['doc:a', 'valve', 'pattern', 2, None]]}}
        marker = {'open_work': [{'check': 'untriaged_candidate', 'item': ['doc:a', 'pump'], 'reason': 'r'},
                                {'check': 'untriaged_candidate', 'item': 'doc:a', 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker),
                         {'closure.untriaged_candidate': [['doc:a', 'valve', 'pattern', 2, None]]})

    def test_entries_that_copy_the_list_name_and_item_keys_of_the_result_file_accept_the_step(self):
        self.build()
        self.write_marker('terms', [])
        result = json.loads(Path(self.build()['next']['inputs']['remaining']['file']).read_text())
        self.write_marker('terms', [{'check': qualified, 'item': key, 'reason': 'no source passage names a term'}
                                    for qualified, keys in result['remaining_items'].items() for key in keys])
        self.assertEqual(self.build()['next']['step'], 'meanings')

    def test_entry_with_the_full_row_covers_the_row(self):
        checked = {'lists': {'closure.untriaged_candidate': [['doc:a', 'pump', 'pattern', 4, None]]}}
        marker = {'open_work': [{'check': 'closure.untriaged_candidate',
                                 'item': ['doc:a', 'pump', 'pattern', 4, None], 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker), {})

    def test_entry_for_one_edition_leaves_the_other_edition(self):
        checked = {'lists': {'coverage.document_without_extraction': [['doc:a', 'ed:a1', 3], ['doc:a', 'ed:a2', 2]],
                             'structure.rule_filter_warning': [['rule:r', 1, 'w1'], ['rule:r', 1, 'w2']]}}
        marker = {'open_work': [{'check': 'coverage', 'item': ['doc:a', 'ed:a1'], 'reason': 'r'},
                                {'check': 'coverage', 'item': 'doc:a', 'reason': 'r'},
                                {'check': 'rule_filter_warning', 'item': ['rule:r', '1', 'w1'], 'reason': 'r'},
                                {'check': 'rule_filter_warning', 'item': 'rule:r', 'reason': 'r'}]}
        self.assertEqual(build.remaining_items(checked, marker),
                         {'coverage.document_without_extraction': [['doc:a', 'ed:a2', 2]],
                          'structure.rule_filter_warning': [['rule:r', 1, 'w2']]})

    def test_check_without_the_key_as_of_stops_and_keeps_the_marker(self):
        self.build()
        self.write_marker('terms', [])
        (self.tmp / 'checks.json').write_text(json.dumps({'declaration': []}))
        with self.assertRaisesRegex(ValueError, 'no key as_of'):
            self.build()
        (self.tmp / 'checks.json').unlink()
        with self.assertRaisesRegex(ValueError, 'no as-of date'):
            self.build()
        self.assertTrue((self.out / 'agent-done' / 'terms.json').is_file())
        self.assertFalse((self.out / 'agent-checks').exists())

    def add_decisions(self, kb_rules=False):
        """Four form decisions of doc:a: one rule decision (http) and three other decisions (head, pump, valve). The
        candidate of pump has noise null and method statistical. kb_rules False: rule noise-url (test noise url) of
        the rule file of the test replaces kb/triage_rules.json (triage.RULES_FILE). kb_rules True: rule kb-http (test
        prefix http) is in the file triage_rules.json in the folder of the database, and the generic rule file of the
        test holds only rule ident (test noise identifier_part), which matches no candidate."""
        rule = {'triage_rule_id': 'noise-url', 'test': {'noise': ['url']}, 'decision': 'not_a_term',
                'reason': 'URL part'}
        generic = self.tmp / 'rules.json'
        if kb_rules:
            rule = dict(rule, triage_rule_id='kb-http', test={'prefix': ['http']})
            (self.tmp / 'triage_rules.json').write_text(json.dumps({'rules': [rule]}))
            generic.write_text(json.dumps({'rules': [{'triage_rule_id': 'ident',
                                                      'test': {'noise': ['identifier_part']},
                                                      'decision': 'not_a_term', 'reason': 'identifier part'}]}))
        else:
            generic.write_text(json.dumps({'rules': [rule]}))
        patcher = mock.patch.object(build.triage, 'RULES_FILE', generic)
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, {
                'candidates': [{'document_id': 'doc:a', 'term': 'http', 'language': 'en', 'method': 'statistical',
                                'count': 5, 'noise': 'url'},
                               {'document_id': 'doc:a', 'term': 'pump', 'language': 'en', 'method': 'statistical',
                                'count': 4, 'noise': None}],
                'decisions': [{'written_form': 'http', 'language': 'en', 'document_id': 'doc:a',
                               'decision': 'not_a_term', 'reason': f"triage rule {rule['triage_rule_id']}: URL part"}]
                             + [{'written_form': form, 'language': 'en', 'document_id': 'doc:a',
                                 'decision': 'not_a_term', 'reason': 'the span of a states no definition'}
                                for form in ('head', 'pump', 'valve')]})

    def review_output(self, batch, reviewed=(), open_work=()):
        """Write the output file of a batch with a review row for each form of reviewed and the open_work entries,
        and load it as a reader does."""
        records = {'decision_reviews': [{'written_form': form, 'language': 'en', 'document_id': 'doc:a',
                                         'reviewer': 'run:reader-1', 'reviewed_on': date.today().isoformat()}
                                        for form in reviewed],
                   'open_work': list(open_work)}
        Path(batch['output']).write_text(json.dumps(records))
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, records)

    def test_review_step_without_decisions_finishes_without_a_stop(self):
        self.build()
        self.write_marker('terms')
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-2:], ['terms', 'decision-review'])
        [check] = state['step_checks']['decision-review']
        self.assertEqual((check['accepted'], check['counts']), (True, {'closure.decision_without_review': 0}))
        self.assertNotIn('batches', check)

    def test_review_step_gives_batches_and_restarts_until_each_decision_has_a_review_or_open_work(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        with mock.patch.object(build, 'REVIEW_BATCH_SIZE', 2):
            state = self.build()
        self.assertEqual(state['next']['step'], 'decision-review')
        self.assertNotIn('marker', state['next'])
        inputs = state['next']['inputs']
        self.assertEqual(inputs['prompt'], 'skills/knowledge-curation/agents/decision-review.md')
        self.assertTrue((ROOT / inputs['prompt']).is_file())
        self.assertEqual(inputs['remaining']['counts'], {'closure.decision_without_review': 3})
        first, second = inputs['batches']
        self.assertEqual((first['count'], second['count']), (2, 1))
        self.assertEqual(Path(first['output']), self.out / 'work' / 'decision-review' / '1' / 'batch-1.out.json')
        decisions = json.loads(Path(first['input']).read_text())['decisions'] + \
            json.loads(Path(second['input']).read_text())['decisions']
        self.assertEqual([d['written_form'] for d in decisions], ['head', 'pump', 'valve'])
        pump = decisions[1]
        self.assertEqual(pump['candidate'], {'method': 'statistical', 'occurrences': 4, 'passage_id': None,
                                             'noise': None})
        self.assertEqual(pump['docling'], str(self.out / 'docling' / 'a.json'))
        self.assertEqual((pump['decision'], pump['reason']), ('not_a_term', 'the span of a states no definition'))
        self.assertIsNone(decisions[0]['candidate'])
        # A run before the readers end gives the same batches and no new check.
        state = self.build()
        self.assertEqual(state['next']['inputs']['batches'], [first, second])
        self.assertEqual(len(state['step_checks']['decision-review']), 1)
        self.review_output(first, reviewed=('head', 'pump'))
        state = self.build()
        self.assertEqual(state['next']['inputs']['batches'], [second])
        # The reader of the second batch writes no review row and no open_work entry: the build starts the step again.
        self.review_output(second)
        state = self.build()
        self.assertEqual(state['next']['step'], 'decision-review')
        [again] = state['next']['inputs']['batches']
        self.assertEqual(Path(again['input']).parent.name, '2')
        self.assertEqual([d['written_form'] for d in json.loads(Path(again['input']).read_text())['decisions']],
                         ['valve'])
        self.assertEqual(state['next']['inputs']['remaining']['counts'], {'closure.decision_without_review': 1})
        self.review_output(again, open_work=[{'check': 'decision_without_review',
                                              'item': ['doc:a', 'valve', 'en', 'valve'],
                                              'reason': 'the text contradicts the reason', 'passages': ['psg:a:1']}])
        state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-1], 'decision-review')
        checks = state['step_checks']['decision-review']
        self.assertEqual([c['accepted'] for c in checks], [False, False, True])
        self.assertEqual(state['records']['decision-review']['checks'], checks[-1]['file'])
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0], 4)
            self.assertEqual(sorted(r for r, in db.execute('SELECT written_form FROM tmp_build_decision_review')),
                             ['head', 'pump'])

    def test_review_step_excludes_the_decisions_of_a_rule_of_the_rule_file_of_the_kb_folder(self):
        self.build()
        self.add_decisions(kb_rules=True)
        self.assertEqual([r['triage_rule_id'] for r in build.check_rules(self.db)], ['ident', 'kb-http'])
        # The check of the step terms lists the rule of the KB folder: the rule has strings and no valid sample.
        unchecked = build.check_lists(self.db, 'terms')['lists']['closure.triage_rule_unchecked']
        self.assertEqual([row[0] for row in unchecked], ['kb-http'])
        self.write_marker('terms')
        state = self.build()
        [batch] = state['next']['inputs']['batches']
        self.assertEqual([d['written_form'] for d in json.loads(Path(batch['input']).read_text())['decisions']],
                         ['head', 'pump', 'valve'])

    def test_review_entry_without_reason_or_passages_covers_no_decision(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        [batch] = self.build()['next']['inputs']['batches']
        self.review_output(batch, open_work=[{'check': 'decision_without_review', 'item': ['doc:a', form, 'en', form]}
                                             for form in ('head', 'pump', 'valve')])
        state = self.build()
        self.assertEqual(state['next']['inputs']['remaining']['counts'], {'closure.decision_without_review': 3})

    def test_review_output_that_is_no_json_covers_no_decision(self):
        self.build()
        self.add_decisions()
        self.write_marker('terms')
        [batch] = self.build()['next']['inputs']['batches']
        Path(batch['output']).write_text('not json')
        state = self.build()
        self.assertEqual(state['next']['step'], 'decision-review')
        self.assertEqual(state['next']['inputs']['batches'][0]['count'], 3)

    def pdf_sources(self):
        """A source list with one PDF of two pages."""
        make_pdf(self.tmp / 'src' / 'p.pdf', [(612, 792, 'Page one'), (612, 792, 'Page two')])
        listing = self.tmp / 'pdf-sources.jsonl'
        acquire.write_source_list(listing, [dict(id='p', path='src/p.pdf')])
        return listing

    def test_build_stops_at_pdf_with_the_windows_and_continues_after_valid_outputs(self):
        listing = self.pdf_sources()
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed'])
        self.assertEqual(state['next']['step'], 'pdf')
        inputs = state['next']['inputs']
        self.assertEqual((inputs['max_ocr_agents'], inputs['prompt']), (3, 'skills/knowledge-curation/agents/pdf.md'))
        [window] = inputs['windows']
        self.assertEqual((window['source_id'], window['start_page'], window['end_page'], window['start']),
                         ('p', 1, 2, None))
        self.assertNotIn('pdf', window)
        self.assertEqual(Path(window['window_file']).name, '000001-000002_p.pdf')
        self.assertTrue(Path(window['window_file']).is_file())
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['next']['inputs']['windows'], [window])
        texts = [{'label': 'section_header', 'text': 'Scope', 'orig': 'Scope', 'level': 1, 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 5]}]},
                 {'label': 'text', 'text': 'Page one.', 'orig': 'Page one.', 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 100, 'r': 300, 'b': 112, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]},
                 {'label': 'text', 'text': 'Page two.', 'orig': 'Page two.', 'prov': [
                     {'page_no': 2, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]}]
        Path(window['output']).write_text(json.dumps({
            'producer': 'model-x', 'source_id': 'p', 'sequence': 1, 'start_page': 1, 'end_page': 2, 'start': None,
            'end': {'page': 2, 'text': 'Page two.'}, 'sequence_end': True, 'texts': texts, 'tables': [], 'pictures': [],
            'empty_pages': [], 'not_found': []}))
        state = build.build(self.db, listing, self.out, 3)
        self.assertFalse(Path(window['window_file']).exists())
        self.assertEqual(state['next']['step'], 'terms')
        self.assertTrue({'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans', 'load'} <= set(state['finished']))
        self.assertEqual(state['records']['pdf-assemble'],
                         {'p': {'failed_pages': [], 'not_found': [], 'unresolved_overlaps': []}})
        manifest = json.loads((self.out / 'manifest.json').read_text())
        entry = next(e for e in manifest['files'] if e['id'] == 'p')
        self.assertEqual(entry['docling_sha256'], acquire.sha256_file(self.out / 'docling' / 'p.json'))
        spans = json.loads((self.out / 'spans' / 'p.json.spans.json').read_text())
        self.assertTrue(any(s['locator'].endswith('p.1') for s in spans['spans']))

    def test_second_run_with_another_db_stops(self):
        self.build()
        with self.assertRaisesRegex(ValueError, 'db'):
            build.build(self.tmp / 'other.sqlite3', self.listing, self.out, 3)
        with self.assertRaisesRegex(ValueError, 'max_ocr_agents'):
            build.build(self.db, self.listing, self.out, 2)
        with self.assertRaisesRegex(ValueError, 'short_pdf_pages'):
            build.build(self.db, self.listing, self.out, 3, short_pdf_pages=2)
        self.assertFalse((self.tmp / 'other.sqlite3').exists())

    def test_domain_option_reaches_seed_and_rdfimport(self):
        build.build(self.db, self.listing, self.out, 3, 'process-engineering', 'Process engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('process-engineering', 'Process engineering')])
            self.assertEqual({d for d, in db.execute('SELECT DISTINCT domain_id FROM kb_meaning')},
                             {'process-engineering'})

    def test_domain_label_comes_from_kb_json_of_the_db_folder(self):
        state = self.build()
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology engineering'))
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['domain_label'], 'Ontology engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology engineering')])

    def test_explicit_domain_label_wins_over_kb_json(self):
        state = build.build(self.db, self.listing, self.out, 3, domain_label='Ontology work')
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology work'))
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology work')])

    def test_command_without_db_fails(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--source-list',
                                 str(self.listing), '--out', str(self.out), '--max-ocr-agents', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--db', result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
