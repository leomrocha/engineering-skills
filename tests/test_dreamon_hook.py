"""A typed DreamOn run runs the code steps in the prompt hook and gives the client agent the waiting assignments."""
import io
import json
import os
import re
import time
from contextlib import closing, redirect_stdout
from unittest import mock

try:
    from .test_dreamon_answers import AnswerTest, BENCH
except ImportError:
    from test_dreamon_answers import AnswerTest, BENCH

from harness import cli, commands, dreamon_run as runner
from harness.state import Store

AGENT = "engineering-skills:dreamon-helper"
# The fixture of the answer tests holds its own tests. This module runs only the tests of the hook.
BASE = type("HookBase", (AnswerTest,), {name: None for name in dir(AnswerTest) if name.startswith("test_")})
del AnswerTest


class HookTest(BASE):
    def setUp(self):
        super().setUp()
        self.session = Store(self.root, session="live-session")
        limits = self.store.base / "dreamon-limits.json"
        limits.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        limits.write_text('{"helper_seconds": 1}')      # No helper answers here, so the run waits one second.
        limits.chmod(0o600)

    def prompt(self, line, **extra):
        return cli.prompt_hook(self.session, dict(hook_event_name="UserPromptSubmit", prompt=line, **extra))

    def context(self, reply):
        self.assertNotIn("decision", reply)
        return reply["hookSpecificOutput"]["additionalContext"]

    def ended(self, ident):
        """Wait for the end of the run that the hook started and return its record."""
        end = time.monotonic() + 120
        while time.monotonic() < end:
            with closing(runner.database(self.store, False)) as db:
                saved = runner.last_pass(db, "run")
            if saved and saved["id"] == ident and saved["finished_at"]:
                return saved
            time.sleep(0.05)
        self.fail((self.store.base / runner.RUN_OUTPUT).read_text())

    def main(self, *argv, tty=False, answer=None):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch("harness.cli.Store", lambda session=None: Store(self.root, session=session)), \
                mock.patch("sys.argv", ["eng_sk", *argv]), mock.patch("sys.stdin.isatty", return_value=tty), \
                mock.patch("sys.stdout", output), mock.patch("sys.stderr", errors), \
                mock.patch.object(output, "isatty", lambda: tty), mock.patch.object(errors, "isatty", lambda: tty), \
                mock.patch("builtins.input", lambda: answer(errors.getvalue()) if answer else ""):
            code = cli.main()
        return code, output.getvalue(), errors.getvalue()

    def test_both_command_names_start_a_run_and_name_its_assignment_without_evidence_text(self):
        for line in ("/eng_sk_dreamon run", "/engineering-skills:eng_sk_dreamon run"):
            with self.subTest(line=line):
                text = self.context(self.prompt(line))
                self.ended(re.search(r"\b[a-f0-9]{32}\b", text)[0])
                ident, = runner.command(self.session, ["status"])["helper_assignments"]
                for part in (AGENT, "eng_sk --session live-session /eng_sk_dreamon review --assignment ID",
                             "eng_sk --session live-session record", "dreamon_advice", "helper_assignments",
                             "eng_sk --session live-session /eng_sk_dreamon run", "permits 10 helpers at one time", "local commits in this project"):
                    self.assertIn(part, text)
                for evidence in ("leaves out the exact limit", BENCH, "pump/limit.py"):
                    self.assertNotIn(evidence, text)
                read = runner.command(self.session, ["review", "--assignment", ident])
                self.assertEqual(read["packet"]["assignment"], ident)
        self.assertIn("Assignment IDs without an answer now: " + ident, text)

    def test_the_run_asks_for_one_helper_for_each_file(self):
        self.write("pump/start.py", "def start():\n    return True\n")
        self.git("add", "pump/start.py")
        self.git("commit", "-qm", "start")
        cases = (("pump/limit.py", "The lower alarm threshold excludes zero flow."),
                 ("pump/start.py", "The motor remains active after the emergency signal."),
                 ("pump/start.py", "The display uses the wrong language for a warning."),
                 ("agent reply", "The report omits the supplier reference."))
        for number, (name, text) in enumerate(cases, 2):
            self.log(kind="failure", case=f"pump-{number}", component=name, outcome="not fixed", text=text)
        self.ended(re.search(r"\b[a-f0-9]{32}\b", self.context(self.prompt("/eng_sk_dreamon run")))[0])
        status = runner.command(self.session, ["status"])
        groups = status["helper_groups"]
        alone, = [name for name in groups if not name.startswith("same file: ")]
        self.assertEqual({name: len(idents) for name, idents in groups.items()},
                         {"same file: pump/limit.py": 2, "same file: pump/start.py": 2, alone: 1})
        self.assertEqual(groups[alone], [alone])
        self.assertEqual(sorted(sum(groups.values(), [])), sorted(status["helper_assignments"]))
        text = self.context(self.prompt("/eng_sk_dreamon run"))
        for part in ("For each group, start one `" + AGENT, "one assignment after the other", "own answer and its own test"):
            self.assertIn(part, text)
        self.assertNotIn("For each assignment ID, start one", text)
        named = re.search("without an answer now: (.*)[.] A semicolon", text)[1]
        self.assertEqual(sorted(len(part.split()) for part in named.split("; ")), [1, 2, 2])
        self.assertNotIn("pump/", text)

    def test_helper_limit_of_the_caller_bounds_the_started_helpers(self):
        reply = self.prompt("/eng_sk_dreamon run --helpers 0")
        self.assertEqual(reply["decision"], "block")
        self.assertEqual(self.ended(json.loads(reply["reason"])["run"])["helpers_started"], 0)

    def test_run_without_helper_assistance_blocks_with_the_run_and_its_commands(self):
        with self.store.transaction() as state:
            state.setdefault("dreamon", {})["agent_assistance"] = dict(master="off")
        reply = self.prompt("/eng_sk_dreamon run")
        self.assertEqual(reply["decision"], "block")
        value = json.loads(reply["reason"])
        self.assertEqual((value["status"], value["status_command"], value["stop_command"]),
                         ("RUNNING", "eng_sk --session live-session /eng_sk_dreamon status",
                          "eng_sk --session live-session /eng_sk_dreamon stop"))
        saved = self.ended(value["run"])
        self.assertEqual((saved["examined"], saved["total"]), (1, 1))
        self.assertEqual(commands.waiting_helpers_sentence(self.session), "")

    def test_status_gives_sentences_and_a_replay_runs_nothing(self):
        reply = self.prompt("/eng_sk_dreamon status")
        self.assertEqual(reply["decision"], "block")
        self.assertIn("DreamOn waits, because automatic full mode is off.", reply["reason"])
        with mock.patch("harness.dreamon_run.command") as launch, mock.patch("harness.dreamon_run.start", launch):
            replay = self.prompt("/eng_sk_dreamon run", replay=True)
            self.assertEqual(json.loads(replay["reason"])["status"], "PREVIEW")
            for line in ("/eng_sk_dreamon run --iterations 2", "/eng_sk_dreamon on automatic-full"):
                self.assertIn(json.loads(self.prompt(line)["reason"])["status"], ("BLOCKED", "PREVIEW"))
            launch.assert_not_called()

    def test_terminal_says_that_helpers_are_unavailable(self):
        code, output, errors = self.main("/eng_sk_dreamon", "run", tty=True)
        value = json.loads(output)
        self.assertIn("Helpers are unavailable in this terminal. 1 assignments stay saved.", value["helpers"], errors)
        # The terminal session holds no assignment, so the next client session starts the helper.
        self.assertEqual((value["helpers_started"], value["helpers_waiting"]), (0, 1))
        client = Store(self.root, session="client")
        self.assertEqual(runner.command(client, ["run"])["helpers_started"], 1)
        sentence = commands.waiting_helpers_sentence(Store(self.root, session="later"))
        self.assertEqual(sentence, "DreamOn: 1 helper assignment has no answer. "
                                   "The command `/eng_sk_dreamon run` starts the helpers.")
        code, output, errors = self.main("/eng_sk_dreamon", "run")
        self.assertNotIn("helpers", json.loads(output))

    def test_only_a_terminal_confirmation_changes_automatic_full_mode(self):
        full = lambda: self.store.snapshot().get("dreamon_stages", {}).get("automatic_full")
        for argv in (("/eng_sk_dreamon", "on", "automatic-full"), ("control", "/eng_sk_dreamon on automatic-full")):
            code, output, errors = self.main(*argv)
            self.assertNotEqual(code, 0, output)
            self.assertIn("Only the owner changes this mode", errors)
            self.assertIsNone(full())
        typed = lambda shown: re.findall(r"apply [a-f0-9]{8}", shown)[-1]
        code, output, errors = self.main("/eng_sk_dreamon", "on", "automatic-full", tty=True, answer=lambda shown: "no")
        self.assertEqual(json.loads(output)["status"], "CANCELLED")
        self.assertIsNone(full())
        for action, expected in (("on", True), ("off", False)):
            code, output, errors = self.main("/eng_sk_dreamon", action, "automatic-full", tty=True, answer=typed)
            self.assertEqual((code, full()), (0, expected), errors)

    def test_run_option_forms(self):
        for line, args in (("run --helpers 3", ("run", "--helpers", "3")),
                           ("run --iterations 2 --helpers 3", ("run", "--helpers", "3", "--iterations", "2")),
                           ("run --fixes 2 --helpers 3", ("run", "--helpers", "3", "--fixes", "2")),
                           ("run --focus high", ("run", "--focus", "high")),
                           ("run --fixes 2 --focus kb/a.py --area memory --focus 'two words'",
                            ("run", "--focus", "kb/a.py", "--focus", "two words", "--fixes", "2", "memory")),
                           ("review --focus memory", ("review", "--focus", "memory")),
                           ("review --focus high --material", ("review", "--focus", "high", "--material")),
                           ("run --helpers 3 --area engine", ("run", "--helpers", "3", "engine")),
                           ("off automatic-full", ("off", "automatic-full"))):
            self.assertEqual(commands.parse("/eng_sk_dreamon " + line).dreamon_args, args)
        for line in ("run --helpers", "run --helpers x", "run --helpers 1 --helpers 2", "run --fixes", "run --fixes x", "on automatic-full engine",
                     "run --focus", "run --focus --fixes 2", "review --focus high engine --documented", "status --focus high",
                     "run --focus high --finding 0123"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                commands.parse("/eng_sk_dreamon " + line)
