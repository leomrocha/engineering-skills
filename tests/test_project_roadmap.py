"""Exact roadmap source pins, revision history and ordinary graph callers."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import project_graph as graph, project_inventory as inventory, project_roadmap as roadmap
from harness.state import Store, digest, encode, private, save


ROOT = Path(__file__).resolve().parents[1]


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.project = base / "project"
        self.project.mkdir()
        self.plan = self.project / "ROADMAP.md"
        self.plan.write_text("# Sequence\n\nConsider an optional mode.\n", encoding="utf-8")
        (self.project / "code.py").write_text("def run():\n    return 2\n", encoding="utf-8")
        for arguments in (("init", "--quiet"), ("add", "ROADMAP.md", "code.py")):
            subprocess.run(["git", *arguments], cwd=self.project, check=True, capture_output=True)
        self.store = Store(self.project, session="roadmap-fixture")
        private(self.store.base)
        self.policy = self.store.base / "project-graph-policy.json"
        save(self.policy, encode(dict(version=1, include=["ROADMAP.md", "code.py"], exclude=[])))

    def row(self, ident="optional", revision=1, state="planned", links=(), **override):
        row = dict(id=ident, revision=revision, kind="feature", declaration="proposal", label="Optional mode",
                   state=state, source=dict(path="ROADMAP.md", digest=digest(self.plan.read_bytes()),
                                            start_line=3, end_line=3), links=list(links))
        return dict(row, **override)

    def authority(self, *rows):
        raw = encode(dict(version=1, records=list(rows)))
        save(self.store.base / "project-roadmap-assertions.json", raw)
        return digest(raw)

    def cli(self, *arguments, data=None):
        call = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "--session", self.store.session, *arguments]
        return subprocess.run(call, cwd=self.project, input=data, text=True, capture_output=True, check=True).stdout

    def test_owner_change_preserves_prior_assertions_inventory_and_journal(self):
        snapshot = self.store.snapshot()
        inventory.refresh(self.store, digest("inventory-1"))
        initial = graph.selection(self.store)["members"]["inventory"]
        first = self.row()
        receipt = roadmap.refresh(self.store, self.authority(first))
        link = dict(relation="supersedes", owner="roadmap", kind="feature", id="optional",
                    revision="1", digest=digest(first))
        second = self.row(revision=2, state="withdrawn", links=[link])
        pinned = self.authority(first, second)
        current = roadmap.refresh(self.store, pinned)
        self.assertEqual(roadmap.refresh(self.store, pinned), current)
        self.assertEqual(current["generation"], receipt["generation"] + 1)
        self.assertEqual(graph.selection(self.store)["members"]["inventory"], initial)
        self.assertEqual(self.store.snapshot(), snapshot)
        self.assertEqual(roadmap.read(self.store)["records"][0]["state"], "withdrawn")
        old, = roadmap.read(self.store, ident="optional", revision=1)["records"]
        self.assertEqual(old["state"], "planned")
        result = roadmap.read(self.store, ident="optional", revision=2, links=True)["links"]
        self.assertEqual(result[0]["status"], "PIN_MATCH")

    def test_independent_current_and_stale_reads_without_inventory(self):
        pin = self.authority(self.row())
        receipt = json.loads(self.cli("project-roadmap-refresh", pin))
        self.assertEqual(receipt["status"], "PUBLISHED")
        direct = json.loads(self.cli("project-roadmap", "--id", "optional"))
        self.assertEqual(direct, json.loads(self.cli("project-roadmap", "--id", "optional",
                                                     "--operation-version", "1")))
        with self.assertRaises(subprocess.CalledProcessError):
            self.cli("project-roadmap", "--id", "optional", "--operation-version", "9")
        messages = [
            dict(jsonrpc="2.0", id=1, method="initialize"),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            dict(jsonrpc="2.0", id=3, method="tools/call",
                 params=dict(name="eng_sk_project_roadmap", arguments={"id": "optional", "operation_version": "1"})),
            dict(jsonrpc="2.0", id=4, method="tools/call",
                 params=dict(name="eng_sk_project_roadmap", arguments={"id": "optional", "operation_version": "9"})),
        ]
        lines = "\n".join(map(json.dumps, messages))
        _, listing, delivery, refusal = [json.loads(row) for row in self.cli("mcp", data=lines).splitlines()]
        contract = next(row for row in listing["result"]["tools"] if row["name"] == "eng_sk_project_roadmap")
        self.assertEqual(contract["_meta"]["read_versions"], ["1"])
        self.assertEqual(delivery["result"]["structuredContent"], direct)
        self.assertIn("error", refusal)
        self.assertEqual(direct["records"][0]["source"]["status"], "CURRENT")
        self.assertNotIn("Consider an optional mode", json.dumps(direct))
        self.plan.write_text("# Changed\n\nThe condition is different.\n", encoding="utf-8")
        self.assertEqual(roadmap.read(self.store)["records"][0]["source"]["status"], "STALE")
        self.plan.unlink()
        self.assertEqual(roadmap.read(self.store)["records"][0]["source"]["status"], "UNAVAILABLE")
        with self.assertRaisesRegex(ValueError, "inventory snapshot unavailable"):
            roadmap.read(self.store, with_inventory=True)

    def test_cursor_policy_recheck_and_exact_source_validation(self):
        rows = [self.row(ident=name) for name in ("alpha", "beta")]
        wrong = self.authority(*rows)
        with self.assertRaisesRegex(ValueError, "input changed"):
            roadmap.refresh(self.store, digest("different"))
        self.plan.write_text("# Changed\n\nThe condition is different.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exact current source"):
            roadmap.refresh(self.store, wrong)
        roadmap.refresh(self.store, self.authority(*(self.row(ident=name) for name in ("alpha", "beta"))))
        page = roadmap.read(self.store, limit=1)
        self.assertTrue(page["has_more"])
        self.assertEqual(roadmap.read(self.store, limit=1, after=page["after"])["records"][0]["id"], "beta")
        save(self.policy, encode(dict(version=1, include=["code.py"], exclude=[])))
        with self.assertRaisesRegex(ValueError, "snapshot unavailable"):
            roadmap.read(self.store, limit=1, after=page["after"])

    def test_invalid_relationship_and_truncated_history_keep_previous_selection(self):
        old = self.row()
        roadmap.refresh(self.store, self.authority(old))
        current = graph.selection(self.store)
        illegal = dict(relation="dependency", owner="roadmap", kind="feature", id="missing",
                       revision="1", digest=digest("missing"))
        with self.assertRaisesRegex(ValueError, "unbound roadmap relationship"):
            roadmap.refresh(self.store, self.authority(old, self.row(revision=2, links=[illegal])))
        with self.assertRaisesRegex(ValueError, "erase earlier assertions"):
            roadmap.refresh(self.store, self.authority(self.row(revision=2)))
        self.assertEqual(graph.selection(self.store), current)

    def test_source_edit_invalidates_inventory_digest_only_when_reconciled(self):
        inventory.refresh(self.store, digest("inventory-1"))
        old = self.row()
        roadmap.refresh(self.store, self.authority(old))
        selected = graph.selection(self.store)
        with graph.open_member(self.store, selected, "inventory") as db:
            prior, = db.execute("SELECT digest FROM graph_records WHERE path=? AND kind='source_file'",
                                ("ROADMAP.md",)).fetchone()
        self.plan.write_text("# Changed\n\nUse the alternative.\n", encoding="utf-8")
        new = self.row(revision=2, state="withdrawn")
        roadmap.refresh(self.store, self.authority(old, new))
        self.assertEqual(graph.selection(self.store)["members"]["inventory"], selected["members"]["inventory"])
        self.assertEqual(roadmap.read(self.store, ident="optional", revision=1)["records"][0]["source"]["status"], "STALE")
        inventory.refresh(self.store, digest("inventory-2"))
        revised = graph.selection(self.store)
        with graph.open_member(self.store, revised, "inventory") as db:
            actual, = db.execute("SELECT digest FROM graph_records WHERE path=? AND kind='source_file'",
                                 ("ROADMAP.md",)).fetchone()
        self.assertNotEqual(prior, actual)
        self.assertEqual(roadmap.read(self.store, ident="optional", revision=2)["records"][0]["source"]["status"], "CURRENT")

    def test_exact_source_reopens_the_pinned_owner_commit(self):
        saved = self.row()
        want = self.plan.read_bytes().splitlines(keepends=True)[2]
        ident = ["-c", "user.name=Leo Rocha (@leomrocha)", "-c", "user.email="]
        subprocess.run(["git", *ident, "commit", "-m", "Record roadmap test fixture"],
                       cwd=self.project, check=True, capture_output=True)
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.project, check=True,
                                capture_output=True, text=True).stdout.strip()
        saved["source"]["git_revision"] = commit
        self.plan.write_text("# Changed\n\nThe original text is different.\n", encoding="utf-8")
        roadmap.refresh(self.store, self.authority(saved))
        actual = json.loads(self.cli("project-roadmap", "--id", "optional", "--revision", "1", "--source"))
        self.assertEqual(actual["source"]["status"], "EXACT")
        self.assertEqual(actual["source"]["git_revision"], commit)
        self.assertEqual(base64.b64decode(actual["source"]["data"]), want)

    def test_inventory_joint_links_are_opt_in_and_match_typed_pin(self):
        inventory.refresh(self.store, digest("inventory-1"))
        current = graph.selection(self.store)
        with graph.open_member(self.store, current, "inventory") as db:
            row = db.execute("SELECT id,kind,revision,digest FROM graph_records WHERE path=? ORDER BY id",
                             ("code.py",)).fetchone()
        link = dict(row, relation="implementation", owner="inventory")
        roadmap.refresh(self.store, self.authority(self.row(links=[link], state="reported")))
        arguments = dict(ident="optional", revision=1, links=True)
        self.assertEqual(roadmap.read(self.store, **arguments)["links"], [])
        match, = roadmap.read(self.store, **arguments, with_inventory=True)["links"]
        self.assertEqual(match["status"], "PIN_MATCH")
        (self.project / "code.py").write_text("def run():\n    return 3\n", encoding="utf-8")
        inventory.refresh(self.store, digest("inventory-2"))
        self.assertTrue(all(item["status"] != "PIN_MATCH" for item in
                            roadmap.read(self.store, **arguments, with_inventory=True)["links"]))
        self.assertEqual(roadmap.read(self.store)["records"][0]["verification"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
