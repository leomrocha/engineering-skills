"""Check the mandatory compact conflict notice and acknowledgment semantics."""

import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import json

from harness import action_mcp, cli, operations, reporting


class ConflictSurfaceTests(unittest.TestCase):
    def projection(self, ident, selected=None):
        return dict(id=ident, fingerprint="f" * 64, alternatives=[
            dict(outcome_digest="a" * 64, outcome={"position": "east"},
                 sources=[dict(id="receipt-east", digest="d" * 64)]),
            dict(outcome_digest="b" * 64, outcome={"position": "west"},
                 sources=[dict(id="receipt-west", digest="e" * 64)]),
        ], differing_fields=["position"], selected=("a" * 64 if selected else None),
            selected_outcome=({"position": "east"} if selected else None),
            decision_required=not bool(selected), decision_revision=1 if selected else None,
            decision_event_id="owner-choice" if selected else None,
            rule={"revision": 2, "source_priority": ["receipt-east"], "rationale": "project rule",
                  "domain": "engineering", "operation": "layout", "field": "position",
                  "purpose": "preview", "conditions": {}, "exclusions": []},
            rule_reason="matched", rule_choice="a" * 64, permitted_endpoint="draft")

    def test_compact_notice_keeps_alternatives_and_correction_route_without_result_payloads(self):
        conflict = dict(
            id="conflict-fixture", alternatives=[
                dict(outcome_digest="a" * 64, outcome={"position": "east", "large": "x" * 10000},
                     sources=[dict(id="receipt-east")]),
                dict(outcome_digest="b" * 64, outcome={"position": "west", "large": "y" * 10000},
                     sources=[dict(id="receipt-west")]),
            ], differing_fields=["position"], selected="a" * 64,
            selected_outcome={"position": "east"}, decision_required=False,
            rule={"revision": 3, "source_priority": ["receipt-east"], "rationale": "owner layout rule"},
            permitted_endpoint="draft",
        )
        job = dict(request_id="layout-job", operation="layout", status="PROVISIONAL",
                   receipt_conflict=conflict, result={"large": "z" * 10000})
        result = operations.compact_job(job)
        self.assertIn("receipt-east", result["conflict_notice"])
        self.assertIn("receipt-west", result["conflict_notice"])
        self.assertIn("eng_sk status layout-job --detail task", result["conflict_notice"])
        self.assertIn("owner layout rule", result["conflict_notice"])
        self.assertNotIn("x" * 100, result["conflict_notice"])
        compact = result["receipt_conflict"]
        self.assertEqual(compact["id"], conflict["id"])
        self.assertEqual(compact["differing_fields"], ["position"])
        self.assertEqual(compact["alternatives"][0]["differences"], {"position": "east"})
        self.assertEqual(compact["alternatives"][0]["sources"][0]["id"], "receipt-east")
        self.assertNotIn("large", json.dumps(compact))
        self.assertNotIn("x" * 100, json.dumps(result))

    def test_acknowledgment_is_not_a_selection(self):
        state = {"decision_events": {
            "auto-choice": {"sequence": 1, "record": {"conflict_id": "c1", "action": "select",
                                                          "selection": "east"}},
            "ack": {"sequence": 2, "record": {"conflict_id": "c1", "action": "acknowledge"}},
        }}
        self.assertEqual([row["record"]["action"] for row in operations.conflict_history(state, "c1")],
                         ["select", "acknowledge"])
        self.assertEqual(state["decision_events"]["auto-choice"]["record"]["selection"], "east")

    def test_direct_owner_record_fails_closed_without_local_terminal(self):
        args = SimpleNamespace(action="decide")
        record = {"action": "preference", "event_id": "unauthenticated", "preference": "ask",
                  "scope": {"request_id": "layout-job"}}
        with patch.object(cli, "read", return_value=record), \
                patch.object(cli.operations, "record_conflict_decision") as apply:
            try:
                cli.invoke(SimpleNamespace(session="session"), args)
            except ValueError as error:
                self.assertIn("interactive local terminal", str(error))
            else:
                self.fail("direct owner record must require a local terminal confirmation")
        apply.assert_not_called()

    def test_cli_mcp_menu_and_report_surfaces_for_unresolved_and_selected_cases(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name).resolve()
        for selected in (False, True):
            with self.subTest(selected=selected):
                projection = self.projection("conflict-selected" if selected else "conflict-open", selected)
                job = dict(request_id="layout-job", operation="layout", status="CONFLICT" if not selected else "PROVISIONAL",
                           receipt_conflict=projection, session="session", project="project", actor="actor",
                           request={"questions": []})
                notice = operations.conflict_notice(projection, job)

                stdout, stderr = StringIO(), StringIO()
                with patch.object(cli, "Store", return_value=object()), \
                        patch.object(cli, "invoke", return_value=job), \
                        redirect_stdout(stdout), redirect_stderr(stderr):
                    self.assertIn(cli.main(["status", "layout-job"]), (0, 1))
                self.assertIn("receipt_conflict", stdout.getvalue())
                self.assertNotIn("PROVISIONAL", stdout.getvalue())
                self.assertIn(notice, stderr.getvalue())

                requests = [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": "eng_sk_execute", "arguments": {"request_id": "layout-job",
                                                                              "response_mode": "compact"}}},
                ]
                output = StringIO()
                fake_store = SimpleNamespace(snapshot=lambda: {"jobs": {}}, project=folder)
                with patch.object(action_mcp.components, "effective", return_value=True), \
                        patch.object(action_mcp.operations, "continue_goal", return_value=job), \
                        patch("sys.stdin", StringIO("\n".join(json.dumps(row) for row in requests) + "\n")), \
                        redirect_stdout(output):
                    action_mcp.serve(fake_store)
                response = json.loads(output.getvalue().splitlines()[-1])["result"]
                self.assertIn(notice, response["content"][0]["text"])
                self.assertIn("receipt_conflict", response["structuredContent"])

                decision = {"action": "preference", "event_id": "pref-1", "preference": "ask",
                            "scope": {"request_id": "layout-job"}}
                with patch("builtins.input", side_effect=[json.dumps(decision), "confirm"]), \
                        patch.object(cli.operations, "record_conflict_decision", return_value={"record": decision}) as apply, \
                        redirect_stdout(StringIO()):
                    cli.conflict_menu_action(SimpleNamespace(session="session"), {"conflict_events": {},
                        "decision_events": {}, "decision_goals": {}, "decision_rules": {}})
                apply.assert_called_once()

                fake = SimpleNamespace(snapshot=lambda: {"jobs": {"layout-job": job}}, session="session",
                                       key="project", actor="actor")
                with patch.object(reporting.operations.components, "require_skills"), \
                        patch.object(reporting.operations, "route", return_value={"skill_digests": {}}), \
                        patch.object(reporting.operations.package, "manifest", return_value={}), \
                        patch.object(reporting.operations.package, "resolve", return_value={"id": "engineering-format",
                                                                                           "content": "fixture"}), \
                        patch.object(reporting.operations, "current_job_conflict", return_value=projection):
                    report = reporting.report({"request_id": "layout-job", "original_request": "Report status",
                                               "sections": [{"kind": "answer", "data": {"question": "status",
                                                                                           "locator": "fixture",
                                                                                           "answers": ["Conflict remains."]}}]},
                                              store=fake)
                self.assertTrue(report["markdown"].startswith("## Receipt conflict"))
                self.assertIn(notice, report["markdown"])


if __name__ == "__main__":
    unittest.main()
