"""Check the research claim conclusion through the ordinary plan command."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness.state import digest


PLAN = Path(__file__).resolve().parents[1] / 'scripts/eng_sk.py'


def pin(ident, revision='scope-1'):
    return dict(id=ident, revision=revision, digest=digest([ident, revision]))


class ResearchClaimsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.conditions = dict(load='mast under reference load', protocol_revision='scope-1')
        self.quality = ['it names the installed specimen and observed condition']
        self.research = dict(decision='assess the existing load path',
                             permitted_origins=['original', 'mirror', 'second', 'spare'],
                             quality_criteria=self.quality, max_reads=5, required_independent_origins=1)

    def claim(self, ident, side, *, duty='mechanism', assertion='rear-load-path', origin='original',
              document=None, conditions=None, derived_from=None):
        publication = dict(document_id=document or ident, edition='1', locator='section-2',
                           date='2026-04-04', pin=pin(ident))
        if derived_from:
            publication['derived_from'] = [derived_from]
        return dict(id=ident, duty=duty, origin_id=origin, assertion=assertion,
                    claim=f'{ident} supplies {side} evidence for {assertion}', side=side,
                    source=publication, applicability=conditions or self.conditions, quality_checked=self.quality)

    def plan(self, rows, *, duties=('mechanism',), **research):
        request = dict(investigation=dict(discipline='mechanical', subject='reference mast',
                                          baseline=pin('load-trace'), conditions=self.conditions,
                                          duties=list(duties), reviewer=dict(id='reviewer', previously_exposed=False),
                                          research={**self.research, 'returns': rows, **research}))
        run = subprocess.run([sys.executable, '-B', str(PLAN), 'plan'], cwd=self.project,
                             input=json.dumps(request), encoding='utf-8', capture_output=True, timeout=30, check=True)
        return json.loads(run.stdout)

    def test_support_meets_the_required_independent_count(self):
        supported = self.claim('installed-load-test', 'for')
        result = self.plan([supported])
        question, = result['packet']['questions']
        assertion, = question['assertions']
        self.assertEqual(question['status'], 'SUPPORTED')
        self.assertEqual(assertion['independent_origins_by_side'], {'for': 1, 'against': 0})
        self.assertEqual(result['research']['stop_condition'], 'sufficient')
        self.assertEqual(result['flags']['result'], 'PASS')

    def test_opposition_alone_requires_an_explicit_policy_to_close_the_question(self):
        against = self.claim('failed-load-trace', 'against')
        result = self.plan([against], permitted_origins=['original'])
        question, = result['packet']['questions']
        assertion, = question['assertions']
        self.assertEqual(assertion['independent_origins_by_side'], {'for': 0, 'against': 1})
        self.assertEqual((question['status'], result['flags']['result']), ('OPEN', 'UNKNOWN'))
        self.assertEqual(result['research']['open_questions'], ['mechanism'])
        self.assertEqual(result['research']['stop_condition'], 'scope_exhausted')
        self.assertEqual(result['research']['claims'], [against])
        result = self.plan([against], rejection_answers=[dict(duty='mechanism', assertion=against['assertion'])])
        question, = result['packet']['questions']
        self.assertEqual((question['status'], question['assertions'][0]['status']), ('REJECTED', 'REJECTED'))
        self.assertEqual(result['research']['stop_condition'], 'sufficient')
        self.assertEqual(result['flags']['result'], 'PASS')

    def test_supported_and_rejected_assertions_close_the_declared_duty(self):
        rows = [self.claim('front-test', 'for', assertion='front-load-path'),
                self.claim('rear-test', 'against', origin='second')]
        result = self.plan(rows, rejection_answers=[dict(duty='mechanism', assertion='rear-load-path')])
        question, = result['packet']['questions']
        self.assertEqual({row['id']: row['status'] for row in question['assertions']},
                         {'front-load-path': 'SUPPORTED', 'rear-load-path': 'REJECTED'})
        self.assertEqual(question['status'], 'RESOLVED')
        self.assertEqual(result['research']['stop_condition'], 'sufficient')

    def test_both_polarities_remain_visible_with_a_sibling_answer(self):
        rows = [self.claim('test', 'for'), self.claim('opposition', 'against', origin='second'),
                self.claim('assembly-map', 'for', duty='location', assertion='mast-assembly-map', origin='spare')]
        for order in (rows, list(reversed(rows))):
            with self.subTest(order=[row['id'] for row in order]):
                result = self.plan(order, duties=('mechanism', 'location'),
                                   rejection_answers=[dict(duty='mechanism', assertion='rear-load-path')])
                self.assertEqual([row['status'] for row in result['packet']['questions']], ['CONFLICT', 'SUPPORTED'])
                self.assertEqual(result['research']['open_questions'], ['mechanism'])
                self.assertEqual(result['research']['claims'], order)
                self.assertNotEqual(result['research']['stop_condition'], 'sufficient')

    def test_mirror_cannot_meet_the_rejection_threshold_and_independent_retry_can(self):
        rows = [self.claim('source', 'against', document='first-test'),
                self.claim('mirror', 'against', origin='mirror', derived_from='first-test')]
        options = dict(required_independent_origins=2,
                       rejection_answers=[dict(duty='mechanism', assertion='rear-load-path')])
        result = self.plan(rows, **options)
        assertion, = result['packet']['questions'][0]['assertions']
        self.assertEqual(assertion['status'], 'OPEN')
        self.assertEqual(assertion['independent_origins_by_side'], {'for': 0, 'against': 1})
        self.assertEqual(assertion['repeated_evidence']['against'][0]['evidence_ids'], ['source', 'mirror'])
        repaired = self.plan([*rows, self.claim('second-test', 'against', origin='second')], **options)
        self.assertEqual(repaired['packet']['questions'][0]['status'], 'REJECTED')
        self.assertEqual(repaired['research']['stop_condition'], 'sufficient')

    def test_rejection_under_an_earlier_protocol_leaves_a_distinct_duty_open(self):
        old = self.claim('original-comparison', 'against')
        witness = self.claim('fixture-location', 'for', duty='location', assertion='mast-location', origin='mirror')
        options = dict(duties=('mechanism', 'location'),
                       rejection_answers=[dict(duty='mechanism', assertion='rear-load-path')])
        result = self.plan([old, witness], **options)
        self.assertEqual(result['packet']['questions'][0]['status'], 'REJECTED')
        self.conditions = dict(self.conditions, protocol_revision='scope-2')
        current_witness = dict(witness, applicability=self.conditions, source={**witness['source'], 'pin': pin('fixture-location', 'scope-2')})
        amended = self.plan([old, current_witness], **options)
        self.assertEqual([question['status'] for question in amended['packet']['questions']], ['OPEN', 'SUPPORTED'])
        self.assertEqual(amended['research']['open_questions'], ['mechanism'])
        self.assertEqual(amended['research']['gaps'][0]['id'], old['id'])
        self.assertEqual(amended['research']['claims'], [current_witness])
