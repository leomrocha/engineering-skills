"""Public report command and section-level regressions on synthetic observations."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness import checks, reporting as r
from harness.state import digest

ROOT = Path(__file__).resolve().parents[1]


def section(renderer, **data):
    return dict(kind=renderer, data=data)


def report(*items):
    return r.report(
        dict(
            sections=list(items),
            request_id="review",
            original_request="Compare the supplied evidence",
        )
    )


class Reports(unittest.TestCase):
    def test_explicit_invalid_view_and_malformed_context(self):
        request = dict(request_id="r", original_request="Report the record.", view=None,
                       response_context=dict(writer_view="inspection"), sections=[])
        with self.assertRaises(ValueError):
            r.report(request)
        request.pop("view")
        request["response_context"] = dict(writer_view=[])
        result = r.report(request)
        self.assertIn("no report section", result["markdown"])

    def test_question_results_isolate_duplicate_and_malformed_records(self):
        questions = [
            dict(id="Q1", question="Which size?", evidence_requirement="size"),
            dict(id="Q1", question="Which size again?", evidence_requirement="size"),
            dict(id="Q2", question="Which material?", evidence_requirement="material"),
        ]
        evidence = [
            dict(id="size", status="PASS", provisions=[dict(claim="20 mm", pin={"locator": "Table 2"})]),
            dict(id="material", status="PASS", provisions=["malformed"]),
        ]
        results, sections = r.answers_from_evidence(questions, evidence)
        self.assertEqual([row["status"] for row in results], ["UNKNOWN", "UNKNOWN", "UNKNOWN"])
        self.assertEqual(results[0]["reason"], "duplicate question ID")
        self.assertEqual(results[2]["reason"], "evidence provisions are malformed")
        self.assertEqual(sections, [])
        safe, _ = r.answers_from_evidence(
            [dict(id="Q3", question="Which revision?", evidence_requirement="revision")],
            [dict(id="revision", status="UNKNOWN", reason="source pending",
                  next_lookup=dict(tool="search_kbs", arguments={"raw_query": "private query"}))],
        )
        self.assertEqual(safe[0]["next_lookup"], {"tool": "search_kbs"})
        self.assertNotIn("arguments", safe[0]["next_lookup"])
        duplicate, _ = r.answers_from_evidence(
            [dict(id="Q4", question="Which size?", evidence_requirement="size")],
            [dict(id="size", status="PASS", provisions=[]),
             dict(id="size", status="PASS", provisions=[])],
        )
        self.assertEqual(duplicate[0]["reason"], "duplicate evidence receipts for requirement")
        conflicting, _ = r.answers_from_evidence(
            [dict(id="Q5", question="Which size?", evidence_requirement="size")],
            [dict(id="size", status="PASS", provisions=[
                dict(claim="20 mm", pin={"edition_id": "A", "locator": "Table 2"}),
                dict(claim="22 mm", pin={"edition_id": "B", "locator": "Table 4"}),
            ])],
        )
        self.assertEqual(conflicting[0]["status"], "CONFLICT")
        self.assertEqual(len(conflicting[0]["claims"]), 2)
        rows, _ = r.answers_from_evidence(
            [dict(id="Q6", question="One?", evidence_requirement="one"),
             dict(id="Q7", question="Two?", evidence_requirement="two")],
            [dict(id="one", status="PASS", provisions=[dict(claim=" ")]),
             dict(id="two", status="ABSENT", reason="complete applicable lookup is absent")],
        )
        self.assertEqual(rows[0]["reason"], "evidence claim is blank or malformed")
        self.assertEqual(rows[1]["reason"], "complete applicable lookup is absent")

    def test_planning_report_uses_canonical_planner(self):
        from harness.planning import plan
        from test_planning import pump

        case = pump()
        rendered = report(section("planning", **case))
        self.assertFalse(rendered["gaps"])
        self.assertEqual(rendered["sections"][0]["plan"], plan(case))
        self.assertIn("Compare sections", rendered["markdown"])
        self.assertIn("Compare solids", rendered["markdown"])
        self.assertIn("Unknown", rendered["markdown"])

    def test_stage_findings_checks_draft_and_report_independently(self):
        occurrence = dict(id="guard", value=74.237604, unit="mm")
        source = dict(
            id="project-guard",
            kind="project",
            revision="R1",
            locator="§3, row 4",
            findings=[occurrence],
        )
        claim = dict(
            occurrence,
            source_id=source["id"],
            kind="project",
            revision="R1",
            locator=source["locator"],
            quote="Guard clearance 74.237604 mm.",
        )
        result = r.stage_findings(
            dict(
                stage={
                    "required_findings": [{"id": "guard", "source_id": source["id"]}]
                },
                source_records=[source],
                draft=dict(id="draft-1", text="Arrangement review.", findings=[claim]),
                report=dict(
                    id="report-1",
                    text=claim["quote"],
                    findings=[dict(claim, kind="catalogue", value=233)],
                ),
            )
        )
        self.assertEqual(
            [(row["deliverable"], row["error"]) for row in result["errors"]],
            [
                ("draft", "omission"),
                ("report", "attribution"),
                ("report", "contradiction"),
            ],
        )
        self.assertTrue(
            all(
                row["original_source"]["locator"] == "§3, row 4"
                for row in result["errors"]
            )
        )
        self.assertEqual(set(result["deliverables"]), {"draft", "report"})
        self.assertFalse(result["complete"])

    def test_stage_findings_binds_quantity_to_supplied_text(self):
        occurrence = dict(id="guard", value=74.237604, unit="mm")
        source = dict(
            id="project-guard",
            kind="project",
            revision="R1",
            locator="§3, row 4",
            findings=[occurrence],
        )
        claim = dict(
            occurrence,
            source_id=source["id"],
            kind="project",
            revision="R1",
            locator=source["locator"],
            quote="Guard clearance",
        )
        data = dict(
            stage=dict(required_findings=[dict(id="guard", source_id=source["id"])]),
            source_records=[source],
            draft=dict(id="draft-1", text="Guard clearance 233 mm", findings=[claim]),
            report=dict(id="report-1", text="Guard clearance", findings=[claim]),
        )
        bad = r.stage_findings(data)
        self.assertFalse(bad["complete"])
        self.assertEqual(
            [(err["deliverable"], err["error"]) for err in bad["errors"]],
            [("draft", "unresolved_text"), ("report", "unresolved_text")],
        )
        for phrase in ("Guard clearance 74.237604 m", "Guard clearance 233 mm"):
            with self.subTest(phrase=phrase):
                data["draft"].update(text=phrase, findings=[dict(claim, quote=phrase)])
                self.assertEqual(
                    r.stage_findings(data)["errors"][0]["error"], "unresolved_text"
                )
        for key in ("draft", "report"):
            phrase = "Guard clearance 74.237604 mm."
            data[key].update(text=phrase, findings=[dict(claim, quote=phrase)])
        self.assertTrue(r.stage_findings(data)["complete"])

        for actual in (
            "-74.237604 mm",
            "−74.237604 mm",
            "174.237604 mm",
            "74.237604 mm²",
            "74.237604 mm/s",
        ):
            with self.subTest(actual=actual):
                for key in ("draft", "report"):
                    data[key].update(
                        text=f"Guard clearance {actual}.",
                        findings=[dict(claim, quote="74.237604 mm")],
                    )
                result = r.stage_findings(data)
                self.assertFalse(result["complete"])
                self.assertEqual(
                    [row["error"] for row in result["errors"]], ["unresolved_text"] * 2
                )
        for actual, expected, excerpt in (
            ("74.237604 mm", 74.237604, "74.237604 mm"),
            ("−74.237604 mm", -74.237604, "−74.237604 mm"),
        ):
            with self.subTest(actual=actual):
                occurrence["value"] = expected
                for key in ("draft", "report"):
                    data[key].update(
                        text=f"Guard clearance {actual}.",
                        findings=[dict(claim, value=expected, quote=excerpt)],
                    )
                self.assertTrue(r.stage_findings(data)["complete"])

    def test_stage_findings_reports_both_omitted_deliverables(self):
        result = report(
            section(
                "stage_findings",
                stage=dict(required_findings=[dict(id="guard", source_id="layout")]),
                source_records=[
                    dict(
                        id="layout",
                        kind="project",
                        revision="R2",
                        locator="Section 2",
                        findings=[dict(id="guard", value="conflict")],
                    )
                ],
                draft=dict(id="draft", text="Review", findings=[]),
                report=dict(id="report", text="Review", findings=[]),
            )
        )
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual(
            [row["deliverable"] for row in result["sections"][0]["errors"]],
            ["draft", "report"],
        )

    def test_dictionary_before_statistics(self):
        payload = dict(
            request_id="brief",
            original_request="Explain the terms",
            sections=[
                section(
                    "dictionary",
                    terms={
                        "Blank": "A saw cuts stock.",
                        "Kerf": "The blade removes material.",
                    },
                ),
                section("answer", question="Count?", answers=["17"], locator="Table 1"),
            ],
        )
        with tempfile.TemporaryDirectory() as folder:
            proc = subprocess.run(
                [sys.executable, "-B", ROOT / "scripts/eng_sk.py", "report"],
                env={**os.environ, "XDG_STATE_HOME": folder},
                cwd=folder,
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                check=True,
            )
        result = json.loads(proc.stdout)
        self.assertIn("engineering-writing", result["route"])
        self.assertEqual(
            result["markdown"],
            "- Blank — A saw cuts stock.\n- Kerf — The blade removes material.\n\nCount? — 17 (Table 1)",
        )
        self.assertRaises(ValueError, r.dictionary, {"terms": {"A": "First\nnext"}})

    def test_corpus_and_media(self):
        source = dict(
            database="data.sqlite3",
            directory="sources/parts",
            files={"a": "PDF", "b": "PNG", "c": "PDF"},
            local_targets=["a", "a", "b"],
            urls=["https://example.org"],
            register=["A", "A", "B"],
            register_path="input.jsonl",
            database_bytes=101,
            file_bytes=500,
            inline_bytes=0,
            text_bytes=55,
            tracking="Local originals stay outside Git",
            rows=dict.fromkeys(r.STORAGE, 2),
            derivative="raw.json",
            with_entries=["a", "b"],
            with_text=["a"],
        )
        out = r.inventory(source)
        for word in (
            "3 lines, 2 distinct source IDs. 1 IDs × 1, 1 IDs × 2",
            "Local links | 3",
            "Distinct files in sources/parts | 2",
            "Files with entries | 2",
            "Files with text | 1",
            "External URLs | 1",
            "Inline data | 0",
            "Plain text | 55",
            "SQLite database | 101",
            "Local originals stay outside Git",
            "discovery_source",
            "discovery_record.content",
            "discovery_fts",
            "kb_fact",
            "raw.json",
            "One row describes a source and edition",
        ):
            self.assertIn(word, out)
        self.assertNotIn("kb_fact", out.split("## data.sqlite3")[0])
        self.assertIn(
            "Unresolved paths — x", r.inventory(dict(source, local_targets=["x"]))
        )
        self.assertRaises(ValueError, r.inventory, dict(source, with_text=["c"]))
        self.assertRaises(ValueError, r.inventory, dict(source, database_bytes=True))

    def test_cache_identity_and_lifecycle(self):
        data = dict(
            project="Library",
            source="parts.sqlite3",
            path="index.sqlite3",
            actor="Operator",
            trigger="Manual",
            lifetime="Until refresh",
            created="day 1",
            refresh="day 3",
            observations=[
                dict(operation="Keyword", input="tenon", result="2 hits"),
                dict(operation="Range", input="25 to 35 mm", result="unavailable"),
            ],
        )
        md = r.cache(data)
        for word in (
            "Library search cache",
            "parts.sqlite3",
            "index.sqlite3",
            "kb/search_index.py build",
            "day 1",
            "day 3",
            "Keyword | tenon | 2 hits",
            "Range | 25 to 35 mm | unavailable",
        ):
            self.assertIn(word, md)
        with checks.collected_warnings() as warnings:
            self.assertIn(data["source"], r.cache(dict(data, path=data["source"])))
        self.assertIn("cache path equals source", warnings[0])

    def test_pipeline_scopes(self):
        a = dict(
            operation="Register files",
            location="inputs",
            unit="files",
            done=["a", "a", "b"],
            population=["a", "b", "c"],
            denominator="files on disk",
        )
        b = dict(
            operation="Prepare statements",
            location="records.json",
            done=["x"],
            unit="batches",
            population=["x", "y"],
            denominator="batches",
        )
        c = dict(
            operation="Import",
            location="kb_fact",
            done=["p", "q"],
            unit="facts",
            population=None,
        )
        result = r.pipeline({"steps": [a, b, c]})
        self.assertIn("2 files of 3 files on disk · Pending: c | 2 / 3 | 66.7%", result)
        self.assertLess(result.index("records.json"), result.index("kb_fact"))
        self.assertIn("2 facts, total target – | – | –", result)
        self.assertIn("Pending: c", result)
        self.assertEqual(r.pipeline_pending({"steps": [a, b, c]}), [
            dict(operation="Register files", unit="files", count=1, items=["c"], locator="steps.population"),
            dict(operation="Prepare statements", unit="batches", count=1, items=["y"], locator="steps.population"),
        ])
        many = dict(a, population=["a", "b", "c", "d", "e"], done=[], location="register.json")
        large_result = r.report(dict(request_id="large", original_request="Show work.",
                                     sections=[section("pipeline", steps=[many])]))
        self.assertIn("Pending: a, b, c, d, e", large_result["markdown"])
        self.assertEqual(large_result["sections"][0]["pending"][0]["items"], ["a", "b", "c", "d", "e"])
        self.assertEqual(large_result["sections"][0]["pending"][0]["locator"], "sections[0].data.steps[0].population")
        self.assertRaises(ValueError, r.pipeline, {"steps": [dict(a, done=["absent"])]})
        self.assertIn(
            "0 / 0 | –", r.pipeline({"steps": [dict(a, done=[], population=[])]})
        )

    def test_completion_names_missing_and_recorded_failed_checks_once(self):
        result = r.completion({
            "tasks": [dict(name="Missing evidence", requires=["missing-check"]),
                      dict(name="Failed evidence", requires=["failed-check"])],
            "endpoint": ["Missing evidence", "Failed evidence"],
            "checks": {"failed-check": "FAIL"},
        })
        self.assertIn("missing-check (record missing)", result["markdown"])
        self.assertIn("failed-check (recorded FAIL)", result["markdown"])
        self.assertEqual(result["markdown"].count("Pending requirements"), 0)
        self.assertEqual(result["open_checks"], {
            "Missing evidence": ["missing-check"], "Failed evidence": ["failed-check"]})
        self.assertEqual(result["pending"], [
            "Missing evidence requires missing-check (record missing)",
            "Failed evidence requires failed-check (recorded FAIL)",
        ])

    def test_bibliography_and_languages(self):
        data = dict(
            author="A. Editor",
            year="1935",
            title="木",
            edition="2",
            language="ja",
            passage_language="en",
            path="book.pdf",
            pages="pp. 10–17",
            task="Inspect the figure",
            sha256="secret",
        )
        out = r.bibliography(data)
        for word in [
            "木",
            "book.pdf",
            "1935",
            "ja",
            "en",
            "pp. 10–17",
            "Inspect the figure",
        ]:
            self.assertIn(word, out)
        self.assertNotIn("secret", out)
        self.assertRaises(KeyError, r.bibliography, dict(data, translation="Tree"))
        self.assertIn(
            "木 — Tree",
            r.bibliography(
                dict(
                    data,
                    translation="Tree",
                    original="木",
                    translation_source="appendix",
                )
            ),
        )

    def test_scope_and_sequence(self):
        d = dict(
            intent="execution",
            effects=["checkpoint"],
            authorized=True,
            permitted=["checkpoint"],
            plan_first=True,
            events=["plan", "approval", "effect", "route", "skills", "draft"],
        )
        self.assertIn("checkpoint", r.action(d))
        for change in (
            dict(intent="plan"),
            dict(intent="correction"),
            dict(authorized=False),
            dict(permitted=[]),
            dict(events=["effect", "plan", "approval"]),
        ):
            self.assertRaises(ValueError, r.action, dict(d, **change))
        with checks.collected_warnings() as warnings:
            self.assertIn("checkpoint", r.action(dict(d, events=["plan", "approval", "effect", "draft", "route", "skills"])))
        self.assertIn("late skill selection", warnings[0])
        for mode in ("question", "correction"):
            self.assertRaises(
                ValueError,
                r.action,
                dict(intent=mode, effects=[], events=[], decision=True),
            )

    def test_private_revisions(self):
        a = dict(
            intent="audit",
            events=[],
            effects=[],
            private=True,
            ignored=True,
            tracked=False,
            revision="article",
            original="article",
            preserve=["figure", "station"],
            retained=["figure", "station", "new"],
        )
        self.assertIn("audit", r.action(a))
        for change in (
            dict(ignored=False),
            dict(tracked=True),
            dict(revision="copy"),
            dict(retained=["new"]),
        ):
            self.assertRaises(ValueError, r.action, dict(a, **change))

    def test_work_roles_and_reuse(self):
        a = dict(
            intent="execution",
            authorized=True,
            events=[],
            effects=["acquire"],
            permitted=["acquire", "interpret", "duplicate_database"],
            role="acquisition",
            delegated=True,
            assignments=["transfer"],
            writers=["owner"],
            coordinator="owner",
        )
        self.assertIn("acquire", r.action(a))
        for change in (
            dict(effects=["interpret"]),
            dict(effects=["duplicate_database"], role="reporter"),
            dict(writers=["other"]),
            dict(assignments=[]),
            dict(prior_results=["acquire"]),
        ):
            self.assertRaises(ValueError, r.action, dict(a, **change))

    def test_comparison_basis(self):
        left = dict(
            tool="first",
            owner="app",
            input="wall",
            format="STEP",
            stage="reopened",
            property="inner loops",
            conditions="same face",
            operation="Export opening",
            unit="loops",
            locator="test A",
            value=1,
        )
        right = dict(left, tool="second", owner="library", value=0, locator="test B")
        c = dict(
            left=left, right=right, consequence="The second export loses the opening."
        )
        out = r.comparison(c)
        self.assertIn("second | library | test B | 0", out)
        for change in (
            dict(input="panel"),
            dict(stage="exported"),
            dict(property="thickness"),
            dict(unit="mm"),
            dict(conditions="another face"),
            dict(format="STL"),
            dict(operation="Model"),
            dict(samples=0),
        ):
            self.assertRaises(
                ValueError, r.comparison, dict(c, right=dict(right, **change))
            )
        with self.assertRaisesRegex(ValueError, "comparison scope differs"):
            r.comparison(dict(c, right=dict(right, stage="exported")))

    def test_inventory_order_and_ownership(self):
        item = dict(
            name="Export",
            owner="adapter",
            input="face",
            operation="Save",
            output="STEP",
            reuse="procedure",
            locator="src",
        )
        data = dict(required=["Export"], items=[item])
        self.assertIn(
            "Export | adapter | face | Save | STEP | procedure", r.capabilities(data)
        )
        with checks.collected_warnings() as warnings:
            self.assertIn("Export | adapter", r.capabilities(dict(data, required=["Export", "Inspect"])))
        self.assertIn("inventory does not match required capabilities", warnings[0])
        with checks.collected_warnings() as warnings:
            r.capabilities(dict(data, items=[item] * 14))
        self.assertIn("inventory does not match required capabilities", warnings[0])
        self.assertRaises(
            ValueError,
            r.capabilities,
            dict(data, items=[dict(item, reuse="unsupported")]),
        )
        result = report(section("comparison"), section("capabilities", **data))
        self.assertEqual(result["gaps"][0]["reason"], "inventory precedes comparison")
        self.assertIn("adapter", result["markdown"])

    def test_draft_scope_and_incomplete_checks(self):
        data = dict(
            subject="Output",
            kind="software",
            answer="The test was completed.",
            evidence_class="software",
            locator="receipt",
        )
        result = report(section("claim", **data))
        self.assertIn("engineering-controlled-language", result["route"])
        self.assertTrue(
            any(c["finding"] == "review_required" for c in result["draft"]["checks"])
        )
        checker = dict(complete=True, exit_code=0, unavailable=[], pending=[])
        for change in (
            dict(exit_code=1),
            dict(complete=False),
            dict(unavailable=["dictionary"]),
            dict(pending=["enumeration"]),
        ):
            self.assertRaises(
                ValueError, r.claim, dict(data, checker=dict(checker, **change))
            )
        self.assertIn(
            "Proposition",
            r.claim(dict(data, kind="proposal", evidence_class="proposal")),
        )

    def test_answers_and_claim_text(self):
        q = dict(question="How many titles?", answers=["17"], locator="Table 1")
        self.assertIn("17", r.answer(q))
        self.assertRaises(ValueError, r.answer, dict(q, answers=["17", "19"]))
        a = dict(
            subject="Count",
            kind="passage",
            answer="17 titles",
            evidence_class="passage",
            locator="page 8",
        )
        self.assertIn("17 titles", r.claim(dict(a, passage="Table lists 17 titles.")))
        self.assertRaises(ValueError, r.claim, dict(a, passage=""))
        self.assertRaises(ValueError, r.claim, dict(a, passage="I agree."))
        self.assertRaises(
            ValueError, r.claim, dict(a, passage="17 titles", evidence_class="software")
        )
        self.assertRaises(
            ValueError,
            r.claim,
            dict(
                a, kind="stability", evidence_class="stability", deferred=["stability"]
            ),
        )

    def test_original_drawing_and_alternatives(self):
        obs = dict(
            sheet="A", region="base", stroke="outer edge", visible=True, original=True
        )
        a = dict(
            subject="Post",
            kind="drawing",
            answer="Visible joint",
            evidence_class="drawing",
            locator="sheet A",
            observations=[obs],
            sheets=["A"],
        )
        for change in (
            dict(sheets=["A", "B"]),
            dict(observations=[dict(obs, original=False)]),
            dict(observations=[dict(obs, visible=False)]),
            dict(contradiction=True),
            dict(alternative="round", decision_source=""),
            dict(analogy=dict(feature="Rafter", date="1950", source="plate")),
            dict(
                alternatives=[
                    dict(name="round", scale="1:5"),
                    dict(name="square", scale="1:2"),
                ]
            ),
        ):
            self.assertRaises(ValueError, r.claim, dict(a, **change))
        out = r.claim(
            dict(
                a,
                contradiction=True,
                resolution="uncertain",
                alternatives=[dict(name=n, scale="1:5") for n in ("round", "square")],
            )
        )
        self.assertIn("Uncertain", out)
        self.assertIn("round, square", out)

    def test_lookup_and_helper_evidence(self):
        receipt = dict(
            status="VERIFIED",
            output_digest=r.digest({"geometry": 1}),
            result={"geometry": 1},
        )
        lookup = dict(
            scope="sheet A",
            status="lookup_failed",
            fallback="passage 3",
            original="sheet A, detail X",
        )
        a = dict(
            subject="Post",
            kind="software",
            answer="Route",
            evidence_class="software",
            locator="receipt",
            helper=receipt,
            lookup=lookup,
        )
        self.assertIn("Post", r.claim(a))
        self.assertRaises(
            ValueError, r.claim, dict(a, helper=dict(receipt, status="ROUTED"))
        )
        self.assertRaises(
            ValueError, r.claim, dict(a, helper=dict(receipt, result={"geometry": 2}))
        )
        self.assertRaises(
            ValueError, r.claim, dict(a, lookup=dict(lookup, fallback=""))
        )

    def test_completion_and_independence(self):
        tasks = [
            dict(
                name="Joint",
                requires=[
                    "entry",
                    "bearing",
                    "restraint",
                    "left end",
                    "right end",
                    "access",
                ],
            ),
            dict(name="Sheet", requires=["source"]),
            dict(name="Finish", requires=["roof", "floor"]),
        ]
        checks = {
            k: "PASS"
            for k in ("entry", "bearing", "left end", "access", "source", "roof")
        }
        checks.update(restraint="FAIL", **{"right end": "UNKNOWN", "floor": "PENDING"})
        a = dict(
            tasks=tasks,
            checks=checks,
            endpoint=["Joint", "Sheet", "Finish", "Inventory"],
        )
        result = r.completion(a)
        self.assertEqual(
            result["open_checks"],
            {"Joint": ["restraint", "right end"], "Finish": ["floor"]},
        )
        self.assertEqual(result["missing_outputs"], ["Inventory"])
        restraint_gap = "Joint requires restraint (recorded FAIL)"
        self.assertIn(restraint_gap, result["pending"])
        self.assertIn("restraint (recorded FAIL)", result["markdown"])
        self.assertIn("right end (recorded UNKNOWN)", result["markdown"])
        self.assertIn("floor (recorded PENDING)", result["markdown"])
        self.assertIn("Endpoint Inventory | OPEN | task record missing", result["markdown"])
        self.assertIn("Sheet | DONE", result["markdown"])
        self.assertFalse(result["complete"])
        without_restraint_receipt = dict(a, checks={key: value for key, value in checks.items()
                                                    if key != "restraint"})
        missing_receipt = r.completion(without_restraint_receipt)
        self.assertIn("Joint requires restraint (record missing)", missing_receipt["pending"])
        self.assertNotIn("restraint (recorded FAIL)", missing_receipt["markdown"])
        self.assertIn("restraint (record missing)", missing_receipt["markdown"])
        self.assertTrue(r.completion(dict(a, endpoint=["Sheet"]))["complete"])


class ProjectRecords(unittest.TestCase):
    """A report section can name a project record in the place of its data."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()

    def put(self, name, value):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode())
        return digest(path.read_bytes())

    def render(self, *sections, expected=0):
        done = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "report"], cwd=self.project, capture_output=True, text=True,
            input=json.dumps(dict(request_id="review", original_request="Report the records", sections=list(sections))),
            env=dict(os.environ, HOME=str(self.root), XDG_STATE_HOME=str(self.root / "state"),
                     XDG_CONFIG_HOME=str(self.root / "config")), timeout=60)
        self.assertEqual(done.returncode, expected, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_the_report_reads_the_named_records(self):
        stages = dict(steps=[dict(operation="Import", location="table", unit="rows", done=["a"], population=["a", "b"],
                                  denominator="rows")])
        terms = dict(terms={"\u67f1": "vertical support"})
        review = dict(tasks=[dict(name="Level", requires=["survey"])], endpoint=["Level"], checks={"survey": "PASS"})
        pins = [self.put("stages.json", stages), self.put("words/terms.json", terms), self.put("review.json", review)]
        result = self.render(
            dict(kind="pipeline", record=dict(path="stages.json")),
            dict(kind="dictionary", record=dict(path="words/terms.json", sha256=pins[1])),
            section("dictionary", terms={"Post": "supplied"}), dict(kind="completion", record=dict(path="review.json")))
        self.assertEqual([(row["section"], row["path"], row["sha256"]) for row in result["evidence"]],
                         [(0, "stages.json", pins[0]), (1, "words/terms.json", pins[1]), (3, "review.json", pins[2])])
        self.assertEqual(result["evidence"][0]["bytes"], (self.project / "stages.json").stat().st_size)
        for text in ("1 rows of 2 rows", "\u67f1 \u2014 vertical support", "Post \u2014 supplied", "| Level | DONE |"):
            self.assertIn(text, result["markdown"])
        self.assertIn("named project records", result["scope"])
        plain = self.render(section("dictionary", terms={"Post": "supplied"}))
        self.assertNotIn("evidence", plain)
        self.assertIn("supplied records only", plain["scope"])

    def test_an_unusable_record_gives_a_gap_of_its_section_only(self):
        good = self.put("good.json", dict(terms={"Post": "support"}))
        self.put("broken.json", b'{"terms": ')
        self.put("twice.json", b'{"terms": {"a": "1"}, "terms": {"a": "2"}}')
        self.put("nan.json", b'{"terms": {"a": NaN}}')
        self.put("list.json", [1])
        (self.root / "outside.json").write_text('{"terms": {"a": "content of another folder"}}')
        (self.project / "link.json").symlink_to(self.root / "outside.json")
        cases = {
            "readable direct project file": [dict(path=name) for name in (
                "absent.json", "link.json", "../outside.json", str(self.root / "outside.json"), ".")],
            "malformed JSON": [dict(path=name) for name in ("broken.json", "twice.json", "nan.json")],
            "digest differs": [dict(path="good.json", sha256="0" * 64)],
            "expected path": [dict(), "good.json", dict(path="good.json", other=1)],
        }
        for reason, records in cases.items():
            for record in records:
                with self.subTest(record=record):
                    result = self.render(dict(kind="dictionary", record=record),
                                         dict(kind="dictionary", record=dict(path="good.json", sha256=good)), expected=1)
                    [gap] = result["gaps"]
                    self.assertEqual(gap["section"], 0)
                    self.assertIn(reason, gap["reason"])
                    self.assertEqual([row["section"] for row in result["evidence"]], [1])
                    self.assertIn("Post \u2014 support", result["markdown"])
                    self.assertNotIn("content of another folder", result["markdown"])
                    self.assertIn("## Open points\n\nThe report identifies these open points:\n\n- Section 1 (dictionary)", result["markdown"])
                    self.assertNotIn(str(self.root), result["markdown"])
        both = self.render(dict(section("dictionary", terms={"a": "b"}), record=dict(path="good.json")), expected=1)
        self.assertIn("not both", both["gaps"][0]["reason"])
        shape = self.render(dict(kind="dictionary", record=dict(path="list.json")), expected=1)
        self.assertEqual(len(shape["gaps"]), 1)
        self.assertIn("a project is required", report(dict(kind="dictionary", record=dict(path="good.json")))["gaps"][0]["reason"])
