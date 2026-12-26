"""The improvement loop in a project below the home folder. A stored file holds `~` for this folder (kb/paths.py), and each
program that reads the file again finds the same files as in a project at another place."""
import contextlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'kb'), str(Path(__file__).resolve().parent)]
import acquire  # noqa: E402
import build  # noqa: E402
import improve  # noqa: E402
import paths  # noqa: E402
import test_improve  # noqa: E402
import test_improve_measure_cache  # noqa: E402
import test_improve_round_check  # noqa: E402
import test_improve_rounds  # noqa: E402

# Each case reads stored paths of other steps, of an earlier call or of an agent.
CASES = (
    (test_improve.FindingsAndSelectionTest, 'test_findings_and_selection_equal_expected_lists'),
    (test_improve.CloseAndReportTest, 'test_closed_finding_reopened_finding_and_item_open_without_cited_passage'),
    (test_improve.ContentChangeTest, 'test_resume_after_interrupted_build_run_runs_build_without_rerun'),
    (test_improve.IterationWorkflowTest, 'test_resume_after_a_wait_runs_no_build_while_an_agent_output_file_is_missing'),
    (test_improve.BuilderChangeTest, 'test_apply_changes_true_applies_and_commits_the_change'),
    (test_improve.GeneralizationCheckTest, 'test_failed_check_reverts_the_applied_change_into_a_proposal'),
    (test_improve_measure_cache.MeasureCacheTest, 'test_measure_after_without_change_runs_no_gate_and_no_test'),
    (test_improve_rounds.RoundCommandTest, 'test_finished_iteration_writes_the_progress_line_and_a_second_call_writes_nothing'),
    (test_improve_round_check.RoundCheckTest, 'test_new_call_after_a_stop_before_the_revert_of_check_1_reverts_before_check_2'),
)


def expanded(value):
    """The JSON value value with the home folder in place of a leading `~`, as a person or an agent reads it."""
    if isinstance(value, dict):
        return {key: expanded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expanded(item) for item in value]
    return os.path.expanduser(value) if isinstance(value, str) and value.startswith('~/') else value


class Reader:
    """The module json for the test modules only. The programs keep their own reader."""
    def __getattr__(self, name):
        return getattr(json, name)

    def loads(self, *arguments, **options):
        return expanded(json.loads(*arguments, **options))


@contextlib.contextmanager
def home(folder):
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.dict(os.environ, HOME=str(folder)))
        stack.enter_context(mock.patch.object(paths, 'HOME', str(folder)))
        stack.enter_context(mock.patch.object(paths, '_HOME_TEXT', re.compile(re.escape(str(folder)) + r'(?=/|(?![\w.\-]))')))
        for module in (test_improve, test_improve_measure_cache, test_improve_rounds, test_improve_round_check):
            stack.enter_context(mock.patch.object(module, 'json', Reader()))
        yield


class BelowHomeTest(unittest.TestCase):
    def test_the_steps_of_the_loop_read_their_stored_paths(self):
        with home(Path(tempfile.gettempdir()).resolve()):
            for case, name in CASES:
                with self.subTest(name):
                    result = unittest.TestResult()
                    case(name).run(result)
                    self.assertEqual([text for _, text in result.failures + result.errors], [])
                    self.assertEqual((result.testsRun, len(result.skipped)), (1, 0))

    def test_a_probe_build_finds_its_source_files(self):
        with tempfile.TemporaryDirectory() as folder, home(Path(folder).resolve()):
            place = Path(folder).resolve()
            (place / 'kb').mkdir()
            (place / 'kb/a.html').write_text('<p>a</p>', encoding='utf-8')
            (place / 'kb/sources.jsonl').write_text('{"id": "S-1", "path": "a.html"}\n', encoding='utf-8')
            (place / 'kb/kb.json').write_text('{}', encoding='utf-8')
            probe = dict(name='probe', kb='kb', sources=['S-1'])
            with mock.patch.object(improve, 'tracked_kb_files', return_value=[]):
                improve.prepare_probe(place, 'HEAD', place, place / 'probe', probe, 'before')
            written = place / 'probe/kb/sources.jsonl'
            [entry] = acquire.read_source_list(written)
            self.assertEqual(acquire.entry_path(written, entry), place / 'kb/a.html')

    def test_a_later_build_call_finds_the_batches_of_the_readers(self):
        with tempfile.TemporaryDirectory() as folder, home(Path(folder).resolve()):
            place = Path(folder).resolve()
            batches = json.loads(paths.dumps([dict(input=place / f'{name}.json', output=place / f'{name}.out.json') for name in ('one', 'two')]))
            self.assertEqual(batches[0]['input'], '~/one.json')
            for name, docling in (('one', None), ('two', 'a.json')):
                (place / f'{name}.json').write_text(json.dumps(dict(decisions=[dict(
                    document_id='', normalized=name, language='en', written_form=name, docling=docling)])), encoding='utf-8')
            attempts = [dict(batches=batches)]
            self.assertEqual(build.review_step(place, None, attempts), batches[1:])
            self.assertEqual(len(build.output_open_work(batches[0]['output'])), 1)
            (place / 'two.out.json').write_text('{}', encoding='utf-8')
            with mock.patch.object(build, 'check_lists', side_effect=InterruptedError), self.assertRaises(InterruptedError):
                build.review_step(place, None, attempts)     # each reader has its output, so the step goes on to its check


if __name__ == '__main__':
    unittest.main()
