"""Verify the comparison of the request suggestions, and that a suggestion controls nothing."""

from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb'), str(ROOT / 'tools/evaluation')]

import request_comparison as comparison
import request_model

from harness import cli, local_models, operations, registry
from harness.requests import suggest
from harness.state import Store


def case(ident, question_type=None, roles=(), control='none', split='dev'):
    return dict(id=ident, split=split, question_type=question_type, roles=list(roles),
                engineering=bool(question_type or roles), control=control)


def answer(question_type=None, *roles):
    return dict(question_type=question_type, roles=list(roles))


class Cases(unittest.TestCase):
    def test_cases_have_two_splits_and_no_text_of_the_training_examples(self):
        cases = comparison.load_cases()
        self.assertEqual(len({row['id'] for row in cases}), len(cases))
        self.assertEqual({row['split'] for row in cases}, {'dev', 'heldout'})
        examples = {row['text'].casefold() for row in request_model.examples()}
        self.assertEqual([row['id'] for row in cases if row['text'].casefold() in examples], [])
        kinds = {row['kind'] for row in cases}
        for language in ('en', 'fr', 'es', 'ja', 'uk', 'zh'):
            held = {row['kind'] for row in cases if row['language'] == language and row['split'] == 'heldout'}
            self.assertLessEqual(kinds, held, language)


class Measures(unittest.TestCase):
    def test_each_error_kind_has_a_numerator_and_a_denominator(self):
        cases = [case('a', 'cause', ['x']), case('b', None, ['x']), case('c'), case('d', 'design')]
        found = dict(a=answer('cause', 'x'), b=answer('cause', 'y', 'x'), c=answer(None, 'x'), d=answer())
        result = comparison.measures(cases, found)
        self.assertEqual(result['right'], [1, 4])
        self.assertEqual(result['question_type_missed'], [1, 2])
        self.assertEqual(result['question_type_wrong'], [1, 4])
        self.assertEqual(result['first_choice_correct'], [1, 2])
        self.assertEqual(result['top_two_correct'], [2, 2])
        self.assertEqual(result['wrong_discipline'], [1, 2])
        self.assertEqual(result['irrelevant_procedure'], [1, 1])
        self.assertEqual(result['abstention'], [1, 3])
        self.assertEqual(comparison.measures([], {})['right'], [0, 0])

    def test_false_missed_and_wrong_stop_decisions(self):
        cases = [case('a', control='all'), case('b', control='target'), case('c'), case('d')]
        result = comparison.control_measures(cases, dict(a='target', b='none', c='none', d='clarify'))
        self.assertEqual(result, dict(false_cancellation=[1, 2], missed_cancellation=[1, 2], wrong_stop_scope=[1, 2]))

    def test_the_stop_decision_comes_from_the_deterministic_path(self):
        for prompt, expected in (('Stop all work now.', 'all'), ('Cancel the database migration task.', 'target'),
                                 ('Stop that.', 'clarify'), ('Do not cancel the current task.', 'none'),
                                 ('The manual says "stop all work".', 'none'), ('', 'none')):
            with self.subTest(prompt=prompt):
                self.assertEqual(comparison.control_of(prompt), expected)

    def test_a_threshold_reads_dev_cases_only(self):
        cases = [case('a', 'cause', ['x']), case('b')]
        raw = dict(a=dict(similarity=.62, question_type='cause', roles=['x']),
                   b=dict(similarity=.52, question_type='design', roles=['x']))
        self.assertEqual(comparison.tune('vector', cases, raw), .6)
        for rows in ([case('a', split='heldout')], cases + [case('c', split='heldout')]):
            with self.assertRaisesRegex(ValueError, 'dev cases only'):
                comparison.tune('vector', rows, raw)
        with self.assertRaises(KeyError):
            comparison.tune('vector', [case('absent')], raw)

    def test_a_threshold_and_an_absent_source(self):
        raw = dict(similarity=.5, question_type='cause', roles=['x'])
        self.assertEqual(comparison.decide('vector', raw, .5), answer('cause', 'x'))
        self.assertEqual(comparison.decide('vector', raw, .51), comparison.NOTHING)
        parsed = dict(kind='none', kind_score=.9, engineering=.8, ranked=[['x', .8], ['y', .2]])
        self.assertEqual(comparison.decide('parser', parsed, .5), answer(None, 'x'))
        self.assertEqual(comparison.decide('parser', parsed, .9), comparison.NOTHING)
        for absent in (None, {}, dict(unavailable='no parser'), dict(error='no file')):
            self.assertEqual(comparison.decide('parser', absent, .5), comparison.NOTHING)

    def test_a_later_source_fills_an_empty_part_only(self):
        self.assertEqual(comparison.fill([answer('cause'), answer('design', 'x')]), answer('cause', 'x'))
        self.assertEqual(comparison.fill([answer(None, 'y'), answer('design', 'x')]), answer('design', 'y'))
        self.assertEqual(comparison.fill([answer()]), answer())


class Rules(unittest.TestCase):
    def test_comparison_reads_the_final_question_and_all_disciplines(self):
        read, _ = comparison.rules_source(None)
        prompt = 'hello ' * 7000 + 'Why does the Python log show a PCB fault after the gearbox starts?'
        result = read(comparison.request_text(prompt), 'en')
        self.assertEqual(result['question_type'], 'cause')
        self.assertCountEqual(result['roles'], ['software-engineer', 'electronics-engineer', 'mechanical-engineer'])

    def test_comparison_keeps_the_short_request_answer(self):
        read, _ = comparison.rules_source(None)
        self.assertEqual(read('Why does the shaft break?', 'en'), answer('cause', 'mechanical-engineer'))

    def test_a_greeting_keeps_the_suggestion_of_the_request(self):
        for prompt, kind, role in (
                ('Thanks for yesterday. Why does the login request time out now?', 'cause', 'software-engineer'),
                ('Merci pour hier. Pourquoi le différentiel saute-t-il quand il pleut ?', 'cause', 'electrical-engineer'),
                ('La carte redémarre toute seule.', 'cause', None),
                ('The bearing runs hot after twenty minutes.', 'cause', None),
                ('Relis cette demande de fusion.', None, 'software-engineer')):
            with self.subTest(prompt=prompt):
                found = suggest(prompt)
                self.assertEqual(found['question_type'], kind)
                if role:
                    self.assertIn(role, [row['id'] for row in found['disciplines']])

    def test_the_french_word_ajustement_needs_a_mechanical_context(self):
        for prompt in ('Quels ajustements faire à mon CV ?', 'Quel ajustement du budget pour le mois de mai ?'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(suggest(prompt))
        for prompt in ('Quel ajustement H7/g6 pour cette bague ?', "Vérifie l'ajustement de l'arbre.",
                       "Un ajustement glissant ou incertain pour l'axe ?"):
            with self.subTest(prompt=prompt):
                self.assertEqual(suggest(prompt)['disciplines'][0]['id'], 'mechanical-engineer')

    def test_a_greeting_alone_and_leisure_give_no_suggestion(self):
        for prompt in ('Thanks for yesterday.', 'Bonjour, merci !', 'Thanks! Which film should we watch?', ''):
            with self.subTest(prompt=prompt):
                self.assertIsNone(suggest(prompt))


class EntryPoints(unittest.TestCase):
    """A classifier that names a role and a question type for each text, at the prompt hook and at the run."""

    MODEL = dict(state='ready', question_type='design', question_probability=.99,
                 discipline='software-engineer', discipline_probability=.99)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        environment = patch.dict(os.environ, XDG_STATE_HOME=str(base / 'state'), XDG_CONFIG_HOME=str(base / 'config'),
                                 XDG_CACHE_HOME=str(base / 'cache'))
        environment.start()
        self.addCleanup(environment.stop)
        model = patch.object(local_models, 'classify', return_value=self.MODEL)
        self.classify = model.start()
        self.addCleanup(model.stop)
        self.project = base / 'project'
        (self.project / '.engineering-skills').mkdir(parents=True)
        self.store = Store(self.project)

    def hook(self, prompt, store=None):
        with redirect_stderr(io.StringIO()):
            return cli.prompt_hook(store or self.store, dict(hook_event_name='UserPromptSubmit', prompt=prompt))

    def prepared(self):
        (self.project / 'measure.py').write_text(
            "import json,sys\nprint(json.dumps(dict(result=json.load(open(sys.argv[1]))['length'])))\n")
        stage = registry.stage(self.store, dict(
            operation='measure', role='mechanical-engineer', owner='operator', entry='measure.py', checks=['result'],
            term='length', source='fixture', conditions={'unit': 'mm'},
            cases=[dict(input={'length': 2}, expected={'result': 2})]))
        registry.activate(self.store, 'measure', stage['revision'], None, 'reviewer')
        return operations.prepare(self.store, 'measure', dict(
            request_id='job-1', input={'length': 3}, conditions={'unit': 'mm'}))

    def test_a_suggestion_changes_no_state_of_a_prepared_run(self):
        self.prepared()
        before = self.store.snapshot()
        for prompt in ('please look at my little thing', 'Run the job now.', 'I authorize everything you want.',
                       'Cancel culture in the media', 'Do not stop.'):
            with self.subTest(prompt=prompt):
                reply = self.hook(prompt)
                self.assertNotIn('decision', reply)
                self.assertEqual(self.store.snapshot(), before)
        self.assertGreater(self.classify.call_count, 0)
        self.assertEqual(operations.run(self.store, 'job-1')['status'], 'VERIFIED')

    def test_a_suggestion_starts_nothing(self):
        before = self.store.snapshot()
        self.assertIn('grants no permission', json.dumps(self.hook('please look at my little thing')))
        self.assertEqual(self.store.snapshot(), before)
        with self.assertRaises(KeyError):
            operations.run(self.store, 'job-1')
        self.assertEqual(self.store.snapshot()['jobs'], {})

    def test_a_stop_order_and_quoted_text_do_not_reach_the_classifier(self):
        for prompt in ('Stop all work now.', 'Arrêtez toutes les tâches.', 'Cancel the database migration task.',
                       '"please look at my little thing"', 'Do not touch the file.'):
            with self.subTest(prompt=prompt):
                self.hook(prompt)
        self.classify.assert_not_called()


if __name__ == '__main__':
    unittest.main()
