"""Owner-aware paired navigation uses the same bounded traversal as inventory."""

import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import project_graph as graph, project_graph_trace as paired, project_inventory as inventory, project_roadmap
from harness.state import Store, digest, encode, private, save


ROOT = Path(__file__).resolve().parents[1]


class PairTraceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(home / "state"))
        self.addCleanup(env.stop)
        env.start()
        self.project = home / "project"
        self.project.mkdir()
        (self.project / "pkg").mkdir()
        (self.project / "pkg" / "subject.py").write_text("def run():\n    return 1\n")
        (self.project / "pkg" / "caller.py").write_text("from . import subject\n")
        self.plan = self.project / "ROADMAP.md"
        self.plan.write_text("# Fixture\nDeclared feature and milestone.\n")
        for argv in (["init", "--quiet"], ["add", "."]):
            subprocess.run(["git", *argv], cwd=self.project, check=True, capture_output=True)
        self.store = Store(self.project, session="pair")
        private(self.store.base)
        self.scope()
        inventory.refresh(self.store, digest("inventory"))
        row, = inventory.read(self.store, mode="records", kind="source_file", path="pkg/subject.py")["records"]
        self.item = row["reference"]
        def decision(session, sequence):
            return dict(actor=self.store.actor, session=session, sequence=sequence,
                        record=dict(kind="option_choice"), authority="owner-private journal")
        local = decision(self.store.session, 1)
        hidden = decision("different-session", 2)
        with self.store.transaction() as state:
            state["decision_events"].update({"choice": local, "hidden-choice": hidden})
        self.choice = self.pin("journal", "decision", "choice", 1, digest(local))
        self.hidden = self.pin("journal", "decision", "hidden-choice", 2, digest(hidden))
        self.feature = self.assertion("feature-1", "feature", [
            self.link("implementation", self.item), self.link("decision", self.choice),
            self.link("decision", self.hidden),
        ])
        self.feature_ref = self.pin("roadmap", "feature", "feature-1", 1, digest(self.feature))
        self.milestone = self.assertion("milestone-1", "milestone", [self.link("dependency", self.feature_ref)])
        self.milestone_ref = self.pin("roadmap", "milestone", "milestone-1", 1, digest(self.milestone))
        self.publish([self.feature, self.milestone])

    def scope(self, excluded=()):
        save(self.store.base / "project-graph-policy.json",
             encode(dict(version=1, include=["."], exclude=list(excluded))))

    def pin(self, owner, kind, ident, revision, sha256):
        return dict(project=self.store.key, owner=owner, kind=kind, id=ident, revision=str(revision), digest=sha256)

    def link(self, relation, reference):
        return dict(relation=relation, **{key: value for key, value in reference.items() if key != "project"})

    def assertion(self, ident, kind, links):
        return dict(id=ident, revision=1, kind=kind, declaration="structured", label=ident, state="planned",
                    source=dict(path="ROADMAP.md", digest=digest(self.plan.read_bytes()), start_line=2, end_line=2),
                    links=links)

    def publish(self, records):
        data = encode(dict(version=1, records=records))
        save(self.store.base / "project-roadmap-assertions.json", data)
        return project_roadmap.refresh(self.store, digest(data))

    def test_independent_inventory_and_roadmap_writers_merge_in_both_orders(self):
        operations = ("inventory", "roadmap")
        context = multiprocessing.get_context("fork")
        assertions = [self.feature, self.milestone]
        for first in operations:
            with self.subTest(first=first):
                last = next(member for member in operations if member != first)
                current = graph.selection(self.store)
                ready = {member: context.Event() for member in operations}
                release = context.Event()
                answers = context.Queue()
                self.addCleanup(answers.close)
                (self.project / "pkg" / "caller.py").write_text(f"from . import subject\n# {first}\n")
                assertions.append(self.assertion(f"feature-{first}", "feature", [
                    self.link("implementation", self.item)]))
                data = encode(dict(version=1, records=assertions))
                save(self.store.base / "project-roadmap-assertions.json", data)
                update_ids = dict(inventory=digest(f"race-{first}"), roadmap=digest(data))
                validate = graph._validate_staged

                def publish(member):
                    def wait_after_staging(path, store, candidate, scope, revision):
                        validate(path, store, candidate, scope, revision)
                        ready[member].set()
                        condition = ready[last] if member == first else release
                        if not condition.wait(10):
                            raise TimeoutError("the sibling publisher did not reach its test checkpoint")

                    producer = inventory if member == "inventory" else project_roadmap
                    try:
                        with patch.object(graph, "_validate_staged", side_effect=wait_after_staging):
                            result = producer.refresh(self.store, update_ids[member])
                    except Exception as error:
                        answers.put((member, type(error).__name__, str(error)))
                    else:
                        answers.put((member, result["status"], result["digest"]))

                children = [context.Process(target=publish, args=(member,)) for member in operations]
                for child in children:
                    child.start()
                try:
                    first_reply = answers.get(timeout=12)
                    self.assertEqual(first_reply[:2], (first, "PUBLISHED"), first_reply)
                    release.set()
                    last_reply = answers.get(timeout=12)
                    self.assertEqual(last_reply[:2], (last, "PUBLISHED"), last_reply)
                finally:
                    release.set()
                    for child in children:
                        child.join(12)
                        if child.is_alive():
                            child.terminate()
                            child.join(2)
                self.assertEqual([child.exitcode for child in children], [0, 0])
                selected = graph.selection(self.store)
                self.assertEqual(selected["generation"], current["generation"] + 2)
                self.assertEqual(
                    {member: state["digest"] for member, state in selected["members"].items()},
                    {first: first_reply[2], last: last_reply[2]})
                self.assertEqual(set(graph.pair(self.store, selected, graph.owner_scope(self.store)[2])), set(operations))
                new_receipts = [selected["updates"][key] for key in selected["updates"].keys() - current["updates"].keys()]
                self.assertEqual(len(new_receipts), 2)
                receipts = {receipt["member"]: receipt for receipt in new_receipts}
                self.assertEqual(set(receipts), set(operations))
                for member in operations:
                    producer = inventory if member == "inventory" else project_roadmap
                    self.assertEqual(producer.refresh(self.store, update_ids[member]), receipts[member])
                self.assertEqual(graph.selection(self.store), selected)
                self.assertEqual(inventory.read(self.store, mode="source", path="pkg/caller.py")["status"], "FOUND")
                answer = paired.trace(self.store, root=self.item)
                self.assertIn(f"feature-{first}", {row["reference"]["id"] for row in answer["nodes"]})

    def test_exact_forward_crosses_all_owners_and_hides_another_session(self):
        answer = paired.trace(self.store, root=self.milestone_ref, direction="forward", depth=3)
        owners = {node["reference"]["owner"] for node in answer["nodes"]}
        self.assertEqual(owners, {"roadmap", "inventory", "journal"})
        self.assertEqual(set(answer["members"]), {"inventory", "roadmap"})
        self.assertTrue({"decision", "implementation", "dependency"} <= {edge["relation"] for edge in answer["edges"]})
        self.assertNotIn("hidden-choice", json.dumps(answer))
        self.assertNotIn("option_choice", json.dumps(answer))
        self.assertEqual(1, answer["coverage"]["roadmap_source_checks"])

    def test_reverse_traversal_from_inventory_and_journal_keeps_distinct_supports(self):
        backward = paired.trace(self.store, root=self.item)
        by_relation = {edge["relation"] for edge in backward["edges"]}
        self.assertTrue({"imports", "implementation", "dependency"} <= by_relation)
        journal = paired.trace(self.store, root=self.choice)
        self.assertEqual({edge["relation"] for edge in journal["edges"]}, {"decision", "dependency"})
        self.assertEqual({row["reference"]["id"] for row in journal["nodes"]}, {"milestone-1", "feature-1"})

    def test_paired_cursor_handles_work_cut_inside_a_node(self):
        rows = [self.feature, self.milestone]
        rows.extend(self.assertion(f"feature-{n}", "feature", [self.link("implementation", self.item)])
                    for n in range(2, 31))
        self.publish(rows)
        args = dict(root=self.item, relations=["implementation"], limit=6, work=9)
        seen = set()
        for _ in range(20):
            page = paired.trace(self.store, **args)
            self.assertLessEqual(len(page["edges"]), 6)
            self.assertLessEqual(page["coverage"]["edge_queries"], 9)
            for edge in page["edges"]:
                key = edge["reference"]["id"]
                self.assertNotIn(key, seen)
                seen.add(key)
            if not page["has_more"]:
                break
            self.assertEqual(page["next"]["tool"], "eng_sk_project_graph_trace")
            args = page["next"]["arguments"]
        self.assertEqual(len(seen), 30)

    def test_fresh_cli_and_action_mcp_share_a_paired_continuation(self):
        def command(*args, lines=None):
            argv = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "--session", "pair", *args]
            return subprocess.run(argv, cwd=self.project, input=lines, text=True, capture_output=True,
                                  check=True, timeout=30).stdout

        args = dict(root=self.item, limit=1)
        requests = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            dict(jsonrpc="2.0", id=3, method="tools/call",
                 params=dict(name="eng_sk_project_graph_trace", arguments=args)),
        ]
        lines = "\n".join(map(json.dumps, requests))
        _, listing, delivery = map(json.loads, command("mcp", lines=lines).splitlines())
        self.assertIn("eng_sk_project_graph_trace", {tool["name"] for tool in listing["result"]["tools"]})
        result = delivery["result"]["structuredContent"]
        self.assertFalse(delivery["result"]["isError"])
        self.assertEqual(json.loads(delivery["result"]["content"][0]["text"]), result)
        cursor = result["next"]["arguments"]["after"]
        cli_page = json.loads(command("project-graph-trace", "--limit", "1", "--after", cursor,
                                      lines=json.dumps(self.item)))
        direct = paired.trace(self.store, **result["next"]["arguments"])
        self.assertEqual(cli_page["edges"], direct["edges"])
        self.assertEqual(cli_page["members"], direct["members"])
        self.assertNotEqual(cli_page["edges"], result["edges"])

    def test_bad_pins_and_session_refusal_leave_an_authorized_reader(self):
        for root in (dict(self.feature_ref, digest="0" * 64), self.hidden,
                     dict(self.item, project="another"), dict(self.item, kind="decision")):
            with self.subTest(root=root), self.assertRaises(ValueError):
                paired.trace(self.store, root=root)
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/subject.py")["status"], "FOUND")

    def test_stale_plan_links_remain_candidates_only(self):
        self.plan.write_text("# Source changed\nThe asserted feature is under review.\n")
        result = paired.trace(self.store, root=self.feature_ref, direction="forward")
        self.assertEqual(result["edges"], [])
        result = paired.trace(self.store, root=self.feature_ref, direction="forward", candidates=True,
                              relations=["implementation", "decision"])
        self.assertEqual({edge["disposition"] for edge in result["edges"]}, {"candidate"})
        statuses = {edge["evidence"][0]["conditions"]["source_status"] for edge in result["edges"]}
        self.assertEqual(statuses, {"STALE"})
        self.assertNotIn("hidden-choice", json.dumps(result))

    def test_revised_journal_and_revoked_owner_scope_refuse_old_cursor(self):
        reply = paired.trace(self.store, root=self.item, limit=1)
        self.assertTrue(reply["has_more"])
        args = reply["next"]["arguments"]
        with self.store.transaction() as state:
            state["decision_events"]["new"] = dict(actor=self.store.actor, session=self.store.session, sequence=3)
        with self.assertRaisesRegex(ValueError, "scope changed"):
            paired.trace(self.store, **args)
        self.scope(excluded=["ROADMAP.md"])
        with self.assertRaisesRegex(ValueError, "compatible pair unavailable"):
            paired.trace(self.store, root=self.item)
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/subject.py")["status"], "FOUND")
