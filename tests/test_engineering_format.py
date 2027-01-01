"""Run the renderer of the skill engineering-format on complete and incomplete records."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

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
