"""Run the renderer of the skill engineering-format on complete and incomplete records."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/engineering-format"
ENGLISH = "| Task ID | Name | What it is | Work done | Work todo | Problems | Model | Status |\n"
FRENCH = "| ID de tâche | Nom | Définition | Travail effectué | Travail à faire | Problèmes | Modèle | Statut |\n"


class RenderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.record = dict(result="The gauge check is complete.", component="Fixture gauge", detail="Reading",
                           classification="observed fact", conditions="8 kPa", claim="8 kPa", issuer="Fixture log",
                           locator="row 2", task_id="1.1", what="Reading of one gauge", action="Read gauge", todo="-", problems="-", model="Fixture model", state="DONE")

    def run_render(self, *args, script=SKILL / "render.py", cwd=None):
        env = dict(os.environ, HOME=str(self.work / "home"), PYTHONIOENCODING="utf-8")
        for name in ("CONFIG", "STATE", "CACHE", "DATA"):
            env[f"XDG_{name}_HOME"] = str(self.work / name.lower())
        return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], cwd=cwd or self.work, env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def render(self, template, record, **options):
        path = self.work / "record.json"
        path.write_text(json.dumps(record))
        return self.run_render(template, path, **options)

    def without(self, *names):
        return {key: value for key, value in self.record.items() if key not in names}

    def test_complete_record_gives_the_template_text_only(self):
        fields = self.without("task_id", "what", "action", "todo", "problems", "model", "state")
        run = self.render("decision", fields)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(run.stdout, "# Decision\n\nThe gauge check is complete.\n\n"
                         "1. Component and scope — Fixture gauge.\n2. Owner decision and dissent — Reading.\n"
                         "3. Evidence class — observed fact.\n4. Conditions and units — 8 kPa.\n"
                         "5. Source claim — 8 kPa (Fixture log, row 2).\n")

    def test_absent_fields_stay_absent_and_the_text_names_each_one(self):
        for template, names, marks in (
                ("decision", ("detail", "conditions"), ("Owner decision and dissent", "Conditions and units")),
                ("evidence", ("classification",), ("Evidence class",)),
                ("requirement", ("result",), ("result line",)),
                ("execution-status", ("component",), ("Component and scope, column Name",))):
            for record in (self.without(*names), dict(self.record, **dict.fromkeys(names)),
                           dict(self.record, **dict.fromkeys(names, " "))):
                with self.subTest(template=template, record=record):
                    run = self.render(template, record)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertIn("(not supplied)", run.stdout)
                    self.assertIn("## Fields without a value in the record", run.stdout)
                    for name, mark in zip(names, marks):
                        self.assertIn(f"- `{name}`: no value for {mark}\n", run.stdout)
                    self.assertEqual(run.stderr, f"missing fields: {', '.join(names)}\n")

    def test_empty_record_renders_with_each_field_absent(self):
        run = self.render("verification", {})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.count(": no value for "), 8)

    def test_field_outside_the_template_stays_in_the_text(self):
        run = self.render("verification", dict(self.record, limit={"upper": "10 kPa"}, note="Read twice"))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        section = run.stdout.split("## Fields outside this template\n\n")[1]
        self.assertIn('- `limit`: {"upper": "10 kPa"}\n', section)
        self.assertIn("- `note`: Read twice\n", section)

    def test_unknown_evidence_class_stays_visible_with_the_known_classes(self):
        run = self.render("evidence", dict(self.record, classification="rumor"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("3. Evidence class — rumor.\n", run.stdout)
        self.assertIn("The evidence class `rumor` is outside the known classes: observed fact, source claim", run.stdout)

    def test_input_that_is_no_json_object_gives_a_message(self):
        for text, message in (("[1]", "the record is no JSON object"), ("{", "cannot read the record")):
            with self.subTest(text=text):
                path = self.work / "record.json"
                path.write_text(text)
                run = self.run_render("decision", path)
                self.assertEqual((run.returncode, run.stdout), (2, ""))
                self.assertIn(message, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
        run = self.run_render("decision", self.work / "absent.json")
        self.assertEqual(run.returncode, 2)
        self.assertNotIn("Traceback", run.stderr)

    def test_status_header_is_english_and_another_language_needs_a_request(self):
        for language, header, note in ((None, ENGLISH, False), ("en", ENGLISH, False), ("fr", FRENCH, False),
                                       ("fr-FR", FRENCH, False), ("de", ENGLISH, True), ("../fr", ENGLISH, True)):
            with self.subTest(language=language):
                run = self.render("execution-status", dict(self.record, language=language))
                self.assertEqual((run.returncode, run.stderr), (0, ""))
                self.assertIn(header, run.stdout)
                self.assertEqual("template exists for the language" in run.stdout, note)
        run = self.render("execution-status", self.record)
        self.assertTrue(run.stdout.endswith(ENGLISH + "|---|---|---|---|---|---|---|---|\n"
                                            "| 1.1 | Fixture gauge | Reading of one gauge | Read gauge | - | - | Fixture model | DONE |\n"))

    def test_old_wave_alias_supplies_task_id(self):
        run = self.render("execution-status", dict(self.without("task_id"), wave="1.1"))
        self.assertEqual(run.stderr, "")
        self.assertIn("| 1.1 | Fixture gauge |", run.stdout)

    def test_status_missing_cells_keep_evidence_and_old_plan(self):
        run = self.render("execution-status", dict(self.without("todo", "problems"), plan="COMPLETE", state="RUNNING"))
        self.assertIn("| Read gauge | - | - | Fixture model | RUNNING |", run.stdout)
        self.assertIn("`todo`: no value for column Work todo", run.stdout)
        self.assertIn("`problems`: no value for column Problems", run.stdout)
        self.assertIn("`plan`: COMPLETE", run.stdout)
        self.assertEqual(run.stderr, "missing fields: todo, problems\n")

    def status_record(self, ids, *rows):
        return dict(period="current session", scope="status fixture",
                    inventory_source=dict(locator="fixture-plan.md", revision="R1"),
                    inventory=[dict(task_id=ident, component=f"Task {ident}", what=f"Definition of {ident}") for ident in ids],
                    rows=[dict(row, evidence=dict(task_id=row["task_id"], period="current session",
                                                 scope="status fixture", inventory_revision="R1",
                                                 locator=f"receipt {row['task_id']}")) for row in rows])

    def status_table(self, run, rows):
        self.assertEqual(run.returncode, 0, run.stderr)
        table = [line for line in run.stdout.splitlines() if line.startswith("|")]
        self.assertEqual(len(table), len(rows) + 2, run.stdout)
        self.assertEqual([line.split("|")[1].strip() for line in table[2:]], rows)
        return dict(zip(rows, table[2:]))

    def test_status_checks_omitted_duplicate_and_unexpected_tasks(self):
        record = self.status_record("ABC", dict(task_id="A", state="DONE", action="The check gives PASS."),
                                    dict(task_id="A", state="FAILED"), dict(task_id="X", state="DONE"))
        run = self.render("execution-status", record)
        rows = self.status_table(run, ["A", "B", "C"])
        self.assertIn("Draft repeats task ID A.", run.stderr)
        self.assertIn("Unexpected task ID X.", run.stderr)
        for ident in ("B", "C"):
            self.assertIn(f"Missing draft task ID {ident}.", run.stderr)
            self.assertIn("Missing execution receipt for this task.", rows[ident])
        self.assertTrue(all(row.endswith("| UNKNOWN |") for row in rows.values()))
        self.assertNotIn("The check gives PASS.", rows["A"])

    def test_status_checks_states_and_keeps_each_supported_work_field(self):
        invalid = ("VERIFIED", "VIOLATION", "PARTIALLY FIXED", "REPORTING FIXED", "PARTIAL")
        draft = [dict(task_id=ident, state=state) for ident, state in zip("ABCDE", invalid)]
        draft.extend([dict(task_id="F", state="DONE", action="Check result PASS.", executed=True),
                      dict(task_id="G", state="RUNNING", action="Inspected the file.", todo="Verify the package."),
                      dict(task_id="H", state="READY"), dict(task_id="I", state="WAITING"),
                      dict(task_id="J", state="READY", assignee="Fixture agent"),
                      dict(task_id="K", state="WAITING", dependency="Task J"),
                      dict(task_id="L", action="Read the first receipt.", model="Fixture model")])
        run = self.render("execution-status", self.status_record("ABCDEFGHIJKL", *draft))
        rows = self.status_table(run, list("ABCDEFGHIJKL"))
        for ident, state in zip("ABCDE", invalid):
            self.assertIn(f"Invalid work state {state}.", rows[ident])
            self.assertTrue(rows[ident].endswith("| UNKNOWN |"))
        self.assertIn("| Check result PASS. | - | - | UNKNOWN | DONE |", rows["F"])
        self.assertIn("| Inspected the file. | Verify the package. | - | UNKNOWN | RUNNING |", rows["G"])
        self.assertIn("READY requires a named assignee.", rows["H"])
        self.assertIn("WAITING requires a named dependency.", rows["I"])
        self.assertIn("| Assignee: Fixture agent | - | - | READY |", rows["J"])
        self.assertIn("| Dependency: Task J | - | WAITING |", rows["K"])
        self.assertIn("| Read the first receipt. |", rows["L"])
        self.assertTrue(rows["L"].endswith("| Fixture model | UNKNOWN |"))

    def test_status_retains_independent_work_and_recovers_current_evidence(self):
        record = self.status_record("BC", dict(task_id="B", state="DONE", action="Built the candidate."),
                                    dict(task_id="C", state="DONE", action="Recorded the findings."))
        record["rows"][1]["evidence"]["inventory_revision"] = "stale"
        partial = self.render("execution-status", record)
        previous = self.status_table(partial, ["B", "C"])
        self.assertIn("Execution receipt conflicts with the report on inventory revision.", previous["C"])
        self.assertNotIn("Recorded the findings.", previous["C"])
        record["rows"][1]["evidence"]["inventory_revision"] = "R1"
        recovered = self.render("execution-status", record)
        current = self.status_table(recovered, ["B", "C"])
        self.assertEqual(current["B"], previous["B"])
        self.assertIn("| Recorded the findings. | - | - | UNKNOWN | DONE |", current["C"])
        self.assertEqual(recovered.stderr, "")
        unavailable = self.render("execution-status", dict(record, rows=record["rows"][:1],
                                                            inventory_gap="The plan reference has a stale revision."))
        remaining = self.status_table(unavailable, ["B"])
        self.assertIn("Built the candidate.", remaining["B"])
        self.assertIn("Task coverage is unknown.", unavailable.stdout)
        self.assertIn("The plan reference has a stale revision.", unavailable.stdout)
        self.assertIn("Period: current session", unavailable.stdout)

    def test_status_preserves_verified_facts_when_inventory_metadata_is_missing(self):
        record = self.status_record("BC", dict(task_id="B", state="DONE", action="Built the candidate."),
                                    dict(task_id="C", state="RUNNING", action="Read the first finding."))
        record["inventory_source"].pop("locator")
        record["rows"][1]["evidence"].pop("inventory_revision")
        report = self.render("execution-status", record)
        rows = self.status_table(report, ["B", "C"])
        self.assertIn("Task coverage is unknown.", report.stdout)
        self.assertIn("The report record lacks inventory source locator.", report.stdout)
        self.assertIn("| Built the candidate. | - | - | UNKNOWN | DONE |", rows["B"])
        self.assertIn("| Read the first finding. | - | Execution receipt lacks inventory revision. |", rows["C"])
        self.assertTrue(rows["C"].endswith("| UNKNOWN |"))
        self.assertEqual(report.stdout.count("Execution receipt lacks inventory"), 1)
        record["inventory_source"]["locator"] = "fixture-plan.md"
        record["rows"][1]["evidence"]["inventory_revision"] = "R1"
        repaired = self.render("execution-status", record)
        current = self.status_table(repaired, ["B", "C"])
        self.assertEqual(current["B"], rows["B"])
        self.assertIn("| Read the first finding. | - | - | UNKNOWN | RUNNING |", current["C"])
        self.assertEqual(repaired.stderr, "")

    def test_status_escapes_cells_and_renders_in_an_independent_skill_copy(self):
        copy = self.work / "engineering-format"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        record = self.status_record("B", dict(task_id="B", state="RUNNING",
                                             action="C:\\work | phase 1\r\n<details> [label](https://example.invalid)"))
        run = self.render("execution-status", dict(record, language="fr"), script=copy / "render.py")
        rows = self.status_table(run, ["B"])
        self.assertIn(FRENCH, run.stdout)
        self.assertIn(r"C:\\work \| phase 1<br>&lt;details&gt;", rows["B"])
        html = MarkdownIt("commonmark", {"html": True}).enable("table").render(run.stdout)
        self.assertEqual(html.count("<td>"), 8)
        self.assertIn(r"C:\work | phase 1<br>&lt;details&gt;", html)
        self.assertNotIn("<a href=", html)

    def test_report_of_an_installed_copy_runs_through_the_bound_runtime(self):
        project = self.work / "project"
        copy = project / ".claude/skills/engineering-format"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        request = {"request_id": "fixture-1", "original_request": "Report the fixture stage status.",
                   "view": "progress", "sections": [{"kind": "progress", "data": {
                       "receipt_id": "fixture-measure-1", "stage": "comparison", "stage_state": "VERIFIED",
                       "check_state": "VERIFIED", "approval_state": "NOT_APPLICABLE",
                       "scope": "synthetic fixture comparison"}}]}
        run = self.render("report", request, script=copy / "render.py", cwd=project)
        self.assertEqual((run.returncode, run.stdout), (2, ""))
        self.assertIn("scripts/bind_runtime.py --project PROJECT --runtime PACKAGE_ROOT", run.stderr)
        self.assertNotIn("Traceback", run.stderr)

        bound = self.run_render("--project", project, "--runtime", ROOT, cwd=project,
                                script=ROOT / "installers/multiclient/adapter/bind_runtime.py")
        self.assertEqual(bound.returncode, 0, bound.stderr)
        run = self.render("report", request, script=copy / "render.py", cwd=project)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("fixture-measure-1", run.stdout)


if __name__ == "__main__":
    unittest.main()
