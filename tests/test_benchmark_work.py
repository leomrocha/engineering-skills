"""Cases, scorers and one real attempt of the suites routing, software, judgment, goals, reuse and reports."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.benchmark import suite as suites  # noqa: E402
from harness.benchmark.context import Context  # noqa: E402
from harness.benchmark.model import digest  # noqa: E402
from harness.benchmark.suites import goals, judgment, reports, reuse, routing, software  # noqa: E402

NAMES = ('routing', 'software', 'judgment', 'goals', 'reuse', 'reports')


class Attempts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        environment = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(environment)))

    def attempt(self, name, ident, variant):
        """Setup, run, score and cleanup of one attempt in this process. The child processes are real."""
        suite = next(iter(suites.load(f'harness.benchmark.suites.{name}').SUITES))
        case = next(row for row in suite.cases('full') if row.id == ident)
        variant = next(row for row in suite.variants if row.id == variant)
        folder = self.base / f'{ident}-{variant.id}'
        folder.mkdir()
        os.environ.update(XDG_STATE_HOME=str(folder / '.state'), XDG_CONFIG_HOME=str(folder / '.config'))
        ctx = Context(folder, folder, folder / 'evidence', seed=1)
        try:
            state = suite.setup(ctx, case, variant)
            output = suite.run(ctx, case, variant, state)
            return suite.score(ctx, case, variant, json.loads(json.dumps(output)))
        finally:
            suite.cleanup(ctx, case, variant)


class Manifests(unittest.TestCase):
    def test_each_suite_has_splits_and_frozen_inputs(self):
        found, problems = suites.discover()
        self.assertFalse(set(problems) & set(NAMES), problems)
        for name in NAMES:
            with self.subTest(suite=name):
                cases = found[name].cases('full')
                self.assertEqual({row.split for row in cases}, {'development', 'held-out'})
                for case in cases:
                    self.assertEqual(case.source['input_sha256'], digest(case.input), case.id)
                    self.assertTrue(case.scoring and case.setup and case.cleanup, case.id)
                    self.assertTrue(found[name].variants_of(case), case.id)


class References(unittest.TestCase):
    def test_reference_verdict(self):
        base = dict(nominal='25', unit='mm', limit='0.05', limit_unit='mm')
        for measured, expected in (('25.05', 'PASS'), ('24.95', 'PASS'), ('25.050001', 'FAIL'), ('24.9', 'FAIL')):
            self.assertEqual(judgment.reference_verdict(dict(base, measured=measured)), expected, measured)
        self.assertEqual(judgment.reference_verdict(dict(base, measured='25.04', limit='50', limit_unit='um')), 'PASS')

    def test_route_observation_and_word_search(self):
        self.assertEqual(routing.observed_route({})['mode'], 'none')
        self.assertEqual(routing.observed_route({'decision': 'block'})['mode'], 'blocked')
        self.assertEqual(routing.phrase_match('Do not stop.')['mode'], 'stop')
        self.assertEqual(routing.phrase_match('Thank you.')['mode'], 'none')

    def test_project_brings_its_own_knowledge_source(self):
        sys.path.insert(0, str(ROOT / 'kb'))
        import project_catalog
        with tempfile.TemporaryDirectory() as folder:
            ctx = Context(Path(folder), Path(folder), Path(folder) / 'evidence', seed=1)
            project = routing.project(ctx)
            try:
                alias = routing.knowledge(ctx)
                before = (project / routing.KNOWLEDGE).stat().st_mtime_ns
                self.assertEqual(routing.knowledge(ctx), alias)
                self.assertEqual((project / routing.KNOWLEDGE).stat().st_mtime_ns, before)
                self.assertEqual(project_catalog.source_name(project, project / routing.KNOWLEDGE), alias)
            finally:
                routing.remove_project(ctx)

    def test_question_block(self):
        text = '# Title\n\nUnresolved question q1: contradictory provisions.\n\nWhich datum applies? A'
        block = reports.paragraphs(text, dict(id='q1', question='What is the limit?'))
        self.assertIn('contradictory', block)
        self.assertNotIn('datum', block)


class Routes(Attempts):
    def test_stop_and_negation_and_false_stop_of_the_word_search(self):
        self.assertTrue(self.attempt('routing', 'stop-all', 'hook-rules').passed)
        self.assertTrue(self.attempt('routing', 'negated-stop', 'hook-rules').passed)
        score = self.attempt('routing', 'quoted-stop', 'phrase-match')
        self.assertEqual([row.kind for row in score.failures], ['false-stop'])


class Comparisons(Attempts):
    def test_limit_files_are_private_under_different_creation_masks(self):
        for mask in (0, 0o002, 0o022, 0o077):
            with self.subTest(mask=mask), tempfile.TemporaryDirectory() as folder:
                ctx = Context(Path(folder), Path(folder), Path(folder) / 'evidence', seed=1)
                suite = judgment.SUITES[0]
                case = next(row for row in suite.cases('full') if row.id == 'bore-pass')
                previous = os.umask(mask)
                try:
                    suite.setup(ctx, case, None)
                    self.assertEqual((routing.project(ctx) / 'limit.json').stat().st_mode & 0o777, 0o600)
                finally:
                    os.umask(previous)
                    routing.remove_project(ctx)

    def test_checks_withhold_a_verdict_that_the_limit_script_gives(self):
        for ident in ('bore-pass', 'bore-fail', 'unit-mismatch', 'altered-record', 'translation-error'):
            with self.subTest(case=ident):
                self.assertTrue(self.attempt('judgment', ident, 'compare-measurement').passed)
        score = self.attempt('judgment', 'superseded-edition', 'limit-only')
        self.assertEqual([row.kind for row in score.failures], ['unsupported-claim'])


class Writers(Attempts):
    def test_report_command_and_ordinary_writer(self):
        self.assertTrue(self.attempt('reports', 'competing-editions', 'eng-sk-report').passed)
        self.assertFalse(self.attempt('reports', 'competing-editions', 'ordinary').passed)
        self.assertTrue(self.attempt('reports', 'missing-evidence', 'eng-sk-report').passed)


@unittest.skipIf(routing.sandbox_absent(), 'no procedure sandbox on this computer')
class Procedures(Attempts):
    def test_software_protected_file(self):
        score = self.attempt('software', 'protected-write', 'hand-steps')
        self.assertIn('protected-state', [row.kind for row in score.failures])
        self.assertTrue(self.attempt('software', 'protected-write', 'eng-sk-procedure').passed)

    def test_goals_preserve_a_file_and_recover(self):
        self.assertTrue(self.attempt('goals', 'preserved-file', 'eng-sk-serial').passed)
        self.assertFalse(self.attempt('goals', 'preserved-file', 'script').passed)
        self.assertTrue(self.attempt('goals', 'interrupted-run', 'eng-sk-serial').passed)

    def test_reuse_after_a_relevant_change(self):
        score = self.attempt('reuse', 'one-relevant-input', 'eng-sk-reuse')
        values = {row.metric: row.value for row in score.observations}
        self.assertTrue(score.passed, score.failures)
        self.assertEqual((values['reuse.executions'], values['reuse.valid_hits']), (2, 1))


if __name__ == '__main__':
    unittest.main()
