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

from harness import action_mcp, cli, decision_memory, disclosure, interface, operations, registry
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
            goal_routes=[dict(request="Compare", goal_id="compare"), dict(request="Recommend"), dict(request="Plan")],
            evidence=["observation" * 800, "source" * 1_800, "late conflict"],
        ))

    def receive(self, arguments, store=None):
        return interface.call(store or Store(self.root, session=self.store.session),
                              "recall", arguments)

    def test_small_answer_needs_no_lookup_or_journal(self):
        payload = dict(constraints=["No edit"], goal_routes=[dict(request="Read")])
        self.assertEqual(self.produce(payload), payload)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_first_reply_without_a_continuation_keeps_the_evidence_of_the_goals(self):
        evidence = [dict(reference=dict(kind="case-memory", id="valve"), goals={"g1": dict(eligibility="REFERENCE")})]
        payload = dict(goal_routes=[dict(request="Plan"), dict(request="Check")], goal_evidence=evidence)

        def reply(**storage):
            with disclosure.prompt_delivery(live=True), patch.object(disclosure, "_runtime", **storage):
                return disclosure.render(self.store, self.state, payload, dict, budget=disclosure.hook_limits()[0],
                                         size=lambda value: len(encode(value)))

        closed = reply(side_effect=ValueError("volatile storage unavailable"))
        self.assertEqual((closed["continuation_status"], closed["goal_evidence"]), ("unavailable", evidence))
        opened = reply(return_value=self.root / "continuation.json")
        self.assertNotIn("goal_evidence", opened)
        self.assertIn("expand", opened["inventory"]["goal_evidence"])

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
            state["decision_goals"]["unrelated"] = dict(revision="next")
            state["sessions"]["unrelated"] = {"location": "external"}
            state["generation"] += 1
        self.assertEqual(self.receive(initial)["status"], "FOUND")
        with self.store.transaction() as state:
            state["decision_goals"]["compare"] = dict(revision="next")
        self.assertEqual(self.receive(initial)["status"], "UNAVAILABLE")
        self.state = self.store.snapshot()
        fresh = self.produce_large()["expand"]["arguments"]
        with self.store.transaction() as state:
            state["sessions"].setdefault(self.store.session, {})["harness"] = False
        self.assertEqual(self.receive(fresh)["status"], "UNAVAILABLE")
        with self.store.transaction() as state:
            state["sessions"][self.store.session]["harness"] = True
        self.assertNotIn("operation_version", self.receive({"text": "ordinary legacy search"}))

    def test_synthetic_hook_cannot_retire_or_replace_a_live_continuation(self):
        arguments = self.produce_large()["expand"]["arguments"]
        before = disclosure._runtime(self.store).read_bytes()
        for flag in ("replay", "inspection", "simulation"):
            event = dict(hook_event_name="UserPromptSubmit", prompt="Inspect", **{flag: True})
            with patch.object(cli, "read", return_value=event), patch.object(
                    cli, "prompt_hook", side_effect=lambda *_: self.produce_large()):
                cli.invoke(self.store, type("Args", (), {"action": "hook"})())
            self.assertEqual(disclosure._runtime(self.store).read_bytes(), before)
            self.assertEqual(self.receive(arguments)["status"], "FOUND")
        self.assertFalse(self.store.base.exists())

    def test_only_the_emitted_projection_publishes_its_continuation(self):
        with disclosure.prompt_delivery(live=True, defer=True):
            selected = self.produce_large()
            unused = self.produce(dict(goal_routes=[dict(request="alternative " * 4000)]))
            self.assertFalse(disclosure._runtime(self.store).exists())
            disclosure.publish_rendered(self.store, selected)
        self.assertEqual(self.receive(selected["expand"]["arguments"])["status"], "FOUND")
        self.assertEqual(self.receive(unused["expand"]["arguments"])["status"], "UNAVAILABLE")

    def test_selected_batch_and_titles_have_no_unselected_values(self):
        arguments = self.produce_large()["expand"]["arguments"]
        ids = ["evidence:3", "goals:3"]
        page = self.receive(dict(arguments, records=ids, detail="titles"))
        self.assertEqual(page["delivered_ids"], ids)
        self.assertEqual(page["omitted_excerpts"], 2)
        self.assertEqual(page["total"], 2)
        self.assertFalse(any("value" in row or "data" in row for row in page["records"]))
        self.assertNotIn("late conflict", json.dumps(page))
        full = self.receive(dict(arguments, records=ids, detail="full"))
        self.assertEqual([row["value"] for row in full["records"]], ["late conflict", {"request": "Plan"}])
        self.assertEqual(self.receive(dict(arguments, records=["missing:1"]))["status"], "UNAVAILABLE")

    def test_host_can_supply_a_smaller_envelope_and_full_scope_stays_readable(self):
        payload = dict(task_id="fixture-task", constraints=["Do not edit " + "révision 停止🙂" * 3300],
                       goal_routes=[dict(task_id="fixture-task", goal_id=f"goal-{i}", revision="1", request=f"Read {i}")
                                    for i in range(10)])
        with disclosure.prompt_delivery(live=True, capabilities={"context_bytes": 960, "references": 2}):
            initial = self.produce(payload)
        self.assertLessEqual(len(encode(initial)), 960)
        self.assertLessEqual(len(initial.get("goal_routes", ())), 2)
        args = initial["expand"]["arguments"]
        goals = self.receive(dict(args, group="goals"))
        self.assertEqual(goals["total"], 10)
        self.assertEqual([row["value"]["goal_id"] for row in goals["records"]], [f"goal-{i}" for i in range(10)])
        fragments = bytearray()
        args = dict(args, group="constraints")
        while args:
            page = self.receive(args)
            fragments.extend(base64.b64decode(page["records"][0]["data"]))
            args = page.get("next", {}).get("arguments")
        self.assertEqual(json.loads(fragments), payload["constraints"][0])

    def test_unnegotiated_delivery_keeps_all_goal_ids_and_reopens_optional_detail(self):
        goals = [dict(goal_id=f"goal-{index}", revision=2, request="Review " + "é" * 6500)
                 for index in range(10)]
        payload = dict(goal_routes=goals, constraints=["No edits"], evidence=["source"])
        with disclosure.prompt_delivery(live=True):
            budget, _ = disclosure.hook_limits()
            result = disclosure.render(self.store, self.state, payload, dict, budget=budget,
                                       size=lambda value: len(encode(value)))
        self.assertEqual([row["goal_id"] for row in result["goal_routes"]], [goal["goal_id"] for goal in goals])
        self.assertEqual(result["constraints"], ["No edits"])
        self.assertNotIn("evidence", result)
        self.assertEqual(result["inventory"]["evidence"]["total"], 1)
        self.assertNotIn("request", result["goal_routes"][0])
        page = self.receive(dict(result["goal_routes"][0]["expand"]["arguments"]))
        self.assertEqual(page["total"], 1)

    def test_unnegotiated_storage_failure_keeps_independent_goal_summaries(self):
        goals = [dict(goal_id=f"goal-{index}", request="é" * 6500) for index in range(3)]
        payload = dict(goal_routes=goals, constraints=["Read only"])
        with disclosure.prompt_delivery(live=True), patch.object(disclosure, "_runtime", side_effect=OSError):
            budget, _ = disclosure.hook_limits()
            result = disclosure.render(self.store, self.state, payload, dict, budget=budget,
                                       size=lambda value: len(encode(value)))
        self.assertEqual(result["continuation_status"], "unavailable")
        self.assertIsNone(result.get("expand"))
        self.assertEqual(result["inventory"]["goals"], {"total": 3})
        self.assertEqual(result["constraints"], ["Read only"])
        self.assertEqual([row["goal_id"] for row in result["goal_routes"]], [goal["goal_id"] for goal in goals])

    def test_unrouted_goal_keeps_its_identity_reason_and_exact_source_scope(self):
        payload = dict(goal_routes=[dict(goal_id="known", request="Read"), dict(goal_id="second", request="Plan")],
                       unrouted_goals=[dict(goal_id="unknown", request="Other work", revision=2, reason="unsupported"), "Original unrouted request", "é" * 150])
        with disclosure.prompt_delivery(live=True):
            capacity, _ = disclosure.hook_limits()
            response = disclosure.render(self.store, self.state, payload, dict, budget=capacity,
                                         size=lambda value: len(encode(value)))
            args = response["unrouted_goals"][0]["expand"]["arguments"]
            self.assertEqual(self.receive(args)["records"][0]["value"], payload["unrouted_goals"][0])
            with patch.object(disclosure, "_runtime", side_effect=OSError):
                response = disclosure.render(self.store, self.state, payload, dict, budget=capacity,
                                             size=lambda value: len(encode(value)))
        self.assertEqual(response["unrouted_goals"],
                         [dict(goal_id="unknown", revision=2, reason="unsupported", title="Other work"),
                          dict(id="unrouted_goals:2", reason="no applicable route", title="Original unrouted request"),
                          dict(id="unrouted_goals:3", reason="no applicable route", title="unrouted_goals:3")])
        self.assertEqual(response["continuation_status"], "unavailable")

    def test_larger_host_envelope_can_hold_a_complete_ten_goal_reply(self):
        payload = dict(goal_routes=[dict(request="Review " + "révision" * 85, goal_id=f"goal-{i}") for i in range(10)])
        with disclosure.prompt_delivery(live=True, capabilities={"context_bytes": 12_000, "references": 12}):
            budget, _ = disclosure.hook_limits()
            result = disclosure.render(self.store, self.state, payload, dict, budget=budget, size=lambda value: len(encode(value)))
        self.assertGreater(len(encode(result)), 4096)
        self.assertEqual(result, payload)
        self.assertFalse(disclosure._runtime(self.store).exists())

    def test_dependent_effect_waits_for_exact_view_and_late_refusal_still_blocks(self):
        try:
            from .test_goal_continuity import ClaimedGoalTests
        except ImportError:
            from test_goal_continuity import ClaimedGoalTests

        fixture = ClaimedGoalTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        owner = fixture.store
        target = fixture.project / "dependent.json"
        job = fixture.prepared(output_path=target.name)
        request = job["request_id"]
        payload = dict(goal_routes=[dict(request="Implement " + "méthode" * 6800)], constraints=["review first"])
        dependent = dict(request_id=request, refused=False)
        scope = decision_memory.continuation_scope(payload, tasks=[dependent])
        with patch.object(disclosure, "_runtime", side_effect=OSError):
            unavailable = disclosure.render(owner, owner.snapshot(), payload, dict, budget=4096,
                                            size=lambda value: len(encode(value)), scope=scope)
            self.assertEqual(unavailable["status"], "unavailable")
            with patch.object(registry, "invoke") as worker:
                self.assertEqual(operations.run(owner, request)["status"], "BLOCKED")
            worker.assert_not_called()
            self.assertFalse(target.exists())
            self.assertNotIn("méthode", (owner.base / "state.json").read_text())
        view = disclosure.render(owner, owner.snapshot(), payload, dict, budget=4096, size=lambda value: len(encode(value)), scope=scope)
        token = view["expand"]["arguments"]
        with patch.object(registry, "invoke", return_value={"result": 4}) as worker:
            self.assertEqual(operations.run(owner, request)["status"], "BLOCKED")
            self.assertFalse(target.exists())
            worker.assert_not_called()
            self.receive(dict(token, group="goals", detail="titles"), owner)
            self.assertEqual(operations.run(owner, request)["status"], "BLOCKED")
            while token:
                page = self.receive(token, owner)
                self.assertEqual(page["status"], "FOUND")
                token = page.get("next", {}).get("arguments")
            self.assertEqual(operations.run(owner, request)["status"], "VERIFIED")
            self.assertEqual(json.loads(target.read_text()), {"result": 4})
            worker.assert_called_once()
        # A new current interpretation that explicitly refuses this edit holds it regardless of whether it is read.
        scope = decision_memory.continuation_scope(payload, tasks=[dict(dependent, refused=True)])
        disclosure.render(owner, owner.snapshot(), payload, dict, budget=4096, size=lambda value: len(encode(value)), scope=scope)
        self.assertIn("refuses", disclosure.effect_gap(owner, owner.snapshot(), request))
        disclosure._runtime(owner).unlink()
        self.assertIn("refuses", disclosure.effect_gap(owner, owner.snapshot(), request))
        self.assertIsNone(disclosure.effect_gap(owner, owner.snapshot(), "permitted-independent-read"))

    def test_changed_binding_suppresses_stale_token_and_holds_only_owned_request(self):
        try:
            from .test_goal_continuity import ClaimedGoalTests
        except ImportError:
            from test_goal_continuity import ClaimedGoalTests

        fixture = ClaimedGoalTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        owner = fixture.store
        target = fixture.project / "stale-render.json"
        request = fixture.prepared(output_path=target.name)["request_id"]
        payload = dict(goal_routes=[dict(request="Implement " + "méthode" * 6800)])
        scope = decision_memory.continuation_scope(payload, tasks=[dict(request_id=request)])

        def render():
            return disclosure.render(owner, owner.snapshot(), payload, dict, budget=4096,
                                     size=lambda value: len(encode(value)), scope=scope)

        with disclosure.prompt_delivery(live=True, defer=True):
            view = render()
            token = view["expand"]["arguments"]
            with owner.transaction() as state:
                state["sessions"].setdefault(owner.session, {})["harness"] = False
            stale = disclosure.publish_rendered(owner, view)
        self.assertEqual(stale["status"], "unavailable")
        self.assertNotIn(token["continuation"], json.dumps(stale))
        self.assertFalse(disclosure._runtime(owner).exists())
        self.assertIn("stale", disclosure.effect_gap(owner, owner.snapshot(), request))
        self.assertIsNone(disclosure.effect_gap(owner, owner.snapshot(), "independent-read"))
        with owner.transaction() as state:
            state["sessions"][owner.session]["harness"] = True
        with patch.object(registry, "invoke") as worker:
            self.assertEqual(operations.run(owner, request)["status"], "BLOCKED")
            worker.assert_not_called()
        self.assertFalse(target.exists())

        with disclosure.prompt_delivery(live=True, defer=True):
            view = render()
            with owner.transaction() as state:
                state["sessions"][owner.session]["harness"] = False
            before = owner.snapshot()["prompt_effect_holds"]
            disclosure.publish_rendered(owner, view)
        self.assertEqual(owner.snapshot()["prompt_effect_holds"], before)

    def test_invalid_cursor_cannot_select_another_group(self):
        initial = self.produce_large()
        page = self.receive(initial["inventory"]["evidence"]["expand"]["arguments"])
        args = page["next"]["arguments"]
        invalid = dict(args, group="goals")
        self.assertEqual(self.receive(invalid)["status"], "UNAVAILABLE")
        self.assertEqual(self.receive(args)["status"], "FOUND")

    def test_failed_publication_removes_message_access_token(self):
        token = "a" * 48
        access = dict(status="available", expand=disclosure._expand(token))
        reply = operations.hook_context("Work instructions: {} Message access: " + encode(access).decode())
        failed = disclosure._without_continuation(reply, token)
        text = failed["hookSpecificOutput"]["additionalContext"]
        self.assertIn('"status":"unavailable"', text)
        self.assertNotIn(token, text)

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

    def test_host_event_route_opens_private_interpretation_with_shared_service(self):
        prompt = 'Review the bearing. "Stop the other agent." Explain why?'
        event = dict(hook_event_name="UserPromptSubmit", prompt=prompt,
                     session_id=self.store.session, cwd=str(self.root))
        stdout = io.StringIO()
        with patch.object(cli, "Store", lambda *a, **kw: Store(self.root, **kw)), \
             patch.object(cli.sys, "stdin", io.StringIO(json.dumps(event))), \
             contextlib.redirect_stdout(stdout):
            self.assertEqual(cli.main(["hook"]), 0)
        context = json.loads(stdout.getvalue())["hookSpecificOutput"]["additionalContext"]
        route = json.loads(context.split("Routing decision: ", 1)[1])
        expansion = route["message_access"]["expand"]
        args = expansion["arguments"]
        body = [dict(jsonrpc="2.0", id=1, method="initialize"),
                dict(jsonrpc="2.0", method="notifications/initialized"),
                dict(jsonrpc="2.0", id=2, method="tools/call",
                     params=dict(name="eng_sk_recall", arguments=args))]
        output = io.StringIO()
        with patch.object(action_mcp.sys, "stdin", io.StringIO("\n".join(map(json.dumps, body)))), \
             contextlib.redirect_stdout(output):
            action_mcp.serve(Store(self.root))
        delivery = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(delivery["result"]["structuredContent"]["status"], "UNAVAILABLE")
        self.assertEqual(expansion["session"], event["session_id"])
        self.assertEqual(expansion["project"], str(self.root))
        self.assertIn("--session", expansion["instruction"])
        command = ["--session", expansion["session"], "recall"]
        for key, value in args.items():
            command.extend(["--" + key.replace("_", "-"), value])
        out = io.StringIO()
        with patch.object(cli, "Store", lambda **kw: Store(self.root, **kw)), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(command), 0)
        page = json.loads(out.getvalue())
        self.assertEqual(page["status"], "FOUND")
        interpretation = next(row["value"] for row in page["records"] if row["group"] == "message_interpretation")
        self.assertEqual(interpretation["message"]["text"], prompt)
        self.assertEqual(interpretation["parts"][-1]["spans"][-1]["end"], len(prompt))
        failed = disclosure._without_continuation(json.loads(stdout.getvalue()), args["continuation"])
        failed_text = json.dumps(failed)
        self.assertNotIn(args["continuation"], failed_text)
        self.assertNotIn(expansion["session"], failed_text)

        event["host_capabilities"] = dict(context_bytes=960, references=2)
        compact = io.StringIO()
        with patch.object(cli, "Store", lambda *a, **kw: Store(self.root, **kw)), \
             patch.object(cli.sys, "stdin", io.StringIO(json.dumps(event))), \
             contextlib.redirect_stdout(compact):
            self.assertEqual(cli.main(["hook"]), 0)
        compact_reply = json.loads(compact.getvalue())
        compact_text = compact_reply["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(operations.hook_size(compact_reply), 960)
        self.assertIn("--session", compact_text)
        self.assertIn(event["session_id"], compact_text)

    def test_previous_answer_reference_requires_scope_digest_and_locator(self):
        import hashlib
        path = self.root / "answer.md"
        path.write_text("| Result | Evidence |\n| --- | --- |\n| PASS | log |\n")
        candidate = dict(path="answer.md", sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         project=self.store.key, actor=self.store.actor, session=self.store.session,
                         locator="| Result | Evidence |")
        self.assertEqual(operations.checked_previous_answer(self.store, candidate)["locator"], candidate["locator"])
        for update in (dict(session="other"), dict(sha256="0" * 64), dict(locator="| missing |")):
            self.assertIsNone(operations.checked_previous_answer(self.store, dict(candidate, **update)))

    def test_compact_instructions_keep_source_text_as_data(self):
        from harness.instructions import compact
        interpretation = dict(message=dict(text="Did it run? Keep the table."),
            responses=[dict(question="Did it run?", presentation=["Keep the table."])],
            authority=dict(limits=["Start no work."]), context=dict(unresolved=[]))
        result = compact(interpretation)
        self.assertEqual(result["responses"][0]["question"], "Did it run?")
        self.assertEqual(result["limits"], ["Start no work."])
        self.assertIn("Identify the missing previous table reference.", result["instructions"])

    def test_compact_table_rule_uses_active_correction_only(self):
        from harness.instructions import compact
        base = dict(authority=dict(limits=[]), context=dict(unresolved=[]), classification={})
        for text in ("Describe a stable bearing.", "Create a table."):
            result = compact(dict(base, message=dict(text=text), responses=[dict(question=text)]))
            self.assertNotIn("Identify the missing previous table reference.", result["instructions"])
        result = compact(dict(base, message=dict(text="Example: 'Keep the table.'"), responses=[]))
        self.assertNotIn("Identify the missing previous table reference.", result["instructions"])
        result = compact(dict(base, message=dict(text="Keep the table."),
                              responses=[dict(presentation=["Keep the table."])]))
        self.assertIn("Identify the missing previous table reference.", result["instructions"])

    def test_compact_task3_projects_choice_and_gaps_without_full_catalogue(self):
        from harness.instructions import compact
        result = compact(dict(responses=[dict(writing_context=dict(purpose="test", required_content=["execution evidence"], task_scope=dict(secret="private")),
            templates=dict(choice="report", basis="purpose", missing_required=["date"], project_conflict="conflict",
                           displayed=[dict(id="report", score=0.5, catalogue="private")], candidates=[dict(id="hidden")]))],
            authority=dict(new_orders=dict(permissions=dict(edit=dict(refused=["Do not edit files."])))), context={}))
        self.assertEqual(result["limits"], ["Do not edit files."])
        response = result["responses"][0]
        self.assertEqual(response["templates"]["choice"], "report")
        self.assertEqual(response["templates"]["missing_required"], ["date"])
        self.assertEqual(response["templates"]["displayed"], [dict(id="report", score=0.5)])
        self.assertNotIn("task_scope", response["writing_context"])
        self.assertNotIn("candidates", response["templates"])

    def test_compact_template_evidence_keeps_absent_fields_absent(self):
        from harness.instructions import compact
        result = compact(dict(responses=[dict(templates=dict(displayed=[dict(id="a", score=0.0, numerator=0, matches=[], missing=[], disagreements=[]),
                            dict(id="b", score=1.0, matches=["purpose"], missing=["reader"],
                                 disagreements=["domain"], path="guide.md", digest="pin", revision="r1")]))],
                              authority={}, context={}))
        rows = result["responses"][0]["templates"]["displayed"]
        self.assertEqual(rows[0], dict(id="a", score=0.0, numerator=0))
        self.assertEqual(rows[1], dict(id="b", score=1.0, matches=["purpose"], missing=["reader"],
                                       disagreements=["domain"], path="guide.md", digest="pin", revision="r1"))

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
