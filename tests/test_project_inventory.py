"""Checked source scope, project inventory readers and immutable publication."""

from base64 import b64decode
from collections import Counter
from contextlib import closing
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, interface, project_graph as graph, project_inventory as inventory, project_roadmap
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

    def test_confirmed_scope_setup_discovers_more_than_a_fixed_source_count(self):
        config = self.store.base / "project-graph-policy.json"
        config.unlink()
        for number in range(82):
            self.write(f"docs/entry-{number:03d}.md", f"# Admitted {number}\n")
        self.write("docs/withheld.md", "# Private from this reader\n")
        self.write("tmp/ungranted.md", "# No private grant\n")
        self.write("docs/untracked.md", "# Working scratch\n")
        self.git("add", "--", *(f"docs/entry-{number:03d}.md" for number in range(82)),
                 "docs/withheld.md", "tmp/ungranted.md")
        decision = dict(action="project_graph_scope", event_id="whole-fixture", expected_scope_digest=None,
                        exclude=["hidden", "docs/withheld.md"])
        with patch("sys.stdin", io.StringIO(json.dumps(decision))), patch.object(cli, "confirm_owner") as confirm:
            reply = cli.invoke(self.store, SimpleNamespace(action="decide"))
        confirm.assert_called_once_with(decision)
        self.assertEqual(reply["project_graph_scope"]["status"], "CONFIGURED")
        self.assertEqual(graph._json(config)["include"], ["."])
        self.assertEqual(graph._json(config)["exclude"], decision["exclude"])
        self.refresh()
        initial = inventory.read(self.store)
        self.assertEqual(initial["coverage_scope"]["selection"], "all_eligible_tracked")
        self.assertEqual(initial["coverage_scope"]["visible_records"], 85)
        self.write("docs/new-tracked.md", "# New source\n")
        self.git("add", "docs/new-tracked.md")
        self.refresh("discover added tracked source")
        updated = self.mcp(dict(mode="coverage", limit=1))[2]["result"]["structuredContent"]
        cli_updated = json.loads(self.invoke("project-inventory", "--mode", "coverage", "--limit", "1"))
        self.assertEqual(updated["coverage_scope"], cli_updated["coverage_scope"])
        self.assertEqual(updated["coverage_scope"]["visible_records"], 86)
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/new-tracked.md")["status"], "FOUND")
        for path in ("docs/withheld.md", "tmp/ungranted.md", "docs/untracked.md", ".env"):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                inventory.read(self.store, mode="source", path=path)

    def test_scope_expansion_preserves_prior_policy_bytes_and_explicit_exclusions(self):
        self.scope(include=["pkg"], exclude=["hidden", "docs/README.md"])
        config = self.store.base / "project-graph-policy.json"
        before = config.read_bytes()
        with self.assertRaisesRegex(ValueError, "policy changed"):
            graph.configure_all_tracked(self.store, expected="a" * 64)
        with self.assertRaisesRegex(ValueError, "current explicit graph exclusions"):
            graph.configure_all_tracked(self.store, expected=digest(before), exclude=[])
        self.assertEqual(config.read_bytes(), before)
        receipt = graph.configure_all_tracked(self.store, expected=digest(before))
        self.assertEqual(receipt["status"], "CONFIGURED")
        self.assertEqual(graph._json(config)["exclude"], ["hidden", "docs/README.md"])
        recovery = graph.root(self.store) / "owner-policy-history" / (digest(before) + ".json")
        self.assertEqual(recovery.read_bytes(), before)
        self.assertEqual(graph.configure_all_tracked(self.store, expected=receipt["policy_sha256"])["status"], "UNCHANGED")

    def test_large_admitted_source_has_exact_paged_bytes_and_stale_continuation(self):
        path = self.project / "docs/large.bin"
        data = bytes(range(251)) * ((1_048_576 // 251) + 1)
        path.write_bytes(data)
        self.git("add", "docs/large.bin")
        self.refresh()
        large, = inventory.read(self.store, mode="records", path="docs/large.bin", kind="source_file")["records"]
        self.assertEqual((large["status"], large["source_sha256"], large["source_bytes"]), ("metadata_only", digest(data), len(data)))
        first = self.mcp(large["source_lookup"]["arguments"])[2]["result"]["structuredContent"]
        self.assertEqual(b64decode(first["data"]), data[:8192])
        self.assertEqual(first["total_bytes"], len(data))
        following = first["next"]["arguments"]
        second = interface.call(self.store, "project-inventory", following)
        self.assertEqual(b64decode(second["data"]), data[8192:16384])
        scope, _, _ = graph.owner_scope(self.store)
        tail = graph.source_page(self.store, scope, "docs/large.bin", offset=len(data)-15, maximum=15)
        self.assertEqual((tail["data"], tail["digest"]), (data[-15:], digest(data)))
        previous = path.stat()
        with path.open("r+b") as stream:
            stream.write(b"changed")
        os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "revision changed during continuation"):
            interface.call(self.store, "project-inventory", second["next"]["arguments"])
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")

    def test_large_jsonl_and_delimited_sources_return_counts_without_copying_values(self):
        name = "docs/example.jsonl"
        line = '{"sample":"invented field value", "payload":"' + ("x" * 1024) + '"}\n'
        self.write(name, (line * 1100) + "{broken}\n\n" + line)
        self.write("docs/table.tsv", 'name\tvalue\n"two\nlines"\t3\n')
        self.write("docs/large-document.md", "# Before\n\n" + ("line\n" * 215_000) + "\n# After\n")
        self.git("add", name, "docs/table.tsv", "docs/large-document.md")
        self.refresh()
        entries = self.mcp(dict(mode="records", path=name))[2]["result"]["structuredContent"]["records"]
        self.assertNotIn("invented field value", json.dumps(entries))
        summary = next(row["declaration"] for row in entries if "declaration" in row)
        self.assertEqual(summary["counts"], dict(valid_values=1101, invalid_values=1, blank_lines=1, physical_lines=1103))
        self.assertGreater(summary["location"]["end_byte"], 1_048_576)
        self.assertEqual(next(row["gap"]["location"]["start_line"] for row in entries
                              if isinstance(row.get("gap"), dict)), 1101)
        counts = inventory.read(self.store, mode="records", path="docs/table.tsv", kind="parsed_declaration")["records"][0]
        self.assertEqual(counts["declaration"]["counts"], dict(valid_rows=2, min_columns=2, max_columns=2,
                                           unclassified_physical_lines=0, physical_lines=3))
        md = inventory.read(self.store, mode="records", path="docs/large-document.md", kind="parsed_declaration")["records"]
        self.assertTrue(any(row["declaration"].get("anchor") == "after" for row in md))
        source = inventory.read(self.store, mode="source", path=name)
        self.assertIn("invented field value", b64decode(source["data"]).decode())

    def test_large_requested_page_continues_inventory_and_coherence(self):
        missing = [f"[Dependency {i}](./missing-{i}.md)" for i in range(25)]
        self.write("docs/README.md", "# Project\n\n" + "\n".join(missing) + "\n")
        self.git("add", "docs/README.md")
        self.refresh()
        requested = 10 ** 30
        listed = inventory.read(self.store, mode="records", kind="source_file", limit=requested)
        self.assertIn("docs/README.md", [row["path"] for row in listed["records"]])
        page = inventory.read(self.store, mode="coherence", path="docs/README.md", limit=requested)
        terminal = json.loads(self.invoke("project-inventory", "--mode", "coherence", "--path", "docs/README.md",
                                         "--limit", str(requested)))
        received = self.mcp(dict(mode="coherence", path="docs/README.md", limit=requested))[-1]["result"]["structuredContent"]
        self.assertEqual(received, terminal)
        self.assertGreater(page["coverage"]["checked"], 16)
        found = page["coverage"]["checked"]
        while page["has_more"]:
            page = inventory.read(self.store, mode="coherence", path="docs/README.md", limit=requested,
                                  after=page["next"]["arguments"]["after"])
            found += page["coverage"]["checked"]
        self.assertEqual(found, 25)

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

    def test_named_private_source_is_readable_via_cli_and_action_mcp(self):
        path = "tmp/plan.md"
        self.write(path, "# Named plan\n")
        self.write("tmp/sibling.md", "# Unnamed private input\n")
        self.write("docs/untracked.md", "# Untracked outside private roots\n")
        self.write("docs/other.md", "# Outside include\n")
        self.git("add", "tmp/sibling.md", "docs/other.md")
        self.scope(include=["pkg", "docs/README.md", path], private_sources=[path])
        receipt = json.loads(self.invoke("project-inventory-refresh", digest("named private plan")))
        self.assertEqual(receipt["details"]["source_count"], 4)
        arguments = dict(mode="source", path=path)
        delivery = self.mcp(arguments)[2]["result"]["structuredContent"]
        direct = json.loads(self.invoke("project-inventory", "--mode", "source", "--path", path))
        self.assertEqual(delivery, direct)
        self.assertEqual(direct["record"]["source_sha256"], digest((self.project / path).read_bytes()))
        self.assertEqual(direct["freshness"], "source_digest_checked")
        coverage = inventory.read(self.store, mode="coverage")
        self.assertNotIn("sibling.md", json.dumps(coverage))
        self.assertNotIn("untracked.md", json.dumps(coverage))
        self.assertNotIn("roadmap", graph.selection(self.store)["members"])

        with graph.open_member(self.store, graph.selection(self.store), "inventory") as db:
            row = db.execute("SELECT value FROM inventory_metadata WHERE key='source-census'").fetchone()
            census = json.loads(row[0])
        tracked = set(self.git("ls-files").splitlines())
        self.assertEqual(census["version"], 1)
        self.assertEqual({row["path"] for row in census["records"] if "path" in row}, tracked - {".env"} | {path})
        entries = {row["path"]: row for row in census["records"] if "path" in row}
        self.assertEqual(entries["hidden/secret.txt"]["disposition"], "outside-owner-scope")
        self.assertEqual(entries["hidden/secret.txt"]["reason"], "explicit-owner-exclusion")
        self.assertEqual(entries["docs/other.md"]["reason"], "no-owner-include")
        self.assertEqual(entries["tmp/sibling.md"]["reason"], "requires-exact-private-grant")
        self.assertEqual(entries["tmp/sibling.md"]["responsible_owner"], "project-data-owner")
        self.assertEqual(entries[path]["origin"], "explicit-private")
        self.assertEqual(entries[path]["authorization"], "exact-private-grant")
        self.assertEqual(entries[path]["parser_family"], "markdown")
        self.assertEqual(entries[path]["expected_operation"], "source-coverage-and-records")
        protected, = (row for row in census["records"] if row["disposition"] == "protected")
        self.assertEqual(protected, {"id": digest(b".env"), "disposition": "protected"})
        self.assertNotIn("outside-owner-scope", json.dumps(coverage))
        self.assertNotIn("docs/other.md", json.dumps(coverage))

    def test_private_grant_withdrawal_blocks_saved_source_and_keeps_sibling(self):
        path = "tmp/plan.md"
        self.write(path, "# Named plan\n")
        self.scope(private_sources=[path])
        self.refresh()
        old_id = self.source(path)["id"]
        self.scope(private_sources=[])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            inventory.read(self.store, mode="source", path=path)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            inventory.read(self.store, mode="record", ident=old_id)
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")
        self.assertNotIn(path, json.dumps(inventory.read(self.store, mode="coverage")))
        self.assertEqual(self.refresh("removed grant")["status"], "PUBLISHED")
        self.assertFalse(inventory.read(self.store, mode="records", ident=old_id)["records"])

    def test_private_input_does_not_follow_links_or_override_exclusions(self):
        path = "tmp/plan.md"
        private = self.write(path, "# Named plan\n")
        private.unlink()
        private.hardlink_to(self.project / "hidden/secret.txt")
        self.scope(private_sources=[path])
        self.refresh()
        self.assertEqual(inventory.read(self.store, mode="coverage", path=path)["coverage"], {"unreadable": 1})
        with self.assertRaisesRegex(ValueError, "one name"):
            inventory.read(self.store, mode="source", path=path)
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")
        baseline = graph.selection(self.store)
        self.scope(private_sources=[path], exclude=["hidden", path])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            inventory.read(self.store, mode="source", path=path)
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")
        for kwargs in (dict(private_sources=["tmp/.env"]), dict(private_sources=["docs/untracked.md"])):
            with self.subTest(kwargs=kwargs):
                self.scope(**kwargs)
                with self.assertRaisesRegex(ValueError, "invalid graph private source scope"):
                    self.refresh("bad scope")
                self.assertEqual(graph.selection(self.store), baseline)
        self.scope(private_sources=[])
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")

    def test_manual_refresh_rejects_late_source_change_even_at_same_stamp(self):
        original = self.refresh()
        previous = graph.selection(self.store)
        changed = self.write("pkg/commands.py", "def parse():\n    return 'second'\n")
        synchronize = inventory._sync

        def change_during_sync(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            stamp = changed.stat()
            changed.write_text("def parse():\n    return 'latest'\n")
            os.utime(changed, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            return result

        with patch.object(inventory, "_sync", side_effect=change_during_sync):
            with self.assertRaisesRegex(ValueError, "source or producer change interrupted"):
                self.refresh("revision")
        self.assertEqual(graph.selection(self.store), previous)
        self.assertEqual(inventory.read(self.store, mode="source", path="docs/README.md")["status"], "FOUND")
        with graph.open_member(self.store, previous, "inventory") as db:
            expected = db.execute("SELECT digest FROM graph_records WHERE path=? AND kind='source_file'",
                                  ("pkg/commands.py",)).fetchone()[0]
        self.assertNotEqual(digest(changed.read_bytes()), expected)
        result = self.refresh("revision")
        self.assertEqual(result["generation"], original["generation"] + 1)
        self.assertEqual(result, self.refresh("revision"))
        self.assertEqual(self.source("pkg/commands.py")["digest"], digest(changed.read_bytes()))

    def test_source_dispositions_distinguish_metadata_size_and_partial_python(self):
        self.write("docs/unknown.bin", "raw unparsed source")
        large = self.write("docs/oversized.txt", "")
        with large.open("wb") as stream:
            stream.truncate(1_048_577)
        self.git("add", "docs/unknown.bin", "docs/oversized.txt")
        extractor = inventory.project_extract.extract

        def partial_source(name, raw):
            if name == "pkg/commands.py":
                raise RuntimeError("structured extraction interrupted")
            return extractor(name, raw)

        with patch.object(inventory.project_extract, "extract", side_effect=partial_source):
            self.refresh()
        def coverage(path):
            rows = inventory.read(self.store, mode="coverage", path=path)["records"]
            return rows[0]
        self.assertEqual(coverage("docs/unknown.bin")["status"], "metadata_only")
        self.assertEqual(coverage("docs/oversized.txt")["status"], "metadata_only")
        partial = coverage("pkg/commands.py")
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["native_status"], "parsed")
        self.assertEqual(partial["structured_status"], "failed")
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/commands.py")["status"], "FOUND")
        self.assertEqual(coverage("docs/README.md")["status"], "parsed")
        with graph.open_member(self.store, graph.selection(self.store), "inventory") as db:
            raw = db.execute("SELECT value FROM inventory_metadata WHERE key='source-census'").fetchone()[0]
        entries = {row["path"]: row for row in json.loads(raw)["records"] if "path" in row}
        binary = entries["docs/unknown.bin"]
        self.assertTrue(binary["possible_binary_format"])
        self.assertEqual(binary["reason"], "no content extractor in this inventory version")
        self.assertEqual(binary["expected_operation"], "exact-source-and-metadata")
        self.assertEqual(binary["responsible_owner"], "project-extraction-owner")
        self.assertEqual(entries["docs/oversized.txt"]["reason"], "no content extractor in this inventory version")
        self.assertEqual(entries["docs/oversized.txt"]["responsible_owner"], "project-extraction-owner")

    def test_dependency_only_change_invalidates_cached_extraction(self):
        self.refresh()
        prior = graph.selection(self.store)
        original_version = inventory.version

        def different_grammar(name):
            return "changed-for-fixture" if name == "tree-sitter-typescript" else original_version(name)

        with patch.object(inventory, "version", side_effect=different_grammar):
            receipt = self.refresh("dependency-only")
            self.assertEqual(receipt["details"]["reused_structured_extractions"], 0)
            self.assertEqual(receipt["details"]["reused_native_resolutions"], 0)
            self.assertEqual(self.refresh("dependency-check")["status"], "UNCHANGED")
        self.assertEqual(receipt["generation"], prior["generation"] + 1)
        with graph.open_member(self.store, graph.selection(self.store), "inventory") as db:
            pin = db.execute("SELECT value FROM inventory_metadata WHERE key='producer-identity'").fetchone()[0]
        self.assertEqual(json.loads(pin)["distributions"]["tree-sitter-typescript"], "changed-for-fixture")

    def test_manual_refresh_rejects_producer_change_during_staging(self):
        self.refresh()
        previous = graph.selection(self.store)
        self.write("docs/README.md", "# Revised\n")
        current_identity = inventory._producer_identity
        changed = False
        synchronize = inventory._sync

        def changed_identity():
            identity = current_identity()
            if changed:
                identity["distributions"]["tree-sitter-typescript"] = "changed-for-fixture"
            return identity

        def change_during_sync(*args, **kwargs):
            nonlocal changed
            result = synchronize(*args, **kwargs)
            changed = True
            return result

        with patch.object(inventory, "_sync", side_effect=change_during_sync), \
                patch.object(inventory, "_producer_identity", side_effect=changed_identity):
            with self.assertRaisesRegex(ValueError, "source or producer change interrupted"):
                self.refresh("producer race")
        self.assertEqual(graph.selection(self.store), previous)
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/cli.py")["status"], "FOUND")
        self.assertEqual(self.refresh("producer race")["status"], "PUBLISHED")

    def test_cached_native_resolution_rechecks_changed_target_only(self):
        self.write("pkg/unrelated.py", "def independent():\n    return None\n")
        self.git("add", "pkg/unrelated.py")
        self.refresh()
        def resolved_calls():
            caller = inventory.read(self.store, mode="records", path="pkg/cli.py", kind="code_symbol")["records"][0]
            impact = inventory.impact(self.store, ident=caller["reference"]["id"], direction="forward", candidates=True)
            return [edge for edge in impact["edges"] if edge["relation"] == "calls"]
        first, = resolved_calls()
        self.write("pkg/commands.py", "def parse():\n    return 'new return value'\n")
        self.assertEqual(self.refresh("changed exact target")["details"]["reused_native_resolutions"], 2)
        revised, = resolved_calls()
        self.assertNotEqual(first["target"]["revision"], revised["target"]["revision"])
        self.assertEqual(first["target"]["id"], revised["target"]["id"])
        self.write("pkg/commands.py", "def replacement():\n    return 'new name'\n")
        receipt = self.refresh("removed target")
        self.assertEqual(receipt["details"]["reused_native_symbols"], 2)
        self.assertEqual(receipt["details"]["reused_native_resolutions"], 1)
        self.assertEqual(resolved_calls(), [])
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/unrelated.py")["status"], "FOUND")
        self.write("pkg/commands.py", "def parse():\n    return 'production'\n")
        self.assertEqual(self.refresh("restored target")["details"]["reused_native_resolutions"], 1)
        self.assertEqual(len(resolved_calls()), 1)

    def test_pair_publication_merges_siblings_and_recovers_a_retry(self):
        self.refresh()
        before = graph.selection(self.store)
        def accept(path, previous):
            with closing(sqlite3.connect(path)) as db:
                db.executescript(project_roadmap.SCHEMA.read_text(encoding="utf-8"))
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

    def test_nested_callbacks_keep_their_lexical_owners_in_both_readers(self):
        from harness import software_inventory
        path = "pkg/callbacks.py"
        self.write(path, "from . import commands\n"
                   "def first():\n    def run(): return commands.parse()\n    return run()\n"
                   "class Second:\n    async def check(self):\n        if self.ready:\n"
                   "            async def run(): return commands.parse()\n            return await run()\n")
        self.git("add", path)
        self.refresh()
        callers = {"pkg.callbacks.first.run", "pkg.callbacks.Second.check.run"}
        symbols = inventory.read(self.store, mode="records", path=path, kind="code_symbol")["records"]
        ids = {row["reference"]["id"]: row["title"] for row in symbols}
        self.assertTrue(callers.issubset(ids.values()))
        target, = inventory.read(self.store, mode="records", path="pkg/commands.py", kind="code_symbol")["records"]
        impact = inventory.impact(self.store, ident=target["reference"]["id"], relations=["calls"], depth=1)
        self.assertEqual({ids[e["source"]["id"]] for e in impact["edges"] if e["source"]["id"] in ids}, callers)
        review = software_inventory.read(self.store, dict(files=[path, "pkg/commands.py"], symbol="pkg.commands.parse"))
        self.assertTrue(callers.issubset(review["symbols"]))
        self.assertTrue({"pkg.callbacks.first", "pkg.callbacks.Second.check"}.issubset(review["affected"]))

    def test_lexical_receiver_and_encoded_call_sites_distinguish_scopes(self):
        source = ("# coding: latin-1\r\nfrom . import commands as catalogue\r\n"
                  "def valid_global():\r\n    'é'; catalogue.parse(); catalogue.parse()\r\n"
                  "def valid_local():\r\n    from . import commands as direct\r\n    return direct.parse()\r\n"
                  "def before_local_import():\r\n    direct.parse()\r\n    from . import commands as direct\r\n"
                  "def hook(flag):\r\n    if flag:\r\n        from . import commands as direct\r\n"
                  "        if direct.parse(): return True\r\n    else: direct.parse()\r\n    direct.parse()\r\n"
                  "def opposite(flag):\r\n    if flag: from . import commands as direct\r\n"
                  "    else: direct.parse()\r\n"
                  "def merged(flag):\r\n    if flag: from . import commands as direct\r\n    direct.parse()\r\n"
                  "def valid_comprehension_outer():\r\n    [catalogue.parse() for catalogue in []]\r\n"
                  "    return catalogue.parse()\r\n"
                  "def unrelated(catalogue):\r\n    return catalogue.parse()\r\n"
                  "def caught():\r\n    try: raise ValueError\r\n    except ValueError as catalogue: catalogue.parse()\r\n"
                  "def captured(value):\r\n    match value:\r\n        case {'name': _, **catalogue}: catalogue.parse()\r\n"
                  "def attached():\r\n    return (lambda catalogue: catalogue.parse())(object())\r\n").encode("latin-1")
        path = self.project / "pkg/lexical.py"
        path.write_bytes(source)
        self.git("add", "pkg/lexical.py")
        self.refresh()
        rows = inventory.read(self.store, mode="records", path="pkg/lexical.py", kind="code_symbol")["records"]
        located = {row["title"].split(".")[-1]: row["reference"]["id"] for row in rows}
        expected = {"valid_global": 2, "valid_local": 1, "valid_comprehension_outer": 1,
                    "hook": 1, "opposite": 0, "merged": 0, "before_local_import": 0, "unrelated": 0, "caught": 0, "captured": 0, "attached": 0}
        from harness import software_inventory
        review = software_inventory.read(self.store, dict(
            files=["pkg/commands.py", "pkg/lexical.py"], symbol="pkg.commands.parse"))
        direct = Counter(e["source"].split(".")[-1] for e in review["edges"]
                         if e["target"] == "pkg.commands.parse" and e["relation"] in ("return call", "call"))
        self.assertEqual(direct, Counter(expected))
        self.assertTrue(any(row.get("reason") == "no preceding import binds this receiver"
                            for row in review["unknown"]))
        for caller, count in expected.items():
            with self.subTest(caller=caller):
                result = inventory.impact(self.store, ident=located[caller], direction="forward")
                calls = [edge for edge in result["edges"] if edge["relation"] == "calls"]
                self.assertEqual(len(calls), count)
                for row in calls:
                    position = row["evidence"][0]["location"]
                    call = source[position["start_byte"]:position["end_byte"]]
                    self.assertIn(call, (b"catalogue.parse()", b"direct.parse()"))
                if not count:
                    candidates = inventory.impact(self.store, ident=located[caller], direction="forward", candidates=True)
                    self.assertTrue(any(row["disposition"] == "unresolved" for row in candidates["edges"]))
        observed = subprocess.run([sys.executable, "-B", "-c", "from pkg.lexical import before_local_import; before_local_import()"],
                                  cwd=self.project, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(observed.returncode, 0)
        self.assertIn("UnboundLocalError", observed.stderr)
        target, = inventory.read(self.store, mode="records", path="pkg/commands.py", kind="code_symbol")["records"]
        reverse = inventory.impact(self.store, ident=target["reference"]["id"], direction="reverse", relations=["calls"])
        from_fixture = [row for row in reverse["edges"] if row["source"]["id"] in located.values()]
        self.assertEqual(Counter(row["source"]["id"] for row in from_fixture),
                         {located[name]: count for name, count in expected.items() if count})

    def test_exact_lookup_cannot_follow_a_revised_current_source(self):
        self.refresh()
        row, = inventory.read(self.store, mode="records", path="pkg/cli.py", kind="source_file")["records"]
        original = (self.project / "pkg/cli.py").read_bytes()
        lookup = row["source_lookup"]["arguments"]
        tool = self.mcp(lookup)[2]["result"]["structuredContent"]
        loaded = json.loads(self.invoke("project-inventory", "--mode", "source", "--id", lookup["id"],
                                        "--expected-revision", lookup["expected_revision"],
                                        "--expected-digest", lookup["expected_digest"]))
        self.assertEqual(tool, loaded)
        self.assertEqual(b64decode(tool["data"]), original)
        revised = self.write("pkg/cli.py", original.decode() + "# changed content\n")
        self.refresh("changed source")
        refused = self.mcp(lookup)[2]
        self.assertTrue("error" in refused or refused.get("result", {}).get("isError"), refused)
        self.assertIn("exact source revision unavailable", json.dumps(refused))
        current = json.loads(self.invoke("project-inventory", "--mode", "source", "--path", "pkg/cli.py"))
        self.assertEqual(b64decode(current["data"]), revised.read_bytes())

    def test_document_edge_needs_current_unique_fragment_and_visible_endpoints(self):
        index = "docs/README.md"
        self.write(index, "[Valid](valid.md#run)\n[Missing](valid.md#missing)\n"
                   "[Ambiguous](ambiguous.md#run)\n[Other](sibling.md#keep)\n")
        self.write("docs/valid.md", "## Run\n")
        self.write("docs/ambiguous.md", "## Run\n## Run\n")
        self.write("docs/sibling.md", "## Keep\n")
        self.git("add", "docs")
        self.refresh()
        result = self.mcp(dict(mode="coherence", path=index))[2]["result"]["structuredContent"]
        self.assertEqual([row["result"] for row in result["findings"]], ["UNKNOWN", "UNKNOWN"])
        self.assertEqual({row["expansion"]["next"]["arguments"]["path"] for row in result["links"]},
                         {"docs/valid.md", "docs/sibling.md"})
        manifest = graph.selection(self.store)
        with graph.open_member(self.store, manifest, "inventory") as db:
            edges = [json.loads(body) for body, in db.execute("SELECT body FROM graph_edges WHERE relation='documents'")]
        by_fragment = {row["evidence"][0]["conditions"]["producer_metadata"]["target"] + "#" +
                       row["evidence"][0]["conditions"]["producer_metadata"]["fragment"]: row for row in edges}
        for key in ("docs/valid.md#missing", "docs/ambiguous.md#run"):
            self.assertEqual(by_fragment[key]["disposition"], "unresolved")
        identifier = by_fragment["docs/valid.md#run"]["reference"]["id"]
        self.write("docs/valid.md", "## Changed\n")
        stale = json.loads(self.invoke("project-inventory", "--mode", "edge", "--id", identifier))["records"][0]
        self.assertEqual((stale["disposition"], stale["freshness"]), ("unresolved", "FAIL"))
        self.scope(exclude=["hidden", "docs/valid.md", "docs/ambiguous.md"])
        result = self.mcp(dict(mode="coherence", path=index))[2]["result"]["structuredContent"]
        self.assertEqual(len(result["links"]), 1)
        self.assertEqual(result["findings"], [])
        self.assertNotIn("valid.md", json.dumps(result))
        self.assertNotIn("ambiguous.md", json.dumps(result))

    def test_command_navigation_checks_the_actual_plan_declarations(self):
        expected = {"command-skill": "skills/engineering-discussion/SKILL.md",
                    "command-code": "harness/planning.py", "command-test": "tests/test_planning.py",
                    "command-instruction": "docs/harness.md"}
        for name in ("contracts/engineering-commands.json", *expected.values()):
            target = self.project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        self.git("add", "contracts", "skills", "harness", "tests", "docs/harness.md")
        self.refresh()
        arguments = dict(mode="coherence", command="plan")
        tool = self.mcp(arguments)[2]["result"]["structuredContent"]
        direct = json.loads(self.invoke("project-inventory", "--mode", "coherence", "--command", "plan"))
        self.assertEqual(tool, direct)
        self.assertEqual({row["relation"]: row["expansion"]["next"]["arguments"]["path"]
                          for row in tool["links"]}, expected)
        self.assertTrue(all(row["source"]["kind"] == "parsed_declaration" for row in tool["links"]))
        guide = next(row for row in tool["links"] if row["relation"] == "command-instruction")
        self.assertEqual(guide["expansion"]["reference"]["kind"], "parsed_declaration")
        self.write("docs/harness.md", "## Superseded heading\n")
        changed = self.mcp(arguments)[2]["result"]["structuredContent"]
        self.assertEqual({row["relation"] for row in changed["links"]}, expected.keys() - {"command-instruction"})
        self.assertEqual([row["code"] for row in changed["findings"]], ["stale-reference"])

    def test_high_degree_diamond_cycle_and_cursor_budget_preserve_alternate_edges(self):
        names = [f"leaf{number:03d}" for number in range(510)]
        self.write("pkg/start.py", "".join(f"from . import {name}\n" for name in names))
        self.write("pkg/end.py", "from . import start\n")
        for name in names:
            self.write(f"pkg/{name}.py", "from . import end\n")
        self.git("add", "pkg")
        self.refresh()
        start = self.source("pkg/start.py")["id"]
        for bound in (199, 200, 201):
            with self.subTest(nodes=bound):
                view = inventory.impact(self.store, ident=start, direction="forward", relations=["imports"],
                                        nodes=bound, limit=900, work=900, reply_bytes=2_000_000)
                self.assertEqual((view["limit_reason"], len(view["nodes"])), ("node-page", bound))
        for bound in (499, 500, 501):
            with self.subTest(edges=bound):
                view = inventory.impact(self.store, ident=start, direction="forward", relations=["imports"],
                                        limit=bound, work=2_000, reply_bytes=2_000_000, milliseconds=8_000)
                self.assertEqual((view["limit_reason"], len(view["edges"])), ("edge-page", bound))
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

    def test_investigation_reads_impact_continuations_and_distinguishes_a_missing_page(self):
        from harness import knowledge_retrieval as retrieval

        self.refresh()
        def investigate(request, **options):
            row = dict(revision="case", scope=dict(knowledge=dict(graph=request)))
            return retrieval.investigate(self.store, row, **options)["graph"]

        request = dict(tool="eng_sk_project_impact", arguments=dict(
            id=self.source("pkg/commands.py")["id"], direction="reverse", relations=["imports"], limit=1))
        self.assertEqual(investigate(dict(request, tool="eng_sk_project_inventory_refresh"))["status"],
                         "invalid graph lookup")
        first = investigate(request)
        self.assertEqual(first["status"], "FOUND")
        self.assertTrue(first["has_more"])
        second = investigate(first["next"])
        self.assertEqual(second["snapshot"], first["snapshot"])
        callers = {edge["source"]["id"] for page in (first, second) for edge in page["edges"]}
        self.assertEqual(callers, {self.source("pkg/cli.py")["id"]})
        self.write("pkg/commands.py", "# changed input\n")
        stale = investigate(first["next"])
        self.assertEqual((stale["status"], stale["reason"]), ("graph read unavailable", "source changed"))
        self.assertEqual(investigate(dict(request, tool=[]))["status"], "invalid graph lookup")
        with patch.object(retrieval.time, "monotonic", side_effect=[0, 3]):
            self.assertEqual(investigate(request)["status"], "time budget exhausted")

    def test_path_pages_reach_both_diamond_supports_and_refuse_changed_pins(self):
        imports = {"start": ("left", "right"), "left": ("end",), "right": ("end",), "end": ("start",)}
        for name, targets in imports.items():
            self.write(f"pkg/{name}.py", "".join(f"from . import {target}\n" for target in targets))
        self.git("add", "pkg")
        self.refresh()
        id_by_name = {name: self.source(f"pkg/{name}.py")["id"] for name in imports}
        args = dict(ident=id_by_name["start"], direction="forward", relations=["imports"], limit=1, work=4,
                    path_targets=[id_by_name["end"]], path_work=2)
        paths, observed = {}, {}
        checkpoint = None
        for _ in range(35):
            page = inventory.impact(self.store, **args)
            for edge in page["edges"]:
                observed[edge["reference"]["id"]] = edge
            for part in page["paths"]:
                segments = paths.setdefault(part["id"], [])
                self.assertEqual(part["edge_offset"], len(segments))
                segments.extend(edge["id"] for edge in part["edges"])
            if not page["has_more"]:
                break
            following = dict(page["next"]["arguments"])
            following["ident"] = following.pop("id")
            checkpoint = checkpoint or following
            args = following
        self.assertFalse(page["has_more"])
        self.assertEqual(len(observed), 5)
        self.assertEqual({tuple(observed[edge]["target"]["id"] for edge in edges) for edges in paths.values()},
                         {(id_by_name["left"], id_by_name["end"]), (id_by_name["right"], id_by_name["end"])})
        self.assertEqual(page["path_targets"]["reached"], [id_by_name["end"]])
        self.assertIsNotNone(checkpoint)
        self.write("pkg/start.py", "# changed input\n")
        with self.assertRaisesRegex(ValueError, "source changed"):
            inventory.impact(self.store, **checkpoint)
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/end.py")["status"], "FOUND")

    def test_database_and_wire_budgets_pause_and_restart_the_same_read(self):
        self.refresh()
        ident = self.source("pkg/cli.py")["id"]
        args = dict(ident=ident, direction="forward", examined=1, work=500, limit=500,
                    database_work=1, reply_bytes=4_000)
        low = inventory.impact(self.store, **args)
        self.assertEqual(low["limit_reason"], "database-work")
        self.assertEqual(low["edges"], [])
        following = dict(low["next"]["arguments"], database_work=100_000)
        following["ident"] = following.pop("id")
        resumed = inventory.impact(self.store, **following)
        self.assertGreater(len(resumed["edges"]), 0)
        self.assertGreater(resumed["coverage"]["cursor"]["bytes"], 0)
        self.assertEqual(resumed["coverage"]["database_work"]["unit"], "SQLite VM instructions")
        self.assertEqual(resumed["coverage"]["examined_candidates"], 1)

    def test_publication_recovers_after_member_install_and_scope_pair_mismatch(self):
        def prepare(path, previous):
            with closing(sqlite3.connect(path)) as db:
                db.executescript(project_roadmap.SCHEMA.read_text(encoding="utf-8"))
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

    def commit_fixture(self):
        self.git("-c", "user.name=Graph Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", "Fixture source tree")
        return self.git("rev-parse", "HEAD")

    def test_census_retains_immutable_tree_identity_after_index_removal(self):
        revision = self.commit_fixture()
        self.git("rm", "--cached", "-q", "docs/README.md")
        self.refresh()
        chosen = graph.selection(self.store)
        with graph.open_member(self.store, chosen, "inventory") as db:
            record = db.execute("SELECT value FROM inventory_metadata WHERE key='source-census'").fetchone()[0]
        census = json.loads(record)
        self.assertEqual(census["tree_revision"], revision)
        row = next(item for item in census["records"] if item.get("path") == "docs/README.md")
        self.assertEqual(row["tree"]["revision"], self.git("rev-parse", f"{revision}:docs/README.md"))
        self.assertEqual(row["index"], [])
        self.assertEqual(row["tree"]["bytes"], len((self.project / "docs/README.md").read_bytes()))
        self.assertEqual(row["disposition"], "removed-from-index")
        self.assertEqual(row["responsible_owner"], "project-source-owner")
        self.assertTrue((self.project / "docs/README.md").is_file())
        self.assertFalse(inventory.read(self.store, mode="coverage", path="docs/README.md")["records"])
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/cli.py")["status"], "FOUND")

    def test_late_bootstrap_change_prevents_publication_and_retries_current_pin(self):
        revision = self.commit_fixture()
        self.refresh()
        previous = graph.selection(self.store)
        snapshot = private(self.root / "bootstrap") / "fixture.sqlite3"
        with closing(sqlite3.connect(snapshot)) as db:
            db.executescript("""
                PRAGMA user_version=1;
                CREATE TABLE project_metadata(key TEXT, value TEXT);
                INSERT INTO project_metadata VALUES ('index_state','complete'),
                    ('indexed_with_version','test'), ('indexed_with_extraction_version','test');
                CREATE TABLE files(path,content_hash,language,size,errors);
                CREATE TABLE nodes(id,kind,name,qualified_name,file_path,start_line,end_line);
                CREATE TABLE edges(id,source,target,kind,metadata,line);
                CREATE TABLE unresolved_refs(id,from_node_id,reference_name,reference_kind,line,status,file_path);
            """)
        snapshot.chmod(0o600)
        pin = dict(path=str(snapshot), digest=digest(snapshot.read_bytes()), source_revision=revision,
                   producer_revision=revision, schema_version=1, build_version="test",
                   extraction_version="test", excluded_prefixes=[])
        self.scope(bootstrap=pin)
        synchronize = inventory._sync

        def change_bootstrap(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            with closing(sqlite3.connect(snapshot)) as db, db:
                db.execute("INSERT INTO project_metadata VALUES ('freshness_fixture', 'changed')")
            return result

        with patch.object(inventory, "_sync", side_effect=change_bootstrap):
            with self.assertRaisesRegex(ValueError, "SpannerCG snapshot changed before inventory publication"):
                self.refresh("bootstrap refresh")
        self.assertEqual(graph.selection(self.store), previous)
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/cli.py")["status"], "FOUND")
        self.scope(bootstrap=dict(pin, digest=digest(snapshot.read_bytes())))
        result = self.refresh("bootstrap refresh")
        self.assertEqual(result["details"]["bootstrap"]["status"], "admitted")
        self.assertEqual(self.refresh("bootstrap refresh"), result)
        self.assertNotIn("gap", result["details"]["bootstrap"])
        self.scope(bootstrap=dict(pin, digest=digest(snapshot.read_bytes()), source_revision="0" * 40))
        found = self.refresh("unknown revision")["details"]["bootstrap"]
        self.assertEqual((found["status"], found["gap"]), ("admitted", "Git does not know the source revision"))

    def test_legacy_private_row_suppresses_previously_mixed_bootstrap_aggregate(self):
        path = "tmp/legacy.md"
        self.write(path, "# Legacy tracked private source\n")
        self.git("add", path)
        with patch.object(graph, "PRIVATE_SOURCE_ROOTS", set()):
            self.refresh()
            earlier = inventory.read(self.store, mode="coverage")
            self.assertIn("bootstrap", earlier)
            self.assertIn(path, json.dumps(earlier))
        current = inventory.read(self.store, mode="coverage")
        self.assertNotIn("bootstrap", current)
        self.assertNotIn(path, json.dumps(current))
        self.assertEqual(inventory.read(self.store, mode="source", path="pkg/cli.py")["status"], "FOUND")

    def test_ineligible_snapshot_binding_preserves_native_read(self):
        self.scope(bootstrap={"path": "/unavailable.db"})
        self.refresh()
        coverage = inventory.read(self.store, mode="coverage")
        self.assertGreaterEqual(coverage["coverage"]["parsed"], 2)
        self.assertEqual(coverage["bootstrap"]["status"], "unavailable")
