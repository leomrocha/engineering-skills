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
    def __init__(self, states, *, prep_ok=True, refused_text=""):
        self.refused_text = refused_text
        self.states = iter(states)
        self.prep_ok = prep_ok
        self.fixed_calls = []
        self.calls = []

    def fixed(self, name, argv):
        self.fixed_calls.append((name, argv))
        helper = Path(argv[4]).stem
        if helper == "iteration_file":
            return {"ok": self.prep_ok, "refused_text": self.refused_text}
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
        entries = [entry for entry in report["failures"] if "builder-change" in entry]
        self.assertEqual(len(entries), 1)
        self.assertIn("5 open, 3 agents; no agent for 3, 4", entries[0])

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

    def test_a_batch_above_the_reader_limit_gets_a_failure_entry(self):
        for count, expected in ((16, []), (17, [
                "decision-review batches: 17 open, 16 agents; no agent for 17; "
                "their decisions become open work in the build state"])):
            ctx = FixtureContext([state(step="decision-review", attempt=1,
                                        open_numbers=list(range(1, count + 1))), DONE])
            report = iteration(ctx, 0, 1)
            self.assertEqual(sum("-reader-" in name for name, _, _ in ctx.calls), 16)
            self.assertEqual([entry for entry in report["failures"] if "no agent for" in entry], expected)

    def test_refused_sources_reach_the_report_and_the_iteration_goes_on(self):
        report = iteration(FixtureContext([DONE], refused_text="1 staged sources not registered: S-1"), 0, 1)
        self.assertTrue(report["complete"])
        self.assertEqual(report["failures"], ["1 staged sources not registered: S-1"])

    def test_an_unrecorded_exit_code_names_its_cause(self):
        ctx = FixtureContext([state(exit_code=-1, exit_code_cause="exit code not recorded"), DONE])
        report = iteration(ctx, 0, 1)
        self.assertIn("runner call 1: exit code -1 (exit code not recorded)", report["failures"])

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

    def test_each_refused_source_has_its_stage_and_error(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        import promote_sources

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / "kb/demo"
            files = root / "_local/sources/demo"
            folder.mkdir(parents=True)
            files.mkdir(parents=True)
            (files / "damaged.pdf").write_text("no PDF")
            for name in ("good.html", "refused.html", "later.html"):
                (files / name).write_text("text")
            rows = [{"id": key, "path": f"../../_local/sources/demo/{name}", "sha256": "ab" * 32} for key, name in
                    (("A", "good.html"), ("B", "refused.html"), ("C", "later.html"), ("D", "damaged.pdf"),
                     ("E", "gone.html"))]
            (folder / "staged.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            kb = {"name": "demo", "kb": "kb/demo", "staging": "kb/demo/staged.jsonl",
                  "files_dir": "_local/sources/demo"}

            def acquire(args, **kwargs):
                refused = args[args.index("--id") + 1] == "B"
                return SimpleNamespace(returncode=int(refused), stderr="digest differs\n" if refused else "", stdout="")

            with patch.object(promote_sources, "ROOT", root), patch.object(
                    promote_sources, "targets", return_value=({}, {"demo": kb})), patch.object(
                    promote_sources.subprocess, "run", side_effect=acquire):
                result = promote_sources.promote("targets.json", "demo", 2, 10)
                named = promote_sources.promote("targets.json", "demo", 1, 10, ids=["D"])
            refused = {row["id"]: row for row in result["refused"]}
            self.assertEqual({key: row["stage"] for key, row in refused.items()},
                             {"B": "registration", "D": "page count", "E": "file absent"})
            self.assertEqual(refused["B"]["error"], "digest differs")
            self.assertTrue(refused["D"]["error"])
            self.assertEqual((result["promoted"], result["remaining"]), (["A"], 4))
            self.assertEqual(result["waiting"], [{"id": "C", "pages": 0}])
            text = promote_sources.refused_text(result["refused"])
            for part in ("3 staged sources not registered", "B, registration: digest differs", "E, file absent"):
                self.assertIn(part, text)
            # --ids registers a PDF without a readable page count, and its page count stays unknown.
            self.assertEqual((named["promoted"], named["pdf_pages"]), (["D"], 0))
            self.assertNotIn("D", [row["id"] for row in named["refused"]])
