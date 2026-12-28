"""Exact roadmap source pins, revision history and ordinary graph callers."""

import base64
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import operations, project_graph as graph, project_inventory as inventory, project_roadmap as roadmap, registry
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

    def authority(self, *rows, version=1):
        raw = encode(dict(version=version, records=list(rows)))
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

    def test_unavailable_cursor_keeps_roadmap_page_and_independent_exact_read(self):
        roadmap.refresh(self.store, self.authority(self.row("one"), self.row("two"), self.row("three")))
        failures = (
            (graph, "_locked", OSError("read-only state")),
            (inventory, "private", ValueError("cursor directory is not owner-private")),
            (inventory, "save", OSError("cursor save has no space")),
        )
        for module, attribute, error in failures:
            with self.subTest(component=attribute):
                with patch.object(module, attribute, side_effect=error):
                    page = roadmap.read(self.store, limit=1)
                    exact = roadmap.read(self.store, ident="two", revision=1)
                self.assertEqual(page["status"], "INCOMPLETE")
                self.assertEqual(page["limit_reason"], "cursor-unavailable")
                self.assertTrue(page["has_more"])
                self.assertIsNone(page["next"])
                self.assertEqual([row["id"] for row in page["records"]], ["one"])
                self.assertEqual([row["id"] for row in exact["records"]], ["two"])

    def test_roadmap_records_resume_at_exact_boundary_and_complete_without_cursor(self):
        roadmap.refresh(self.store, self.authority(self.row("one"), self.row("two"), self.row("three")))
        for limit in (1, 2, 3):
            with self.subTest(limit=limit):
                next_cursor, found = None, []
                while True:
                    page = roadmap.read(self.store, limit=limit, after=next_cursor)
                    self.assertEqual(page["status"], "FOUND")
                    found.extend(row["id"] for row in page["records"])
                    next_cursor = page["after"]
                    if not page["has_more"]:
                        self.assertIsNone(next_cursor)
                        break
                    self.assertIsNotNone(next_cursor)
                self.assertEqual(found, ["one", "three", "two"])
        with patch.object(inventory, "_cursor", side_effect=AssertionError("no cursor is needed")):
            self.assertEqual(roadmap.read(self.store, ident="absent")["records"], [])

    def test_large_requested_roadmap_page_streams_with_byte_continuations(self):
        ids = [f"assertion-{i:02}" for i in range(45)]
        roadmap.refresh(self.store, self.authority(*(self.row(ident) for ident in ids)))
        requested = 10 ** 30
        page = roadmap.read(self.store, limit=requested)
        terminal = json.loads(self.cli("project-roadmap", "--limit", str(requested)))
        messages = [dict(jsonrpc="2.0", id=1, method="initialize"),
                    dict(jsonrpc="2.0", method="notifications/initialized"),
                    dict(jsonrpc="2.0", id=2, method="tools/call",
                         params=dict(name="eng_sk_project_roadmap", arguments=dict(limit=requested)))]
        received = json.loads(self.cli("mcp", data="\n".join(map(json.dumps, messages))).splitlines()[-1])
        self.assertEqual(received["result"]["structuredContent"], terminal)
        self.assertTrue(page["has_more"])
        collected = [row["id"] for row in page["records"]]
        while page["has_more"]:
            page = roadmap.read(self.store, limit=requested, after=page["after"])
            collected.extend(row["id"] for row in page["records"])
        self.assertEqual(collected, ids)
        with self.assertRaisesRegex(ValueError, "invalid roadmap page"):
            roadmap.read(self.store, limit=0)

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
        with self.assertRaisesRegex(ValueError, "scope changed"):
            roadmap.read(self.store, limit=1, after=page["after"])
        fresh = roadmap.read(self.store, limit=1)
        self.assertFalse(fresh["scope_current"])
        self.assertEqual(fresh["records"], [])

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

    def test_selected_member_digest_controls_open_and_independent_sibling(self):
        inventory.refresh(self.store, digest("content-pinned-inventory"))
        roadmap.refresh(self.store, self.authority(self.row()))
        manifest = graph.selection(self.store)
        pin = manifest["compatible"]["members"]["roadmap"]["digest"]
        artifact = graph.path_for(self.store, "roadmap", pin)
        artifact.chmod(0o600)
        with sqlite3.connect(artifact) as database:
            before = database.execute("SELECT * FROM graph_snapshot").fetchall()
            database.execute("UPDATE roadmap_revisions SET label='Altered label'")
            self.assertEqual(database.execute("SELECT * FROM graph_snapshot").fetchall(), before)
        database.close()
        artifact.chmod(0o400)
        self.assertEqual(graph.selection(self.store), manifest)
        for arguments in ({}, {"with_inventory": True}):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, "snapshot digest mismatch"):
                roadmap.read(self.store, **arguments)
        self.assertEqual(inventory.read(self.store, mode="source", path="code.py")["status"], "FOUND")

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


    def test_incompatible_latest_member_keeps_working_pair_and_independent_reads(self):
        inventory.refresh(self.store, digest("selection-inventory"))
        first = self.row()
        roadmap.refresh(self.store, self.authority(first))
        original = graph.selection(self.store)["compatible"]
        item, = inventory.read(self.store, mode="records", path="code.py", kind="source_file")["records"]
        ref = {key: value for key, value in item["reference"].items() if key != "project"}
        prior = first
        history = [first]
        for number, bad in enumerate((dict(ref, digest=digest("old exact pin")),
                                      dict(ref, id="missing-inventory-endpoint")), 2):
            with self.subTest(reference=bad):
                prior = self.row(revision=number, links=[dict(bad, relation="implementation")])
                history.append(prior)
                update = self.authority(*history)
                receipt = roadmap.refresh(self.store, update)
                self.assertEqual(receipt["pair_status"], "UNVERIFIED")
                self.assertEqual(roadmap.refresh(self.store, update), receipt)
                selection = graph.selection(self.store)
                self.assertEqual(selection["compatible"], original)
                self.assertEqual(selection["members"]["roadmap"]["digest"], receipt["digest"])
                self.assertEqual(roadmap.read(self.store)["records"][0]["revision"], number)
                self.assertEqual(roadmap.read(self.store, with_inventory=True)["records"][0]["revision"], 1)
                self.assertEqual(inventory.read(self.store, mode="source", path="code.py")["status"], "FOUND")
        last = self.row(revision=4, links=[dict(ref, relation="implementation")])
        update = self.authority(*history, last)
        receipt = roadmap.refresh(self.store, update)
        self.assertEqual(receipt["pair_status"], "SELECTED")
        self.assertEqual(roadmap.refresh(self.store, update), receipt)
        self.assertEqual(roadmap.read(self.store, with_inventory=True)["records"][0]["revision"], 4)
        self.assertEqual(roadmap.read(self.store, ident="optional", revision=2)["records"][0]["direction"],
                         {"status": "SUPERSEDED", "current_revision": 4, "current_state": "planned"})

    def test_ambiguous_document_endpoint_and_revocation_leave_independent_sources(self):
        self.plan.write_text("# Sequence\n\n## Repeated\nFirst.\n## Repeated\nSecond.\n", encoding="utf-8")
        inventory.refresh(self.store, digest("ambiguous-inventory"))
        first = self.row()
        roadmap.refresh(self.store, self.authority(first))
        original = graph.selection(self.store)["compatible"]
        sections = inventory.read(self.store, mode="records", path="ROADMAP.md", kind="parsed_declaration")["records"]
        repeats = [row for row in sections if row.get("declaration", {}).get("anchor") == "repeated"]
        self.assertEqual(len(repeats), 2)
        link = {key: value for key, value in repeats[0]["reference"].items() if key != "project"}
        denied = self.row(revision=2, links=[dict(link, relation="verification")])
        receipt = roadmap.refresh(self.store, self.authority(first, denied))
        self.assertEqual(receipt["pair_status"], "UNVERIFIED")
        self.assertEqual(graph.selection(self.store)["compatible"], original)
        self.assertEqual(roadmap.read(self.store)["records"][0]["revision"], 2)
        self.assertEqual(inventory.read(self.store, mode="source", path="code.py")["status"], "FOUND")
        save(self.policy, encode(dict(version=1, include=["code.py"], exclude=[])))
        with self.assertRaisesRegex(ValueError, "compatible pair unavailable"):
            roadmap.read(self.store, with_inventory=True)
        source = inventory.read(self.store, mode="source", path="code.py")
        self.assertEqual(source["status"], "FOUND")
        self.assertNotIn("Repeated", json.dumps(source))

    def test_cli_mcp_comparable_claims_and_qualified_symbol_absence(self):
        broken = self.project / "broken.py"
        broken.write_text("def invalid(:\n", encoding="utf-8")
        subprocess.run(["git", "add", "broken.py"], cwd=self.project, check=True, capture_output=True)
        save(self.policy, encode(dict(version=1, include=["ROADMAP.md", "code.py", "broken.py"], exclude=[])))
        inventory.refresh(self.store, digest("scoped-presence"))
        available, = inventory.read(self.store, mode="records", path="code.py", kind="source_file")["records"]
        unavailable, = inventory.read(self.store, mode="records", path="broken.py", kind="source_file")["records"]
        quantity = dict(subject="fixture", predicate="requirement-height", scope="prototype A", version="A1",
                        conditions={"mounting": "horizontal"}, value=22, unit="mm", cardinality="single",
                        valid_from="2026-01-01", valid_until="2026-03-01")
        other = self.row(ident="other", coherence=dict(claim=dict(quantity, value=25)))
        different = self.row(ident="different", coherence=dict(claim=dict(quantity, conditions={"mounting": "vertical"})))
        untyped = self.row(ident="untyped")
        references = [dict(relation="comparison", owner="roadmap", kind=row["kind"], id=row["id"],
                           revision="1", digest=digest(row)) for row in (other, different, untyped)]
        main = self.row(links=references, coherence=dict(claim=quantity, presence=dict(
            kind="native_python_symbol", symbol="not_declared", source=available["reference"])))
        no_parser = self.row(ident="no-parser", coherence=dict(presence=dict(
            kind="native_python_symbol", symbol="not_declared", source=unavailable["reference"])))
        present = self.row(ident="present", coherence=dict(presence=dict(
            kind="native_python_symbol", symbol="run", source=available["reference"])))
        with self.assertRaisesRegex(ValueError, "schema version 2"):
            roadmap.refresh(self.store, self.authority(main, other, different, untyped, no_parser, present))
        receipt = roadmap.refresh(self.store, self.authority(main, other, different, untyped, no_parser, present, version=2))
        self.assertEqual(receipt["pair_status"], "SELECTED")
        def actual(ident):
            args = dict(id=ident, revision=1, links=True, with_inventory=True)
            direct = json.loads(self.cli("project-roadmap", "--id", ident, "--revision", "1", "--links", "--with-inventory"))
            messages = [dict(jsonrpc="2.0", id=1, method="initialize"),
                        dict(jsonrpc="2.0", method="notifications/initialized"),
                        dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="eng_sk_project_roadmap", arguments=args))]
            served = json.loads(self.cli("mcp", data="\n".join(map(json.dumps, messages))).splitlines()[-1])
            self.assertEqual(served["result"]["structuredContent"], direct)
            return direct
        answer = actual("optional")
        self.assertEqual({row["id"]: row["comparison"]["result"] for row in answer["links"]},
                         {"other": "CONFLICT", "different": "NOT_APPLICABLE", "untyped": "UNKNOWN"})
        absence = answer["presence"]
        self.assertEqual((absence["result"], absence["information"], absence["scope"]["path"]), ("FAIL", "COMPLETE", "code.py"))
        self.assertEqual(absence["window"], dict(first_revision=available["reference"]["revision"],
                                                last_revision=available["reference"]["revision"]))
        self.assertEqual(absence["evidence"], [available["reference"]])
        unknown = actual("no-parser")["presence"]
        self.assertEqual((unknown["result"], unknown["missing"]), ("UNKNOWN", ["complete native Python syntax extraction"]))
        self.assertEqual(actual("present")["presence"]["result"], "PASS")
        (self.project / "code.py").write_text("def not_declared():\n    return 3\n", encoding="utf-8")
        self.assertEqual(actual("optional")["presence"]["result"], "UNKNOWN")
        self.assertEqual(actual("optional")["links"][1]["comparison"]["result"], "CONFLICT")
        self.plan.write_text("# Revised plan\n", encoding="utf-8")
        stale = actual("optional")
        self.assertTrue(all(item["comparison"]["result"] == "UNKNOWN" for item in stale["links"]))

    def test_roadmap_publication_rechecks_source_before_selection(self):
        roadmap.refresh(self.store, self.authority(self.row()))
        original = graph.selection(self.store)
        plan = self.plan.read_bytes()
        first = self.row()
        second = self.row(ident="second")
        pin = self.authority(first, second)
        validate = graph._validate_staged

        def revise_after_staging(*args):
            validate(*args)
            self.plan.write_bytes(plan + b"Changed after staging.\n")

        with patch.object(graph, "_validate_staged", side_effect=revise_after_staging):
            with self.assertRaisesRegex(ValueError, "source changed before publication"):
                roadmap.refresh(self.store, pin)
        self.assertEqual(graph.selection(self.store), original)
        self.assertEqual(roadmap.read(self.store)["records"][0]["id"], "optional")
        self.plan.write_bytes(plan)
        self.assertEqual(roadmap.refresh(self.store, pin)["status"], "PUBLISHED")

    def test_cli_and_action_mcp_distinguish_decision_rationale_and_observed_run(self):
        entry = self.project / "code.py"
        entry.write_text('import json\nprint(json.dumps({"result": 2}))\n', encoding="utf-8")
        conditions = dict(object="fixture", purpose="conversion", stage="output", input_revision="R1")
        contract = dict(entry=entry.name, owner="fixture", source="fixture", role="mechanical-engineer",
                        operation="fixture-check", term="fixture check", checks=["result"], conditions=conditions,
                        cases=[dict(input={"value": 2}, expected={"result": 2})])
        staged = registry.stage(self.store, contract)
        registry.activate(self.store, "fixture-check", staged["revision"], None, "reviewer")
        requested = dict(request_id="roadmap-run", input={"value": 2}, conditions=conditions)
        with patch.object(operations, "evidence", return_value={}):
            operations.prepare(self.store, "fixture-check", requested)
            actual = operations.run(self.store, "roadmap-run")
        self.assertEqual(actual["status"], "VERIFIED")
        local = dict(actor=self.store.actor, project=self.store.key, session=self.store.session,
                     sequence=1, record=dict(reasons=["private fixture rationale"]))
        incomplete = dict(local, sequence=2, record={})
        hidden = dict(local, sequence=3, session="other-session")
        with self.store.transaction() as state:
            state["decision_events"].update({"why": local, "without-reason": incomplete, "hidden": hidden})
        def decision(relation, ident, event):
            return dict(relation=relation, owner="journal", kind="decision", id=ident,
                        revision=str(event["sequence"]), digest=digest(event))
        report = operations.record_work(self.store, {"id": "progress", "result": "Fixture author reported progress."})
        report_row = self.store.snapshot()["reported_work"][report["id"]]["revisions"][0]
        progress = dict(relation="progress", owner="journal", kind="reported-work", id=report["id"],
                        revision="1", digest=digest(report_row))
        fields = ("actor", "project", "session", "request_id", "operation", "revision", "claim", "input_digest",
                  "output_digest", "started", "completed")
        run = dict(owner="journal", kind="runtime-result", id="roadmap-run", revision=str(actual["claim"]),
                   digest=digest({key: actual.get(key) for key in fields}))
        links = [decision("decision", "why", local), decision("rationale", "why", local),
                 decision("rationale", "without-reason", incomplete), decision("rationale", "hidden", hidden),
                 dict(run, relation="runtime_result"), dict(run, relation="observed_use"),
                 dict(run, relation="verification"), progress]
        roadmap.refresh(self.store, self.authority(self.row(links=links)))
        direct = json.loads(self.cli("project-roadmap", "--id", "optional", "--revision", "1", "--links"))
        messages = [dict(jsonrpc="2.0", id=1, method="initialize"),
                    dict(jsonrpc="2.0", method="notifications/initialized"),
                    dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="eng_sk_project_roadmap",
                        arguments=dict(id="optional", revision=1, links=True)))]
        served = json.loads(self.cli("mcp", data="\n".join(map(json.dumps, messages))).splitlines()[-1])
        self.assertEqual(served["result"]["structuredContent"], direct)
        observed = {(row["relation"], row["id"]): (row["evidence_role"], row["verification"]) for row in direct["links"]}
        self.assertEqual(observed, {("decision", "why"): ("original_decision", "PASS"),
            ("rationale", "why"): ("recorded_rationale", "PASS"),
            ("rationale", "without-reason"): ("recorded_rationale", "UNKNOWN"),
            ("runtime_result", "roadmap-run"): ("runtime_result", "PASS"),
            ("observed_use", "roadmap-run"): ("observed_use", "UNKNOWN"),
            ("verification", "roadmap-run"): ("verification", "UNKNOWN"),
            ("progress", report["id"]): ("reported_progress", "UNKNOWN")})
        self.assertNotIn("private fixture rationale", json.dumps(direct))
        self.assertNotIn("Fixture author reported progress.", json.dumps(direct))
        self.assertNotIn('"hidden"', json.dumps(direct))
        runtime, = [row for row in direct["links"] if row["relation"] == "runtime_result"]
        self.assertEqual(runtime["output_digest"], actual["output_digest"])
        self.assertEqual(runtime["expand"], {"tool": "eng_sk_status", "arguments": {"request_id": "roadmap-run"}})
        with self.store.transaction() as state:
            state["jobs"]["roadmap-run"]["result"] = {"result": -1}
        revised = roadmap.read(self.store, ident="optional", revision=1, links=True)
        self.assertTrue(all(row["status"] == "UNKNOWN" and row["verification"] == "UNKNOWN"
                            for row in revised["links"] if row["id"] == "roadmap-run"))
        self.assertTrue(any(row["relation"] == "decision" for row in revised["links"]))
        self.plan.write_text("Changed source.\n", encoding="utf-8")
        lost_source = roadmap.read(self.store, ident="optional", revision=1, links=True)
        decision_pin, = [row for row in lost_source["links"] if row["relation"] == "decision"]
        self.assertEqual((decision_pin["status"], decision_pin["target_verification"], decision_pin["verification"]),
                         ("PIN_STALE", "PASS", "UNKNOWN"))


if __name__ == "__main__":
    unittest.main()
