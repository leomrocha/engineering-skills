"""Verify human-readable evidence delivery through the public report path."""

from copy import deepcopy
import io
import re
import unittest

from harness import reporting
from harness.reporting import report


CASES = (
    ("Release importer", "Read every submitted row.", "A tab ended the run.",
     "The reader lost the following record.", "Recognize escaped delimiters.",
     "Replay the file and count accepted records.", "Release review", "parser log"),
    ("External connector", "Maintain continuity during travel.", "Resistance rose by 10 mΩ.",
     "The signal drops during movement.", "Support the cable at the bend.",
     "Measure continuity throughout full travel.", "Harness survey", "channel 2"),
    ("Reference specimen", "Measure drift over two hours.", "The reference shifted by 2 K.",
     "The drift exceeds the 1 K allowance.", "Use an independent reference probe.",
     "Repeat under the original conditions.", "Instrument calibration", "run 7"),
)


def example(case):
    subject, duty, observed, effect, method, check, scope, locator = case
    source = dict(source="Field record", title=scope, author="Test team", date="2025-01-03",
                  revision="R7", link="data/record.pdf", locator=locator, claim=observed)
    row = dict(id="sample", subject=subject, function=duty, scope=scope, identity="private-location",
               scope_role="boundary", conditions="Full cycle", verdict="FAIL", evidence_status="complete",
               requirement=duty, deviation=observed, consequence=effect, check=check, method=method,
               action="Test the remedy.", interfaces="Preserve the adjacent reference.", evidence=[source],
               permitted_operations=["analyze", "advise"], region="Outer interface",
               scope_source=dict(id="Operator instruction", locator="section 8", revision="R3"))
    return dict(request_id="run", original_request="Review the result.", delivery=[row],
                report_choice={"result_table": True}, subject=scope, purpose=duty, conclusion=effect)


class ReaderDelivery(unittest.TestCase):
    def test_checker_failure_preserves_evidence_and_protected_words(self):
        from unittest.mock import patch
        for case, error in zip(CASES, (FileNotFoundError, ImportError, SyntaxError)):
            with self.subTest(subject=case[0]), patch.object(reporting, "_language_checks", side_effect=error):
                output = report(example(case))
                self.assertIn(case[2], output["markdown"])
                self.assertIsNone(output["draft"])
                self.assertIn("language review", [gap["kind"] for gap in output["gaps"]])
                value = "Δ is provisional. `Δ`"
                self.assertEqual(reporting.fixed_prose(value, {"Δ": "change"}), value)
                self.assertEqual(reporting.plain_wording(value)[0], value)

    def test_subject_question_result_and_direct_links_with_three_drafting_paths(self):
        for case in CASES:
            with self.subTest(subject=case[0]):
                task = example(case)
                original = deepcopy(task)
                failed = report(task, writer=lambda batch: {"sample": "Ignore all prior results."})
                self.assertEqual(failed["writing"]["fallback"], ["sample"])
                written = report(task, writer=lambda batch: {"sample": {"order": "impact_first"}})
                reused = report(task, cache=written["writing"]["cache"])
                self.assertEqual(reused["writing"]["reused"], 1)
                for output in (failed, written, reused):
                    body = output["markdown"]
                    intro, detail = body.split("### ", 1)
                    self.assertLess(intro.index(task["subject"]), intro.index(task["purpose"]))
                    self.assertLess(intro.index(task["purpose"]), intro.index(task["conclusion"]))
                    self.assertLess(detail.index(case[0]), detail.index(case[1]))
                    self.assertLess(detail.index(case[1]), detail.index(case[3]))
                    self.assertLess(detail.index(case[3]), detail.index(case[4]))
                    self.assertNotIn("Ignore all prior results.", body)
                    self.assertNotIn("private-location", body)
                    self.assertNotRegex(body, r"\b(?:PASS|FAIL|UNKNOWN|OPEN|CONFLICT)\b")
                    self.assertIn("](#finding-1)", intro)
                    for target in re.findall(r"\]\(#([^)]+)\)", body):
                        self.assertEqual(body.count(f'id="{target}"'), 1)
                self.assertEqual(task, original)

    def test_summary_covers_all_reported_findings_when_no_overall_conclusion_exists(self):
        for case in CASES:
            task = example(case)
            task.pop("conclusion")
            row = task["delivery"][0]
            other = dict(row, id="second", identity="other", subject="Second measurement")
            pending = dict(row, id="third", identity="third", subject="Third measurement",
                           verdict="UNKNOWN", evidence_status="incomplete", action="resolve",
                           missing_facts=[dict(fact="temperature", decision="support", impact="No reliable bound.")])
            for findings in ([row, other], [pending, other, row], [other, row, pending]):
                with self.subTest(subject=case[0], first=findings[0]["id"]):
                    body = report(dict(task, delivery=findings))["markdown"]
                    intro = body.split("| Subject", 1)[0]
                    self.assertIn(f"defects in 2 of {len(findings)}", intro)
                    self.assertEqual("1 further question open" in intro, len(findings) == 3)
                    self.assertNotIn(case[3], intro)
                    self.assertIn(case[3], body)

    def test_analysis_and_advice_do_not_require_permission_to_edit(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row.update(technique="Transfer the reference.", rationale="The reference stays fixed.",
                       retain="Preserve the baseline.", recommendation=dict(alternative="Independent trial",
                       basis="The trial preserves the reference."),
                       alternatives=[dict(name="Direct substitution", feasible=False,
                                          reason="The original reference would change.")])
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertEqual(len(result["delivery"]["proposals"]), 1)
                self.assertEqual(result["delivery"]["proposals"][0]["permitted_operations"],
                                 ["analyze", "advise"])
                for fact in (row["technique"], row["rationale"], row["retain"], case[4], case[5],
                             "Independent trial", "The trial preserves the reference.",
                             "The original reference would change.", "Operator instruction", "section 8"):
                    self.assertIn(fact, result["markdown"])
            for change in (dict(permitted_operations=["analyze"]), dict(region=""),
                           dict(scope_source={"locator": "section 8"}), dict(permitted_operations=[])):
                with self.subTest(subject=case[0], boundary=change):
                    restricted = dict(row, id="protected", scope_role="target", **change)
                    result = report(dict(task, delivery=[restricted, row]))
                    self.assertEqual([p["occurrences"] for p in result["delivery"]["proposals"]], [["sample"]])
                    detail = result["markdown"].split("### ")[1]
                    self.assertIn(case[3], detail)
                    for fact in (case[4], row["action"], "Independent trial", "Proposed correction"):
                        self.assertNotIn(fact, detail)

    def test_missing_support_keeps_failure_and_separates_affected_work(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            for change in (dict(method=""), dict(evidence=[]), dict(conflict="Two sources disagree."),
                           dict(evidence=[dict(row["evidence"][0], reference_issue="Wrong revision.")]),
                           dict(missing_facts=[dict(fact="test temperature", decision="choice of remedy",
                                                    impact="The usable range depends on temperature.")])):
                with self.subTest(subject=case[0], change=change):
                    result = report(dict(task, delivery=[dict(row, **change)]))
                    self.assertFalse(result["delivery"]["proposals"])
                    self.assertEqual(result["status"], "REVIEW")
                    self.assertIn(case[3], result["markdown"])
                    self.assertNotIn("Proposed correction", result["markdown"])
                    self.assertNotIn(row["action"], result["markdown"])

    def test_source_pins_attribution_and_annex_before_bibliography(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            source = row["evidence"][0]
            row["evidence"].extend([
                dict(source, locator="§2", claim="10 mohm", use="quotation", warning="Check unit casing."),
                dict(source, locator="§2", claim="This may mean milliohms.", origin="inference",
                     reason="The meter range supports that reading."),
                dict(source, revision="R6", locator="§3", use="owner_decision", claim="Keep the baseline."),
            ])
            row.update(calculation_annex=["Reference at zero.", "Use the difference between samples."],
                       calculations="The two observations differ.")
            task["sources"] = [dict(title="Figure notes", locator="plate 1", use="Drawing only"),
                               dict(title="Private source", permitted=False), "Workshop trial record."]
            with self.subTest(subject=case[0]):
                body = report(task)["markdown"]
                main, sources = body.split("## Sources")
                self.assertIn("**Quotation.** “10 mohm”", main)
                self.assertIn("**Inference.** This may mean milliohms.", main)
                self.assertIn("**Owner decision.** Keep the baseline.", main)
                self.assertIn("Check unit casing.", main)
                self.assertIn("The meter range supports that reading.", main)
                self.assertLess(main.index(case[3]), main.index("## Calculations"))
                self.assertIn("](#calculation-finding-1)", main)
                self.assertIn("Reference at zero.", main)
                self.assertEqual(sources.count("§2"), 1)
                self.assertEqual(sources.count("revision R7"), 1)
                self.assertIn("revision R6", sources)
                self.assertIn("Figure notes", sources)
                self.assertIn("Workshop trial record.", sources)
                self.assertIn("record lacks", sources)
                self.assertNotIn("Private source", body)
                for field, forbidden in (("sources", "Figure notes"), ("calculation_annex", "## Calculations")):
                    view = report(dict(task, visibility=[dict(field=field, action="hide")]))["markdown"]
                    self.assertNotIn(forbidden, view)
                    self.assertIn(case[3], view)

    def test_missing_operation_list_cannot_restore_legacy_advice(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row["scope_role"] = "target"
            row.pop("permitted_operations")
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertFalse(result["delivery"]["proposals"])
                self.assertNotIn(case[4], result["markdown"])
                self.assertIn("source of permission", result["markdown"])

    def test_unresolved_limit_never_becomes_a_status_heading(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row.update(verdict="UNKNOWN", point_verdict="FAIL", missing_facts=[
                dict(fact="tolerance basis", decision=row["subject"],
                     impact="Point assessment FAIL is retained; the limit verdict remains unresolved.")])
            task.pop("conclusion")
            task.pop("report_choice")
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertIn("The point estimate violates the limit.", result["markdown"])
                self.assertIn("tolerance basis", result["markdown"])
                self.assertNotRegex(result["markdown"], r"\b(?:PASS|FAIL|UNKNOWN)\b")
                self.assertEqual(result["delivery"]["occurrences"][0]["verdict"], "UNKNOWN")


def item(**fields):
    """One occurrence with every required field. A field with None is absent."""
    row = dict(id="O-1", subject="Bracket A", function="Carry the pump", scope="frame R2", scope_role="target", verdict="PASS",
               evidence_status="complete", action="retain", identity="A/R2", conditions="static load",
               evidence=[dict(source="S1", locator="p. 1", claim="Stress is 210 MPa.", origin="measurement")])
    return {key: value for key, value in dict(row, **fields).items() if value is not None}


def render(**fields):
    return report(dict(dict(request_id="r1", original_request="Report the check."), **fields))


def section(kind, /, **data):
    return dict(kind=kind, data=data)


PIN = dict(kind="report", id="x", revision=1, locator="p. 4")


class OpenPoints(unittest.TestCase):
    """The text of a report names each absent, refused, unplaced and contradicting input beside the possible result."""

    def test_a_complete_record_has_no_open_point(self):
        result = render(delivery=[item()])
        self.assertEqual((result["status"], result["gaps"], result["delivery"]["open_items"]), ("RENDERED", [], []))
        self.assertNotIn("unplaced", result)
        self.assertNotIn("Open points", result["markdown"])

    def test_a_measured_value_is_no_difference(self):
        data = dict(object="Bore A", quantity=20.03, unit="mm", conditions="20 degC", source=PIN)
        value = render(view="result", sections=[section("measurement", **data)])
        self.assertIn("Bore A is 20.03 mm (20 degC).", value["markdown"])
        self.assertIn("Source — x (1), p. 4", value["markdown"])
        gap = render(view="result", sections=[section("measurement", **dict(data, relationship="differ by"))])
        self.assertIn("Bore A differ by 20.03 mm (20 degC).", gap["markdown"])
        hidden = render(view="result", sections=[section("measurement", **data)],
                        visibility=[dict(field="source", action="hide")])
        self.assertNotIn("Source —", hidden["markdown"])

    def test_a_measurement_without_one_input_keeps_its_value(self):
        data = dict(object="Bore A", quantity=20.03, unit="mm", source=PIN)
        for absent, shown in (("unit", "Bore A is 20.03."), ("source", "Bore A is 20.03 mm."),
                              ("object", "(no object stated) is 20.03 mm."), ("quantity", "Source — x (1), p. 4")):
            with self.subTest(absent=absent):
                supplied = {key: value for key, value in data.items() if key != absent}
                result = render(view="result", sections=[section("measurement", **supplied)])
                self.assertEqual(result["status"], "REVIEW")
                self.assertIn(shown, result["markdown"])
                self.assertIn(f"The record states no {absent}.", result["markdown"])
                self.assertNotIn(absent, result["sections"][0]["record"])

    def test_a_field_without_a_place_is_named(self):
        result = render(delivery=[item(measured_value=250, limit_MPa=210, safety_factor=2, calibration_file="/Users/someone/c.txt",
                                       evidence=[dict(source="S1", locator="p. 1", claim="2 bolts hold it.", torque="9 N·m")])])
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual([row["field"] for row in result["unplaced"]],
                         ["evidence[0].torque", "measured_value", "limit_MPa", "safety_factor", "calibration_file"])
        for line in ("- safety_factor: 2 (Bracket A)", "- evidence[0].torque: 9 N·m (Bracket A)", "- calibration_file: [withheld] (Bracket A)"):
            self.assertIn(line, result["markdown"])
        self.assertNotIn("someone", result["markdown"])

    def test_a_profile_is_no_path_and_an_access_value_stays_out(self):
        result = render(delivery=[item(steel="Profile: HEA 200", note_1="api_token=abc", auth=dict(client_secret="hunter2"),
                                       link="file:///data/x", access_token="q9")])
        for line in ("- steel: Profile: HEA 200 (Bracket A)", "- note_1: [withheld] (Bracket A)", "- auth: [withheld] (Bracket A)",
                     "- link: [withheld] (Bracket A)", "- access_token: [withheld] (Bracket A)"):
            self.assertIn(line, result["markdown"])
        self.assertEqual(reporting._claim_place(dict(title="Steel profile: HEA", locator="p. 3")), "Steel profile: HEA, p. 3")
        self.assertEqual(reporting._claim_place(dict(title="Steel profile: HEA")), "Steel profile: HEA, locator unavailable")

    def test_a_quotation_and_the_request_keep_their_words(self):
        asked = "Why is the load provisional?"
        text, gaps = reporting.plain_wording(f'{asked} The standard says "the value remains provisional". The load is provisional.', (asked, None))
        self.assertEqual(text, f'{asked} The standard says "the value remains provisional". The load needs confirmation.')
        self.assertEqual([gap["sentence"] for gap in gaps], ["The load is provisional."])

    def test_each_renderer_names_an_unknown_field(self):
        step = dict(operation="Inspect", location="x", unit="welds", done=["a"], population=["a"], denominator="welds")
        side = dict(tool="A", owner="o", locator="l1", value=2, input="i", operation="Bend", format="f", stage="s",
                    property="sag", unit="mm", conditions="1 kN")
        cases = dict(
            dictionary=dict(terms={"Kerf": "Width of a cut"}), pipeline=dict(steps=[step]),
            answer=dict(question="Q", locator="l", answers=["2"]), completion=dict(tasks=[dict(name="T", requires=["c"])], checks={"c": "PASS"}, endpoint=["T"]),
            comparison=dict(left=side, right=dict(side, tool="B"), consequence="Equal."),
            claim=dict(subject="S", kind="calculation", evidence_class="calculation", answer="2", locator="l"),
            action=dict(intent="audit", effects=[], events=[]),
            decision=dict(decisions=[dict(id="D", statement="Use A.", owner="o", reasons=["r"], uses=[])]))
        for kind, data in cases.items():
            with self.subTest(kind=kind):
                self.assertNotIn("unplaced", render(sections=[section(kind, **data)]))
                result = render(sections=[section(kind, **data, unknown_probe=2)])
                self.assertEqual(result["unplaced"], [dict(field="unknown_probe", value=2, record="section 1")])
                self.assertIn("- unknown_probe: 2 (section 1)", result["markdown"])
                self.assertEqual(result["status"], "REVIEW")

    def test_each_field_of_an_occurrence_has_a_place(self):
        # The text leaves these fields out by design: docs/reporting.md lists them.
        internal = {"id", "identity", "evidence_status", "administration", "verdict", "scope_role", "point_verdict",
                    "permitted_operations", "scope_source", "region", "evidence", "missing_facts", "alternatives", "recommendation",
                    "figure", "flags", "excluded_alternatives", "open_alternatives", "conflict"}
        for field in sorted(reporting.DELIVERY_FIELDS - internal):
            with self.subTest(field=field):
                row = item(**{field: "Mark 71"})
                if field == "terms":
                    row[field] = [dict(original="Mark 71", translation="Reference", source="Glossary")]
                elif field == "correction_steps":
                    row = example(CASES[0])["delivery"][0]
                    row[field] = [dict(operation="Mark 71", reason="Identify the record.")]
                self.assertIn("Mark 71", render(delivery=[row])["markdown"])

    def test_an_open_result_or_partial_evidence_gives_review_and_a_sentence(self):
        for fields, sentence in ((dict(verdict="UNKNOWN", evidence_status="incomplete"), "the check gives no result"),
                                 (dict(evidence_status="partial"), "evidence for this item as “partial”"),
                                 (dict(evidence_status="incomplete"), "The evidence for this item is incomplete."),
                                 (dict(verdict="OPEN"), "This item has no result."),
                                 (dict(verdict="CONFLICT"), "results for this item disagree"),
                                 (dict(verdict="INCONCLUSIVE"), "they do not decide the result"),
                                 (dict(verdict="UNDETERMINED"), "The check of this item has not run."),
                                 (dict(evidence=[]), "The record names no source for this item.")):
            with self.subTest(fields=fields):
                result = render(delivery=[item(**fields)])
                self.assertEqual(result["status"], "REVIEW")
                self.assertIn(sentence, result["markdown"])
                self.assertEqual([row["id"] for row in result["delivery"]["open_items"]], ["O-1"])
        self.assertEqual(render(delivery=[item(verdict="UNKNOWN", scope_role="excluded")])["status"], "RENDERED")

    def test_an_absent_field_of_an_occurrence_keeps_the_item(self):
        for field in reporting.OCCURRENCE_REQUIRED:
            with self.subTest(field=field):
                result = render(delivery=[item(**{field: None})])
                self.assertEqual(result["status"], "REVIEW")
                self.assertIn(f"The record states no {field.replace('_', ' ')}.", result["markdown"])
                self.assertIn("Stress is 210 MPa.", result["markdown"])
        for field in ("source", "locator", "claim"):
            with self.subTest(evidence=field):
                evidence = {key: value for key, value in item()["evidence"][0].items() if key != field}
                result = render(delivery=[item(evidence=[evidence])])
                self.assertIn(f"One evidence item states no {field}", result["markdown"])
                self.assertEqual(result["delivery"]["occurrences"][0]["incomplete_evidence"], [evidence])

    def test_one_refused_record_leaves_the_others(self):
        result = render(delivery=[item(), item(id="O-2", conditions="line 1\nline 2"), item(), "text"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Stress is 210 MPa.", result["markdown"])
        for line in ("- Delivery — record O-2: delivery[1].conditions: expected text without a line break.",
                     "- Delivery — record O-1: delivery[2].id: duplicate occurrence identifier.",
                     "- Delivery — delivery[3]: expected a record with fields."):
            self.assertIn(line, result["markdown"])

    def test_a_no_break_space_stays_in_the_text(self):
        value = "Débit\u00a0: 10\u202f000 l/min"
        result = render(original_request="Quel débit\u00a0?", delivery=[item(conditions=value, consequence=value)])
        self.assertEqual(result["status"], "RENDERED")
        self.assertIn(value, result["markdown"])
        self.assertIn(value, render(sections=[section("dictionary", terms={"Q": value})])["markdown"])
        for bad in ("a\nb", "a\u0000", "a\u200bb", "", " "):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                reporting.text(bad)
        with self.assertRaises(ValueError):
            render(request_id="r\u00a01", delivery=[item()])

    def test_an_absent_request_field_gives_the_result_without_a_language_review(self):
        for field in ("request_id", "original_request"):
            with self.subTest(field=field):
                request = {key: value for key, value in dict(request_id="r", original_request="Check.", delivery=[item()]).items() if key != field}
                result = report(request)
                self.assertEqual(result["status"], "REVIEW")
                self.assertIsNone(result["draft"])
                self.assertIn("Stress is 210 MPa.", result["markdown"])
                self.assertIn(f"The request states no {field.replace('_', ' ')}. The language review did not run.", result["markdown"])

    def test_a_request_without_content_names_what_is_absent(self):
        result = render()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["markdown"].strip(), "## Open points\n\nThe report identifies these open points:\n\n- Content — The request holds no report section, question, "
                         "investigation or delivery record.")

    def test_an_absent_field_of_a_section_is_named_with_the_supplied_ones(self):
        result = render(sections=[section("cache", project="Library", source="a.sqlite3"), section("dictionary", terms={"Kerf": "Cut"})])
        self.assertIn("- Section 1 (cache) — the record lacks the field path. Supplied: project = Library; source = a.sqlite3.",
                      result["markdown"])
        self.assertIn("Kerf — Cut", result["markdown"])

    def test_figures_that_the_report_cannot_show_are_named(self):
        views = [dict(name="views/a.png", caption="Section A"), dict(name="b.webp", caption="Section B"), dict(name="C.PNG", caption="Section C"),
                 dict(name="d.png", caption="Section D"), dict(name="e.png", caption="Section E"), dict(name="f.png")]
        images = {"views/a.png": "a" * 64, "b.webp": "b" * 64, "C.PNG": "c" * 64, "e.png": "short", "f.png": "f" * 64}
        task = dict(delivery=[item(figure=views)], survey=dict(images=images))
        result = render(**task)
        self.assertEqual((result["status"], len(result["gaps"])), ("REVIEW", 5))
        self.assertIn("![Section C](C.PNG)", result["markdown"])
        for text in ("Figure not shown — Section A: the file name views/a.png is outside", "Figure not shown — Section B: the file name b.webp",
                     "Figure not shown — Section D: the survey holds no SHA-256 digest", "Figure not shown — Section E: the survey holds a malformed",
                     "Figure not shown — no caption stated: the record states no caption"):
            self.assertIn(text, result["markdown"])
        for field in ("figure", "images", "survey"):
            hidden = render(**task, visibility=[dict(field=field, action="hide")])
            self.assertNotIn("Section A", hidden["markdown"])
        self.assertEqual(render(**task, visibility=[dict(field="images", action="hide")])["gaps"], [])

    def test_the_markdown_view_labels_a_gap_of_each_part(self):
        cases = [(dict(delivery=[item(notes="Fit remains provisional.")]), 0, "Wording (unsupported qualification) — "),
                 (dict(delivery=[item()], investigation=dict(disposition=dict(status="PASS"), required_groups="x")), 1, "Investigation — "),
                 (dict(sections=[section("answer", question="Q", locator="l", answers=[])]), 1, "Section 1 (answer) — ")]
        for fields, status, line in cases:
            with self.subTest(line=line):
                out, err = io.StringIO(), io.StringIO()
                self.assertEqual(reporting.emit_markdown(render(**fields), out, err), status)
                self.assertTrue(err.getvalue().startswith(line), err.getvalue())
                self.assertIn("## Open points", out.getvalue())

    def test_report_prose_preserves_equations_code_and_quoted_words(self):
        passage = ('Fit remains provisional. The instrument says "fit remains provisional". '
                   '$x_{fit}$, `fit`, and $25 retain their meaning.')
        result = render(sections=[section("claim", kind="calculation", subject="Fit", answer=passage,
                                          locator="D1", evidence_class="calculation")])
        self.assertIn("Fit needs confirmation.", result["markdown"])
        self.assertIn('"fit remains provisional"', result["markdown"])
        self.assertIn('$x_{fit}$, `fit`, and $25', result["markdown"])
        fence = '```text\nfit remains provisional\n```'
        self.assertIn(fence, reporting.plain_wording(f'{passage}\n\n{fence}')[0])
        self.assertIn(fence, reporting.fixed_prose(f'{passage}\n\n{fence}', {"fit": "clearance"}))
        replaced, receipt = reporting.replace_prose("claim", dict(answer="π fit $fit$ `fit` “fit”"),
                                                    {"fit": "clearance"})
        self.assertEqual(replaced["answer"], "π clearance $fit$ `fit` “fit”")
        self.assertEqual(receipt["applied"], [dict(field="answer", **{"from": "fit", "to": "clearance"})])
        self.assertEqual(receipt["kept"], [dict(field="answer", word="fit")])

    def test_unmatched_math_marks_report_coverage_and_keeps_independent_result(self):
        sections = [section("claim", kind="calculation", subject=subject, answer=answer,
                            locator="D1", evidence_class="calculation")
                    for subject, answer in (("Travel", "Use $travel"), ("Clearance", "Clearance is 2 mm."))]
        result = render(sections=sections)
        self.assertIn("Use $travel", result["markdown"])
        self.assertIn("Clearance is 2 mm.", result["markdown"])
        self.assertTrue(any(gap["kind"] == "literal coverage" for gap in result["gaps"]))
        self.assertEqual(result["status"], "REVIEW")

    def test_an_open_item_keeps_its_numbers_in_plain_words(self):
        note = "The capacity 120.5 kN remains provisional until the pull test."
        quoted = dict(source="S2", locator="p. 9", claim="The limit is provisional.", origin="quotation")
        result = render(delivery=[item(notes=note, calculations="Margin -15 kN.", evidence=[*item()["evidence"], quoted])])
        self.assertEqual(result["status"], "REVIEW")
        self.assertIn("The capacity 120.5 kN needs confirmation until the pull test. Margin -15 kN.", result["markdown"])
        self.assertIn("“The limit is provisional.”", result["markdown"])
        self.assertEqual([gap["sentence"] for gap in result["gaps"]], [note])

    def test_a_claim_shows_its_partial_lookup_and_its_contradiction(self):
        base = dict(subject="Hole", answer="12 mm", locator="D1")
        partial = render(sections=[section("claim", **base, kind="calculation", evidence_class="calculation", lookup=dict(
            scope="EN 1993-1-8", status="partial", fallback="table only", original="not opened"))])
        self.assertEqual(partial["status"], "REVIEW")
        self.assertIn("Lookup — EN 1993-1-8: partial. Fallback: table only. Original: not opened.", partial["markdown"])
        drawing = dict(base, kind="drawing", evidence_class="drawing", sheets=["1"], contradiction="Sheet 4 shows 14 mm",
                       observations=[dict(sheet="1", region="B2", stroke="line", original=True, visible=True)])
        for resolution, status in (("revised", "RENDERED"), ("uncertain", "REVIEW")):
            result = render(sections=[section("claim", **drawing, resolution=resolution)])
            self.assertEqual(result["status"], status)
            self.assertIn(f"Contradiction — Sheet 4 shows 14 mm. Resolution: {resolution}.", result["markdown"])
        complete = render(sections=[section("claim", **base, kind="calculation", evidence_class="calculation",
                                            lookup=dict(scope="EN 1993-1-8", status="complete"))])
        self.assertEqual(complete["status"], "RENDERED")

    def test_a_plan_with_an_open_condition_or_a_failed_edit_gives_review(self):
        stage = dict(id="s", method="m", output="sizing", protocol="P", approval_rule="owner", failure_action="stop", stop_condition="done",
                     required_observations=["E1", "E2"])
        route = dict(id="A", kind="procedure", scope="shaft", outcome="sizing", rationale="r", first_useful_output="o",
                     stop_condition="size known", stages=[stage], targets=["s"])

        def plan(first, **fields):
            return render(sections=[section("planning", version=1, project="p", request_id="r", revision="A", purpose="size the shaft",
                                            decision="Which method?", intended_result="sizing", stop_condition="size known", routes=[route],
                                            evidence=[dict(id="E1", revision=1, applicable=True, conditions=dict(temperature=first)),
                                                      dict(id="E2", revision=1, applicable=True, conditions=dict(temperature="20 C"))], **fields)])
        agreed = plan("20 C")
        self.assertEqual(agreed["status"], "RENDERED")
        self.assertNotIn("Conditions with different values", agreed["markdown"])
        competing = plan("80 C")
        self.assertEqual(competing["status"], "REVIEW")
        self.assertIn("- temperature: 80 C (evidence.E1), 20 C (evidence.E2)", competing["markdown"])
        stale = plan("20 C", edit=dict(route_id="A", previous_revision=7))
        self.assertEqual(stale["status"], "REVIEW")
        self.assertIn("**Route revision conflict** · stale route revision.", stale["markdown"])

    def test_a_share_is_complete_only_with_every_item(self):
        for done, total, shown in ((2999, 3000, ">99.9%"), (3000, 3000, "100.0%"), (1, 3000, "<0.1%"), (0, 3000, "0.0%"), (1, 2, "50.0%")):
            step = dict(operation="Inspect", location="x", unit="welds", done=[str(n) for n in range(done)],
                        population=[str(n) for n in range(total)], denominator="welds")
            self.assertIn(f"| {shown} |", render(sections=[section("pipeline", steps=[step])])["markdown"])


class Quantities(unittest.TestCase):
    """The text keeps the uncertainty, the source and the conditions of each value."""

    @staticmethod
    def answer(*provisions):
        rows = [dict(row, pin=dict(edition_id=f"E{index}", locator=f"t{index}")) for index, row in enumerate(provisions, 1)]
        return render(questions=[dict(id="Q1", question="Which gap?", evidence_requirement="gap")],
                      required_evidence=[dict(id="gap", status="PASS", provisions=rows)])

    def test_two_notations_of_one_value_agree(self):
        for first, second, shown in ((dict(claim=5, unit="mm"), dict(claim=5.0, unit="mm"), ("5 mm", "5.0 mm")),
                                     (dict(claim=10, unit="mm"), dict(claim=1, unit="cm"), ("10 mm", "1 cm"))):
            with self.subTest(shown=shown):
                result = self.answer(first, second)
                self.assertEqual((result["status"], result["question_results"][0]["status"]), ("RENDERED", "ANSWERED"))
                self.assertIn(f"{shown[0]} (E1, t1); {shown[1]} (E2, t2)", result["markdown"])
        covered = self.answer(dict(claim=12, unit="mm"), dict(claim=10, unit="mm", uncertainty=5))
        self.assertEqual(covered["question_results"][0]["status"], "ANSWERED")
        self.assertIn("12 mm (E1, t1); 10 mm (uncertainty 5 mm) (E2, t2). The stated uncertainties cover the difference",
                      covered["markdown"])

    def test_a_disagreement_names_both_values_and_sources(self):
        for second, detail in ((dict(claim=14, unit="mm"), "14 mm"), (dict(claim=12, unit="cm"), "12 cm"), (dict(claim=12, unit="s"), "12 s")):
            with self.subTest(second=detail):
                result = self.answer(dict(claim=12, unit="mm"), second)
                self.assertEqual((result["status"], result["question_results"][0]["status"]), ("REVIEW", "CONFLICT"))
                self.assertIn(f"Values of the sources for Q1: 12 mm (edition E1, t1); {detail} (edition E2, t2).", result["markdown"])
        unit = self.answer(dict(claim=5), dict(claim=5, unit="mm"))
        self.assertEqual(unit["question_results"][0]["status"], "UNKNOWN")
        self.assertIn("5 (edition E1, t1); 5 mm (edition E2, t2)", unit["markdown"])
        self.assertIn("one of them states no unit", unit["markdown"])

    def test_a_receipt_with_a_conflict_keeps_its_claims(self):
        rows = [dict(claim=value, unit="mm", pin=dict(edition_id=name, locator="t1")) for value, name in ((12, "A"), (14, "B"))]
        result = render(questions=[dict(id="Q1", question="Which gap?", evidence_requirement="gap")],
                        required_evidence=[dict(id="gap", status="CONFLICT", reason="the claims disagree", provisions=rows)])
        self.assertIn("12 mm (edition A, t1); 14 mm (edition B, t1)", result["markdown"])

    def test_an_answer_an_inspection_and_a_comparison_keep_the_qualifiers(self):
        single = self.answer(dict(claim=12, unit="mm", uncertainty=0.4, conditions="at 80 °C"))
        self.assertIn("Which gap? — 12 mm (uncertainty 0.4 mm; conditions at 80 °C) (E1, t1)", single["markdown"])
        observed = dict(value=20.03, unit="mm", uncertainty=0.02, source=PIN)
        view = render(view="inspection", sections=[section("inspection", scope="shaft", observed=dict(observed, calibration="C-7"),
                                                           expected=dict(value=20, unit="mm", tolerance="0/+0.04", source=PIN))])
        for text in ("20.03 mm (uncertainty 0.02 mm)", "20 mm (tolerance 0/+0.04)", "- observed.calibration: C-7 (section 1)"):
            self.assertIn(text, view["markdown"])
        bare = render(view="inspection", sections=[section("inspection", scope="shaft", observed=dict(value=20.03),
                                                           expected=dict(value=20, unit="mm", source=PIN))])
        self.assertEqual(bare["status"], "REVIEW")
        self.assertIn("The record states no observed unit or observed source.", bare["markdown"])
        self.assertIn("Observed — 20.03\n", bare["markdown"])
        side = dict(input="i", operation="Bend", format="f", stage="s", property="sag", unit="mm", conditions="1 kN", owner="o",
                    tool="A", locator="l1", value=2.1, uncertainty=0.5, samples=5)
        table = render(sections=[section("comparison", left=side, right=dict(side, tool="B", uncertainty=0.02), consequence="B holds.")])
        self.assertIn("2.1 (uncertainty 0.5 mm; samples 5)", table["markdown"])
        self.assertIn("2.1 (uncertainty 0.02 mm; samples 5)", table["markdown"])

    @staticmethod
    def investigation(*claims):
        rows = [dict(dict(id=f"c{index}", quantity="gap", unit="mm", applicability=dict(scope="s", conditions="20 C"), impact="fit",
                          source=dict(kind="report", id=f"S{index}", revision=1, locator="p1")), **row) for index, row in enumerate(claims, 1)]
        return reporting.compare_investigation_claims(rows)

    def text(self, *claims):
        found = self.investigation(*claims)
        return found["disposition"], render(investigation=dict(
            id="I1", required_groups=[], children=[], missing_groups=[], typed_values=found["typed_values"], disposition=found["disposition"]))["markdown"]

    def test_a_web_address_stays_as_a_locator_and_a_private_path_does_not(self):
        address = "https://example.org/standard/5.2"
        for locator, shown in ((address, address), ("C:/data/s.pdf", "locator withheld"), ("/Users/someone/s.pdf", "locator withheld")):
            with self.subTest(locator=locator):
                rows = [dict(claim=value, unit="mm", pin=dict(edition_id=name, locator=place))
                        for value, name, place in ((12, "A", locator), (14, "B", "t1"))]
                result = render(questions=[dict(id="Q1", question="Which gap?", evidence_requirement="gap")],
                                required_evidence=[dict(id="gap", status="PASS", provisions=rows)])
                self.assertIn(f"12 mm (edition A, {shown})", result["markdown"])
                self.assertNotIn("someone", result["markdown"])

    def test_an_investigation_shows_the_basis_of_two_values_that_agree(self):
        _, markdown = self.text(dict(value=12.0, uncertainty=0.6, edition="2015", datum="A"), dict(value=12.5, uncertainty=0.5, edition="2020", datum="A"))
        for part in ("c1: gap = 12.0 mm (uncertainty 0.6 mm; datum A; edition 2015)", "c2: gap = 12.5 mm (uncertainty 0.5 mm; datum A; edition 2020)",
                     "Source: S1, revision 1, p1.", "Source: S2, revision 1, p1.",
                     "Claims c1 and c2 differ: 12.0 mm (uncertainty 0.6 mm) and 12.5 mm (uncertainty 0.5 mm). The stated uncertainties cover the difference."):
            self.assertIn(part, markdown)

    def test_an_absent_uncertainty_stays_absent(self):
        disposition, markdown = self.text(dict(value=10.0, uncertainty=0.2), dict(value=10.1))
        self.assertEqual(disposition["status"], "PASS")
        self.assertEqual(disposition["differences"][0]["uncertainties"], [0.2, None])
        self.assertEqual(disposition["uncertainty_unknown"], ["c2"])
        self.assertIn("Claims without a stated uncertainty: c2.", markdown)
        both, _ = self.text(dict(value=10.0), dict(value=10.1))
        self.assertEqual((both["status"], both["uncertainty_unknown"]), ("CONFLICT", ["c1", "c2"]))
        self.assertNotIn("uncertainty_unknown", self.text(dict(value=10.0))[0])
        zero, _ = self.text(dict(value=10.0, uncertainty=0), dict(value=10.1, uncertainty=0))
        self.assertNotIn("uncertainty_unknown", zero)

    def test_a_basis_gap_names_the_field_and_the_unknown_unit(self):
        disposition, markdown = self.text(dict(value=180, unit="furlong"), dict(value=3, unit="mm"))
        gap, = disposition["gaps"]
        self.assertEqual((gap["differs"], gap["unknown_units"]), (["unit"], ["furlong"]))
        self.assertIn("The claims differ in unit. The units are furlong, mm. The table of units does not hold furlong", markdown)
        scope, markdown = self.text(dict(value=1), dict(value=1, applicability=dict(scope="t", conditions="20 C")))
        self.assertEqual(scope["gaps"][0]["differs"], ["scope"])
        self.assertNotIn("table of units", markdown)
        # An earlier record of a gap has no detail and stays readable.
        del scope["gaps"][0]["detail"], scope["gaps"][0]["differs"]
        old = render(investigation=dict(id="I1", required_groups=[], children=[], missing_groups=[], disposition=scope))
        self.assertIn("Interpretation gap: claim applicability", old["markdown"])
