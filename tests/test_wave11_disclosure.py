"""Wave 11.1 continuation boundaries and receiving interfaces."""

import base64
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import action_mcp, cli, disclosure, interface
from harness.state import Store, encode


class DisclosureTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        self.addCleanup(env.stop)
        env.start()
        self.store = Store(self.root, session="test-session")
        self.state = self.store.snapshot()

        # Only the filesystem adapter is substituted. Production requires tmpfs.
        def runtime(store, *, create=False):
            return self.root / f"{store.actor}-{store.key}-{store.session}.json"

        adapter = patch.object(disclosure, "_runtime", runtime)
        self.addCleanup(adapter.stop)
        adapter.start()

    def produce(self, payload):
        return disclosure.render(self.store, self.state, payload, dict, budget=4096,
                                 size=lambda value: len(encode(value)))

    def produce_large(self):
        return self.produce(dict(
            constraints=["No code change"],
            goal_routes=[dict(request="Compare"), dict(request="Recommend"), dict(request="Plan")],
            evidence=["observation" * 800, "source" * 1_800, "late conflict"],
        ))

    def receive(self, arguments, store=None):
        return interface.call(store or Store(self.root, session=self.store.session),
                              "recall", arguments)

    def test_small_answer_needs_no_lookup_or_journal(self):
        payload = dict(constraints=["No edit"], goal_routes=[dict(request="Read")])
        self.assertEqual(self.produce(payload), payload)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_complete_initial_projection_keeps_optional_details_expandable(self):
        initial = dict(constraints=["Do not implement"], goal_routes=[dict(request="Plan")])
        payload = dict(initial, skill_references=["large source" * 800])
        reply = disclosure.render(self.store, self.state, payload, dict, initial=initial,
                                  budget=4096, size=lambda value: len(encode(value)))
        self.assertEqual(reply["goal_routes"], initial["goal_routes"])
        self.assertEqual(reply["constraints"], initial["constraints"])
        self.assertNotIn("required_before_dependent_action", reply)
        page = self.receive(dict(reply["expand"]["arguments"], group="skill_references"))
        self.assertEqual(page["records"][0]["value"], payload["skill_references"][0])

    def test_group_lookup_and_independent_late_exact_lookup(self):
        initial = self.produce_large()
        self.assertLessEqual(len(encode(initial)), 4096)
        self.assertEqual(initial["status"], "resolution_required")
        self.assertEqual(initial["constraints"], ["No code change"])
        self.assertEqual(len(initial["goal_routes"]), 3)
        direct = self.receive(initial["goal_routes"][2]["expand"]["arguments"])
        self.assertEqual(direct["records"][0]["value"], dict(request="Plan"))
        goal_group = self.receive(initial["inventory"]["goals"]["expand"]["arguments"])
        self.assertEqual([row["value"]["request"] for row in goal_group["records"]],
                         ["Compare", "Recommend", "Plan"])

    def test_full_enumeration_uses_producer_cursor(self):
        initial = self.produce_large()
        values = {}
        arguments = initial["expand"]["arguments"]
        while arguments:
            page = self.receive(arguments)
            self.assertEqual(page["status"], "FOUND")
            self.assertLessEqual(len(encode(page)), disclosure.PAGE_BYTES)
            for record in page["records"]:
                self.assertNotIn(record["id"], values)
                values[record["id"]] = record["value"]
            arguments = page.get("next", {}).get("arguments")
        self.assertEqual(len(values), 7)
        self.assertEqual(values["evidence:3"], "late conflict")

    def test_exact_record_reassembles_oversized_unicode_and_refusal(self):
        text = "é停🙂" * 9000 + ", and no edit"
        initial = self.produce(dict(goal_routes=[dict(request=text)]))
        arguments = initial["goal_routes"][0]["expand"]["arguments"]
        fragments = bytearray()
        while arguments:
            page = self.receive(arguments)
            self.assertLessEqual(len(encode(page)), disclosure.PAGE_BYTES)
            row, = page["records"]
            self.assertEqual(row["offset"], len(fragments))
            fragments.extend(base64.b64decode(row["data"]))
            arguments = page.get("next", {}).get("arguments")
        self.assertEqual(json.loads(fragments), dict(request=text))
        self.assertFalse(self.store.base.exists())

    def test_wrong_session_rejects_reuse(self):
        initial = self.produce_large()
        other = Store(self.root, session="other")
        self.assertEqual(self.receive(initial["expand"]["arguments"], other)["status"], "UNAVAILABLE")
        self.assertEqual(self.receive(initial["expand"]["arguments"])["status"], "FOUND")

    def test_expired_and_superseded_handles_fail(self):
        first = self.produce_large()["expand"]["arguments"]
        with patch.object(disclosure.time, "time", return_value=disclosure.time.time() + disclosure.TTL_SECONDS):
            self.assertEqual(self.receive(first)["status"], "UNAVAILABLE")
        disclosure.invalidate(self.store)
        self.assertEqual(self.receive(first)["status"], "UNAVAILABLE")
        second = self.produce_large()["expand"]["arguments"]
        self.assertEqual(self.receive(first)["status"], "UNAVAILABLE")
        self.assertEqual(self.receive(second)["status"], "FOUND")

    def test_revocation_or_task_revision_change_refuses_and_preserves_legacy_recall(self):
        initial = self.produce_large()["expand"]["arguments"]
        with self.store.transaction() as state:
            state["decision_goals"]["changed"] = dict(revision="next")
        self.assertEqual(self.receive(initial)["status"], "UNAVAILABLE")
        self.state = self.store.snapshot()
        fresh = self.produce_large()["expand"]["arguments"]
        with self.store.transaction() as state:
            state["sessions"].setdefault(self.store.session, {})["harness"] = False
        self.assertEqual(self.receive(fresh)["status"], "UNAVAILABLE")
        with self.store.transaction() as state:
            state["sessions"][self.store.session]["harness"] = True
        self.assertNotIn("operation_version", self.receive({"text": "ordinary legacy search"}))

    def test_invalid_cursor_cannot_select_another_group(self):
        initial = self.produce_large()
        page = self.receive(initial["inventory"]["evidence"]["expand"]["arguments"])
        args = page["next"]["arguments"]
        invalid = dict(args, group="goals")
        self.assertEqual(self.receive(invalid)["status"], "UNAVAILABLE")
        self.assertEqual(self.receive(args)["status"], "FOUND")

    def test_volatile_store_failure_returns_gate_without_persisting(self):
        with patch.object(disclosure, "_runtime", side_effect=OSError):
            initial = self.produce_large()
        self.assertEqual(initial["status"], "unavailable")
        self.assertTrue(initial["required_before_dependent_action"])
        self.assertNotIn("expand", initial)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_explicit_version_echoes_encoding_and_capability_on_refused_handle(self):
        reply = self.receive(dict(operation_version="1", continuation="invalid"))
        self.assertEqual({key: reply[key] for key in ("status", "operation_version", "capability_id", "encoding")},
                         dict(status="UNAVAILABLE", operation_version="1", capability_id="scoped-recall",
                              encoding="json"))
        self.assertTrue(interface.failed("recall", reply))

    def test_legacy_recall_keeps_unversioned_response(self):
        legacy = self.receive({"text": "ordinary legacy search"})
        self.assertTrue({"capability_id", "operation_version", "encoding"}.isdisjoint(legacy))
        self.assertIn("references", legacy)

    def test_generated_help_and_tool_schema_publish_required_version_inputs(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as result:
            cli.command_parser().parse_args(["recall", "--help"])
        self.assertEqual(result.exception.code, 0)
        help_text = " ".join(output.getvalue().split())
        for phrase in ("Capability scoped-recall", "read 1, write none, dispatch none",
                       "--operation-version 1 requires --continuation"):
            self.assertIn(phrase, help_text)
        tool = next(row for row in interface.tool_list() if row["name"] == "eng_sk_recall")
        self.assertEqual(tool["_meta"], dict(capability_id="scoped-recall", read_versions=["1"],
                                             write_versions=[], dispatch_versions=[]))
        self.assertIn("operation_version 1 requires continuation", tool["description"])
        schema = tool["inputSchema"]
        self.assertEqual(schema["properties"]["operation_version"]["enum"], ["1"])
        clause, = [item for item in schema["allOf"]
                   if item.get("if", {}).get("properties", {}).get("operation_version") == {"const": "1"}]
        self.assertEqual(clause["then"]["required"], ["continuation"])

    def test_unnegotiated_or_mixed_inputs_never_reach_recall_handler(self):
        cases = [
            (dict(operation_version="99", continuation="handle"), "unknown operation version"),
            (dict(operation_version="1"), "missing input continuation"),
            (dict(continuation="handle"), "requires operation_version"),
            (dict(operation_version="1", continuation="handle", text="new question"), "input text is unavailable"),
            (dict(operation_version="1", continuation="handle", group="a", record="b"), "give only one"),
        ]
        for arguments, reason in cases:
            with self.subTest(arguments=arguments), patch.dict(interface.RUN, recall=lambda *_: self.fail("recall ran")):
                with self.assertRaisesRegex(ValueError, reason):
                    self.receive(arguments)

    def test_unsupported_dispatch_version_never_reaches_a_side_effect(self):
        with patch.dict(interface.RUN, execute=lambda *_: self.fail("execute ran")):
            with self.assertRaisesRegex(ValueError, "unexpected input 'operation_version'"):
                interface.call(self.store, "execute", dict(request_id="fixture", operation_version="1"),
                               side="action_service")

    def test_cli_and_action_mcp_accept_the_same_direct_lookup(self):
        args = self.produce_large()["goal_routes"][2]["expand"]["arguments"]
        command = ["--session", self.store.session, "recall"]
        for key, value in args.items():
            command.extend(["--" + key.replace("_", "-"), value])
        stdout = io.StringIO()
        with patch.object(cli, "Store", lambda **kw: Store(self.root, **kw)), contextlib.redirect_stdout(stdout):
            self.assertEqual(cli.main(command), 0)
        cli_result = json.loads(stdout.getvalue())

        body = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            dict(jsonrpc="2.0", id=3, method="tools/call",
                 params=dict(name="eng_sk_recall", arguments=args)),
        ]
        stdin = io.StringIO("\n".join(map(json.dumps, body)))
        stdout = io.StringIO()
        with patch.object(action_mcp.sys, "stdin", stdin), contextlib.redirect_stdout(stdout):
            action_mcp.serve(Store(self.root, session=self.store.session))
        _, listing, delivery = map(json.loads, stdout.getvalue().splitlines())
        recall = next(tool for tool in listing["result"]["tools"] if tool["name"] == "eng_sk_recall")
        self.assertEqual(recall["inputSchema"]["properties"]["operation_version"]["enum"], ["1"])
        self.assertFalse(delivery["result"]["isError"])
        self.assertEqual(delivery["result"]["structuredContent"], cli_result)
        shape = interface.find("recall")["versioning"]["versions"]["1"]["reply"]
        self.assertLessEqual(set(shape["fields"]), cli_result.keys())
        self.assertLessEqual(cli_result.keys(), set(shape["fields"] + shape["optional"]))
        self.assertEqual((cli_result["capability_id"], cli_result["operation_version"], cli_result["encoding"]),
                         ("scoped-recall", "1", "json"))
        self.assertEqual(json.loads(delivery["result"]["content"][0]["text"]), cli_result)
