"""The command DreamOn through its terminal command and the prompt hook, in a separate project with its own home folder."""
from contextlib import contextmanager
import difflib
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PACKAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PACKAGE), str(PACKAGE / "tests")]
import test_share_improvement  # noqa: E402

AREAS = ("engine", "project", "memory", "knowledge")
OFF = {area: dict(on=False, auto=False) for area in AREAS}
LOGBOOK = "skills/verified-improvement/logbook.py"


class Project(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / "plant"
        self.root.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("ENGINEERING_", "GIT_", "IMPROVEMENT_", "APPLY_"))}
        self.env.update(HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state"), XDG_CONFIG_HOME=str(self.home / "config"),
                        XDG_CACHE_HOME=str(self.home / "cache"))

    def run_program(self, name, *arguments, text="", code=0):
        done = subprocess.run([sys.executable, "-B", str(PACKAGE / name), *map(str, arguments)], cwd=self.root, env=self.env, input=text,
                              text=True, capture_output=True, timeout=300)
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done

    def eng(self, *arguments, record=None, code=0):
        done = self.run_program("scripts/eng_sk.py", *arguments, text="" if record is None else json.dumps(record), code=code)
        return json.loads(done.stderr if code == 2 else done.stdout)

    def dreamon(self, words, code=0):
        if words == "stats":
            return self.eng("/eng_sk_dreamon", "export", "stats", code=code)
        return self.eng("/eng_sk_dreamon", "area", *words.split(), code=code)

    def prompt(self, words, **fields):
        event = dict(hook_event_name="UserPromptSubmit", prompt=words, cwd=str(self.root), **fields)
        return json.loads(self.run_program("scripts/eng_sk.py", "hook", text=json.dumps(event)).stdout)

    def git(self, *arguments):
        return subprocess.run(["git", "-C", str(self.root), *arguments], env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        return path

    def repository(self, engine=False, ignore="tmp/\n_local/\n.engineering-skills/\n__pycache__/\n"):
        self.write("pump/limit.py", "def limit(torque):\n    return torque > 60\n")
        self.write(".gitignore", ignore)
        if engine:
            self.write("tools/improvement-loop/targets.json", dict(engine=[dict(name="pump", kind="files", paths=["pump"])]))
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.org")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "first")

    def add(self, *texts, **fields):
        for text in texts:
            entry = dict(kind="finding", author="tester", project="plant", component="pump/limit.py", outcome="not fixed", text=text, **fields)
            self.run_program(LOGBOOK, "_local/project-log", "append", text=json.dumps(entry))

    def pointers(self):
        return json.loads(self.run_program(LOGBOOK, "_local/project-log", "pointers").stdout)["readers"]

    def journal(self):
        return self.root / "_local/state/state.json"

    def files(self):
        """Return each file below the home folder except files internal to Git."""
        return {str(path.relative_to(self.home)): path.read_bytes() for path in self.home.rglob("*") if path.is_file() and ".git/" not in str(path)}

    def lock(self):
        folder = self.journal().parent
        stream = (folder / "dreamon.lock").open("a")
        self.addCleanup(stream.close)
        fcntl.flock(stream, fcntl.LOCK_EX)
        (folder / "dreamon-run.json").write_text(json.dumps(dict(area="knowledge", start="2026-01-01T00:00:00+00:00")))
        return stream


class SettingsTest(Project):
    def test_each_area_goes_on_and_off_and_a_repeated_order_changes_nothing(self):
        status = self.dreamon("status")
        self.assertEqual({area: dict(on=row["on"], auto=row["auto"]) for area, row in status["areas"].items()}, OFF)
        self.assertEqual(self.files(), {})
        for area in AREAS:
            with self.subTest(area=area):
                first = self.dreamon(f"on {area}")["areas"]
                self.assertEqual(first, {**OFF, area: dict(on=True, auto=False)})
                before = self.journal().read_bytes()
                self.assertEqual(self.dreamon(f"on {area}")["areas"], first)
                self.assertEqual(self.journal().read_bytes(), before)
                self.assertEqual(self.dreamon(f"off {area}")["areas"], OFF)
                self.assertEqual(self.dreamon(f"off {area}")["areas"], OFF)
        self.assertEqual(json.loads(self.journal().read_bytes())["dreamon"], {})
        self.assertEqual(set(self.files()), {"plant/_local/state/state.json", "plant/_local/state/state.lock"})

    def test_a_journal_of_an_earlier_version_and_a_damaged_setting_read_as_off(self):
        self.eng("/eng_sk_llm", "off")
        state = json.loads(self.journal().read_text())
        self.assertNotIn("dreamon", state)
        for value in ([], dict(engine="on"), dict(engine=dict(on="yes", auto=True)), dict(memory=dict(auto=True))):
            with self.subTest(value=value):
                self.journal().write_text(json.dumps(dict(state, dreamon=value)))
                self.assertEqual({area: row["on"] or row["auto"] for area, row in self.dreamon("status")["areas"].items()}, dict.fromkeys(AREAS, False))
        self.dreamon("on engine")
        self.assertFalse(self.eng("/eng_sk_llm", "status")["policy"]["llm"])

    def test_a_wrong_form_stops_with_the_help_of_the_family(self):
        for words in ("on", "on pump", "on ENGINE", "run", "run engine now", "auto engine", "auto on pump", "share", "start engine"):
            with self.subTest(words=words):
                self.assertIn("Use /eng_sk_help dreamon.", self.dreamon(words, code=2)["reason"])
        self.assertFalse((self.home / "state").exists())

    def test_the_automatic_mode_needs_an_area_and_a_log_and_ends_with_the_area(self):
        self.dreamon("on memory")
        self.assertIn("eng_sk capture on", self.dreamon("auto on memory", code=2)["reason"])
        self.eng("capture", "on")
        self.assertIn("is off", self.dreamon("auto on engine", code=2)["reason"])
        self.assertEqual(self.dreamon("auto on memory")["areas"]["memory"], dict(on=True, auto=True))
        self.assertEqual(self.dreamon("auto off memory")["areas"]["memory"], dict(on=True, auto=False))
        self.dreamon("auto on memory")
        self.dreamon("off memory")
        self.assertEqual(self.dreamon("on memory")["areas"]["memory"], dict(on=True, auto=False))


class RunTest(Project):
    def test_idle_issues_preserve_history_and_wait_for_real_work(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        for area in ("engine", "project"):
            self.dreamon(f"on {area}")
            reply = self.dreamon(f"run {area}")
            self.assertEqual((reply["status"], reply["iteration"], reply["next"]), ("IDLE", None, []))
            self.assertFalse((self.root / reply["folder"] / "iterations.jsonl").exists())
        self.add("New evidence", case="one")
        first = self.dreamon("run engine")
        self.assertEqual(first["status"], "STARTED")
        self.run_program(LOGBOOK, "_local/project-log", "append", text=json.dumps(dict(
            kind="correction", author="tester", project="plant", component="pump/limit.py",
            outcome="fixed", case="one", text="Correction with proof.")))
        closing = self.dreamon("run engine")
        self.assertEqual((closing["status"], closing["total"], len(closing["next"])), ("CONTINUED", 0, 1))
        subprocess.run(shlex.split(closing["next"][0]), cwd=self.root, env=self.env, check=True, capture_output=True)
        self.assertEqual(self.dreamon("run engine")["status"], "IDLE")
        self.add("New case", case="second")
        self.assertEqual(self.dreamon("run engine")["iteration"], 2)

    def test_a_refusal_before_the_start_writes_no_file(self):
        self.repository(engine=True)
        self.dreamon("on engine")
        self.dreamon("on memory")
        self.dreamon("off memory")
        before = self.files()
        self.assertIn("the area memory is off", self.dreamon("run memory", code=2)["reason"])
        self.assertEqual(self.files(), before)
        self.eng("/eng_sk_harness", "off")
        self.assertIn("harness off", self.dreamon("run engine", code=2)["reason"])
        self.assertFalse((self.root / "tmp").exists())

    def test_the_engine_starts_continues_and_ends_an_iteration(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        self.add("The limit 60 N m passes.", "The limit value gives no refusal.", case="torque-limit")
        self.dreamon("on engine")
        first = self.dreamon("run engine")
        self.assertEqual((first["status"], first["iteration"], first["folder"], first["total"], first["agents"]),
                         ("STARTED", 1, "tmp/improvement-loop/loops/engine", 1, None))
        self.assertEqual([command.split(" --out ")[0].rsplit(" ", 1)[1] for command in first["next"]], ["brief", "propose", "apply", "end"])
        self.assertEqual(self.dreamon("status")["areas"]["engine"]["iteration"]["state"], "unfinished")
        second = self.dreamon("run engine")
        self.assertEqual((second["status"], second["iteration"]), ("CONTINUED", 1))
        subprocess.run(first["next"][0], shell=True, check=True, cwd=self.root, env=self.env, capture_output=True)
        subprocess.run(first["next"][-1], shell=True, check=True, cwd=self.root, env=self.env, capture_output=True)
        area = self.dreamon("status")["areas"]["engine"]
        self.assertEqual((area["iteration"]["state"], area["issues_total"], area["issues"][0]["occurrences"]), ("ended", 1, 2))
        self.assertIn("repeated_issues", [row["measure"] for row in area["change"]])
        third = self.dreamon("run engine")
        self.assertEqual((third["status"], third["iteration"]), ("STARTED", 2))

    def test_the_project_has_its_own_targets_pointer_and_statistics(self):
        self.repository()
        self.eng("capture", "on")
        self.add("The limit 60 N m passes.", "The limit value gives no refusal.", case="torque-limit")
        self.dreamon("on project")
        reply = self.dreamon("run project")
        folder = self.root / "_local/improvement-loop/project"
        self.assertEqual((reply["status"], reply["folder"], reply["total"]), ("STARTED", "_local/improvement-loop/project", 1))
        targets = json.loads((folder / "targets.json").read_text())
        self.assertEqual(targets, dict(engine=[dict(name="project", kind="files", paths=[".gitignore", "pump"])]))
        pointers = self.pointers()
        self.assertEqual((pointers["improvement-project"]["waiting"], pointers["improvement"]["waiting"]), (0, 2))
        targets["engine"][0]["paths"] = [".gitignore"]
        (folder / "targets.json").write_text(json.dumps(targets))
        self.dreamon("run project")
        self.assertEqual(json.loads((folder / "targets.json").read_text()), targets)
        subprocess.run(reply["next"][-1], shell=True, check=True, cwd=self.root, env=self.env, capture_output=True)
        report = json.loads((folder / "iteration-1/report.json").read_text())
        self.assertEqual((report["identity"]["area"], report["statistics"]["iteration"]["area"]), ("project", "project"))

    def test_a_program_that_refuses_gives_its_complete_reason(self):
        for area in ("engine", "project", "knowledge"):
            self.dreamon(f"on {area}")
        before = self.files()
        self.assertIn("no source of the engine", self.dreamon("run engine", code=1)["reason"])
        self.assertIn("Git repository", self.dreamon("run project", code=1)["reason"])
        self.assertEqual(self.files(), {**before, "plant/_local/state/dreamon.lock": b""})
        self.repository(ignore="tmp/\n")
        self.assertIn("Git does not ignore", self.dreamon("run project", code=1)["reason"])
        self.write(".gitignore", "_local/\n")
        self.assertIn("no project log", self.dreamon("run project", code=1)["reason"])
        reply = self.dreamon("run knowledge", code=1)
        for words in ("_local/improvement-loop/knowledge/iteration.json", "Iteration input", "gaps.py"):
            self.assertIn(words, reply["reason"])

    def test_the_memory_runs_with_programs_and_continues_after_a_stop(self):
        self.repository()
        self.eng("capture", "on")
        self.add("The seal leaks.")
        for name in ("a", "b"):
            self.eng("record", record=dict(id=name, object="Pump seal", result="It leaks.", failures=[dict(failure="leak", cause="wrong seat")]))
        self.dreamon("on memory")
        reply = self.dreamon("run memory")
        self.assertEqual((reply["status"], reply["iteration"], reply["total"], reply["cleanup"]["status"]), ("DONE", 1, 1, "done"), reply)
        self.assertEqual(self.pointers()["compaction"]["waiting"], 0)
        folder = self.root / "_local/improvement-loop/memory"
        measures = json.loads((folder / "iteration-1/report.json").read_text())["statistics"]["measure"]
        self.assertEqual([(row["name"], row["value"], row["unit"], row["cases"]) for row in measures],
                         [("repeated_causes", 1, "causes", 2), ("proposals_without_answer", 1, "proposals", 2)])
        path = folder / "iterations.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        path.write_text(json.dumps(dict(lines[0], end=None)) + "\n")        # the state of a run that stopped before its end
        self.assertEqual(self.dreamon("status")["areas"]["memory"]["iteration"]["state"], "unfinished")
        self.assertEqual(self.dreamon("run memory")["iteration"], 1)
        self.assertEqual(self.dreamon("run memory")["iteration"], 2)
        self.assertEqual([bool(json.loads(line)["end"]) for line in path.read_text().splitlines()], [True, True])
        self.assertEqual(json.loads(self.journal().read_text())["attempts"], {})
        stats = self.dreamon("stats")
        self.assertIn(("repeated_causes", "equal"), [(row["measure"], row["result"]) for row in stats["comparisons"]])
        self.assertTrue((self.root / stats["page"]).is_file())

    def test_the_memory_works_without_git_and_without_a_log(self):
        self.dreamon("on memory")
        self.assertIn("run AREA", self.dreamon("stats", code=1)["next"][0])
        reply = self.dreamon("run memory")
        self.assertEqual((reply["status"], reply["cleanup"]["status"], [row["source"] for row in reply["missing"]]),
                         ("DONE", "not applicable", ["project log"]))
        self.assertEqual(self.dreamon("status")["areas"]["memory"]["iteration"]["state"], "ended")
        self.assertEqual(self.dreamon("stats")["status"], "DONE")

    def test_a_damaged_list_of_iterations_stops_the_area_and_stays(self):
        self.dreamon("on memory")
        path = self.write("_local/improvement-loop/memory/iterations.jsonl", '{"iteration": 1\n')
        self.assertIn("line 1", self.dreamon("run memory", code=1)["reason"])
        self.assertEqual(path.read_text(), '{"iteration": 1\n')
        status = self.dreamon("status")
        self.assertIn("iterations of the area memory", [row["source"] for row in status["missing"]])
        self.assertTrue(status["areas"]["memory"]["on"])

    def test_a_second_start_names_the_running_area_and_a_stop_frees_the_lock(self):
        self.repository()
        self.dreamon("on memory")
        stream = self.lock()
        before = self.files()
        self.assertIn("the area knowledge runs", self.dreamon("run memory", code=2)["reason"])
        self.assertEqual(self.files(), before)
        self.assertEqual(self.dreamon("status")["running"], dict(area="knowledge", start="2026-01-01T00:00:00+00:00"))
        stream.close()
        self.assertIsNone(self.dreamon("status")["running"])
        self.assertEqual(self.dreamon("run memory")["status"], "DONE")

    def test_a_killed_command_leaves_the_lock_to_its_program(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        self.add("The limit 60 N m passes.")
        self.dreamon("on engine")
        self.dreamon("on memory")
        with self.held_log():
            process = subprocess.Popen([sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "/eng_sk_dreamon", "area", "run", "engine"], cwd=self.root,
                                       env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            lock = self.root / "tmp/improvement-loop/loops/engine/engine.lock"
            for _ in range(400):
                if lock.exists():
                    break
                time.sleep(.05)
            process.send_signal(signal.SIGKILL)
            process.wait()
            self.assertIn("the area engine runs", self.dreamon("run memory", code=2)["reason"])
        for _ in range(400):
            if self.dreamon("status")["running"] is None:
                break
            time.sleep(.05)
        reply = self.dreamon("run engine")
        self.assertEqual((reply["status"], reply["iteration"], reply["total"]), ("CONTINUED", 1, 1))

    @contextmanager
    def held_log(self):
        """Hold the lock of the project log: a program that reads the log waits until the end of the block."""
        fd = os.open(self.root / "_local/project-log", os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


class KnowledgeTest(Project):
    def setUp(self):
        super().setUp()
        import test_improve

        self.fixture = test_improve
        repo = test_improve.MeasureRepo()
        self.addCleanup(repo.close)
        self.repo, self.root, self.folder = repo, repo.root, repo.root / "_local/improvement-loop/knowledge"
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.org")
        self.dreamon("on knowledge")

    def give(self, **more):
        self.folder.mkdir(parents=True, exist_ok=True)
        entry = dict(kb="kb/demo", db="kb/demo/demo.sqlite3", build_out="_local/build", input=self.fixture.FIXTURE_INPUT,
                     target=self.fixture.FIXTURE_TARGET[:3], **more)
        (self.folder / "iteration.json").write_text(json.dumps(dict(iterations=[entry])))

    def test_a_wait_for_agents_a_continuation_and_a_second_iteration(self):
        build_out = self.fixture.write_build_state(self.repo)
        self.give()
        done = self.run_program("scripts/eng_sk.py", "/eng_sk_dreamon", "area", "run", "knowledge")
        first = json.loads(done.stdout)
        self.assertEqual((first["status"], first["iteration"], first["agents"]), ("WAITING_FOR_AGENTS", 1, 33), first)
        self.assertIn("maximum agent count: 33", done.stderr)
        self.assertTrue(first["waiting_for"])
        self.assertEqual(self.dreamon("status")["areas"]["knowledge"]["iteration"]["state"], "waiting for agents")
        (self.folder / "iteration.json").write_text("{}")       # an edit of the user belongs to the next iteration
        again = self.dreamon("run knowledge")
        self.assertEqual((again["status"], again["waiting_for"]), ("WAITING_FOR_AGENTS", first["waiting_for"]))
        for _ in range(10):
            for name in again["waiting_for"]:
                path = Path(name).expanduser()
                path.parent.mkdir(parents=True, exist_ok=True)
                value = dict(step=path.stem, open_work=[]) if path.parent.parent == build_out else dict(
                    finding=[], patch=None, tests=[], reason="No cause is known.", evidence=[], cause="not known")
                path.write_text(json.dumps(value))
            again = self.dreamon("run knowledge", code=None)
            if again["status"] != "WAITING_FOR_AGENTS":
                break
        self.assertEqual((again["status"], again["iteration"]), ("DONE", 1), again)
        self.assertTrue((self.root / again["report"]).is_file())
        self.assertIn("iterations is no list", self.dreamon("run knowledge", code=1)["reason"])
        self.give()
        self.assertEqual(self.dreamon("run knowledge")["iteration"], 2)

    def test_a_refused_input_and_its_correction(self):
        self.give(build="wrong")
        self.assertIn("key build unknown", self.dreamon("run knowledge", code=1)["reason"])
        self.give()
        self.assertEqual(self.dreamon("run knowledge")["iteration"], 1)

    def test_the_absent_input_names_the_knowledge_bases(self):
        self.write(".engineering-skills/data.json", dict(catalog="catalogue.json"))
        self.write("catalogue.json", dict(mosses="kb/demo/demo.sqlite3"))
        self.assertIn("mosses", self.dreamon("run knowledge", code=1)["reason"])


class AutomaticTest(Project):
    def settle(self, reader="compaction"):
        for _ in range(200):
            if self.pointers()[reader]["waiting"] == 0:
                return True
            time.sleep(.05)
        return False

    def test_a_prompt_collects_and_compacts_only_with_the_automatic_mode(self):
        self.eng("capture", "on")
        self.add("The seal leaks.")
        self.dreamon("on memory")
        self.prompt("Thank you, see you tomorrow.")
        time.sleep(1.5)
        self.assertEqual(self.pointers()["compaction"]["waiting"], 1)
        self.dreamon("auto on memory")
        self.prompt("Thank you, see you tomorrow.")
        self.assertTrue(self.settle())
        self.assertEqual(json.loads(self.journal().read_text())["attempts"], {})
        self.assertFalse((self.root / "_local/improvement-loop").exists())
        self.dreamon("auto off memory")
        self.add("The seal leaks again.")
        self.prompt("Thank you, see you tomorrow.")
        time.sleep(1.5)
        self.assertEqual(self.pointers()["compaction"]["waiting"], 1)

    def test_the_option_compact_belongs_to_collect(self):
        self.eng("capture", "on")
        self.add("The seal leaks.")
        self.assertNotIn("compaction", self.eng("capture", "collect"))
        compacted = self.eng("capture", "collect", "--compact")["compaction"]
        coverage, = compacted.pop("coverage")
        filename = coverage.pop("name")
        self.assertRegex(filename, r"^compaction-L0-1\.1-1\.1-[0-9a-f]{64}\.json$")
        self.assertTrue((self.root / "_local/project-log" / filename).is_file())
        self.assertEqual(coverage, dict(first="1:1", last="1:1", entries=1))
        self.assertEqual(compacted, dict(state="compacted", read=1, damaged=[], diagnostics=[], pending=0, pointer="1:1"))
        self.assertEqual(self.pointers()["compaction"]["waiting"], 0)
        self.assertIn("--compact belongs to", self.eng("capture", "status", "--compact", code=2)["reason"])

    def test_the_session_hook_collects_always_and_compacts_only_with_the_automatic_mode(self):
        import test_codex_session_start as session
        from harness import capture, session_start
        from harness.state import Store

        case = next(value for value in vars(session).values() if isinstance(value, type) and hasattr(value, "verify_source"))()
        self.addCleanup(case.doCleanups)
        case.setUp()
        project, nested, _, identity = case.bound
        raw = json.dumps(dict(hook_event_name="SessionStart", source="startup", cwd=str(nested), session_id="019c7714-3b77-74d1-9866-e1f484aae2ab")).encode()
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(nested)
        for automatic, starts in ((False, [dict(compact=False)]), (True, [dict(compact=True)])):
            with self.subTest(automatic=automatic):
                with Store(project).transaction() as state:
                    state["dreamon"] = dict(memory=dict(on=True, **(dict(auto=True) if automatic else {})))
                with mock.patch.object(capture, "start_collect") as start:
                    self.assertIsNotNone(session_start.context(PACKAGE, raw, "project", *identity))
                self.assertEqual([call.kwargs for call in start.call_args_list], starts)


class ReadTest(Project):
    def test_the_prompt_hook_previews_a_write_and_gives_a_short_status(self):
        self.dreamon("on engine")
        before = self.files()
        for words in ("area on memory", "area off engine", "area run engine", "area auto on engine", "area auto off engine", "export stats", "area share patch", "area share pr"):
            with self.subTest(words=words):
                reply = self.prompt(f"/eng_sk_dreamon {words}")
                self.assertEqual((reply["decision"], json.loads(reply["reason"])["status"]), ("block", "PREVIEW"))
        value = json.loads(self.prompt("/eng_sk_dreamon area status")["reason"])
        self.assertEqual((value["areas"]["engine"], value["running"], value["terminal"]), (dict(on=True, auto=False), None, "eng_sk /eng_sk_dreamon area status"))
        self.assertEqual(json.loads(self.prompt("/eng_sk_dreamon area review")["reason"])["status"], "BLOCKED")
        self.assertIn("/eng_sk_help dreamon", self.prompt("/eng_sk_dreamon area on pump")["reason"])
        self.assertEqual(self.files(), before)
        self.assertNotEqual(self.prompt("DreamOn is the name of the command.").get("decision"), "block")
        after = self.files()
        classifier_cache = r"cache/engineering-skills/worker/(?:classifier-\d+-[0-9a-f]{12}\.lock|worker\.log)"
        for path in after.keys() - before.keys():
            self.assertIsNotNone(re.fullmatch(classifier_cache, path), path)
        self.assertEqual({path: after[path] for path in after.keys() & before.keys()}, before)

    def test_status_and_review_write_nothing_and_name_a_damaged_log(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        self.add("The limit 60 N m passes.", "The limit value gives no refusal.", case="torque-limit")
        self.dreamon("on engine")
        self.dreamon("run engine")
        before = self.files()
        status = self.dreamon("status")
        self.assertEqual((status["log"]["entries"], status["log"]["issues"][0]["count"], status["log"]["readers"]["improvement"]), (2, 2, 0))
        self.assertEqual([row["cause"] for row in self.dreamon("review")["candidates"]], ["The limit 60 N m passes."])
        self.assertEqual(self.files(), before)
        (self.root / "_local/project-log/state.json").write_text("{")
        status = self.dreamon("status")
        self.assertIn("project log", [row["source"] for row in status["missing"]])
        self.assertEqual((status["areas"]["engine"]["on"], status["areas"]["engine"]["issues_total"]), (True, 1))
        self.assertIn("project log", [row["source"] for row in self.dreamon("review")["missing"]])

    def test_review_shows_the_gain_and_the_case_against_and_names_an_absent_part(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        self.add("The limit 60 N m passes.", "The limit value gives no refusal.", case="torque-limit")
        self.dreamon("on engine")
        self.dreamon("run engine")
        folder = "tmp/improvement-loop/loops/engine"
        test = ("import sys\nimport unittest\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pump'))\n"
                "import limit\n\n\nclass LimitTest(unittest.TestCase):\n    def test_equal(self):\n        self.assertTrue(limit.limit(60))\n")
        old = (self.root / "pump/limit.py").read_text()
        patch = "".join([*difflib.unified_diff(old.splitlines(True), old.replace("> 60", ">= 60").splitlines(True), "a/pump/limit.py", "b/pump/limit.py"),
                         "diff --git a/tests/test_limit.py b/tests/test_limit.py\nnew file mode 100644\n",
                         *difflib.unified_diff([], test.splitlines(True), "/dev/null", "b/tests/test_limit.py")])
        change = dict(finding=[dict(check="log.issue", item="torque-limit")], tests=["test_limit.LimitTest.test_equal"],
                      reason="Refuse the limit value", evidence=["pump/limit.py"], cause="The comparison leaves out the limit.")
        words = ("--root", self.root, "propose", "--out", folder, "--no-sandbox", "--change")
        full = dict(change, expected_gain="Refused limit values: 0 before, 1 expected.", against="A drive that needs exactly 60 N m stops.")
        def give(number, value):
            self.write(f"{folder}/iteration-1/changes/{number}.patch", patch)
            return self.write(f"{folder}/iteration-1/changes/{number}.json", dict(value, patch=f"{number}.patch"))

        for number, value in enumerate((full, change), 1):
            self.run_program("kb/engine_loop.py", *words, give(number, value))
        wrong = give(3, dict(change, against=3))
        self.assertIn("against is no text", self.run_program("kb/engine_loop.py", *words, wrong, code=2).stdout)
        rows = self.dreamon("review")["proposals"]
        self.assertEqual([(row["id"], row["expected_gain"], row["against"], row["count"], row["missing"]) for row in rows], [
            ("iteration-1/P-1", full["expected_gain"], full["against"], 2, []),
            ("iteration-1/P-2", None, None, 2, ["expected_gain", "against"])])
        subprocess.run(rows[0]["next"] + " --no-sandbox", shell=True, check=True, cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual([row["id"] for row in self.dreamon("review")["proposals"]], ["iteration-1/P-2"])
        self.write(f"{folder}/iteration-1/proposals/P-3.json", "{")
        reply = self.dreamon("review")
        self.assertEqual(([row["id"] for row in reply["proposals"]], [row["source"] for row in reply["missing"]]),
                         (["iteration-1/P-2"], [f"{folder}/iteration-1/proposals/P-3.json"]))
        self.assertEqual(self.dreamon("status")["areas"]["engine"]["issues"], [])

    def test_review_gives_the_command_that_answers_a_proposal_of_the_memory(self):
        for name in ("a", "b"):
            self.eng("record", record=dict(id=name, object="Pump seal", result="It leaks.", failures=[dict(failure="leak", cause="wrong seat")]))
        row, = self.dreamon("review")["proposals"]
        self.assertEqual((row["area"], row["kind"], row["count"], row["missing"]), ("memory", "rule", 2, ["test", "expected_gain", "against"]))
        answer = json.loads(shlex.split(row["next"])[2])
        self.eng("record", record=answer)
        self.assertEqual(self.dreamon("review")["proposals"][0]["decided"]["decision"], "DECISION")
        self.assertEqual(self.dreamon("status")["areas"]["memory"]["issues"], [])

    def test_the_folder_of_another_area_gives_a_refusal(self):
        self.repository(engine=True)
        self.eng("capture", "on")
        words = ("--root", self.root, "findings", "--out", "tmp/loop")
        self.run_program("kb/engine_loop.py", *words)
        self.assertIn("iterations of the area engine", self.run_program("kb/engine_loop.py", *words, "--area", "project", code=2).stdout)


class ShareTest(unittest.TestCase):
    """The commands share patch and share pr with the invented repository of tests/test_share_improvement.py."""

    def setUp(self):
        self.case = test_share_improvement.ShareTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def share(self, words, record=None, code=0):
        options = [] if record is None else ["--record"]
        done = subprocess.run([sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "control", *options, f"/eng_sk_dreamon area share {words}"],
                              cwd=self.case.project, env=self.case.env, input=json.dumps(record or {}), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stderr if code == 2 else done.stdout)

    def test_the_form_the_patch_the_approval_and_no_push(self):
        case = self.case
        form = self.share("patch")
        self.assertEqual(form["required"], ["package", "patch", "review", "text", "out"])
        self.assertIn("control --record", form["command"])
        case.write()                                        # it prepares the inputs
        shutil.rmtree(case.out)
        record = dict(package=str(case.work / "base.zip"), patch="../change.patch", review=str(case.work / "review.json"),
                      text=str(case.work / "text.md"), out=str(case.out))
        # An unknown field gives a warning on the error output, and the command uses the other fields.
        self.assertNotEqual(self.share("patch", dict(record, push=True))["status"], "BLOCKED")
        self.assertTrue((case.out / "improvement.patch").is_file())
        case.repository()
        request = dict(out=str(case.out), repository="sample-org/sample-tools", base="main", head="state-units", clone=str(case.clone))
        waiting = self.share("pr", request)
        self.assertEqual((waiting["status"], waiting["title"]), ("WAITING_FOR_APPROVAL", test_share_improvement.TITLE))
        self.assertIn("Store both values with their units.", waiting["diff"])
        self.assertIn("the approval belongs to another text", self.share("pr", dict(request, approve="0" * 64), code=1)["reason"])
        self.assertEqual(self.share("pr", dict(request, approve=waiting["approval"]))["status"], "PREPARED")
        self.assertEqual(case.git("branch", "--list", folder=case.remote), "* main")

    def test_a_wrong_record_and_a_private_name_stop(self):
        self.assertIn("absent fields", self.share("pr", dict(out="x"), code=2)["reason"])
        self.assertIn("needs a list of texts", self.share("patch", dict.fromkeys(("package", "patch", "review", "text", "out"), "x")
                                                         | dict(accept="a"), code=2)["reason"])
        case = self.case
        case.write()
        shutil.rmtree(case.out)
        reply = self.share("patch", dict(package=str(case.work / "base.zip"), patch=str(case.work / "change.patch"), review=str(case.work / "review.json"),
                                         text=str(case.work / "text.md"), out=str(case.out), private_term=["pressure"]), code=1)
        self.assertEqual(reply["status"], "BLOCKED")
        self.assertTrue(reply["private"])


if __name__ == "__main__":
    unittest.main()
