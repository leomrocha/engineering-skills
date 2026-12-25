"""Synthetic assessment examples. These do not qualify the publisher edition."""

import copy
import importlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/engineering-controlled-language"
sys.path.insert(0, str(SKILL))
audit = importlib.import_module("audit")
check = importlib.import_module("check")


def request(text="Fixture pressure is 12 kPa."):
    rules = [dict(id="fixture.sense", locator="fixture/1", namespace="synthetic")]
    return dict(
        text=text,
        request_id="B5",
        original_request="Report the observed fixture pressure.",
        owner="writer",
        evidence={"gauge": {"record": "fixture gauge at 12 kPa"}},
        track="synthetic",
        authorized_reviewers=["reviewer"],
        rule_inventory=rules,
        pins=dict(
            snapshot="synthetic-1",
            policy="owner-v1",
            glossary="fixture-v1",
            recipient="reviewer",
            source_inventory=check.digest(rules),
        ),
        term_evidence={
            "fixture-entry": {"snapshot": "synthetic-1", "locator": "fixture/sense"}
        },
    )


def receipts(req):
    initial = audit.audit(req)
    commissioned = []
    for row in initial["coverage"]:
        rec = dict(
            key=row["key"],
            reviewer="reviewer",
            basis=initial["review_basis"],
            reason="Synthetic reviewer fixture.",
            evidence=["gauge"],
            state="applicable_pass",
        )
        if row["kind"] == "word":
            rec.update(state="approved_sense", entry="fixture-entry")
        if row["kind"] == "document":
            rec["state"] = "pass"
        commissioned.append(rec)
    return commissioned


def confirmation(req, text):
    return dict(
        basis=check.revision_basis(req, text),
        reviewer=req["owner"],
        reason="Compared the fixture source claims.",
        request_answered=True,
        facts_scope_order_conditions_preserved=True,
    )


class LocatedChecks(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("B5_ISSUE9_TEST") == "1",
        "requires selected owner-authorized Issue 9 source",
    )
    def test_installed_edition_dispositions(self):
        private = Path(os.environ["ENGINEERING_SKILLS_BINDING"]).parent / "private"
        access = json.loads((private / "issue9-access.json").read_bytes())
        selected = json.loads((private / "issue9-selection.json").read_bytes())
        req = request("B5")
        req.update(
            track="issue9",
            source_scope={k: access[k] for k in ("project", "edition", "purpose")},
            original_request="Return the identifier B5 exactly.",
            term_evidence={},
            evidence={"identifier": {"value": "B5"}},
            authorized_reviewers=[access["recipient"]],
        )
        pins = req["pins"]
        pins.update({k: selected[k] for k in ("snapshot", "policy", "glossary")})
        pins.update(
            recipient=access["recipient"],
            edition_inventory=selected["inventory_digest"],
        )
        ids = {
            f"rule-{section}.{n}"
            for section, size in enumerate((14, 2, 7, 5, 5, 6, 3, 7, 4), 1)
            for n in range(1, size + 1)
        }
        records = check.edition_records(req, ids)
        self.assertIsNotNone(records)
        rules = [
            dict(id=k, namespace="issue9", locator=records[k]["locator"])
            for k in sorted(ids)
        ]
        req["rule_inventory"] = rules
        pins["source_inventory"] = check.digest(rules)
        req["protected"] = [
            dict(
                start=0,
                end=2,
                digest=check.digest(b"B5"),
                reason="Requested verbatim identifier",
            )
        ]
        out = audit.audit(req)
        self.assertFalse(out["gaps"])
        self.assertFalse(out["coverage_complete"])
        dispositions = []
        for row in out["coverage"]:
            kind = row["kind"]
            state, reason = {
                "word": ("fixed_literal", "The requested identifier is protected."),
                "rule": (
                    "inapplicable",
                    "This span consists exclusively of the required verbatim identifier.",
                ),
                "local": (
                    "inapplicable",
                    "This identifier has no prose or sentence to assess.",
                ),
                "document": (
                    "pass",
                    "The answer contains exactly the supplied identifier in the requested format.",
                ),
            }[kind]
            dispositions.append(
                dict(
                    key=row["key"],
                    basis=out["review_basis"],
                    reviewer=access["recipient"],
                    state=state,
                    reason=reason,
                    evidence=["identifier"],
                )
            )
        req["receipts"] = dispositions
        out = audit.audit(req)
        self.assertEqual(out["status"], "reviewed_within_track")
        self.assertTrue(out["coverage_complete"])
        self.assertFalse(out["publication_authorized"])
        self.assertEqual(req["text"].encode(), b"B5")
        for text, source_id, project_id, source_state, project_state in (
            (
                "This valve opens.",
                "rule-4.5",
                "adjectives",
                "applicable_pass",
                "unresolved",
            ),
            (
                "Check both valves:\n- Inlet\n- Outlet.",
                "rule-4.3",
                "list_punctuation",
                "applicable_pass",
                "violation",
            ),
            (
                "Select the larger diameter.",
                "rule-4.5",
                "adjectives",
                "applicable_pass",
                "applicable_pass",
            ),
            (
                "Select the excellent larger diameter.",
                "rule-4.5",
                "adjectives",
                "applicable_pass",
                "violation",
            ),
        ):
            case = {
                **req,
                "text": text,
                "protected": [],
                "receipts": [],
                "evidence": {
                    "basis": {
                        "selection": "Compare the inlet and outlet diameters and choose the greater value.",
                        "host": "Omit a colon introducing examples or explanations.",
                    }
                },
            }
            result = audit.audit(case)
            region = result["inventory"]["regions"][0]["id"]
            expected = {
                f"{region}/rule/{source_id}": source_state,
                f"{region}/project/{project_id}": project_state,
            }
            case["receipts"] = [
                dict(
                    key=k,
                    state=v,
                    reviewer=access["recipient"],
                    basis=result["review_basis"],
                    reason="Located fixture disposition for the cited criterion.",
                    evidence=["basis"],
                )
                for k, v in expected.items()
            ]
            checked = audit.audit(case)
            self.assertFalse(checked["errors"])
            self.assertEqual(
                {
                    r["key"]: r["disposition"]
                    for r in checked["coverage"]
                    if r["key"] in expected
                },
                expected,
            )
        case = {
            **req,
            "text": "# Report\nCaption: arm.\n# Appendix\nOpen the valve.",
            "protected": [],
            "receipts": [],
            "evidence": {
                "figure": {"description": "A pivoting machine component."},
                "appendix": {"role": "procedure"},
            },
        }
        case["term_evidence"] = {}
        initial = audit.audit(case)
        caption = initial["inventory"]["regions"][1]
        arm = next(w for w in caption["words"] if w["text"] == "arm")
        senses = check.edition_records(req, {"p166.r4.sense1", "p166.r4.sense2"})
        self.assertTrue(
            all(
                senses[k]["data"]["part_of_speech"] == "v"
                for k in ("p166.r4.sense1", "p166.r4.sense2")
            )
        )
        appendix = initial["inventory"]["regions"][-1]
        appendix_key = appendix["id"] + "/rule/rule-5.1"
        for key, state, reason, reference in (
            (
                arm["id"],
                "violation",
                "The caption names a machine part. Both cited senses are verbs; no project term evidence was supplied.",
                "figure",
            ),
            (
                appendix_key,
                "applicable_pass",
                "The only instruction contains three separate counting units.",
                "appendix",
            ),
        ):
            case["receipts"].append(
                dict(
                    key=key,
                    state=state,
                    reviewer=access["recipient"],
                    basis=initial["review_basis"],
                    reason=reason,
                    evidence=[reference],
                )
            )
        checked = audit.audit(case)
        self.assertEqual(checked["status"], "findings")
        self.assertFalse(checked["errors"])
        case["receipts"].pop()
        self.assertEqual(
            next(r for r in audit.audit(case)["coverage"] if r["key"] == appendix_key)[
                "execution"
            ],
            "did_not_run",
        )
        quoted = {
            **req,
            "text": "The report says “excellent”.",
            "protected": [],
            "receipts": [],
        }
        quoted_inventory = check.inventory(quoted)
        self.assertTrue(
            next(
                w
                for w in quoted_inventory["regions"][0]["words"]
                if w["text"] == "excellent"
            )["protected"]
        )
        del req["receipts"]
        # Match an occurrence to its actual entry. A cited sense for a different
        # spelling cannot count as checked even when the reviewer names it.
        sense_id = "p149.r1.sense1"
        source_entry = check.edition_records(req, {sense_id})[sense_id]
        req["term_evidence"] = {
            sense_id: dict(snapshot=pins["snapshot"], locator=source_entry["locator"])
        }
        for token, expected in (
            (source_entry["data"]["label"], True),
            ("unrelated", False),
        ):
            case = {**req, "text": token, "protected": []}
            first = audit.audit(case)
            word = next(r for r in first["coverage"] if r["kind"] == "word")
            case["receipts"] = [
                dict(
                    key=word["key"],
                    basis=first["review_basis"],
                    reviewer=access["recipient"],
                    evidence=["identifier"],
                    reason="Test of source identity and spelling.",
                    state="approved_sense",
                    entry=sense_id,
                )
            ]
            checked = audit.audit(case)
            self.assertEqual(not checked["errors"], expected)
            self.assertFalse(checked["coverage_complete"])
        req["term_evidence"] = {}
        rules.pop()
        pins["source_inventory"] = check.digest(rules)
        self.assertIn(
            "edition_rule_inventory_conflict",
            [g["reason"] for g in audit.audit(req)["gaps"]],
        )
        del req["protected"]
        req["text"] = "Open the valve."
        reg = check.inventory(req)["regions"][0]
        words = reg["words"]
        count = dict(
            region=reg["id"],
            start=words[0]["start"],
            end=words[-1]["end"],
            groups=[[w["id"]] for w in words],
            rule="rule-5.1",
            role="procedure",
            limit=20,
            basis=check.inventory(req)["artifact"],
            reviewer=req["owner"],
            reason="Three separate counting units.",
        )
        req["count_reviews"] = [count]
        rule = dict(
            id=count["rule"],
            limit=20,
            role="procedure",
            locator=records["rule-5.1"]["locator"],
        )
        req["rules"] = [rule]
        self.assertEqual(
            check.review(req)["checks"][-1]["finding"], "none_within_checked_scope"
        )
        req["text"] = "Open " + " ".join(["valve"] * 20) + "."
        inv = check.inventory(req)
        words = inv["regions"][0]["words"]
        count.update(
            basis=inv["artifact"],
            end=words[-1]["end"],
            groups=[[w["id"]] for w in words],
            reason="21 occurrences separated by spaces.",
        )
        self.assertEqual(check.review(req)["checks"][-1]["finding"], "confirmed")
        rule["limit"] = count["limit"] = 21
        self.assertEqual(check.review(req)["checks"][-1]["execution"], "did_not_run")

    def test_unicode_repeated_protection_and_table(self):
        text = "# Scope\n- café café `X-2` remains.\n  - Record x\\|y.\n| Part | Limit |\n| --- | --- |\n| `a|b` | 12 |"
        req = request(text)
        req["columns"] = ["Part", "Limit"]
        out = check.review(req)
        regs = out["inventory"]["regions"]
        words = [w for r in regs for w in r["words"]]
        cafe = [w for w in words if w["text"] == "café"]
        self.assertEqual(len(cafe), 2)
        self.assertNotEqual(cafe[0]["start"], cafe[1]["start"])
        for w in cafe:
            self.assertEqual(text.encode()[w["start"] : w["end"]].decode(), "café")
        self.assertTrue(next(w for w in words if w["text"] == "X-2")["protected"])
        self.assertFalse(next(w for w in words if w["text"] == "remains")["protected"])
        escaped = next(r for r in regs if "x|y" in r["rendered"])
        i = escaped["rendered"].index("|")
        lo, hi = escaped["mapping"][i]
        self.assertEqual(text.encode()[lo:hi], b"\\|")
        self.assertFalse(any(c["finding"] == "confirmed" for c in out["checks"]))
        req["columns"] = ["Limit", "Part"]
        self.assertTrue(
            any(c["finding"] == "confirmed" for c in check.review(req)["checks"])
        )

    def test_counts_ran_clean_failed_or_did_not_run(self):
        req = request("Open the valve.")
        inv = check.inventory(req)
        r = inv["regions"][0]
        ws = r["words"]
        c = dict(
            region=r["id"],
            start=ws[0]["start"],
            end=ws[-1]["end"],
            groups=[[w["id"]] for w in ws],
            rule="synthetic.count",
            role="procedure",
            limit=3,
            basis=inv["artifact"],
            reviewer="writer",
            reason="Fixture count convention.",
        )
        req["count_reviews"] = [c]
        rule = dict(id=c["rule"], limit=3, role="procedure", locator="fixture/2")
        req["rules"] = [rule]
        self.assertEqual(
            check.review(req)["checks"][-1]["finding"], "none_within_checked_scope"
        )
        rule["limit"] = c["limit"] = 2
        self.assertEqual(check.review(req)["checks"][-1]["finding"], "confirmed")
        c["groups"].pop()
        self.assertEqual(check.review(req)["checks"][-1]["execution"], "did_not_run")
        self.assertEqual(
            check.review(request())["checks"][-1]["execution"], "did_not_run"
        )

    def test_source_spans_fences_comments_figures(self):
        out = check.inventory(
            request(
                "“Keep Δ” stays.\n~~~py\n# Count fixture samples\nvalue = 1\n~~~\n![Plot](figure.png)"
            )
        )
        quoted = out["regions"][0]["words"]
        self.assertEqual([w["protected"] for w in quoted], [True, True, False])
        self.assertIn("comment", [r["kind"] for r in out["regions"]])
        self.assertTrue(out["gaps"])
        self.assertTrue(check.inventory(request("~~~\nfoo"))["gaps"])
        req = request()
        req["format"] = "pdf"
        self.assertEqual(
            check.inventory(req)["gaps"][0]["reason"], "unsupported_format"
        )
        req = request("fixed text")
        req["protected"] = [dict(start=0, end=5, digest="old", reason="identifier")]
        with self.assertRaises(ValueError):
            check.review(req)

    def test_revision_authority_facts_and_single_recheck(self):
        req = request("Do not start before venting. Mark inlet at 12 kPa.")
        req.update(invariants=["inlet"], ordered_actions=["venting", "Mark inlet"])
        good = (
            req["text"]
            .replace("Mark inlet", "Mark inlet")
            .replace("before venting", "prior to venting")
        )
        for bad in (
            good.replace("12 kPa", "12 Pa"),
            good.replace("not ", ""),
            good.replace("inlet", "outlet"),
            "Mark inlet at 12 kPa. Do not start before venting.",
        ):
            tr = check.Revision(req)
            self.assertEqual(
                tr.revise("B5", "writer", bad, confirmation(req, bad))["status"],
                "rejected",
            )
            self.assertEqual(tr.request["text"], req["text"])
        tr = check.Revision(req)
        self.assertEqual(
            tr.revise("B5", "nested", good, {})["status"], "return_to_owner"
        )
        self.assertEqual(
            tr.revise("B5", "writer", good, confirmation(req, good))["status"],
            "verified_revision",
        )
        self.assertEqual(
            tr.revise("B5", "writer", good, confirmation(req, good))["status"],
            "stopped",
        )
        self.assertEqual(
            check.Revision({**req, "mode": "audit"}).revise("B5", "writer", good, {})[
                "status"
            ],
            "stopped",
        )
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", good, {})["status"], "unresolved"
        )
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", req["text"], {})["reason"],
            "repeated_revision",
        )

    def test_protected_and_requested_structure_after_correction(self):
        req = request("Use `AX` at 12 kPa.")
        bad = "Use BX at 12 kPa."
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", bad, confirmation(req, bad))[
                "reason"
            ],
            "protected_content_changed",
        )
        req = request("| Part | Limit |")
        req["columns"] = ["Part", "Limit"]
        bad = "| Limit | Part |"
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", bad, confirmation(req, bad))[
                "reason"
            ],
            "failed_recheck",
        )
        req = request("Use the inlet.")
        req["mode"] = "procedure"
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", "Use inlet.", {})["reason"],
            "read_only_scope",
        )

    def test_release_coverage_and_context(self):
        req = request("# Report\nFixture clip.\n# Appendix\nCaption: spring.")
        req["rule_inventory"].append(
            dict(id="fixture.appendix", locator="fixture/2", namespace="synthetic")
        )
        req["pins"]["source_inventory"] = check.digest(req["rule_inventory"])
        empty = audit.audit(req)
        self.assertFalse(empty["coverage_complete"])
        self.assertTrue(all(r["execution"] == "did_not_run" for r in empty["coverage"]))
        req["receipts"] = receipts(req)
        complete = audit.audit(req)
        self.assertTrue(complete["coverage_complete"])
        self.assertFalse(complete["publication_authorized"])
        wrong = next(
            w["id"]
            for r in complete["inventory"]["regions"]
            for w in r["words"]
            if w["text"] == "spring"
        )
        for rec in req["receipts"]:
            if rec["key"] == wrong:
                rec.update(
                    state="violation",
                    reason="Fixture source uses the season; caption means a component.",
                )
        self.assertEqual(audit.audit(req)["status"], "findings")
        omitted = next(
            r for r in req["receipts"] if r["key"] == "region-4/rule/fixture.appendix"
        )
        req["receipts"].remove(omitted)
        self.assertFalse(audit.audit(req)["coverage_complete"])

    def test_stale_evidence_nonliteral_and_full_source(self):
        req = request("Fixture clip.")
        req["receipts"] = receipts(req)
        for field in ("policy", "recipient", "snapshot", "glossary"):
            changed = copy.deepcopy(req)
            changed["pins"][field] = "changed"
            self.assertFalse(audit.audit(changed)["coverage_complete"])
        changed = copy.deepcopy(req)
        changed["evidence"]["gauge"]["record"] = "changed"
        self.assertTrue(audit.audit(changed)["errors"])
        rec = next(r for r in req["receipts"] if "/word-" in r["key"])
        rec["state"] = "fixed_literal"
        self.assertTrue(audit.audit(req)["errors"])
        req = request("Fixture.")
        req["track"] = "issue9"
        req["receipts"] = receipts(req)
        self.assertFalse(audit.audit(req)["coverage_complete"])

    def test_declared_facts_and_semantic_receipts(self):
        req = request("The pump ran dry.")
        req["invariants"] = ["ran dry"]
        changed = "The pump ran."
        self.assertEqual(
            check.Revision(req).revise(
                "B5", "writer", changed, confirmation(req, changed)
            )["status"],
            "rejected",
        )
        req = request("The pump is stable.")
        candidate = "The pump operates."
        req["invariants"] = ["absent evidence value"]
        self.assertEqual(
            check.Revision(req).revise(
                "B5", "writer", candidate, confirmation(req, candidate)
            )["status"],
            "rejected",
        )
        req = request("Use `AX` as marked.")
        plain = "Use AX as marked."
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", plain, confirmation(req, plain))[
                "reason"
            ],
            "protected_rendering_changed",
        )
        benchmark = json.loads(
            (ROOT / "benchmarks/controlled-language/cases.json").read_text()
        )
        case = next(
            c for c in benchmark if c["id"] == "V0" and c["split"] == "authoring"
        )
        draft = request(case["control"]["answer"])
        draft.update(
            original_request=case["request"], evidence={"V0": case["evidence"]}
        )
        handoff = check.review(draft)["handoff"]
        self.assertEqual(handoff["request"], case["request"])
        self.assertEqual(handoff["evidence"], {"V0": case["evidence"]})

    def test_conflict_pending_and_authority(self):
        req = request("# Main\nFixture.\n# Appendix\nFixture.")
        req["receipts"] = receipts(req)
        r = next(r for r in req["receipts"] if r["key"] == "document/claim_consistency")
        r["state"] = "violation"
        r["reason"] = "Fixture evidence gives conflicting actions."
        self.assertEqual(audit.audit(req)["status"], "findings")
        r["reviewer"] = "unauthorized"
        self.assertEqual(audit.audit(req)["status"], "incomplete")
        req["required_sections"] = ["Absent"]
        self.assertTrue(
            any(
                g["reason"] == "missing_named_section" for g in audit.audit(req)["gaps"]
            )
        )

    def test_exact_locked_spans_and_link_labels(self):
        for old, new in (
            ("Use `a+b`. Record a+b and a/b.", "Use `a/b`. Record a+b and a+b."),
            ("Use “++”. Log ++ and --.", "Use “--”. Log ++ and ++."),
            ("Use `a+b` twice: `a+b`.", "Use `a-b` twice: `a+b`."),
        ):
            req = request(old)
            self.assertEqual(
                check.Revision(req).revise("B5", "writer", new, confirmation(req, new))[
                    "status"
                ],
                "rejected",
            )
        req = request("Use `a+b` when needed.")
        new = "At the fixture, use `a+b` when needed."
        self.assertEqual(
            check.Revision(req).revise("B5", "writer", new, confirmation(req, new))[
                "status"
            ],
            "verified_revision",
        )
        reg = check.inventory(request(r"[use `AX` and x\|y](fixture) next"))["regions"][
            0
        ]
        self.assertEqual(reg["rendered"], "use AX and x|y next")
        self.assertEqual([w["text"] for w in reg["words"] if w["protected"]], ["AX"])

    def test_table_and_rendered_line_contract(self):
        for text, expected in (
            ("| A | B |", "confirmed"),
            ("| A || B |\n| --- | --- | --- |", "confirmed"),
            ("| A | B |\n| --- | ! |", "confirmed"),
            ("| A | B |\n| --- | --- |", "none_within_checked_scope"),
        ):
            req = request(text)
            req["columns"] = ["A", "B"]
            result = check.review(req)
            self.assertEqual(
                next(c for c in result["checks"] if c["rule"] == "request.columns")[
                    "finding"
                ],
                expected,
            )
        req = request("~~~\nInspect.\n~~~")
        req.update(required_lines=["Inspect."], required_source_lines=["Inspect."])
        by_rule = {c["rule"]: c for c in check.review(req)["checks"]}
        self.assertEqual(by_rule["request.line"]["finding"], "confirmed")
        self.assertEqual(
            by_rule["request.source_line"]["finding"], "none_within_checked_scope"
        )

    def test_receipt_requires_same_context(self):
        req = request("Use the fixture.")
        new = "Use this fixture."
        receipt = confirmation(req, new)
        for key, value in (
            ("request_id", "other"),
            ("amendments", ["another task"]),
            ("pins", {"policy": "changed"}),
            ("columns", ["extra"]),
            ("owner", "other"),
        ):
            changed = {**req, key: value}
            out = check.Revision(changed).revise(
                changed["request_id"], changed["owner"], new, receipt
            )
            self.assertEqual(out["status"], "unresolved")

    def test_grouped_audit_and_exhaustion(self):
        req = request("# First\nValve.\n# Second\nValve.")

        def run(action, **options):
            return audit.audit({**req, "grouping": dict(action=action, **options)})

        index = run("index")
        self.assertEqual(len(index["sections"]), 2)
        groups = {}
        for section in index["sections"]:
            sid = section["id"]
            initial = run("section", section=sid)
            self.assertEqual(initial["document_basis"], index["document_basis"])
            self.assertEqual(initial["source_byte_base"], section["start"])
            rows = []
            for row in initial["coverage"]:
                state = {"word": "approved_sense", "document": "pass"}.get(
                    row["kind"], "applicable_pass"
                )
                rows.append(
                    dict(
                        key=row["key"],
                        reviewer="reviewer",
                        basis=initial["review_basis"],
                        reason="fixture section",
                        evidence=["gauge"],
                        state=state,
                        entry="fixture-entry",
                    )
                )
            groups[sid] = rows
        pending = run("reconcile", section_receipts=groups)
        self.assertFalse(pending["coverage_complete"])
        decision = dict(
            basis=pending["cross_section_basis"],
            reviewer="reviewer",
            reason="Compared valve claims in both sections.",
            evidence=["gauge"],
            sections=list(groups),
            state="violation",
        )
        final = run("reconcile", section_receipts=groups, cross_section_review=decision)
        self.assertTrue(final["coverage_complete"])
        self.assertEqual(final["status"], "findings")
        self.assertEqual(
            run("section", section="section-1", max_bytes=2)["reason"],
            "group_budget_exhausted",
        )
        self.assertEqual(
            run("index", max_sections=1)["reason"], "group_budget_exhausted"
        )

    def test_grouped_limits_follow_the_section_and_name_the_setting(self):
        def run(text, action="section", rules=53, **options):
            req = request(text)
            req["rule_inventory"] = [dict(id=f"rule-{i}", locator=f"fixture/{i}", namespace="synthetic")
                                     for i in range(rules)]
            if action == "section":
                options["section"] = "section-1"
            return audit.audit({**req, "grouping": dict(action=action, **options)})

        text = "# First\n\n" + "The pump moves water. " * 90
        for size in (text, "# A\n\n" + "é" * 20_000):
            result = run(size)
            self.assertNotIn("reason", result)
            self.assertTrue(result["coverage"])
        needed = (len(text) + 1) * 57 + 8
        stopped = run(text, max_rows=100)
        self.assertEqual((stopped["reason"], stopped["needed"], stopped["setting"], stopped["limit"]),
                         ("group_row_budget_exhausted", needed, "grouping.max_rows", 100))
        self.assertEqual(stopped["explanation"],
                         f"the limit grouping.max_rows = 100 stopped the audit; the document needs {needed}; "
                         "a request sets another value, or null for no limit")
        self.assertNotIn("reason", run(text, max_rows=needed))
        self.assertNotIn("reason", run(text, max_rows=None))
        size = len(text.encode())
        self.assertNotIn("reason", run(text, max_bytes=size))
        self.assertEqual(run(text, max_bytes=size - 1)["needed"], size)
        self.assertNotIn("reason", run("# A\n\n" + "x" * 100_001, max_bytes=None))
        many = "".join(f"# Part {i}\nValve.\n" for i in range(300))
        self.assertEqual(len(run(many, "index")["sections"]), 300)
        stopped = run(many, "index", max_sections=2)
        self.assertEqual((stopped["processed"], len(stopped["sections"]), stopped["total_sections"],
                          stopped["needed"]), (2, 2, 300, 300))
        self.assertIn("grouping.max_sections = 2", stopped["explanation"])
        self.assertEqual(run(many, "index", max_sections=1)["reason"], "group_budget_exhausted")
        with self.assertRaisesRegex(ValueError, "invalid_group_budget"):
            run(text, max_rows=0)

    def test_revision_rejects_each_removed_negation_and_changed_number_word(self):
        def revise(old, new):
            req = request(old)
            return check.Revision(req).revise("B5", "writer", new, confirmation(req, new))

        for old, new, reason in (
                ("The valve cannot open.", "The valve can open.", "negation_changed"),
                ("No operator may enter.", "The operator may enter.", "negation_changed"),
                ("Don't open the valve.", "Open the valve.", "negation_changed"),
                ("Don’t open the valve.", "Open the valve.", "negation_changed"),
                ("The valve isn't open.", "The valve is open.", "negation_changed"),
                ("N'ouvrez pas la vanne.", "Ouvrez la vanne.", "negation_changed"),
                ("Aucun opérateur ici.", "Un opérateur ici.", "negation_changed"),
                ("Le montage est non conforme.", "Le montage est conforme.", "negation_changed"),
                ("The cable is non-conductive.", "The cable is conductive.", "negation_changed"),
                ("Personne ouvre la vanne.", "On ouvre la vanne.", "negation_changed"),
                ("Rien bouge.", "Tout bouge.", "negation_changed"),
                ("Use M8 bolts.", "Use M10 bolts.", "fact_or_quantity_changed"),
                ("Use an M8x1.25 thread.", "Use an M8x1.5 thread.", "fact_or_quantity_changed"),
                ("Cut a 2x4 beam.", "Cut a 2x6 beam.", "fact_or_quantity_changed"),
                ("Close five valves.", "Close nine valves.", "fact_or_quantity_changed"),
                ("Fermez cinq vannes.", "Fermez deux vannes.", "fact_or_quantity_changed"),
                ("Open 12 vents and five taps.", "Open five taps and 12 vents.", "fact_or_quantity_changed")):
            with self.subTest(old=old):
                answer = revise(old, new)
                self.assertEqual((answer["status"], answer["reason"]), ("rejected", reason))
                self.assertIn("cannot", answer["guards"]["negation"])
                self.assertIn("each word that holds a digit, for example M8", answer["guards"]["quantity"])
        for old, new in (("Do not open the valve.", "Don't open the valve."),
                         ("The valve cannot open.", "The valve can not open."),
                         ("Close five valves now.", "Close five valves."),
                         ("The note names the inlet.", "The knot of the note names the inlet.")):
            with self.subTest(old=old):
                answer = revise(old, new)
                self.assertEqual(answer["status"], "verified_revision", answer)
                self.assertEqual(answer["guards"]["limit"], "meaning beyond these forms: not checked")

    def test_wording_checks_name_the_searched_forms(self):
        text = "The files were extracted and the result is clearly good. The point above covers it."
        rows = {c["rule"]: c for c in check.review(request(text))["checks"]}
        for rule, form in (("project.wording", "was <word>ed"), ("project.enumeration", "three single words")):
            self.assertEqual(rows[rule]["finding"], "none_within_checked_scope")
            self.assertIn(form, rows[rule]["reason"])
            self.assertIn("no other form is checked", rows[rule]["reason"])
            self.assertTrue(rows[rule]["pattern"])
        found = [c for c in check.review(request("The valve was opened."))["checks"]
                 if c["finding"] == "review_required" and c["rule"] == "project.wording"]
        self.assertEqual(len(found), 1)
        self.assertIn("no other form is checked", found[0]["reason"])

    def test_quantity_without_a_source_gives_one_signal(self):
        def anchors(text, evidence, **fields):
            req = {**request(text), "evidence": evidence, **fields}
            return [c for c in check.review(req)["checks"] if c["rule"] == "project.quantity_anchor"]

        evidence = {"gauge": {"record": "The reading is 50.064 mm."}}
        draft = "é The bore measures 50.031 mm."
        rows = anchors(draft, evidence)
        self.assertEqual([(r["execution"], r["finding"]) for r in rows], [("ran", "review_required")])
        self.assertIn("50.031 mm", rows[0]["reason"])
        self.assertEqual(draft.encode()[rows[0]["start"]:rows[0]["end"]], b"50.031 mm")
        for text, source, fields in (
                ("The bore measures 50.064 mm.", evidence, {}),
                ("The bore measures 50,064 mm.", evidence, {}),
                ("The bore measures 50.064mm.", evidence, {}),
                ("The bore measures 50.064 mm.", {"gauge": {"value": 50.064, "unit": "mm"}}, {}),
                ("The limit is 7 kPa.", evidence, {"original_request": "Compare with 7 kPa."}),
                ("Copy `51 mm` as marked.", evidence, {}),
                ("The bore is round.", evidence, {})):
            with self.subTest(text=text):
                rows = anchors(text, source, **fields)
                self.assertEqual([(r["execution"], r["finding"]) for r in rows],
                                 [("ran", "none_within_checked_scope")])
        # The text names what the comparison leaves out: code, quotations, protected text and words such as M8.
        for text in ("Use M8 bolts and `7 mm`.", "The bore is round.", "Use M8 bolts and a bore of 50.064 mm."):
            reason = anchors(text, evidence)[0]["reason"]
            self.assertIn("no comparison of digits in code, in a quotation, in protected text or in a word such as M8",
                          reason)
            self.assertNotIn("the draft holds no quantity", reason)
        rows = anchors("The bore measures 50.064 kPa.", evidence)
        self.assertEqual(rows[0]["finding"], "review_required")
        rows = anchors(draft, {})
        self.assertEqual([(r["execution"], r["finding"]) for r in rows], [("did_not_run", "review_required")])
        self.assertIn("holds no evidence, so no comparison ran for these quantities of the draft: 50.031 mm",
                      rows[0]["reason"])

    def test_actual_cli_readonly_and_format_renderer(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            fields = {
                "classification": "observed fact",
                "id": "E1",
                "source": "fixture",
                "claim": "12 kPa",
                "scope": "fixture",
                "limits": "fixture",
            }
            template = (
                ROOT / "skills/engineering-format/templates/evidence.md"
            ).read_text()
            from string import Template

            for key in Template(template).get_identifiers():
                fields.setdefault(key, "fixture")
            record = tmp / "record.json"
            record.write_text(json.dumps(fields))
            rendered = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    ROOT / "skills/engineering-format/render.py",
                    "evidence",
                    record,
                ]
            )
            artifact = tmp / "rendered.md"
            artifact.write_bytes(rendered)
            req = request(artifact.read_text())
            result = subprocess.run(
                [sys.executable, "-B", SKILL / "audit.py"],
                input=json.dumps(req),
                text=True,
                capture_output=True,
                check=True,
            )
            out = json.loads(result.stdout)
            self.assertEqual(artifact.read_bytes(), rendered)
            self.assertEqual(out["artifact"], hashlib.sha256(rendered).hexdigest())
            self.assertEqual(out["status"], "incomplete")
            out = subprocess.run(
                [sys.executable, "-B", SKILL / "check.py"],
                input="{}",
                text=True,
                capture_output=True,
            )
            self.assertEqual(out.returncode, 2)
            self.assertEqual(json.loads(out.stdout)["execution"], "error")


if __name__ == "__main__":
    unittest.main()
