"""Exercise the source launcher and Engineering Format report projection."""

from copy import deepcopy
import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import cli, reporting
from harness.state import Store


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "eng_sk.py"
RENDERER = ROOT / "skills" / "engineering-format" / "render.py"
MEASUREMENT = ("Four roof support contacts differ by 0.576 mm (nominal model).\n\n"
               "Source — fixture-model (R1), Section 2")


def pointer(ident, *, kind="project", revision="R1", locator="Section 2"):
    return dict(kind=kind, id=ident, revision=revision, locator=locator)


def rule(field, action, when=None):
    value = dict(field=field, action=action)
    if when:
        value["when"] = dict(field=when[0], equals=when[1])
    return value


def section(kind, data, **metadata):
    return dict(kind=kind, data=data, **metadata)


def legacy(label):
    return section("answer", dict(question=label, locator="§2", answers=["Measured clearance is 3 mm."]))


def measurement(**overrides):
    data = dict(object="Four roof support contacts", quantity=0.576, unit="mm", relationship="differ by",
                conditions="nominal model", source=pointer("fixture-model"),
                assessment=dict(status="OPEN"), tolerance=dict(status="UNDEFINED"))
    return section("measurement", dict(data, **overrides))


def request(*sections, view=None, **options):
    structure = dict(request_id="report-check", original_request="Report the supplied observations",
                     sections=list(sections), **options)
    if view is not None:
        structure["view"] = view
    return structure


HIDE_OPEN = rule("assessment", "hide", ("assessment.status", "OPEN"))
HIDE_UNDEFINED = rule("tolerance", "hide", ("tolerance.status", "UNDEFINED"))


class ReportProjectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.home = self.root / "home"
        self.config = self.root / "config"
        self.environment = dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home / ".codex"),
                                XDG_STATE_HOME=str(self.root / "state"), XDG_CONFIG_HOME=str(self.config))
        for key in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            self.environment.pop(key, None)
        # A store of the test process writes its state below the temporary folder, not below the home folder of the user.
        change = patch.dict(os.environ, self.environment, clear=True)
        change.start()
        self.addCleanup(change.stop)
        self.global_file = self.config / "engineering-skills" / "report-visibility.json"
        self.project_file = self.project / ".engineering-skills" / "report-visibility.json"

    def run_process(self, program, *args, data=None, raw=None, code=0, environment=None):
        value = raw if raw is not None else (json.dumps(data) if data is not None else "")
        result = subprocess.run(
            [sys.executable, "-B", str(program), *args], input=value,
            cwd=self.project, env=environment or self.environment,
            capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def report(self, data, *, rendered="markdown", code=0, environment=None):
        args = ("--view", rendered) if rendered else ()
        return self.run_process(LAUNCHER, "report", *args, data=data, code=code, environment=environment)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        path.chmod(0o600)

    def control(self, command):
        return json.loads(self.run_process(LAUNCHER, "control", command).stdout)

    def file_bytes(self):
        return {path.relative_to(self.root): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file()}

    def standalone(self, data, *, code=0):
        record = self.project / "report-input.json"
        self.write(record, data)
        return self.run_process(RENDERER, "report", record.name, code=code)

    def test_exact_measurement_and_one_value_are_shared(self):
        data = request(measurement(), view="result", visibility=[HIDE_OPEN, HIDE_UNDEFINED])
        before = deepcopy(data)
        direct = reporting.report(data)
        self.assertEqual(direct["markdown"], MEASUREMENT)
        self.assertEqual(self.report(data).stdout, MEASUREMENT + "\n")
        self.assertEqual(self.standalone(data).stdout, MEASUREMENT + "\n")
        self.assertEqual(data, before)
        self.assertEqual(direct["sections"][0]["record"], before["sections"][0]["data"])
        number_only = dict(data, requested_fields=["quantity"])
        self.assertEqual(self.report(number_only).stdout, "0.576 mm\n")
        self.assertFalse((self.root / "state").exists())

    def test_legacy_default_explicit_json_and_partial_keep_shape(self):
        data = request(legacy("Before"), legacy("After"))
        expected = reporting.report(data)
        default = self.report(data, rendered=None)
        explicit = self.report(data, rendered="json")
        self.assertEqual(default.stderr, "")
        self.assertEqual(json.loads(default.stdout), expected)
        self.assertEqual(default.stdout, explicit.stdout)
        problem = section("answer", dict(question="Fail", locator="§2", answers=[]))
        partial = self.report(request(legacy("Before"), problem, legacy("After")), rendered=None, code=1)
        self.assertEqual(partial.stderr, "")
        result = json.loads(partial.stdout)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["gaps"][0]["section"], 1)
        self.assertIn("Before", result["markdown"])
        self.assertIn("After", result["markdown"])
        self.assertLess(result["markdown"].index("Before"), result["markdown"].index("After"))
        self.assertTrue(result["gaps"][0]["reason"])
        self.assertEqual(result["sections"][1]["markdown"], "")

    def test_scoped_consequence_tables_and_multiple_registered_details(self):
        for feature, effect, next_step in (("relay", "The relay stayed open.", "Repeat the trip test."),
                                            ("parser", "The reader dropped a row.", "Check the row count."),
                                            ("joint", "The seat lost contact.", "Measure the gap.")):
            with self.subTest(case=feature):
                names = [feature+"-location.png",feature+"-detail.jpg"]
                views = [dict(name=name, caption=caption) for name,caption in zip(names, ["Locator","Detail"])]
                row = dict(id=feature, identity=feature, subject=feature, scope="fixture", scope_role="target",
                           verdict="FAIL", evidence_status="incomplete", function="support the test",
                           action="Unverified repair.", conditions="test", consequence=effect, check=next_step,
                           figure=views, evidence=[dict(source="fixture",locator=feature,claim=effect)])
                task = dict(request_id="inspect", original_request="Check "+feature, delivery=[row],
                            survey=dict(images={n:"a"*64 for n in names}), report_choice=dict(result_table=True))
                body = reporting.report(task)["markdown"]
                lead, detail = body.split("### ",1)
                self.assertIn(effect, lead)
                self.assertIn(next_step, lead)
                self.assertNotIn(row["action"], lead)
                self.assertLess(detail.index(names[0]),detail.index(names[1]))
                for view in views:
                    self.assertIn("!["+view["caption"]+"]("+view["name"]+")",detail)
                for field in ("figure","images","survey"):
                    restricted = reporting.report(dict(task,visibility=[rule(field,"hide")]))["markdown"]
                    self.assertTrue(all(name not in restricted for name in names))
                    self.assertNotIn("Locator",restricted)
                for replacement in [dict(views[1], caption=""),dict(views[1],name="../private.png"),None]:
                    changed = dict(row,figure=[views[0],replacement])
                    result = reporting.report(dict(task,delivery=[changed]))["markdown"]
                    self.assertNotIn("![Detail]",result)
                    self.assertIn("![Locator]",result)
                basic = reporting.report(dict(task,report_choice={}))["markdown"]
                self.assertNotIn("Proposed action or check",basic)
                self.assertEqual(task["delivery"][0]["figure"],views)
                unknown = dict(row, verdict="UNKNOWN", function="Verify "+feature, scope_role="control",
                               missing_facts=[dict(fact="test pressure", decision="Verify "+feature,
                                                   impact="The pressure was not recorded.")])
                review = reporting.report(dict(task, delivery=[unknown]))["markdown"]
                self.assertNotIn("The Verify",review)
                self.assertIn("Verification needs evidence for test pressure.", review)
                self.assertIn("Outside correction scope",review)

    def test_first_glance_and_local_evidence_follow_reader_intent(self):
        cases = [
            ("Reproduce a parser error", "Parser", "Read a tab.", "Build 6 stopped at a tab.",
             "The importer skipped the next record.", "rerun.png", "parser log"),
            ("Inspect the water circuit", "Inlet", "Supply the pump.", "Pressure measured 2 bar.",
             "The valve could not open.", "inlet.png", "pressure chart"),
            ("Check installation", "Beam", "Support the ceiling.", "The end missed the seat.",
             "The beam lacks end support.", "seat.jpg", "station 3")]
        for purpose, subject, duty, observed, effect, figure, locator in cases:
            with self.subTest(subject=subject):
                record = dict(id="internal-001", subject=subject, function=duty, requirement=duty,
                              scope="trial", scope_role="target", verdict="FAIL", evidence_status="complete",
                              action="Repeat the check.", identity="internal-location",
                              conditions="as tested", figure=figure, observation=observed, consequence=effect,
                              evidence=[dict(source="Inspection", locator=locator, claim=observed)])
                task = dict(request_id="review", original_request=purpose, delivery=[record],
                            survey=dict(images={figure:"a"*64}, assumptions="See trial record."))
                result = reporting.report(task)
                markdown = result["markdown"]
                opening, detail = markdown.split("### ", 1)
                self.assertIn(purpose, opening)
                self.assertIn(subject, opening)
                self.assertIn("defects", opening)
                self.assertIn(subject, detail)
                for fact in (duty, observed, effect, locator, f"![{subject}]({figure})"):
                    self.assertEqual(detail.count(fact), 1)
                for key in ("internal-001", "internal-location", "Function —", "Evidence status", "Action —"):
                    self.assertNotIn(key, markdown)
                self.assertEqual(result["writing"]["calls"], 0)
                for key in ("figure", "images", "survey"):
                    restricted = reporting.report(dict(task, visibility=[rule(key, "hide")]))
                    self.assertNotIn(figure, restricted["markdown"])
                    self.assertIn(effect, restricted["markdown"])
                with self.subTest(failure="vague limit"):
                    rejected = reporting.report(dict(task, delivery=[dict(record, notes="Fit remains provisional.")]))
                    self.assertEqual(rejected["status"], "REVIEW")
                    self.assertNotIn("provisional", rejected["markdown"])
                    self.assertIn("Fit needs confirmation.", rejected["markdown"])
                    self.assertIn(effect, rejected["markdown"])
                    self.assertEqual(rejected["delivery"]["occurrences"][0]["notes"], "Fit remains provisional.")
                wrong = reporting.report(dict(task, survey=dict(images={figure:"not a digest"})))
                self.assertNotIn(figure, wrong["markdown"])
                self.assertIn(locator, wrong["markdown"])

    def test_grouped_delivery_preserves_occurrences_and_requires_supported_correction(self):
        evidence = [dict(source="inspection-R2", locator="View 4, contact A", claim="Measured contact exceeds limit.")]
        base = dict(subject="Roof contact A", function="support contact", scope="roof model",
                    scope_role="target", verdict="PASS",
                    evidence_status="complete", action="retain", identity="contact-A/R2",
                    conditions="nominal model", evidence=evidence)
        rows = [
            dict(base, id="O-1"), dict(base, id="O-2"),
            dict(base, id="O-3", verdict="FAIL", action="retain", requirement="Limit is 0.6 mm.",
                 deviation="Observed 0.8 mm.", consequence="Contact clearance fails.", method="Move contact face.",
                 interfaces="Adjacent bearing face", check="Measure clearance after edit."),
            dict(base, id="O-4", verdict="UNKNOWN", evidence_status="incomplete", action="resolve",
                 missing_facts=[dict(fact="applicable limit", decision="acceptability", impact="cannot determine pass/fail")]),
            dict(base, id="O-5", scope_role="deferred", action="deferred"),
            dict(base, id="O-6", scope_role="excluded", action="excluded", conflict="Owner note excludes this contact; drawing includes it."),
        ]
        result = reporting.report(request(delivery=rows))
        self.assertEqual(len(result["delivery"]["occurrences"]), 6)
        self.assertEqual(result["delivery"]["groups"][0]["occurrences"], ["O-1", "O-2"])
        self.assertEqual(len(result["delivery"]["proposals"]), 1)
        self.assertIn("O-1, O-2", result["markdown"])
        self.assertIn("Conflict for Roof contact A", result["markdown"])
        self.assertIn("applicable limit", result["markdown"])
        changed = deepcopy(rows)
        changed[1]["action"] = "inspect"
        self.assertEqual(reporting.report(request(delivery=changed))["delivery"]["groups"], [])
        changed_function = deepcopy(rows)
        changed_function[1]["function"] = "stiffener"
        self.assertEqual(reporting.report(request(delivery=changed_function))["delivery"]["groups"], [])
        duplicate_defect = dict(rows[2], id="O-7")
        repeated = reporting.report(request(delivery=[rows[2], duplicate_defect]))
        self.assertEqual(len(repeated["delivery"]["proposals"]), 1)
        self.assertEqual(repeated["delivery"]["proposals"][0]["occurrences"], ["O-3", "O-7"])
        self.assertEqual(len(repeated["delivery"]["groups"]), 1)
        repeated_id = reporting.report(request(delivery=[rows[2], rows[2]]))
        self.assertEqual(repeated_id["status"], "BLOCKED")
        self.assertIn("record O-3: delivery[1].id: duplicate occurrence identifier", repeated_id["markdown"])
        self.assertEqual([row["id"] for row in repeated_id["delivery"]["occurrences"]], ["O-3"])
        excluded_defect = dict(rows[2], id="O-8", scope_role="excluded",
                               conflict="Owner note excludes this subject.")
        self.assertEqual(reporting.report(request(delivery=[excluded_defect]))["delivery"]["proposals"], [])
        unresolved_defect = dict(rows[2], id="O-9", missing_facts=[dict(
            fact="inspection temperature", decision="deviation", impact="cannot establish operating state")])
        self.assertEqual(reporting.report(request(delivery=[unresolved_defect]))["delivery"]["proposals"], [])
        unsupported = dict(rows[2])
        unsupported.pop("method")
        blocked = reporting.report(request(delivery=[unsupported]))
        self.assertEqual(blocked["delivery"]["proposals"], [])
        self.assertEqual(len(blocked["delivery"]["gaps"]), 1)
        self.assertIn("method", blocked["markdown"])


    def test_numeric_evidence_answer_and_generated_answer_in_typed_report(self):
        evidence = [{"id": "clearance", "status": "PASS", "provisions": [{
            "pin": {"edition_id": "drawing-R4", "locator": "Detail 2"},
            "claim": 0.576, "unit": "mm",
        }]}]
        questions = [{"id": "Q-CLEARANCE", "question": "What clearance was measured?",
                      "evidence_requirement": "clearance"}]
        result = reporting.report(request(view="result", questions=questions,
                                           required_evidence=evidence))
        self.assertIn("0.576 mm", result["markdown"])
        self.assertEqual(result["question_results"][0]["answer"], "0.576 mm")
        bad = deepcopy(evidence)
        bad[0]["provisions"][0]["claim"] = float("inf")
        blocked = reporting.report(request(view="result", questions=questions,
                                            required_evidence=bad))
        self.assertEqual(blocked["question_results"][0]["status"], "UNKNOWN")

    def test_report_connects_question_to_exact_evidence_or_gap(self):
        store = Store(self.project)
        evidence = [
            {"id": "roof-joint", "status": "PASS", "provisions": [{
                "pin": {"kb": "fixture", "kind": "statement", "id": "joint-1", "revision": 1,
                        "edition_id": "drawing-edition", "locator": "Sheet 48547, detail 3"},
                "claim": "The target sheet shows the roof joint.",
                "content_sha256": "a" * 64,
            }]},
            {"id": "brace-material", "status": "UNKNOWN", "reason": "target brace material is not recorded",
             "next_lookup": {"tool": "search_kbs", "arguments": {"term": "brace material"}}},
        ]
        with store.transaction() as state:
            state["jobs"]["roof-review"] = {
                "request_id": "roof-review", "operation": "review engineering input", "status": "BLOCKED",
                "session": store.session, "project": store.key, "actor": store.actor,
                "revision": "procedure-R1", "evidence": {"required_evidence": evidence},
                "request": {"questions": [
                    {"id": "Q-ROOF-JOINT", "question": "What does the target sheet show at the roof joint?",
                     "evidence_requirement": "roof-joint"},
                    {"id": "Q-BRACE-MATERIAL", "question": "What material forms the target brace?",
                     "evidence_requirement": "brace-material"},
                ]},
            }
        result = reporting.report({
            "request_id": "roof-review", "original_request": "Answer the two named roof questions.",
            "sections": [],
        }, store=store)
        self.assertIn("The target sheet shows the roof joint.", result["markdown"])
        self.assertIn("Sheet 48547, detail 3", result["markdown"])
        self.assertEqual([row["status"] for row in result["question_results"]], ["ANSWERED", "UNKNOWN"])
        self.assertEqual(result["question_results"][0]["procedure_revision"], "procedure-R1")
        self.assertEqual(result["question_results"][1]["next_lookup"]["tool"], "search_kbs")

    def test_cli_report_reuses_questions_and_evidence_by_request_id(self):
        store = Store(self.project)
        evidence = [{"id": "revision", "status": "PASS", "provisions": [{
            "pin": {"kb": "fixture", "kind": "statement", "id": "rev-1", "revision": 1,
                    "edition_id": "drawing-edition", "locator": "Sheet 2"},
            "claim": "The target drawing uses revision R4.",
            "content_sha256": "b" * 64,
        }]}]
        with store.transaction() as state:
            state["jobs"]["cli-reuse"] = {
                "request_id": "cli-reuse", "operation": "review engineering input", "status": "VERIFIED",
                "session": store.session, "project": store.key, "actor": store.actor,
                "revision": "procedure-R4", "evidence": {"required_evidence": evidence},
                "request": {"questions": [
                    {"id": "Q-REV", "question": "Which drawing revision applies?",
                     "evidence_requirement": "revision"},
                    {"id": "Q-BRACE", "question": "Which material forms the brace?",
                     "evidence_requirement": "brace-material"},
                ]},
            }
        payload = {"request_id": "cli-reuse", "sections": []}
        with patch("sys.stdin", io.StringIO(json.dumps(payload))):
            result = cli.invoke(store, SimpleNamespace(action="report"))
        self.assertIn("The target drawing uses revision R4.", result["markdown"])
        self.assertEqual(result["draft"]["handoff"]["request"],
                         "Which drawing revision applies? ; Which material forms the brace?")
        self.assertEqual([row["status"] for row in result["question_results"]], ["ANSWERED", "UNKNOWN"])
        self.assertEqual(result["question_results"][0]["procedure_revision"], "procedure-R4")
        self.assertEqual(result["question_results"][1]["evidence_requirement"], "brace-material")


    def test_delivery_visibility_keeps_consequence_and_check_without_method(self):
        row = dict(id="O-DELIVERY", subject="Roof contact", function="limit clearance",
                   scope="roof model", scope_role="target", verdict="FAIL",
                   evidence_status="complete", action="resolve", identity="internal-contact-id",
                   conditions="nominal", requirement="Maximum is 0.6 mm", deviation="Observed 0.8 mm",
                   consequence="The contact exceeds the limit", interfaces="bearing face",
                   check="Measure clearance", evidence=[dict(source="R2", locator="View 4", claim="0.8 mm")])
        result = reporting.report(request(delivery=[row], visibility=[rule("identity", "hide"),
                                                       rule("method", "hide")]))
        self.assertNotIn("internal-contact-id", result["markdown"])
        self.assertIn("The contact exceeds the limit", result["markdown"])
        self.assertIn("Measure clearance", result["markdown"])
        self.assertIn("needs evidence for method", result["markdown"])
        self.assertNotIn("method unavailable", result["markdown"])
        self.assertEqual(result["delivery"]["occurrences"][0]["identity"], "internal-contact-id")
        self.assertNotIn("identity", result["delivery"]["selected_occurrences"][0])

    def test_report_reuses_delivery_from_verified_owned_job(self):
        with patch.dict(os.environ, self.environment):
            store = Store(self.project)
        delivery = [{"id": "O-1", "subject": "Contact", "function": "support",
                    "scope": "assembly", "scope_role": "target", "verdict": "PASS",
                    "evidence_status": "complete", "action": "retain", "identity": "contact-1",
                    "conditions": "nominal", "evidence": []}]
        with store.transaction() as state:
            state["jobs"]["delivery-job"] = {
                "request_id": "delivery-job", "status": "VERIFIED", "session": store.session,
                "project": store.key, "actor": store.actor,
                "request": {}, "evidence": {"delivery": delivery},
            }
        result = reporting.report({"request_id": "delivery-job", "sections": []}, store=store)
        self.assertEqual(result["delivery"]["occurrences"][0]["id"], "O-1")

    def test_unresolved_question_only_report_renders_explicit_gap(self):
        store = Store(self.project)
        result = reporting.report({
            "request_id": "missing-job", "original_request": "Answer the named question.",
            "sections": [], "questions": [{"id": "Q-MISSING", "question": "Which revision applies?",
                                              "evidence_requirement": "revision"}],
        }, store=store)
        self.assertEqual(result["status"], "REVIEW")
        self.assertIn("Unresolved question Q-MISSING", result["markdown"])
        self.assertEqual(result["question_results"][0]["status"], "UNKNOWN")

    def test_cli_report_consumes_validated_delivery_envelope(self):
        store = Store(self.project)
        envelope = {
            "completed": ["target-1"], "remaining": [],
            "readback": {"operation_id": "operation-7", "status": "completed",
                         "row_measurements": {"pitches": [12.0]}},
            "report_request": {
                "request_id": "operation-7", "original_request": "Report the question result.",
                "sections": [], "questions": [{"id": "Q-7", "question": "Which revision applies?",
                                                  "evidence_requirement": "revision"}],
            },
        }
        with patch("sys.stdin", io.StringIO(json.dumps(envelope))):
            result = cli.invoke(store, SimpleNamespace(action="report"))
        self.assertIn("Unresolved question Q-7", result["markdown"])
        envelope["readback"]["status"] = "failed"
        with patch("sys.stdin", io.StringIO(json.dumps(envelope))):
            with self.assertRaisesRegex(ValueError, "completed readback"):
                cli.invoke(store, SimpleNamespace(action="report"))
        envelope["readback"]["status"] = "completed"
        envelope["report_request"]["request_id"] = "other-operation"
        with patch("sys.stdin", io.StringIO(json.dumps(envelope))):
            with self.assertRaisesRegex(ValueError, "report request operation ID differs"):
                cli.invoke(store, SimpleNamespace(action="report"))
        envelope["report_request"]["request_id"] = "operation-7"
        envelope["remaining"] = ["target-2"]
        with patch("sys.stdin", io.StringIO(json.dumps(envelope))):
            with self.assertRaisesRegex(ValueError, "remaining targets"):
                cli.invoke(store, SimpleNamespace(action="report"))

    def test_direct_envelope_checks_effect_without_writing_state(self):
        store = Store(self.project)
        for task, checks, mismatch in (
                ("export", {"revision": "build-3"}, {"revision": "build-2"}),
                ("position", {"inserted": True}, {"inserted": False}),
                ("contact", {"collision": False}, {"collision": 0})):
            with self.subTest(task=task):
                payload = dict(remaining=[], expected_effect=dict(target=task, artifact_revision="A", checks=checks),
                               report_request=dict(request_id=task, original_request="Read back " + task,
                                                   sections=[legacy(task)]))
                for values in (mismatch, checks):
                    observation = dict(target=task, artifact_revision="A", values=values, evidence="trace")
                    payload["readback"] = dict(operation_id=task, status="completed", observed_effect=observation)
                    with patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                            patch.object(store, "transaction", side_effect=AssertionError("journal write")):
                        if values is checks:
                            result = cli.invoke(store, SimpleNamespace(action="report"))
                            self.assertIn(task, result["markdown"])
                        else:
                            with self.assertRaisesRegex(ValueError, "report delivery failed"):
                                cli.invoke(store, SimpleNamespace(action="report"))

    def test_lookup_permission_and_partial_markdown_recovery(self):
        self.control("/eng_sk_skills disable knowledge-search")
        complete = request(measurement(), view="result", visibility=[HIDE_OPEN, HIDE_UNDEFINED])
        self.assertEqual(self.report(complete).stdout, MEASUREMENT + "\n")
        self.assertEqual(self.standalone(complete).stdout, MEASUREMENT + "\n")
        source = pointer("required-feature-evidence")
        dependent = dict(measurement(object="Dependent contact"), required_lookup={"source": source})
        affected = dict(complete, sections=[
            measurement(object="First support"), dependent, measurement(object="Independent support"),
        ])
        before = self.file_bytes()
        denied = self.report(affected, code=1)
        self.assertEqual(denied.stdout.count("First support"), 1)
        self.assertEqual(denied.stdout.count("Independent support"), 1)
        self.assertLess(denied.stdout.index("First support"), denied.stdout.index("Independent support"))
        self.assertNotIn("Dependent contact", denied.stdout)
        self.assertIn("Section 2", denied.stderr)
        self.assertIn("required-feature-evidence", denied.stderr)
        self.assertIn("disabled", denied.stderr)
        self.assertEqual(self.file_bytes(), before)
        self.control("/eng_sk_skills enable knowledge-search")
        awaiting = self.report(affected, code=1)
        self.assertIn("the section supplies no evidence from this source", awaiting.stderr)
        for output in (awaiting.stdout, denied.stdout):
            self.assertIn("## Open points", output)
            self.assertIn("required source required-feature-evidence", output)
        self.assertEqual(awaiting.stdout.partition("## Open points")[0], denied.stdout.partition("## Open points")[0])
        dependent["required_lookup"]["evidence"] = dict(source, revision="wrong")
        self.assertIn("identity differs", self.report(affected, code=1).stderr)
        dependent["required_lookup"]["evidence"] = source
        recovered = self.report(affected)
        self.assertEqual(recovered.stdout.count("Dependent contact"), 1)
        self.assertEqual(recovered.stderr, "")

    def test_four_settings_layers_and_reversal_preserve_bytes(self):
        store_env = patch.dict(os.environ, self.environment, clear=True)
        with store_env:
            store = Store(self.project)
            with store.transaction() as state:
                state["generation"] = 1
        data = request(measurement(), view="result", report_id="contact",
                       visibility=[rule("assessment", "hide"), HIDE_UNDEFINED])
        global_rules = dict(version=1, visibility=[rule("assessment", "show"), HIDE_UNDEFINED])
        project_rules = dict(version=1, visibility=[rule("assessment", "hide")],
                             reports={"contact": dict(visibility=[rule("assessment", "show")])})
        self.write(self.global_file, global_rules)
        self.write(self.project_file, project_rules)
        expected = reporting.report(data, settings={"global": global_rules, "project": project_rules})["markdown"]
        self.assertEqual(self.standalone(data).stdout, expected + "\n")
        before = self.file_bytes()
        self.assertEqual(self.report(data).stdout, MEASUREMENT + "\n")
        without_request = dict(data, visibility=[])
        self.assertIn("Assessment — OPEN", self.report(without_request).stdout)
        malformed = self.report(dict(data, view="unavailable"), code=2)
        self.assertEqual(malformed.stdout, "")
        self.assertEqual(self.report(data).stdout, MEASUREMENT + "\n")
        self.assertEqual(self.file_bytes(), before)
        self.write(self.project_file, dict(project_rules, reports={}))
        self.assertEqual(self.report(without_request).stdout, MEASUREMENT + "\n")
        self.project_file.unlink()
        self.assertIn("Assessment — OPEN", self.report(without_request).stdout)
        self.global_file.unlink()
        self.assertEqual(self.report(without_request).stdout, MEASUREMENT + "\n")

    def test_specificity_independent_enums_and_exact_requested_leaf(self):
        data = request(measurement(assessment=dict(status="OPEN", finding="Specific finding")),
                       view="result")
        for visibility in (
            [HIDE_OPEN, rule("assessment.finding", "show")],
            [rule("assessment.finding", "show"), HIDE_OPEN],
        ):
            with self.subTest(visibility=visibility):
                result = reporting.report(dict(data, visibility=[*visibility, HIDE_UNDEFINED]))
                self.assertIn("Specific finding", result["markdown"])
                self.assertNotIn("OPEN", result["sections"][0]["visible_fields"].values())
        result = reporting.report(dict(data, visibility=[
            rule("assessment.finding", "hide"), rule("assessment.finding", "show"),
            rule("assessment.finding", "hide", ("assessment.status", "UNKNOWN")), HIDE_UNDEFINED,
        ]))
        self.assertIn("Specific finding", result["markdown"])
        self.assertNotIn("Tolerance", result["markdown"])
        for assessment in ("OPEN", "UNKNOWN", "NOT_APPLICABLE"):
            for tolerance in ("UNDEFINED", "NOT_APPLICABLE", "DEFINED"):
                fields = dict(status=tolerance, **({"value": 0.5, "unit": "mm"} if tolerance == "DEFINED" else {}))
                with self.subTest(assessment=assessment, tolerance=tolerance):
                    value = request(measurement(assessment=dict(status=assessment), tolerance=fields),
                                    view="result", visibility=[HIDE_OPEN, HIDE_UNDEFINED])
                    visible = reporting.report(value)["sections"][0]["visible_fields"]
                    self.assertEqual("assessment.status" in visible, assessment != "OPEN")
                    self.assertEqual("tolerance.status" in visible, tolerance != "UNDEFINED")
        leaf = request(measurement(tolerance=dict(status="DEFINED", value=0.5, unit="mm")),
                       view="result", requested_fields=["tolerance.value"],
                       visibility=[rule("tolerance", "hide"), rule("tolerance.value", "hide")])
        self.assertIn("Tolerance — 0.5 mm", self.report(leaf).stdout)

    def test_physical_gap_cannot_be_hidden(self):
        hidden = [rule(key, "hide") for key in (
            "assessment", "tolerance", "quantity", "unit", "scope", "source", "conditions", "material_uncertainty",
        )]
        data = request(measurement(scope="roof model", material_uncertainty="Support material is unknown."),
                       view="result", report_id="contact", requested_fields=["assessment.status"], visibility=hidden)
        self.write(self.global_file, dict(version=1, visibility=hidden))
        self.write(self.project_file, dict(version=1, visibility=hidden,
                                          reports={"contact": dict(visibility=hidden)}))
        result = self.report(data).stdout
        self.assertIn("Physical acceptability cannot be determined", result)
        self.assertIn("applicable feature tolerance", result)
        for expected in ("0.576 mm", "nominal model", "roof model", "fixture-model", "Support material is unknown"):
            self.assertIn(expected, result)

    def test_physical_verdict_requires_matching_feature_and_limit_source(self):
        scope = dict(object="Four roof support contacts", feature="contact offset",
                     characteristic="contact offset", direction="positive Z", rule_revision="R4",
                     conditions="nominal model", scope="roof model")
        source = pointer("engineering-assessment", kind="test report")
        limit = pointer("feature-specification", kind="standard")
        physical = dict(source=source, unit="mm", finding="Specified contact limit applies.", **scope)
        tolerance = dict(status="DEFINED", source=limit, value=0.6, unit="mm", **scope)

        def evaluate(assessment, limit_record, **top_level):
            item = measurement(assessment=assessment, tolerance=limit_record, **top_level)
            return self.report(request(item, view="result", requested_fields=["assessment.status"])).stdout

        for status, value in (("PASS", 0.6), ("FAIL", 0.5)):
            with self.subTest(status=status):
                rendered = evaluate(dict(physical, status=status), dict(tolerance, value=value), **scope)
                self.assertIn(f"Physical assessment {status}", rendered)
                self.assertIn("engineering-assessment", rendered)
                self.assertIn("feature-specification", rendered)
        without_feature = {key: value for key, value in scope.items() if key != "feature"}
        failures = [
            (dict(physical, status="PASS"), dict(tolerance, feature="other contact"), without_feature),
            *[(dict(physical, status="PASS"), dict(tolerance, source=pointer("probe", kind=kind)), scope)
              for kind in ("tool-result", "proposal", "model-interpretation")],
            (dict(physical, status="PASS"), dict(tolerance, value=0.5), scope),
            (dict(physical, status="PASS"), dict(tolerance, unit="m"), scope),
            (dict(physical, status="PASS"), dict(tolerance, scope="other floor"), scope),
            *[(dict(physical, status="PASS", **{key: "original"}),
               dict(tolerance, **{key: "different"}), dict(scope, **{key: "original"}))
              for key in ("paired_revision", "datum", "owner", "characteristic", "direction", "rule_revision")],
            (dict(physical, status="PASS"), tolerance,
             dict(scope, competing_evidence=[pointer("opposing-evidence", kind="test report")])),
        ]
        for assessment, limit_record, top_level in failures:
            with self.subTest(limit=limit_record):
                result = evaluate(assessment, limit_record, **top_level)
                self.assertIn("Physical acceptability cannot be determined", result)
                self.assertNotIn("Physical assessment PASS", result)
                self.assertIn("0.576 mm", result)
        assessment_only = evaluate(dict(physical, status="PASS", scope="other roof"), tolerance, **scope)
        self.assertIn("assessment differs from measurement in scope", assessment_only)
        tolerance_only = evaluate(dict(physical, status="PASS"), dict(tolerance, scope="other roof"), **scope)
        self.assertIn("tolerance differs from measurement in scope", tolerance_only)

    def test_physical_verdict_uses_explicit_tolerance_ranges(self):
        scope = dict(object="Four roof support contacts", feature="contact offset",
                     characteristic="contact offset", direction="positive Z", rule_revision="R4",
                     conditions="nominal model", scope="roof model")
        assessment_source = pointer("engineering-assessment", kind="test report")
        tolerance_source = pointer("feature-specification", kind="standard")

        def evaluate(quantity, bounds, status, *, source=tolerance_source):
            item = measurement(
                quantity=quantity,
                assessment=dict(status=status, source=assessment_source, unit="mm", **scope),
                tolerance=dict(status="DEFINED", source=source, range=bounds, unit="mm", **scope),
                **scope,
            )
            return self.report(request(item, view="result", requested_fields=["assessment.status"])).stdout

        cases = (
            (0.5, {"upper": {"value": "0.6", "inclusive": True}}, "PASS"),
            (-0.5, {"upper": {"value": "0", "inclusive": True}}, "PASS"),
            (0.5, {"upper": {"value": "0.5", "inclusive": False}}, "FAIL"),
            (0.5, {"upper": {"value": "0.4", "inclusive": True}}, "FAIL"),
            (0.5, {"lower": {"value": "0.4", "inclusive": True}}, "PASS"),
            (0.5, {"lower": {"value": "0.6", "inclusive": True}}, "FAIL"),
            (0.5, {"lower": {"value": "0.4", "inclusive": True},
                   "upper": {"value": "0.6", "inclusive": True}}, "PASS"),
            (0.5, {"lower": {"value": "0.6", "inclusive": True},
                   "upper": {"value": "0.8", "inclusive": True}}, "FAIL"),
        )
        for quantity, bounds, status in cases:
            with self.subTest(quantity=quantity, bounds=bounds, status=status):
                self.assertIn(f"Physical assessment {status}", evaluate(quantity, bounds, status))
        two_sided = cases[6][1]
        self.assertIn("Applicable tolerance — ≥ 0.4 and ≤ 0.6 mm", evaluate(0.5, two_sided, "PASS"))
        mismatched_claim = dict(tolerance_source, claim_type="physical-assessment")
        rejected = evaluate(0.5, two_sided, "PASS", source=mismatched_claim)
        self.assertIn("source claim type does not establish", rejected)
        self.assertNotIn("Physical assessment PASS", rejected)

    def test_range_skill_denial_preserves_scalar_sibling(self):
        scope = dict(object="Range-dependent contact", feature="contact offset",
                     characteristic="contact offset", direction="positive Z", rule_revision="R4",
                     conditions="nominal model", scope="roof model")
        source = pointer("engineering-assessment", kind="test report")
        limit = pointer("feature-specification", kind="standard")
        ranged = measurement(
            **scope,
            assessment=dict(status="PASS", source=source, unit="mm", **scope),
            tolerance=dict(status="DEFINED", source=limit, range={
                "upper": {"value": "0.6", "inclusive": True},
            }, unit="mm", **scope),
        )
        scalar = measurement(object="Independent scalar contact")
        request_data = request(
            ranged,
            scalar,
            view="result",
            requested_fields=["assessment.status"],
        )

        def require_skill(target_store, state, *keys, trusted=()):
            if keys == ("feature-tolerances",):
                raise ValueError("required skill is disabled: feature-tolerances")
            return None

        with patch.dict(os.environ, self.environment, clear=True), \
                patch.object(reporting.operations.components, "require_skills", side_effect=require_skill):
            store = Store(self.project)
            result = reporting.report(request_data, store=store)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertNotIn("Range-dependent contact", result["markdown"])
        self.assertIn("Independent scalar contact", result["markdown"])
        self.assertTrue(any("feature-tolerances" in gap["reason"] for gap in result["gaps"]))

    def test_scalar_tolerance_requires_difference_relationship(self):
        scope = dict(object="Gauge contact", feature="contact height",
                     characteristic="contact height", direction="positive Z", rule_revision="R2",
                     conditions="nominal model", scope="fixture")
        source = pointer("engineering-assessment", kind="test report")
        limit = pointer("height-limit", kind="standard")
        item = measurement(
            **scope,
            quantity=9,
            relationship="measures",
            assessment=dict(status="PASS", source=source, unit="mm", **scope),
            tolerance=dict(status="DEFINED", source=limit, value=10, unit="mm", **scope),
        )
        result = self.report(request(item, view="result", requested_fields=["assessment.status"])).stdout
        self.assertIn("scalar tolerance applies only to the symmetric difference", result)
        self.assertNotIn("Physical assessment PASS", result)
        del item["data"]["relationship"]
        unstated = reporting.report(request(item, view="result", requested_fields=["assessment.status"]))
        self.assertEqual(unstated["status"], "REVIEW")
        self.assertIn("the measurement has no field relationship that states a difference", unstated["markdown"])
        self.assertIn("Gauge contact is 9 mm (nominal model).", unstated["markdown"])

    def test_explicit_report_leaves_outweigh_visibility(self):
        first = measurement(assessment=dict(status="OPEN", finding="Review the contact geometry."),
                            tolerance=dict(status="UNDEFINED", owner="Design owner"))
        for field, expected in (
            ("assessment.status", "OPEN"),
            ("assessment.finding", "Review the contact geometry."),
            ("tolerance.owner", "Design owner"),
        ):
            with self.subTest(field=field):
                data = request(first, view="result", requested_fields=[field],
                               visibility=[HIDE_OPEN, HIDE_UNDEFINED, rule(field, "hide")])
                self.assertIn(expected, self.report(data).stdout)

    def test_inspection_conflict_preserves_supplied_material_uncertainty(self):
        source = pointer("inspection-source")
        data = dict(scope="roof model", material_uncertainty="Thermal drift not measured.",
                    observed=dict(value=1.0, unit="m", source=source),
                    expected=dict(value=1.0, unit="mm", source=source),
                    finding="Observation passes.")
        rendered = self.report(request(section("inspection", data), view="inspection",
                                       visibility=[rule("material_uncertainty", "hide")])).stdout
        self.assertIn("Thermal drift not measured.", rendered)
        self.assertIn("different units", rendered)
        self.assertNotIn("Observation passes.", rendered)

    def test_inspection_gap_names_each_incompatible_side(self):
        observed_source = pointer("observed-view", locator="View 1")
        expected_source = pointer("expected-view", locator="View 2")
        data = dict(scope="neighbor check", material_uncertainty="Camera alignment unknown.",
                    observed=dict(value=3, unit="px", scope="neighbor check", conditions="stage A",
                                  source=observed_source),
                    expected=dict(value=27, unit="px", scope="neighbor check", conditions="stage B",
                                  source=expected_source), finding="The neighbor check passes.")
        rendered = self.report(request(section("inspection", data), view="inspection")).stdout
        self.assertIn("conditions: observed 'stage A', expected 'stage B'", rendered)
        for value in ("3 px", "27 px", "observed-view", "expected-view", "View 1", "View 2", "neighbor check"):
            self.assertIn(value, rendered)
        self.assertNotIn("The neighbor check passes.", rendered)

    def test_legacy_comparison_failure_keeps_discrepancy_in_body(self):
        left = dict(tool="first", owner="worker", input="frame", operation="measure",
                    format="pixel", stage="neighbor check", property="offset", unit="px",
                    conditions="view 1", locator="View 1", value=3)
        right = dict(left, tool="second", stage="different stage", conditions="view 2",
                     locator="View 2", value=27)
        result = reporting.report(request(section("comparison", dict(
            left=left, right=right, consequence="The observations cannot be compared."))))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Comparison discrepancy — stage: left 'neighbor check' (View 1), right 'different stage' (View 2)", result["markdown"])
        self.assertIn("left 3 px at neighbor check (View 1), right 27 px at different stage (View 2)", result["markdown"])
        self.assertEqual(result["sections"][0]["markdown"], "")
        self.assertIn("comparison scope differs", result["gaps"][0]["reason"])
        self.assertEqual(result["gaps"][0]["differences"], [
            "stage: left 'neighbor check' (View 1), right 'different stage' (View 2)",
            "conditions: left 'view 1' (View 1), right 'view 2' (View 2)",
            "Observed values: left 3 px at neighbor check (View 1), right 27 px at different stage (View 2).",
        ])
        gap = result["gaps"][0]
        self.assertEqual(gap["structured_differences"], [
            dict(field="stage", left="neighbor check", right="different stage"),
            dict(field="conditions", left="view 1", right="view 2"),
        ])
        private = dict(left, stage="view 1 /private/model.dwg file:/private/source")
        private_result = reporting.report(request(section("comparison", dict(left=private, right=right,
                                                                              consequence="Blocked."))))
        self.assertNotIn("/private/", private_result["markdown"])
        self.assertNotIn("file:", private_result["markdown"])
        self.assertEqual(private_result["gaps"][0]["structured_differences"][0]["left"], "[withheld]")

    def test_investigation_comparison_keeps_conflicts_and_incomparable_basis(self):
        def claim(ident, value, *, conditions="load case A", source="drawing-A"):
            return dict(id=ident, value=value, unit="mm", quantity="pin diameter",
                        applicability=dict(scope="fastener 1", conditions=conditions),
                        source=dict(kb="project-kb", kind="drawing", id=source,
                                    revision="R1", locator=f"Detail {source}"),
                        impact="selecting the clearance")

        result = reporting.compare_investigation_claims([
            claim("claim-1", 8.0), claim("claim-2", 10.0, source="drawing-B"),
            claim("claim-3", 8.0, conditions="load case B", source="drawing-C"),
        ])
        self.assertEqual(result["disposition"]["status"], "CONFLICT")
        self.assertEqual(result["disposition"]["conflicts"][0]["claim_ids"], ["claim-1", "claim-2"])
        self.assertEqual(result["disposition"]["gaps"][0]["claim_ids"], ["claim-1", "claim-2", "claim-3"])
        self.assertEqual(result["disposition"]["independent_source_count"], 3)
        self.assertEqual(result["typed_values"][0]["source"]["locator"], "Detail drawing-A")

    def test_numeric_source_comparison_keeps_originals_and_distinguishes_conditions(self):
        for quantity, base, small, magnitude, unit, value in (
                ("length", "flange", "mm", 250, "m", 0.25),
                ("latency", "gateway", "ms", 5, "s", 0.005),
                ("pressure", "inlet", "Pa", 100000, "kPa", 100)):
            with self.subTest(quantity=quantity):
                first = dict(id="observed", quantity=quantity, value=magnitude, unit=small,
                             applicability=dict(scope=base, conditions="rated"),
                             source=dict(kind="trace", id=base, revision="7", locator="page 1"))
                other = dict(first, id="converted", unit=unit, value=value,
                             source=dict(kind="trace", id="reference", revision="R4", locator="calibration"))
                def compare(second):
                    return reporting.compare_investigation_claims([first, second])
                equal = compare(other)
                self.assertEqual(equal["disposition"]["status"], "PASS")
                self.assertEqual([(r["unit"], r["value"]) for r in equal["typed_values"]],
                                 [(small, magnitude), (unit, value)])
                for delta in (-0.001, 0.001):
                    mismatch = compare(dict(other, value=value+delta))
                    self.assertEqual(mismatch["disposition"]["status"], "CONFLICT")
                    conflict, = mismatch["disposition"]["conflicts"]
                    self.assertEqual(conflict["sources"], [first["source"], other["source"]])
                    self.assertEqual(conflict["unit"], {"pressure": "Pa", "latency": "s", "length": "m"}[quantity])
                for different in (dict(other, unit="unknown"), dict(other, datum="remote datum"),
                                  dict(other, applicability=dict(scope=base, conditions="idle")),
                                  dict(other, quantity="second characteristic")):
                    result = compare(different)["disposition"]
                    self.assertFalse(result["conflicts"])
                    self.assertEqual(result["status"], "UNKNOWN")
                reproduction = dict(other, source=dict(other["source"], provision_pin=first["source"]))
                self.assertEqual(compare(reproduction)["disposition"]["independent_source_count"], 1)

    def test_factual_answers_count_originals_and_retain_all_distinct_locators(self):
        for topic, value, primary, other in (("timer", "4 s", "Device manual 4", "Trace 3"),
                                             ("bearing", "flush", "Sheet 7", "Inspection 8"),
                                             ("release", "build 9", "Change log", "Manifest")):
            with self.subTest(topic=topic):
                first = dict(kb=topic,kind="statement",id="first",revision=1,source_revision="r1",
                             locator=primary,edition_id="A")
                copy = dict(first,kind="passage",id="copy",locator="index")
                second = dict(first,id="second",locator=other)
                question = dict(id=topic,evidence_requirement=topic,question="Which value applies?")
                def answer(*provisions):
                    results, sections = reporting.answers_from_evidence([question],[
                        dict(id=topic,status="PASS",provisions=list(provisions))])
                    return results[0],sections
                source = dict(claim=value,pin=first)
                reproduction = dict(claim=value,pin=copy,provision_pin=first)
                independent = dict(claim=value,pin=second)
                for inputs in ((source,reproduction),(reproduction,source),(source,source)):
                    result, sections = answer(*inputs)
                    self.assertEqual(result["corroboration"],1)
                    self.assertEqual(len(result["supporting_pins"]),2)
                    self.assertEqual(sections[0]["data"]["locator"],"A, "+primary)
                result, sections = answer(source,reproduction,independent)
                self.assertEqual(result["corroboration"],2)
                self.assertEqual(result["source"],"A, "+primary+" · A, "+other)
                self.assertEqual(sections[0]["data"]["answers"],[value])
                for broken in (dict(pin={}),dict(provision_pin=None),dict(pin=dict(second,locator=12))):
                    result, sections = answer(source,dict(independent,**broken))
                    self.assertEqual(result["status"],"UNKNOWN")
                    self.assertFalse(sections)
                result, sections = answer(source,dict(independent,claim="other"))
                self.assertEqual(result["status"],"CONFLICT")
                self.assertFalse(sections)

    def test_investigation_reuses_one_source_and_reports_missing_impact(self):
        same = dict(id="claim-1", value=8.0, unit="mm", quantity="pin diameter",
                    applicability=dict(scope="fastener 1", conditions="load case A"),
                    source=dict(kb="project-kb", kind="drawing", id="drawing-A",
                                revision="R1", locator="Detail 1"), impact="clearance")
        repeated = dict(same, id="claim-2")
        comparison = reporting.compare_investigation_claims([same, repeated])
        self.assertEqual(comparison["disposition"]["status"], "PASS")
        self.assertEqual(comparison["disposition"]["independent_source_count"], 1)
        linked_a = dict(same, id="linked-a", source=dict(
            kb="project-kb", kind="passage", id="page-a", revision="R1", digest="a" * 64,
            locator="page 2", provision_pin=dict(kb="project-kb", kind="statement", id="statement-1",
                                                  source_revision="catalog-R1", locator="§2")))
        linked_b = dict(same, id="linked-b", source=dict(
            kb="project-kb", kind="passage", id="page-b", revision="R1", digest="b" * 64,
            locator="page 3", provision_pin=dict(kb="project-kb", kind="statement", id="statement-1",
                                                  source_revision="catalog-R1", locator="§2")))
        linked = reporting.compare_investigation_claims([linked_a, linked_b])
        self.assertEqual(linked["disposition"]["independent_source_count"], 1)
        investigation = dict(id="parent-1", required_groups=[
            dict(id="group-1", question_id="Q-1", scope="fastener 1", permitted_uses=["clearance"]),
            dict(id="group-2", question_id="Q-2", scope="fastener 1", permitted_uses=["clearance"]),
        ], children=[
            dict(id="group-1", question_id="Q-1", status="PASS",
                 provision_pins=[dict(pin=same["source"])])],
            missing_groups=[dict(id="group-2", status="UNKNOWN", reason="later page not read",
                                 impact="material choice", provision_pins=[],
                                 next_lookup=dict(tool="search_kbs"))],
            claims=[dict(id="text-claim", value="The opening is 8 mm.",
                         source=dict(locator="Drawing A, detail 1"))],
            disposition=dict(status="UNKNOWN", conflicts=[], gaps=[], action=[], independent_source_count=1))
        report = reporting.investigation_summary(investigation)
        self.assertIn("Detail 1", report)
        self.assertIn("later page not read", report)
        self.assertIn("Affects: material choice", report)
        self.assertIn("Next lookup: search_kbs", report)
        self.assertIn("The opening is 8 mm.", report)

    def test_unstructured_claim_disagreement_remains_visible_as_text(self):
        notes = reporting.investigation_question_notes([dict(
            id="Q-1", status="CONFLICT", claims=[
                dict(claim="The opening is 8 mm.", pin=dict(locator="Drawing A, detail 1")),
                dict(claim="The opening is 10 mm.", pin=dict(locator="Drawing B, detail 4")),
            ])])
        self.assertIn("text alone does not establish a physical contradiction", notes)
        self.assertIn("The opening is 8 mm.", notes)
        self.assertIn("The opening is 10 mm.", notes)

    def test_empty_decision_keeps_independent_option_and_exits_blocked(self):
        decision = section("decision", dict(alternatives=[dict(id="option-A", description="Retain member")]))
        missing = section("decision", dict(alternatives=[]))
        result = self.report(request(missing, decision, view="decision"), code=1)
        self.assertIn("option-A", result.stdout)
        self.assertIn("Section 1", result.stderr)
        self.assertIn("alternatives", result.stderr)

    def receipts(self, *rows):
        return reporting.RENDERERS["receipts"](dict(receipts=list(rows)))

    def test_receipts_of_one_identity_count_once_and_name_the_recovery(self):
        first = dict(identity="batch-7", writer="writer-a", state="interrupted", sequence=1, digest="a1")
        second = dict(identity="batch-7", writer="writer-b", state="complete", sequence=2, digest="a1")
        for rows in ([first, second], [second, first]):
            result = self.receipts(*rows)
            self.assertEqual(len(result["identities"]), 1)
            row = result["identities"][0]
            self.assertEqual((row["conflict"], row["recovery"], result["authority"], result["complete"]), (True, second, "NONE", False))
            self.assertIn("**Identity batch-7.** 1 identity, 2 receipts.", result["markdown"])
            self.assertIn("Recovery: the receipt of writer writer-b with sequence 2 recovers batch-7.", result["markdown"])
            self.assertIn("The receipts of batch-7 give no permission for a transfer or an import.", result["markdown"])

    def test_receipts_state_what_stays_open(self):
        def row(state, sequence=None, writer="writer-a", **more):
            return dict(dict(identity="batch-7", writer=writer, state=state, **more), **({} if sequence is None else dict(sequence=sequence)))
        cases = [
            ([row("complete", 1)], False, None, "No receipt recovers batch-7."),
            ([row("complete", 1), row("failed", 2)], False, None, "No receipt recovers batch-7."),
            ([row("failed", 1), row("failed", 2)], False, None, "No receipt recovers batch-7."),
            ([row("failed"), row("complete")], False, None, "their order is unknown"),
            ([row("failed", 1), row("complete", 1)], False, None, "No receipt recovers batch-7."),
            ([row("complete", 1, digest="a"), row("complete", 2, digest="b")], True, None, "more than one digest"),
        ]
        for rows, conflict, recovery, words in cases:
            with self.subTest(words=words, rows=rows):
                result = self.receipts(*rows)
                self.assertEqual((result["identities"][0]["conflict"], result["identities"][0]["recovery"]), (conflict, recovery))
                self.assertIn(words, result["markdown"])
        later = self.receipts(row("failed", 1), row("complete", 2), row("failed", 3))
        self.assertEqual(later["identities"][0]["recovery"]["sequence"], 2)
        self.assertIn("After the recovery: writer writer-a, state failed.", later["markdown"])

    def test_receipts_without_an_identity_or_a_writer_stay_visible(self):
        known, unnamed = dict(identity="batch-7", state="complete", sequence=1), dict(writer="writer-c", state="complete")
        result = self.receipts(known, unnamed)
        self.assertEqual((result["without_identity"], result["complete"]), ([unnamed], False))
        self.assertIn("Writer not recorded: state complete (sequence 1)", result["markdown"])
        self.assertIn("Receipts without an identity: 1.", result["markdown"])
        shown = self.report(request(section("receipts", dict(receipts=[known]))))
        self.assertIn("**Identity batch-7.** 1 identity, 1 receipt.", shown.stdout)
        self.report(request(section("receipts", dict(receipts=[]))), code=1)

    def test_progress_decision_inspection_and_diagnostic_fields(self):
        source = pointer("original")
        conflicting = pointer("alternative")
        observations = dict(value=4.5, unit="mm", source=source)
        rows = [
            ("progress", dict(receipt_id="receipt-1", stage="layout", stage_state="RUNNING",
                              approval_state="UNKNOWN"), "receipt-1"),
            ("decision", dict(alternatives=[dict(id="option-A", description="Retain member",
                                                 supporting_evidence=[source], competing_evidence=[conflicting])],
                              owner="owner-1", authorized_changes=["Move bracket"],
                              model_interpretation="Model indicates a gap.", next_intervention="Review limit"),
             "Model interpretation"),
            ("inspection", dict(observed=observations, expected=dict(observations, value=4.0),
                                scope="roof model"), "4.5 mm"),
            ("diagnostic", dict(affected_input="fixture-2", failure_code="SOURCE_UNAVAILABLE",
                                recovery_reference=source, unaffected=["fixture-1"]), "SOURCE_UNAVAILABLE"),
        ]
        for view, data, expected in rows:
            with self.subTest(view=view):
                result = self.report(request(section(view, data), view=view)).stdout
                self.assertIn(expected, result)
        decision = self.report(request(section("decision", rows[1][1]), view="decision")).stdout
        self.assertIn("option-A", decision)
        self.assertIn("alternative", decision)
        self.assertIn("Move bracket", decision)
        self.assertIn("Review limit", decision)

    def test_progress_keeps_mixed_stage_check_and_approval_states(self):
        complete = section("progress", dict(receipt_id="installed-1", stage="installation",
                                            stage_state="DONE", check_state="VERIFIED", approval_state="UNKNOWN"))
        active = section("progress", dict(receipt_id="layout-2", stage="layout",
                                          stage_state="RUNNING", check_state="FAILED", approval_state="PENDING"))
        shown = self.report(request(complete, active, view="progress")).stdout
        earlier, later = shown.split("Receipt id — layout-2")
        for field in ("installed-1", "Stage state — DONE", "Check state — VERIFIED", "Approval state — UNKNOWN"):
            self.assertIn(field, earlier)
        for field in ("Stage state — RUNNING", "Check state — FAILED", "Approval state — PENDING"):
            self.assertIn(field, later)

    def test_decision_visibility_preserves_competing_sources_and_intervention(self):
        decision = section("decision", dict(
            alternatives=[
                dict(id="option-A", description="Retain member", supporting_evidence=[pointer("survey")],
                     competing_evidence=[pointer("second-survey", locator="Sheet B")]),
                dict(id="option-B", description="Review member", supporting_evidence=[pointer("drawing")]),
                dict(id="option-C", description="Inspect fastener"),
            ],
            owner_decision="Review both sources", authorized_changes=["Inspect bracket"],
            model_interpretation="Model indicates a gap.", next_intervention="Review limit",
            material_uncertainty="Survey control point uncertainty remains unresolved.",
        ))
        before = self.file_bytes()
        shown = self.report(request(decision, view="decision")).stdout
        for value in ("option-A", "option-B", "survey", "second-survey", "Sheet B", "drawing",
                      "Review both sources", "Inspect bracket", "Model interpretation", "Review limit"):
            self.assertIn(value, shown)
        self.assertEqual(self.file_bytes(), before)
        hidden = request(decision, view="decision",
                         visibility=[rule("alternatives", "hide"), rule("material_uncertainty", "hide")])
        restored = dict(hidden, requested_fields=["alternatives"])
        for data, visible, omitted in (
            (hidden, ("option-A", "Supporting evidence — survey", "Competing evidence — second-survey", "Sheet B",
                      "option-B", "Supporting evidence — drawing"),
             ("Retain member", "Review member", "option-C", "Inspect fastener")),
            (restored, ("option-A", "Retain member", "second-survey", "option-B", "Review member", "drawing",
                        "option-C", "Inspect fastener"), ()),
        ):
            with self.subTest(explicit="requested_fields" in data):
                original = deepcopy(data)
                path = self.project / "decision-report.json"
                self.write(path, data)
                before = self.file_bytes()
                launcher = self.report(data)
                standalone = self.run_process(RENDERER, "report", path.name)
                self.assertEqual(launcher.stdout, standalone.stdout)
                self.assertEqual(launcher.stderr, "")
                self.assertEqual(standalone.stderr, "")
                self.assertIn("Survey control point uncertainty remains unresolved.", launcher.stdout)
                for value in visible:
                    self.assertIn(value, launcher.stdout)
                for value in omitted:
                    self.assertNotIn(value, launcher.stdout)
                self.assertEqual(data, original)
                self.assertEqual(self.file_bytes(), before)

    def test_failed_diagnostic_retains_recovery_and_independent_result(self):
        failure = section("diagnostic", dict(affected_input="fixture-2", failure_code="SOURCE_UNAVAILABLE",
                                             recovery_reference=pointer("restart-2", locator="Stage 7"),
                                             unaffected=["fixture-1"]))
        incomplete = section("diagnostic", dict(affected_input="fixture-3", failure_code="INVALID_SOURCE",
                                                recovery_reference="not a source pointer"))
        data = request(incomplete, failure, view="diagnostic")
        shown = self.report(data, code=1)
        self.assertIn("Section 1", shown.stderr)
        self.assertIn("recovery_reference", shown.stderr)
        for value in ("fixture-2", "SOURCE_UNAVAILABLE", "restart-2", "Stage 7", "fixture-1"):
            self.assertIn(value, shown.stdout)

    def test_bad_inputs_enum_rules_and_settings_use_expected_channels(self):
        command = (LAUNCHER, "report", "--view", "markdown")
        for raw in ("{broken", "[]", json.dumps(request(view="wrong")), json.dumps(request(view="result") | {"sections": {}})):
            for arguments in (command, (LAUNCHER, "report", "--view", "json")):
                with self.subTest(raw=raw, view=arguments[-1]):
                    result = self.run_process(*arguments, raw=raw, code=2)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr)
        invalid_cli = self.run_process(LAUNCHER, "report", "--view", "text", code=2)
        self.assertEqual(invalid_cli.stdout, "")
        for malformed in (
            rule("invented", "show"), rule("tolerance", "only"),
            rule("assessment", "hide", ("assessment.status", "open")),
            rule("assessment", "hide", ("invented", "OPEN")),
            dict(field="assessment", action="hide", when={"field": "assessment.status"}),
        ):
            with self.subTest(rule=malformed):
                failed = self.report(request(measurement(), view="result", visibility=[malformed]), code=2)
                self.assertEqual(failed.stdout, "")
                self.assertIn("visibility[0]", failed.stderr)
        self.write(self.project_file, dict(version=2, visibility=[]))
        self.assertIn("invalid visibility settings", self.report(request(measurement(), view="result"), code=2).stderr)

    def test_non_report_commands_keep_json_output_and_exit_status(self):
        normal = self.run_process(LAUNCHER, "inspect")
        self.assertIn("policy", json.loads(normal.stdout))
        self.assertEqual(normal.stderr, "")
        unavailable = self.run_process(
            LAUNCHER, "prepare", "verify-bytes", code=1,
            data=dict(request_id="bytes", input=dict(path="missing.json", sha256="1" * 64)),
        )
        self.assertEqual(json.loads(unavailable.stdout)["status"], "UNKNOWN")
        self.assertEqual(unavailable.stderr, "")
        invalid = self.run_process(LAUNCHER, "status", "missing", code=2)
        self.assertEqual(invalid.stdout, "")
        self.assertEqual(json.loads(invalid.stderr)["status"], "BLOCKED")

    def test_invalid_source_sections_do_not_hide_independent_result(self):
        valid = measurement(object="Independent support")
        # A source without a revision and without a digest stays in the report, and a warning names it.
        incomplete = pointer("incomplete")
        del incomplete["revision"]
        shown = self.report(request(measurement(source=incomplete), valid, view="result"))
        self.assertIn("Four roof support contacts", shown.stdout)
        self.assertIn("source requires a revision or SHA-256 digest", shown.stderr)
        for key in ("kind", "id", "locator"):
            with self.subTest(missing_pointer_field=key):
                incomplete = pointer("incomplete")
                del incomplete[key]
                data = request(measurement(source=incomplete), valid, view="result")
                failed = self.report(data, code=1)
                self.assertEqual(failed.stdout.count("Independent support"), 1)
                self.assertIn("Section 1", failed.stderr)
                self.assertIn("source", failed.stderr)

    def test_settings_home_fallback_and_unsafe_paths(self):
        fallback = self.home / ".config" / "engineering-skills" / "report-visibility.json"
        self.write(fallback, dict(version=1, visibility=[HIDE_OPEN, HIDE_UNDEFINED]))
        environment = dict(self.environment)
        del environment["XDG_CONFIG_HOME"]
        data = request(measurement(), view="result")
        self.assertEqual(self.report(data, environment=environment).stdout, MEASUREMENT + "\n")
        self.project_file.parent.mkdir()
        self.project_file.symlink_to(fallback)
        self.assertIn("unsafe report visibility path", self.report(data, code=2).stderr)
        self.project_file.unlink()
        self.write(self.project_file, dict(version=1, visibility=[]))
        self.project_file.chmod(0o622)
        self.assertIn("ownership or permissions", self.report(data, code=2).stderr)
        self.project_file.chmod(0o600)
        self.assertEqual(self.report(data, environment=environment).stdout, MEASUREMENT + "\n")

    def test_permission_denial_and_recovery_for_both_renderers(self):
        data = request(measurement(), view="result", visibility=[HIDE_OPEN, HIDE_UNDEFINED])
        for operation, restore, expected in (
            ("/eng_sk_harness off", "/eng_sk_harness on", "harness off"),
            *[(f"/eng_sk_skills disable {name}", f"/eng_sk_skills enable {name}", name)
              for name in ("engineering-format", "engineering-writing",
                           "engineering-controlled-language", "engineering-router")],
        ):
            with self.subTest(operation=operation):
                self.control(operation)
                for denied in (self.report(data, code=2), self.standalone(data, code=2)):
                    self.assertEqual(denied.stdout, "")
                    self.assertIn(expected, denied.stderr)
                self.control(restore)
                self.assertEqual(self.report(data).stdout, MEASUREMENT + "\n")

    def test_vocabulary_scope_quotation_competing_source_and_legacy_template(self):
        first = measurement(quotation="Four roof support contacts.",
                            competing_evidence=[pointer("opposing-evidence")])
        first["vocabulary"] = {"roof support": "roof bearing"}
        second = measurement()
        data = request(first, second, view="result",
                       visibility=[HIDE_OPEN, HIDE_UNDEFINED, rule("competing_evidence", "hide")])
        rendered = self.report(data).stdout
        self.assertIn("Four roof bearing contacts differ", rendered)
        self.assertIn("> Four roof support contacts.", rendered)
        self.assertIn(MEASUREMENT, rendered)
        self.assertIn("opposing-evidence", rendered)
        template_input = self.project / "legacy-template.json"
        fields = dict(result="Keep the fixture.", component="Roof contact", detail="Measure at nominal position",
                      classification="assumption", conditions="Nominal model, mm", claim="Fixture geometry",
                      issuer="Project register", locator="Section 2")
        self.write(template_input, fields)
        output = self.run_process(RENDERER, "requirement", template_input.name).stdout
        self.assertIn("# Requirement", output)
        self.assertIn("Source claim — Fixture geometry (Project register, Section 2).", output)


if __name__ == "__main__":
    unittest.main()
