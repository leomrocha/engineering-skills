"""Checked source scope, project inventory readers and immutable publication."""

from contextlib import closing
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import interface, project_graph as graph, project_inventory as inventory
from harness.state import Store, digest, private, save, encode


ROOT = Path(__file__).resolve().parents[1]


class ProjectInventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        self.addCleanup(env.stop)
        env.start()
        self.project = self.root / "project"
        self.project.mkdir()
        self.store = Store(self.project, session="graph")
        self.git("init", "--quiet")
        self.write("pkg/commands.py", "def parse():\n    return 'production'\n")
        self.write("pkg/cli.py", "from . import commands as catalogue\n\ndef main():\n    return catalogue.parse()\n")
        self.write("docs/README.md", "# Project\n")
        self.write("hidden/secret.txt", "secret source")
        self.write(".env", "secret")
        self.git("add", ".")
        self.scope()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.project, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True).stdout.strip()

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def scope(self, **fields):
        private(self.store.base)
        config = dict(version=1, include=["."], exclude=["hidden"])
        config.update(fields)
        save(self.store.base / "project-graph-policy.json", encode(config))

    def refresh(self, name="first"):
        return inventory.refresh(self.store, digest(name))

    def source(self, name):
        reply = inventory.read(self.store, mode="records", path=name, kind="source_file")
        return reply["records"][0]["reference"]

    def invoke(self, *args, lines=None):
        cmd = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "--session", "graph", *args]
        return subprocess.run(cmd, cwd=self.project, input=lines, text=True, capture_output=True,
                              check=True, timeout=30).stdout

    def mcp(self, arguments=None):
        messages = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
        ]
        if arguments is not None:
            messages.append(dict(jsonrpc="2.0", id=3, method="tools/call",
                                 params=dict(name="eng_sk_project_inventory", arguments=arguments)))
        return [json.loads(row) for row in self.invoke("mcp", lines="\n".join(map(json.dumps, messages))).splitlines()]

    def test_native_reads_are_available_without_roadmap_or_spannercg(self):
        published = self.refresh()
        self.assertEqual(published["status"], "PUBLISHED")
        view = inventory.read(self.store, mode="coverage")
        self.assertEqual(sum(view["coverage"].values()), 3)
        self.assertEqual(view["bootstrap"]["status"], "unavailable")
        self.assertNotIn("hidden", json.dumps(view))
        self.assertNotIn("roadmap", graph.selection(self.store)["members"])
        exact = inventory.read(self.store, mode="source", path="pkg/cli.py")
        self.assertEqual(exact["total_bytes"], (self.project / "pkg/cli.py").stat().st_size)
        caller = self.source("pkg/cli.py")
        trace = inventory.impact(self.store, ident=caller["id"], direction="forward", relations=["imports"])
        self.assertEqual([edge["relation"] for edge in trace["edges"]], ["imports"])

    def test_unchanged_refresh_does_not_publish_and_changed_source_has_new_revision(self):
        self.refresh()
        old = self.source("pkg/commands.py")
        self.assertEqual(self.refresh("no-op")["status"], "UNCHANGED")
        self.write("pkg/commands.py", "def parse():\n    return 'new source'\n")
        changed = self.refresh("new")
        new = self.source("pkg/commands.py")
        self.assertEqual(new["id"], old["id"])
        self.assertNotEqual(new["revision"], old["revision"])
        self.assertGreater(changed["details"]["record_and_edge_changes"], 0)
        self.assertEqual(changed["details"]["reused_structured_extractions"], 2)

    def test_missed_delete_and_confirmed_rename_keep_identity(self):
        self.refresh()
        original = self.source("pkg/commands.py")
        self.git("mv", "pkg/commands.py", "pkg/parser.py")
        self.scope(identities={"pkg/parser.py": original["id"]})
        self.refresh("renamed")
        self.assertEqual(self.source("pkg/parser.py")["id"], original["id"])
        self.assertFalse(inventory.read(self.store, mode="records", path="pkg/commands.py")["records"])

    def test_hidden_and_stale_sources_are_refused_without_losing_sibling(self):
        self.refresh()
        token = inventory.read(self.store, mode="records", limit=1)["next"]["arguments"]
        self.scope(exclude=["hidden", "pkg/commands.py"])
        with self.assertRaises((OSError, ValueError)):
            interface.call(self.store, "project-inventory", token)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            inventory.read(self.store, mode="source", path="pkg/commands.py")
        rendered = inventory.read(self.store, mode="coverage")
        self.assertNotIn("commands.py", json.dumps(rendered))
        self.write("pkg/cli.py", "changed source")
        with self.assertRaisesRegex(ValueError, "exact source revision unavailable"):
            inventory.read(self.store, mode="source", path="pkg/cli.py")
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")

    def test_project_input_symlink_never_reads_target_and_retains_gap(self):
        path = self.project / "pkg/commands.py"
        path.unlink()
        path.symlink_to(self.project / "hidden/secret.txt")
        self.refresh()
        view = inventory.read(self.store, mode="coverage")
        self.assertEqual(view["coverage"]["unreadable"], 1)
        self.assertNotIn("secret", json.dumps(view))

    def test_actual_cli_and_mcp_read_agree_and_tool_listing_requires_authority(self):
        self.refresh()
        arguments = dict(mode="source", path="pkg/cli.py")
        listing, delivery = self.mcp(arguments)[1:]
        names = {tool["name"] for tool in listing["result"]["tools"]}
        self.assertIn("eng_sk_project_inventory", names)
        self.assertNotIn("eng_sk_project_inventory_refresh", names)
        actual = delivery["result"]["structuredContent"]
        self.assertEqual(actual, json.loads(self.invoke("project-inventory", "--mode", "source", "--path", "pkg/cli.py")))
        self.assertEqual(json.loads(delivery["result"]["content"][0]["text"]), actual)
        (self.store.base / "project-graph-policy.json").unlink()
        denied = self.mcp(arguments)
        self.assertFalse(any(tool["name"].startswith("eng_sk_project_") for tool in denied[1]["result"]["tools"]))
        self.assertIn("error", denied[2])

    def test_pair_publication_merges_siblings_and_recovers_a_retry(self):
        self.refresh()
        before = graph.selection(self.store)
        def accept(path, previous):
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE roadmap_item(id TEXT PRIMARY KEY)")
            return dict(rows=0)

        self.write("pkg/commands.py", "def parse():\n    return 'changed'\n")
        self.refresh("inventory-change")
        selected = graph.publish(self.store, member="roadmap", expected=before, update_id=digest("roadmap"), prepare=accept)
        pinned = graph.selection(self.store)
        self.assertEqual(pinned["members"]["inventory"]["digest"], self.refresh("again")["digest"])
        self.assertEqual(set(graph.pair(self.store, pinned, graph.owner_scope(self.store)[2])), set(graph.MEMBERS))
        retry = graph.publish(self.store, member="roadmap", expected=before, update_id=digest("roadmap"),
                              prepare=lambda *_: self.fail("retry repeated publication"))
        self.assertEqual(retry, selected)
        earlier = graph.selection(self.store)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            graph.publish(self.store, member="inventory", expected=earlier, update_id=digest("interrupted"),
                          prepare=lambda *_: (_ for _ in ()).throw(RuntimeError("interrupted")))
        self.assertEqual(graph.selection(self.store), earlier)

    def test_source_pinned_alias_call_and_shadowed_receiver_are_distinct(self):
        self.write("pkg/shadowed.py", "from . import commands as catalogue\n"
                   "def run():\n    catalogue.parse()\n    catalogue = object()\n")
        self.git("add", "pkg/shadowed.py")
        self.refresh()
        def symbol(path):
            rows = inventory.read(self.store, mode="records", path=path, kind="code_symbol")["records"]
            return rows[0]["reference"]["id"]
        direct = inventory.impact(self.store, ident=symbol("pkg/cli.py"), direction="forward")
        call, = [row for row in direct["edges"] if row["relation"] == "calls"]
        self.assertEqual(call["evidence"][0]["basis"], "explicit_binding")
        target = inventory.read(self.store, mode="record", ident=call["target"]["id"])
        self.assertEqual(target["records"][0]["path"], "pkg/commands.py")
        shadowed = inventory.impact(self.store, ident=symbol("pkg/shadowed.py"), direction="forward", candidates=True)
        self.assertFalse(any(row["relation"] == "calls" for row in shadowed["edges"]))
        self.assertTrue(any(row["disposition"] == "unresolved" for row in shadowed["edges"]))

    def test_high_degree_diamond_cycle_and_cursor_budget_preserve_alternate_edges(self):
        names = [f"leaf{number:03d}" for number in range(510)]
        self.write("pkg/start.py", "".join(f"from . import {name}\n" for name in names))
        self.write("pkg/end.py", "from . import start\n")
        for name in names:
            self.write(f"pkg/{name}.py", "from . import end\n")
        self.git("add", "pkg")
        self.refresh()
        start = self.source("pkg/start.py")["id"]
        request = dict(ident=start, direction="forward", relations=["imports"], depth=4, limit=200, work=234)
        edges, found = {}, set()
        pages = 0
        while request:
            view = inventory.impact(self.store, **request)
            self.assertLessEqual(len(view["edges"]), 200)
            self.assertLessEqual(view["coverage"]["edge_queries"], 234)
            for edge in view["edges"]:
                key = edge["reference"]["id"]
                self.assertNotIn(key, edges)
                edges[key] = edge
            for node in view["nodes"]:
                self.assertNotIn(node["reference"]["id"], found)
                found.add(node["reference"]["id"])
            pages += 1
            if not view["has_more"]:
                break
            request = dict(view["next"]["arguments"])
            request["ident"] = request.pop("id")
        self.assertGreater(pages, 3)
        self.assertEqual(len(edges), 1021)
        self.assertEqual(len(found), 511)

    def test_publication_recovers_after_member_install_and_scope_pair_mismatch(self):
        def prepare(path, previous):
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE roadmap_item(id TEXT PRIMARY KEY)")
            return dict(rows=0)

        self.refresh()
        old = graph.selection(self.store)
        identifier = digest("lost-ack")
        with patch.object(graph, "save", side_effect=OSError("interrupted selection")):
            with self.assertRaisesRegex(OSError, "interrupted selection"):
                graph.publish(self.store, member="roadmap", expected=old, update_id=identifier, prepare=prepare)
        self.assertEqual(graph.selection(self.store), old)
        graph.publish(self.store, member="roadmap", expected=old, update_id=identifier, prepare=prepare)
        paired = graph.selection(self.store)
        self.scope(exclude=["hidden", "pkg/commands.py"])
        self.refresh("new-scope")
        changed = graph.selection(self.store)
        self.assertEqual(changed["compatible"], paired["compatible"])
        with self.assertRaisesRegex(ValueError, "compatible pair unavailable"):
            graph.pair(self.store, changed, graph.owner_scope(self.store)[2])
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")

    def test_paged_record_and_traversal_handles_expire_without_hiding_direct_reads(self):
        self.refresh()
        view = inventory.read(self.store, mode="records", limit=1)
        arguments = dict(view["next"]["arguments"])
        query_id = arguments.pop("id", None)
        with patch.object(inventory.time, "time", return_value=inventory.time.time() + inventory.CURSOR_TTL):
            with self.assertRaisesRegex(ValueError, "expired or scope changed"):
                inventory.read(self.store, ident=query_id, **arguments)
            self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")

    def test_generic_database_discovery_and_replacement_exclude_graph_members_and_aliases(self):
        with patch.dict(sys.modules):
            sys.path.insert(0, str(ROOT / "kb"))
            try:
                from one_database import readable_database, require_only
                from project_catalog import discovery
                from mcp_catalog import catalog_metadata
            finally:
                sys.path.pop(0)
            folder = self.project / "kb"
            folder.mkdir()
            tracked = folder / "project-inventory.sqlite3"
            sidecar = folder / "project-inventory.sqlite3-wal"
            alias = folder / "alias.sqlite3"
            with closing(sqlite3.connect(tracked)) as db:
                db.execute("CREATE TABLE test(id INTEGER)")
            sidecar.write_bytes(b"fixture")
            alias.symlink_to(tracked)
            self.assertEqual(list(discovery(self.project, {})), [])
            config = self.write("catalog.json", json.dumps({"manual": "kb/alias.sqlite3"}))
            _, paths, *_ = catalog_metadata(config, project=self.project)
            self.assertNotIn("manual", paths)
            with self.assertRaisesRegex(sqlite3.OperationalError, "dedicated reader"):
                with readable_database(alias):
                    self.fail("generic reader admitted graph alias")
            with self.assertRaisesRegex(ValueError, "dedicated writer"):
                require_only(tracked)

    def test_incremental_edges_equal_independent_rebuild_after_changed_target(self):
        self.refresh()
        self.write("pkg/commands.py", "def renamed():\n    return 'production'\n")
        changed = self.refresh("new-declaration")
        self.assertEqual(changed["details"]["reused_structured_extractions"], 2)

        def rows(store):
            with graph.open_member(store, graph.selection(store), "inventory") as db:
                return ([tuple(row) for row in db.execute("SELECT id,revision FROM graph_records ORDER BY id")],
                        [tuple(row) for row in db.execute("SELECT id,body FROM graph_edges ORDER BY id")])

        incremental = rows(self.store)
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "rebuild-state")):
            independent = Store(self.project, session="graph")
            private(independent.base)
            old_scope = self.store.base / "project-graph-policy.json"
            save(independent.base / "project-graph-policy.json", old_scope.read_bytes())
            inventory.refresh(independent, digest("reference-build"))
            self.assertEqual(incremental, rows(independent))

    def test_ineligible_snapshot_binding_preserves_native_read(self):
        self.scope(bootstrap={"path": "/unavailable.db"})
        self.refresh()
        coverage = inventory.read(self.store, mode="coverage")
        self.assertGreaterEqual(coverage["coverage"]["parsed"], 2)
        self.assertEqual(coverage["bootstrap"]["status"], "unavailable")
