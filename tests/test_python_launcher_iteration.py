"""Bounded transition and output-custody tests for the Python iteration driver."""

from pathlib import Path
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1] / "tools" / "improvement-loop"
sys.path.insert(0, str(TOOLS))
from empty_outputs import empty_outputs
from launcher_iteration import iteration


def state(wait="build", step="", **changes):
    return dict({"exit_code": 3, "complete": False, "wait": wait, "step": step,
                 "windows": 0, "recoveries": 0, "builder_open": 1}, **changes)


DONE = state(exit_code=0, complete=True)


class FixtureContext:
    def __init__(self, states, *, prep_ok=True):
        self.states = iter(states)
        self.prep_ok = prep_ok
        self.fixed_calls = []
        self.calls = []

    def fixed(self, name, argv):
        self.fixed_calls.append((name, argv))
        helper = Path(argv[4]).stem
        if helper == "iteration_file":
            return {"ok": self.prep_ok}
        if helper == "loop_call":
            return next(self.states)
        if helper == "empty_outputs":
            return {"written": 1}
        if helper == "load_batches":
            if "corrected-load" in name:
                return {"loaded": 1}
            return {"failed": 2, "failed_batches": [2, 3]}
        raise AssertionError(argv)

    def call(self, name, role, brief, schema):
        self.calls.append((name, role, brief))
        return {key: 1 if key == "done" else kind() for key, kind in schema.items()}


class IterationTests(unittest.TestCase):
    def test_preparation_refusal_ends_before_loop(self):
        ctx = FixtureContext([], prep_ok=False)
        report = iteration(ctx, 1, 3, add_sources=False)
        self.assertEqual(report["end"], "no iteration file")
        self.assertEqual(ctx.fixed_calls[0][1][-6:], ["--add-sources", "0", "--pages", "0", "--variant", "3"])
        self.assertEqual(len(ctx.fixed_calls), 1)

    def test_builder_roles_and_pdf_partition_use_distinct_ids(self):
        ctx = FixtureContext([state("builder", builder_open=5)] * 3 +
                             [state(step="pdf", windows=9), state(step="pdf", windows=2), DONE])
        report = iteration(ctx, 0, 1)
        self.assertTrue(report["complete"])
        self.assertEqual(len(ctx.calls), 3 * 3 + 8 + 2)
        self.assertEqual(len({row[0] for row in ctx.calls}), len(ctx.calls))
        self.assertIn("modulo 8 equals 7", ctx.calls[16][2])
        self.assertIn("proposal fixer", ctx.calls[8][2])

    def test_second_wait_creates_empty_outputs_and_third_ends(self):
        ctx = FixtureContext([state(step="meanings")] * 3 + [DONE])
        report = iteration(ctx, 0, 1)
        self.assertEqual(len(ctx.calls), 1)
        self.assertEqual(report["calls"], 4)
        self.assertIn("third time", report["end"])
        self.assertEqual(ctx.fixed_calls[-1][1][-1], "--end-wait")

    def test_readers_are_bounded_and_only_one_corrector_loads(self):
        ctx = FixtureContext([state(step="decision-review", attempt=7, open_numbers=[3, 1, 2, 3]), DONE])
        report = iteration(ctx, 0, 1, limits={"readers": 2, "loadFixers": 1})
        self.assertEqual(len(ctx.calls), 3)
        self.assertEqual(ctx.fixed_calls[2][1][-4:], ["7", "1", "2", "--json"])
        self.assertEqual(ctx.fixed_calls[3][1][-3:], ["7", "2", "--json"])
        self.assertIn("1 failed loads above the corrector limit", report["failures"])

    def test_denial_never_runs_an_end_wait(self):
        ctx = FixtureContext([state(exit_code=-1, denied=True)])
        report = iteration(ctx, 0, 1)
        self.assertFalse(report["complete"])
        self.assertEqual(len(ctx.fixed_calls), 2)

    def test_unknown_step_never_selects_an_agent_or_command(self):
        ctx = FixtureContext([state(step="../foreign.py"), DONE])
        report = iteration(ctx, 0, 1)
        self.assertTrue(report["complete"])
        self.assertEqual(ctx.calls, [])
        self.assertFalse(any("../foreign.py" in argv for _, argv in ctx.fixed_calls))

    def test_invalid_index_and_limit_refused_before_any_operation(self):
        for index, limits in ((-1, None), (0, {"builderRounds": 4})):
            ctx = FixtureContext([])
            with self.assertRaises(ValueError):
                iteration(ctx, index, 1, limits=limits)
            self.assertFalse(ctx.fixed_calls)


class EmptyOutputTests(unittest.TestCase):
    def test_untrusted_marker_rejected_before_batch_write(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp).resolve() / "build"
            batch = out / "work/decision-review/1/batch-2.out.json"
            marker = Path(temp).resolve() / "foreign"
            nxt = {"step": "decision-review", "marker": str(marker), "inputs": {"batches": [{"output": str(batch)}]}}
            with self.assertRaises(ValueError):
                empty_outputs(out, nxt)
            self.assertFalse(batch.exists())
            self.assertFalse(marker.exists())
            nxt["marker"] = str(out / "agent-done/decision-review.json")
            self.assertEqual(empty_outputs(out, nxt), 2)
            batch.write_text("existing")
            self.assertEqual(empty_outputs(out, nxt), 0)
            self.assertEqual(batch.read_text(), "existing")

    def test_symlink_inside_build_cannot_redirect_output(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp).resolve() / "build"
            out.mkdir()
            (out / "agent-done").symlink_to(Path(temp).resolve())
            with self.assertRaises(ValueError):
                empty_outputs(out, {"step": "terms", "marker": str(out / "agent-done/terms.json")})
            self.assertFalse((Path(temp).resolve() / "terms.json").exists())


class InputCustodyTests(unittest.TestCase):
    def test_resume_paths_stay_in_the_assigned_loop(self):
        import json
        from unittest.mock import patch
        import common

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            run = root / "loop/run"
            run.mkdir(parents=True)
            iteration_file = run / "iteration.json"
            configuration = run / "run-config.json"
            iteration_file.touch()
            configuration.touch()
            state = {"complete": False, "options": {
                "iteration": str(iteration_file), "run_config": str(configuration)}}
            with patch.object(common, "ROOT", root):
                (run.parent / "state.json").write_text(json.dumps(state))
                self.assertEqual(common.run_paths("loop", "unused")[2], "run")
                other = root / "private"
                other.mkdir()
                (other / "iteration.json").touch()
                state["options"]["iteration"] = str(other / "iteration.json")
                (run.parent / "state.json").write_text(json.dumps(state))
                with self.assertRaises(ValueError):
                    common.run_paths("loop", "unused")

    def test_source_staging_cannot_select_an_unrelated_file(self):
        import json
        from unittest.mock import patch
        import promote_sources

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / "kb/demo"
            folder.mkdir(parents=True)
            (root / "unrelated-file").touch()
            staged = folder / "staged.jsonl"
            staged.write_text(json.dumps({"id": "invalid", "path": "../../unrelated-file", "sha256": "ab" * 32}))
            kb = {"name": "demo", "kb": "kb/demo", "staging": "kb/demo/staged.jsonl",
                  "files_dir": "_local/sources/demo"}
            with patch.object(promote_sources, "ROOT", root), patch.object(
                    promote_sources, "targets", return_value=({}, {"demo": kb})):
                with self.assertRaises(ValueError):
                    promote_sources.promote("targets.json", "demo", 1, 10)
            self.assertFalse((folder / "sources.jsonl").exists())
