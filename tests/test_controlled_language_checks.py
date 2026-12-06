"""Synthetic assessment examples. These do not qualify the publisher edition."""

import copy
import importlib
import hashlib
import json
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
