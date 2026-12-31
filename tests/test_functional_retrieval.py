"""I4 source catalog tests using only synthetic search and evidence databases."""

import base64
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import operations, registry, reporting
from harness.cli import control
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import collection_store
import mcp_catalog
from catalog_search import compact_page
from resource_mcp import tools_list, validate_arguments
from resource_private import SCHEMA as PRIVATE_SCHEMA
from resources import query
from search_index import build_index

INVENTORY_LIMIT = 8192
SEARCH_LIMIT = 16384     # reply_bytes of the tests that fill one reply
STATEMENT = "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) VALUES(?,?,'definition',?,?,'','active','fixture')"


def wire(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def identities(rows):
    return [(row["kb"], row["kind"], row["id"], row["revision"]) for row in rows]


class RequiredEvidenceRetrievalTests(unittest.TestCase):
    def test_missing_alias_refresh_follows_pages_and_stops_on_nonprogress(self):
        names = ["first", "second", "third"]
        contract = dict(evidence_requirements={name: {"kb": name} for name in names})

        for stalled in (False, True):
            calls = []
            result = dict(lookup=dict(sources=names), evidence_policy=dict(required=names, supporting=[]))

            def call(_context, tool, args):
                self.assertEqual(tool, "list_kbs")
                calls.append(dict(args))
                offset = args.get("offset", 0)
                if offset == 0:
                    return dict(aliases=[dict(kb="first", availability="available", revision="r1")],
                                page=dict(snapshot="fixture", next_offset=1, has_more=True))
                if stalled:
                    return dict(aliases=[dict(kb="second", availability="available", revision="r1")],
                                page=dict(snapshot="fixture", next_offset=1, has_more=True))
                return dict(aliases=[dict(kb=name, availability="available", revision="r1")
                                     for name in names[1:]],
                            page=dict(snapshot="fixture", next_offset=None, has_more=False))

            def evaluate(_call, key, _spec, available, *_args, **_kwargs):
                return dict(id=key, status="PASS" if key in available else "UNKNOWN")

            with self.subTest(stalled=stalled), patch.object(operations, "recall_required_item", side_effect=evaluate):
                operations.recall_required(call, contract, [], result)
                self.assertEqual([args.get("offset", 0) for args in calls], [0, 1])
                self.assertEqual(result["inventory_recovery"]["restored"], names[:2] if stalled else names)
                self.assertEqual([row["status"] for row in result["required_evidence"]],
                                 ["PASS", "PASS", "UNKNOWN"] if stalled else ["PASS"] * 3)
                if stalled:
                    self.assertEqual(result["inventory_recovery"]["failure"], "ValueError")
                    self.assertEqual(result["inventory_recovery"]["next_lookup"]["arguments"]["offset"], 1)

    def test_launcher_follows_inventory_pages_and_preserves_search_constraints(self):
        names = [f"source-{number}" for number in range(81)]
        lookup = dict(term="needle", sources=names, page_size=3, detail="references", reply_bytes=4096)
        calls = []

        def call(_context, tool, args):
            calls.append((tool, dict(args)))
            if tool == "list_kbs":
                offset = args.get("offset", 0)
                end = min(offset + 80, len(names))
                return dict(aliases=[dict(kb=name, availability="available", revision="r1")
                                     for name in names[offset:end]],
                            page=dict(snapshot="fixture", next_offset=end if end < len(names) else None,
                                      has_more=end < len(names)))
            self.assertEqual(tool, "search_kbs")
            return dict(outcome="complete", sources=[dict(kb=name, revision="r1", outcome="complete")
                                                       for name in args["sources"]], matches=[])

        result = dict(lookup=lookup, catalog_gaps=[])
        operations.catalogue_evidence(call, {}, {}, result, follow_inventory=True)
        inventory = [args for tool, args in calls if tool == "list_kbs"]
        self.assertEqual([args.get("offset", 0) for args in inventory], [0, 80])
        self.assertTrue(all("limit" not in args and args["reply_bytes"] == 0 for args in inventory))
        searches = [args for tool, args in calls if tool == "search_kbs"]
        searched = [name for args in searches for name in args["sources"]]
        self.assertEqual(searched, names)
        self.assertEqual(len(searched), len(set(searched)))
        self.assertTrue(all(args["page_size"] == 3 and args["reply_bytes"] == 4096 for args in searches))
        self.assertEqual([row["kb"] for row in result["aliases"]], names)

    def test_discovery_lead_expands_after_literal_miss_without_becoming_evidence(self):
        calls = []
        def call(_context, tool, args):
            calls.append((tool, args))
            if args.get("kind") == "discovery":
                return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s1", "has_more": False},
                        "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                        "matches": [{"kb": "fixture", "kind": "discovery", "id": "page-7",
                                     "revision": 1, "source_revision": "r1", "metadata": {},
                                     "expand": {"arguments": {"source_id": "manual", "page": 7}}}]}
            if args.get("kind") == "passage":
                return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s2", "has_more": False},
                        "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                        "matches": [{"kb": "fixture", "kind": "passage", "id": "P7", "revision": 1,
                                     "source_revision": "r1", "metadata": {"edition_id": "ed", "locator": "Page 7"}}]}
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s0", "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []}

        def reader(ctx, tool, args):
            if tool == "discovery_record":
                return dict(source_revision="r1", result=dict(source_id="manual", edition_id="ed",
                            records=[dict(discovery_id="page-7", content="index", locator="Page 7")]))
            if tool == "passage_source":
                return dict(source_revision="r1", result=dict(passage_id="P7", edition_id="ed",
                            locator="Page 7", text="Inspect the pressure port.", scope="applicable"))
            return call(ctx, tool, args)

        spec = self.item(related_terms=["pressure port"], discovery_leads=True,
                         matching={"scope": "applicable"})
        result = operations.recall_required_item(reader, "range", spec,
                {"fixture": {"availability": "available", "revision": "r1"}})
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["leads"][0]["pin"]["id"], "P7")
        self.assertEqual(result["permitted_use"], "method_only")
        self.assertFalse(result["provisions"])
        self.assertEqual(result["source_ancestry"][0]["discovery_lookup"],
                         {"source_id": "manual", "page": 7})
        self.assertEqual(result["source_ancestry"][0]["discovery_pin"]["id"], "page-7")
        self.assertEqual(result["source_ancestry"][0]["original_pin"]["id"], "P7")
        self.assertEqual([(args["kind"], args["mode"]) for _, args in calls],
                         [(kind, mode) for kind in ("statement", "discovery", "passage")
                          for mode in ("exact", "phrase")])
        self.assertEqual([args["term"] for _, args in calls], ["pressure port"] * 6)

    def test_functional_question_selection_uses_declared_duty_and_interface(self):
        request = {
            "conditions": {"function": "measure pressure", "interface": "sensing-port",
                           "occurrence": "instrument-2"},
            "questions": [
                {"id": "Q-SENSE", "question": "What pressure range applies?",
                 "evidence_requirement": "range"},
                {"id": "Q-ISOLATE", "question": "What leakage limit applies?",
                 "evidence_requirement": "leakage"},
            ],
        }
        active = {"conditions": {}, "investigation": {"required_groups": [
            {"question_id": "Q-SENSE", "scope": "sensing-port", "affects": "measure pressure",
             "id": "range", "permitted_uses": ["numeric"]},
            {"question_id": "Q-ISOLATE", "scope": "isolation-port", "affects": "isolate flow",
             "id": "leakage", "permitted_uses": ["numeric"]},
        ]}}
        functional, current = operations.prepare_functional_context(request, active, {}, {})
        self.assertFalse(current)
        self.assertEqual([row["id"] for row in functional["questions"]], ["Q-SENSE"])
        self.assertEqual(functional["conditions"]["function"], "measure pressure")
        self.assertEqual(functional["conditions"]["interface"], "sensing-port")
        self.assertEqual(len(request["questions"]), 2)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        settings = tempfile.TemporaryDirectory()
        self.addCleanup(settings.cleanup)
        self.root = Path(workspace.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.config = self.project / "catalog.json"
        isolated = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                              XDG_STATE_HOME=str(self.root / "state"), XDG_CACHE_HOME=str(self.root / "cache"),
                              XDG_CONFIG_HOME=settings.name,
                              PYTHONDONTWRITEBYTECODE="1")
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop("ENGINEERING_SKILLS_BINDING", None)
        os.environ.pop("ENGINEERING_SKILLS_RUNTIME", None)
        operations.local_models.change(classifier=False, vectors=False)
        self.store = Store(self.project)

    def state(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def database(self, alias, count=1, *, locator="Section 2", locators=None, body=None):
        path = self.project / f"{alias}.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.executescript((ROOT / "kb/schema.sql").read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test','Fixture')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('edition','doc','R1','fixture','urn:retrieval:fixture')")
            if locators is None:
                db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition',?)",
                           (locator,))
                sections = ["section"] * count
            else:
                sections = [f"section-{n:03}" for n in range(count)]
                db.executemany("INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,'edition',?)",
                               zip(sections, locators))
            text = body or "fixture needle"
            db.executemany(STATEMENT, [(f"item-{n:03}", section, text, "fixture")
                                      for n, section in enumerate(sections)])
            db.commit()
        return path

    def catalog(self, paths):
        self.config.write_text(json.dumps({alias: path.name for alias, path in paths.items()}))

    @contextmanager
    def coordinator(self):
        with patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)):
            with mcp_catalog.coordinator(self.config, query, project=self.project) as (call, _):
                yield lambda tool, **args: call(None, tool, args)

    def public(self, requests, *, errors=()):
        """Measure actual stdio JSON-RPC result objects, including both representations."""
        messages = [
            {"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "I4"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ]
        for sequence, (name, args) in enumerate(requests, 1):
            messages.append({"jsonrpc": "2.0", "id": sequence, "method": "tools/call",
                             "params": {"name": name, "arguments": args}})
        proc = subprocess.run(
            [sys.executable, "-B", ROOT / "kb/resources.py", "mcp", "--config", self.config,
             "--data-root", self.root / "no-canonical-databases"], cwd=self.project,
            input=b"\n".join(map(wire, messages)) + b"\n", capture_output=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = {row["id"]: row for line in proc.stdout.splitlines()
                   if (row := json.loads(line)).get("id") is not None}
        results = []
        for sequence in range(1, len(messages) - 1):
            envelope = replies[sequence]["result"]
            if sequence in errors:
                self.assertTrue(envelope["isError"], envelope)
                results.append((envelope["content"][0]["text"], len(wire(envelope))))
            else:
                self.assertFalse(envelope["isError"], envelope)
                data = envelope["structuredContent"]["result"]
                self.assertEqual(json.loads(envelope["content"][0]["text"]), data)
                results.append((data, len(wire(envelope))))
        return results

    def test_open_catalog_finds_new_discovery_layer_without_listing_again(self):
        path = self.database("fixture")
        self.catalog({"fixture": path})
        with self.coordinator() as call:
            self.assertTrue(call("search_kbs", sources=["fixture"], term="needle", kinds=["statement"])["matches"])
            with closing(sqlite3.connect(path)) as writer:
                writer.executescript((ROOT / "kb/discovery.sql").read_text())
                writer.executescript("""
                    INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,
                        discovery_status,text_status,ocr_status,updated_at)
                    VALUES('source','edition',hex(zeroblob(32)),'text','Guide','ready','extracted_text','not_applicable','t');
                    INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,
                        locator,source_title,content,discovery_status,text_status,ocr_status,created_at)
                    VALUES('late','source','edition',hex(zeroblob(32)),'text','Appendix','Guide','sprocket',
                           'ready','extracted_text','not_applicable','t');
                """)
            args = dict(sources=["fixture"], term="sprocket", kinds=["discovery"])
            result = call("search_kbs", **args)
            self.assertEqual([m["record"]["locator"] for m in result["matches"]], ["Appendix"])
            self.assertTrue(call("search_kbs", detail="references", **args)["matches"])

    def test_public_schemas_tools_caps_and_legacy_results(self):
        self.catalog({"fixture": self.database("fixture", 25, body="fixture needle " + "文" * 800)})
        init = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "I4"}}}
        listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        proc = subprocess.run(
            [sys.executable, "-B", ROOT / "kb/resources.py", "mcp", "--config", self.config,
             "--data-root", self.root / "no-canonical-databases"], cwd=self.project,
            input=b"\n".join((wire(init), wire({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                              wire(listing))) + b"\n", capture_output=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        advertised = next(json.loads(line)["result"]["tools"] for line in proc.stdout.splitlines()
                          if json.loads(line).get("id") == 1)
        advertised = {item["name"]: item["inputSchema"] for item in advertised}
        for name in ("list_kbs", "search_kbs", "impact"):
            self.assertIn("detail", advertised[name]["properties"])
        schema = {item["name"]: item["inputSchema"] for item in tools_list(mcp_catalog.CATALOG_TOOLS)}
        self.assertTrue({"detail", "aliases", "limit", "offset", "snapshot"} <= set(schema["list_kbs"]["properties"]))
        self.assertIn("detail", schema["impact"]["properties"])
        self.assertIn("detail", schema["search_kbs"]["properties"])
        with self.assertRaisesRegex(ValueError, "unknown argument"):
            validate_arguments("list_kbs", {"invalid": True}, mcp_catalog.CATALOG_TOOLS)
        scope = {"sources": ["fixture"], "term": "needle", "kinds": ["statement"]}
        requests = [
            ("list_kbs", {}),
            ("list_kbs", {"detail": "references", "aliases": ["fixture"]}),
            ("search_kbs", dict(scope, page_size=10)),
            ("search_kbs", dict(scope, detail="references")),
            ("search_kbs", dict(scope, detail="references", page_size=20, reply_bytes=SEARCH_LIMIT)),
            ("search_kbs", dict(scope, detail="references", page_size=-1)),
            ("search_kbs", dict(scope, detail="references", page_size=1000, reply_bytes=SEARCH_LIMIT)),
            ("list_kbs", {"detail": "invalid"}),
            ("list_kbs", {"detail": "references", "aliases": "fixture"}),
            ("list_kbs", {"detail": "references", "limit": -1}),
            ("search_kbs", scope),
        ]
        before = self.state()
        legacy, inventory, full, default, maximum, below, large, wrong, wrong_type, negative, whole = self.public(
            requests, errors=(6, 8, 9, 10))
        self.assertIsInstance(legacy[0], list)
        self.assertLessEqual(inventory[1], INVENTORY_LIMIT)
        self.assertLess(default[1], whole[1])
        self.assertLessEqual(maximum[1], SEARCH_LIMIT)
        self.assertEqual(default[0]["page"]["page_size"], 100)
        self.assertEqual(maximum[0]["page"]["page_size"], 20)
        self.assertEqual(identities(default[0]["matches"]),
                         identities(whole[0]["matches"]))
        self.assertEqual(identities(full[0]["matches"]), identities(whole[0]["matches"])[:10])
        self.assertTrue(all("record" in row for row in full[0]["matches"]))
        self.assertTrue(all("record" not in row and "expand" in row for row in default[0]["matches"]))
        self.assertIn("positive", below[0])
        self.assertLessEqual(large[1], SEARCH_LIMIT)
        self.assertEqual((large[0]["page"]["total"], large[0]["page"]["next_offset"]), (25, len(large[0]["matches"])))
        self.assertIn("detail", wrong[0])
        self.assertIn("aliases", wrong_type[0])
        self.assertIn("0 for no limit", negative[0])
        self.assertEqual(self.state(), before)
        hook = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/eng_sk.py", "hook"], cwd=self.project,
            input=wire({"hook_event_name": "UserPromptSubmit", "prompt": "Please search the project archive",
                        "host_capabilities": {"context_bytes": 4096, "references": 8}}),
            capture_output=True, timeout=15, check=True,
        ).stdout
        self.assertLessEqual(len(hook), 4096)
        self.assertLessEqual(inventory[1] + maximum[1], 24576)
        self.assertLessEqual(inventory[1] + maximum[1] + len(hook), 28672)
        print(f"I4 public result bytes: inventory={inventory[1]} compact_search={maximum[1]} "
              f"full_search={whole[1]} controlled_hook={len(hook)}", flush=True)

    def test_collector_compact_budgets_and_inventory_continuation(self):
        names = [f"source-{number:03}" for number in range(81)]
        self.catalog({name: self.database(name) for name in names})
        before = self.state()
        calls = []

        lookup = dict(term="needle", sources=names, page_size=10, detail="references", reply_bytes=SEARCH_LIMIT)
        result = dict(lookup=lookup, catalog_gaps=[], evidence_policy={"required": ["target"], "supporting": []})
        requirement = self.item(kb=names[-1], record_id="item-000",
                                matching={"scope": "fixture", "edition_id": "edition"})
        contract = dict(evidence_requirements={"target": requirement}, require_search=True)
        initial = dict(detail="references", aliases=names, reply_bytes=0)
        search = dict(lookup, sources=names[:80])
        with self.coordinator() as dispatch:
            def call(_context, tool, args):
                calls.append((tool, args))
                return dispatch(tool, **args)

            operations.catalogue_evidence(call, contract, {}, result)
            self.assertEqual(calls, [("list_kbs", initial), ("search_kbs", search)])
            cursor = result["inventory_coverage"]["next_lookup"]
            page = result["inventory_coverage"]["page"]
            self.assertEqual(cursor, dict(tool="list_kbs", arguments=dict(
                initial, snapshot=page["snapshot"], offset=page["next_offset"])))
            restart = result["inventory_coverage"]["restart_lookup"]
            self.assertEqual(restart, dict(tool="list_kbs", arguments=dict(initial, offset=0)))
            required, = result["required_evidence"]
            self.assertEqual(required["status"], "UNKNOWN")
            self.assertEqual(required["lookup_status"], "alias_unprobed")
            self.assertEqual(required["next_lookup"], cursor)
            self.assertEqual(required["restart_lookup"], restart)
            self.assertNotIn("inventory_recovery", result)
            remaining = call(None, cursor["tool"], cursor["arguments"])
            self.assertEqual([row["kb"] for row in remaining["aliases"]], names[80:])
        with self.coordinator() as dispatch:
            with self.assertRaisesRegex(ValueError, "inventory snapshot mismatch"):
                dispatch(cursor["tool"], **cursor["arguments"])
            restarted = dispatch(restart["tool"], **restart["arguments"])
            restarted_page = restarted["page"]
            self.assertEqual(restarted_page["offset"], 0)
            next_page = dispatch("list_kbs", **dict(
                initial, snapshot=restarted_page["snapshot"], offset=restarted_page["next_offset"]))
            self.assertEqual([row["kb"] for row in next_page["aliases"]], names[80:])
            verified = operations.recall_required_item(
                lambda _context, tool, args: dispatch(tool, **args), "target", requirement,
                {row["kb"]: row for row in next_page["aliases"]},
            )
            self.assertEqual(verified["status"], "PASS")
        ((_, inventory_size), (_, search_size)) = self.public(calls[:2])
        self.assertGreater(inventory_size, 0)
        self.assertLessEqual(search_size, SEARCH_LIMIT)
        self.assertEqual(self.state(), before)
        print(f"I4 collector result bytes: inventory={inventory_size} search={search_size}", flush=True)

    def test_launcher_bounds_initial_aliases_and_recovers_later_required_search(self):
        names = [f"source-{number:03}" for number in range(81)]
        paths = {name: self.database(name) for name in names}
        for path in paths.values():
            self.assertEqual(build_index(path)["status"], "ready")
        self.catalog(paths)
        before = self.state()
        for aliases in (names[:80], names):
            with self.subTest(aliases=len(aliases)):
                plain, calls = self.measured_evidence("search", None, aliases=aliases, extras={"term": "needle"})
                expected = (["list_kbs", "search_kbs", "list_kbs", "search_kbs"]
                            if aliases == names else ["list_kbs", "search_kbs"])
                self.assertEqual([tool for tool, _, _ in calls], expected)
                self.assertEqual(calls[1][1]["sources"], names[:80])
                coverage = plain["inventory_coverage"]
                if aliases == names:
                    self.assertEqual(plain["search_scope"]["status"], "separate")
                    self.assertEqual(calls[2][1]["offset"], 80)
                    self.assertEqual(calls[3][1]["sources"], names[-1:])
                    self.assertNotIn("next_lookup", coverage)
                else:
                    self.assertNotIn("next_lookup", coverage)

        specs = {"source-scope": self.item(kb=names[-1], record_id="item-000", matching={"scope": "fixture"}),
                 "independent": self.item(kb=names[0], record_id="item-000", matching={"scope": "fixture"})}
        extras = {"term": "needle", "require_search": True}
        raw_coordinator = mcp_catalog.coordinator

        @contextmanager
        def interrupted(*args, **kwargs):
            with raw_coordinator(*args, **kwargs) as (call, proof):
                def checked(context, tool, parameters):
                    if tool == "search_kbs" and parameters.get("sources") == names[-1:] and parameters["term"] == "needle":
                        raise ValueError("synthetic later search failure")
                    return call(context, tool, parameters)
                yield checked, proof

        with patch.object(mcp_catalog, "coordinator", side_effect=interrupted):
            failed, failed_calls = self.measured_evidence("search", specs, aliases=names, extras=extras)
        self.assertTrue(failed_calls[1][2]["matches"])
        contract = extras | {"evidence_requirements": specs}
        with self.assertRaisesRegex(ValueError, "^required evidence did not pass$"):
            operations.required_pins(contract, failed)
        self.assertEqual(failed["evidence_status"], "UNKNOWN")
        self.assertEqual(failed["search_scope"]["status"], "partial")
        self.assertIn("synthetic later search failure", failed["catalog_gaps"])
        self.assertEqual(failed["additional_searches"][0]["arguments"]["sources"], names[-1:])
        self.assertEqual(failed["additional_searches"][0]["result"],
                         {"outcome": "incomplete", "sources": [], "matches": []})
        self.assertEqual(next(row for row in failed["required_evidence"] if row["id"] == "independent")["status"], "PASS")
        recovered, calls = self.measured_evidence("search", specs, aliases=names, extras=extras)
        self.assertEqual([tool for tool, _, _ in calls[:3]], ["list_kbs", "search_kbs", "list_kbs"])
        self.assertEqual(calls[1][1]["sources"], names[:80])
        self.assertEqual(calls[2][1]["offset"], 80)
        self.assertEqual(recovered["search"]["outcome"], "complete")
        self.assertTrue(operations.required_pins(contract, recovered))
        self.assertEqual(recovered["additional_searches"][0]["arguments"]["sources"], names[-1:])
        later, = recovered["additional_searches"]
        complete = later["result"]
        self.assertEqual(complete["outcome"], "complete")
        without_revision = dict(complete, sources=[
            dict(source, revision=None) if source["kb"] == names[-1] else source
            for source in complete["sources"]
        ])
        unpinned = dict(recovered, additional_searches=[dict(later, result=without_revision)])
        with self.assertRaisesRegex(ValueError, "^missing required source revision$"):
            operations.required_pins(contract, unpinned)
        match, = complete["matches"]
        search_contract = {"require_search": True}
        label = f"{match['kind']} {match['id']} of {names[-1]}"
        changed_match = dict(match, record_sha256="b" * 64)
        changed = dict(recovered, additional_searches=[dict(later, result=dict(complete, matches=[changed_match]))])
        self.assertIn(f"{label}: content", operations.evidence_changes(search_contract, recovered, changed))
        removed = dict(recovered, additional_searches=[dict(later, result=dict(complete, matches=[]))])
        self.assertIn(f"{label}: no longer found", operations.evidence_changes(search_contract, recovered, removed))
        incomplete = dict(recovered, additional_searches=[dict(later, result=dict(complete, matches=[], outcome="incomplete"))])
        self.assertNotIn(f"{label}: no longer found", operations.evidence_changes(search_contract, recovered, incomplete))
        updated_state = dict(match, record_state={"superseded_by": "later-fixture"})
        with_state = dict(recovered, additional_searches=[dict(later, result=dict(complete, matches=[updated_state]))])
        self.assertIn(dict(kind=match["kind"], id=match["id"], kb=names[-1], superseded_by="later-fixture"),
                      operations.source_state(search_contract, with_state))
        self.assertEqual({row["id"]: row["provisions"][0]["pin"]["kb"] for row in recovered["required_evidence"]},
                         {"source-scope": names[-1], "independent": names[0]})
        self.assertEqual(self.state(), before)

    def test_launcher_restarts_after_inventory_reports_changed_source(self):
        names = [f"source-{number:03}" for number in range(81)]
        paths = {name: self.database(name) for name in names}
        for path in paths.values():
            self.assertEqual(build_index(path)["status"], "ready")
        self.catalog(paths)
        contract = dict(term="needle", require_search=True)
        original, _ = self.measured_evidence("search", None, aliases=names, extras=contract)
        original_pins = operations.required_pins(contract, original)
        raw_coordinator = mcp_catalog.coordinator

        for marker in ("changed_during_call", "changed_after_an_earlier_page"):
            with self.subTest(marker=marker):
                mutations = []

                @contextmanager
                def changed(*args, **kwargs):
                    with raw_coordinator(*args, **kwargs) as (call, proof):
                        def checked(context, tool, parameters):
                            reply = call(context, tool, parameters)
                            if marker == "changed_during_call" and tool == "list_kbs" and not parameters.get("offset"):
                                return dict(reply, changed_during_call=names[:1])
                            if (marker == "changed_after_an_earlier_page" and tool == "search_kbs"
                                    and parameters.get("sources") == names[:80] and not mutations):
                                self.assertIn(names[0], {row["kb"] for row in reply["matches"]})
                                rules = [dict(kb=alias, id=f"rule-{alias}", condition="fixture applies",
                                              action="Inspect fixture") for alias in names[:2]]
                                gaps = [dict(kb=alias, reason="fixture record unavailable")
                                        for alias in names[:2]]
                                reply = dict(reply, gaps=[*gaps, {"reason": "unscoped gap"}],
                                             related_rules=dict(information="INCOMPLETE", rules=rules,
                                                                gaps=gaps, total=len(rules),
                                                                page={"snapshot": "synthetic-rule-page",
                                                                      "next_offset": 2}))
                                with closing(sqlite3.connect(paths[names[0]])) as db:
                                    db.execute("UPDATE source_statement SET statement_text='fixture needle updated'")
                                    db.commit()
                                mutations.append(names[0])
                            return reply
                        yield checked, proof

                with patch.object(mcp_catalog, "coordinator", side_effect=changed):
                    failed, calls = self.measured_evidence("search", None, aliases=names, extras=contract)
                self.assertIn(names[:1], [reply.get(marker) for tool, _, reply in calls if tool == "list_kbs"])
                self.assertEqual(failed["search_scope"]["stale_sources"], names[:1])
                self.assertEqual(failed["search_scope"]["status"], "partial")
                self.assertNotIn(names[0], {row["kb"] for row in failed["search"]["matches"]})
                self.assertIn(names[1], {row["kb"] for row in failed["search"]["matches"]})
                if marker == "changed_after_an_earlier_page":
                    partial = failed["search"]
                    self.assertNotIn("page", partial)
                    self.assertEqual(partial["gaps"], [dict(kb=names[1], reason="fixture record unavailable")])
                    self.assertEqual(partial["related_rules"], dict(
                        information="INCOMPLETE",
                        rules=[dict(kb=names[1], id=f"rule-{names[1]}", condition="fixture applies",
                                    action="Inspect fixture")],
                        gaps=[dict(kb=names[1], reason="fixture record unavailable")]))
                inventory = failed["inventory_coverage"]
                self.assertIsNone(inventory["page"]["snapshot"])
                self.assertNotIn("next_lookup", inventory)
                self.assertEqual(inventory["restart_lookup"], dict(tool="list_kbs",
                                 arguments=dict(calls[0][1], offset=0)))
                with self.assertRaises(ValueError):
                    operations.required_pins(contract, failed)
                self.assertFalse(any("no longer found" in row for row in operations.evidence_changes(
                    contract, original, failed)))

        self.assertEqual(build_index(paths[names[0]])["status"], "ready")
        recovered, calls = self.measured_evidence("search", None, aliases=names, extras=contract)
        self.assertEqual(calls[0][1].get("offset", 0), 0)
        self.assertEqual(recovered["search"]["outcome"], "complete")
        self.assertNotEqual(operations.required_pins(contract, recovered), original_pins)

    def test_lazy_inventory_and_exact_alias_independent_of_growth(self):
        records = {f"alias-{n:03}": self.database(f"alias-{n:03}") for n in range(127)}
        records["target-final"] = self.database("target-final", body="unique required clause")
        for size in (1, 8, 9, 128):
            with self.subTest(aliases=size):
                chosen = [*list(records)[:size - 1], "target-final"]
                self.catalog({alias: records[alias] for alias in reversed(chosen)})
                with patch.object(collection_store, "dbopen", wraps=collection_store.dbopen) as opened, self.coordinator() as call:
                    self.assertEqual(opened.call_count, 0)
                    page_options = {"detail": "references", "aliases": list(reversed(chosen)), "limit": 8}
                    page = call("list_kbs", **page_options)
                    self.assertEqual(opened.call_count, min(8, size))
                    self.assertEqual([r["kb"] for r in page["aliases"]], sorted(chosen)[:8])
                    seen = [r["kb"] for r in page["aliases"]]
                    while page["page"]["next_offset"] is not None:
                        opened.reset_mock()
                        offset = page["page"]["next_offset"]
                        self.assertEqual(offset, len(seen))
                        snapshot = page["page"]["snapshot"]
                        page = call("list_kbs", **page_options, offset=offset, snapshot=snapshot)
                        self.assertEqual(page["page"]["snapshot"], snapshot)
                        self.assertEqual(opened.call_count, min(8, size - offset))
                        seen.extend(r["kb"] for r in page["aliases"])
                    self.assertEqual(seen, sorted(chosen))
                    whole = call("list_kbs", detail="references", limit=0, reply_bytes=0)
                    self.assertLessEqual(set(chosen), {r["kb"] for r in whole["aliases"]})
                    self.assertFalse(whole["page"]["has_more"])
                    opened.reset_mock()
                    with patch.object(mcp_catalog, "catalog_file_stamp", wraps=mcp_catalog.catalog_file_stamp) as stamped:
                        exact = call("list_kbs", detail="references", aliases=["target-final"])
                    self.assertEqual({entry.args[0] for entry in stamped.call_args_list}, {records["target-final"]})
                    self.assertEqual([r["kb"] for r in exact["aliases"]], ["target-final"])
                    self.assertEqual(exact["aliases"][0]["availability"], "available")
                    self.assertEqual(opened.call_count, 1)
                    result = call("search_kbs", detail="references", sources=["target-final"], term="item-000",
                                  mode="exact", kinds=["statement"])
                    self.assertEqual(identities(result["matches"]),
                                     [("target-final", "statement", "item-000", None)])

    def test_inventory_states_and_permission_recheck_through_exact_expansion(self):
        path = self.database("healthy")
        private = self.project / "private.sqlite3"
        with closing(sqlite3.connect(private)) as db:
            db.executescript(PRIVATE_SCHEMA)
            db.commit()
        self.catalog({"healthy": path, "denied": private, "unavailable": self.project / "absent.sqlite3"})
        selection = ["missing", "denied", "unavailable", "healthy"]
        with self.coordinator() as call:
            inventory = call("list_kbs", detail="references", aliases=selection)
            self.assertEqual({row["kb"]: row["availability"] for row in inventory["aliases"]},
                             {"missing": "absent", "denied": "denied", "unavailable": "unavailable",
                              "healthy": "available"})
            self.assertNotIn(str(self.project), json.dumps(inventory))
            request = dict(detail="references", sources=["healthy"], term="item-000", mode="exact")
            result = call("search_kbs", **request)
            ref, = result["matches"]
            expansion = ref["expand"]
            source = call(expansion["tool"], **expansion["arguments"])["result"]
            self.assertEqual((source["statement_id"], source["edition_id"], source["locator"]),
                             ("item-000", "edition", "Section 2"))
            self.assertIn("fixture needle", source["statement_text"])

            project_policy = self.project / ".engineering-skills/policy.json"
            project_policy.parent.mkdir()
            project_policy.write_text('{"locations":["host"]}')
            for tool, args in (
                ("list_kbs", dict(detail="references", aliases=selection)),
                ("search_kbs", request),
                (expansion["tool"], expansion["arguments"]),
            ):
                with self.subTest(tool=tool), self.assertRaisesRegex(ValueError, "policy"):
                    call(tool, **args)
            self.assertEqual(control(self.store, "/eng_sk_status")["scope"], "project")
            project_policy.unlink()
            self.assertEqual(call(expansion["tool"], **expansion["arguments"])["result"], source)

    def test_authorized_private_exact_record_pin_rechecks_after_revocation(self):
        path = self.project / "private.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(PRIVATE_SCHEMA)
            db.executemany("INSERT INTO private_record(record_id,revision,access_scope,kind,content) "
                           "VALUES(?,1,'PROJECT','decision',?)",
                           [("note", "Private synthetic decision"), ("note-nearby", "Neighboring decision")])
            db.commit()
        path.chmod(0o600)
        owner = self.project / ".engineering-skills/data.json"
        owner.parent.mkdir()
        authorized = json.dumps({"inputs": [path.name]})
        owner.write_text(authorized)
        self.catalog({"selected-private": path})
        request = dict(detail="references", sources=["selected-private"], term="note", kinds=["private"], mode="exact")
        ((result, _),) = self.public([("search_kbs", request)])
        reference = next(row for row in result["matches"] if row["id"] == "note")
        pointer = reference["expand"]
        self.assertEqual(pointer["tool"], "private_record_exact")
        args = pointer["arguments"]
        ((expanded, _),) = self.public([(pointer["tool"], args)])
        self.assertEqual(expanded["result"]["record_id"], "note")
        self.assertEqual(expanded["result"]["revision"], 1)
        self.assertEqual(expanded["result"]["content"], "Private synthetic decision")
        owner.write_text("{}")
        ((failure, _),) = self.public([(pointer["tool"], args)], errors=(1,))
        self.assertNotIn("Private synthetic decision", failure)
        owner.write_text(authorized)
        ((restored, _),) = self.public([(pointer["tool"], args)])
        self.assertEqual(restored, expanded)

    def test_inventory_snapshot_rejects_a_changed_catalog_and_names_a_changed_file(self):
        paths = {alias: self.database(alias) for alias in ("alpha", "beta", "gamma")}
        configured = {"alpha": paths["alpha"], "beta": paths["beta"]}
        self.catalog(configured)
        with self.coordinator() as call:
            options = {"detail": "references", "limit": 1}
            page = call("list_kbs", **options)
            old = {"snapshot": page["page"]["snapshot"], "offset": page["page"]["next_offset"]}
            self.catalog(paths)
            with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
                call("list_kbs", **options, **old)
            recovered = call("list_kbs", **options)
            self.assertTrue(recovered["aliases"])
            pinned = {"snapshot": recovered["page"]["snapshot"], "offset": recovered["page"]["next_offset"]}
            with closing(sqlite3.connect(paths["alpha"])) as db:
                db.execute("UPDATE source_statement SET statement_text='changed clause'")
                db.commit()
            later = call("list_kbs", **options, **pinned)
            self.assertEqual([row["kb"] for row in later["aliases"]], ["beta"])
            self.assertEqual(later["changed_after_an_earlier_page"], ["alpha"])
            exact = call("list_kbs", detail="references", aliases=["beta"])
            self.assertEqual(exact["aliases"][0]["availability"], "available")

    def test_compact_search_scope_does_not_probe_beyond_exact_aliases(self):
        aliases = [f"alias-{n}" for n in range(9)]
        self.catalog({alias: self.database(alias) for alias in aliases})
        with patch.object(collection_store, "dbopen", wraps=collection_store.dbopen) as opened, self.coordinator() as call:
            for selection in (None, [], [aliases[0], aliases[0]]):
                with self.subTest(selection=selection):
                    args = {"sources": selection} if selection is not None else {}
                    result = call("search_kbs", detail="references", term="needle", **args)
                    self.assertEqual(result["diagnostic"], "explicit-local-alias-selection-required")
                    self.assertEqual(result["next_lookup"]["tool"], "list_kbs")
                    self.assertEqual(opened.call_count, 0)
            for selection in (aliases[:1], aliases):
                with self.subTest(selection=selection):
                    opened.reset_mock()
                    result = call("search_kbs", detail="references", term="needle", sources=selection)
                    self.assertEqual(result["outcome"], "complete")
                    self.assertEqual(opened.call_count, len(selection))
                    self.assertEqual({row["kb"] for row in result["sources"]}, set(selection))
                    self.assertEqual(result["selected"], selection)
                    matches, _ = self.search_pages(
                        call, dict(detail="references", term="needle", sources=selection))
                    self.assertEqual({row["kb"] for row in matches}, set(selection))

    def test_a_compact_search_without_exact_sources_gives_its_cause_and_a_call_that_answers(self):
        aliases = ["alpha", "beta"]
        self.catalog({alias: self.database(alias) for alias in aliases})
        cases = (
            (dict(), "this call names none", set(aliases)),
            (dict(sources=[]), "this call names none", set(aliases)),
            (dict(sources=["alpha", "bad name"]), "no alias: bad name", {"alpha"}),
            (dict(sources=["beta", "alpha", "beta"]), "more than one time: beta", set(aliases)),
            (dict(sources=["alpha"], access="live", public_query="needle"), "no external provider", {"alpha"}),
        )
        with patch.object(collection_store, "dbopen", wraps=collection_store.dbopen) as opened, self.coordinator() as call:
            known = {row["kb"] for row in call("list_kbs", detail="references")["aliases"]}
            for args, cause, selected in cases:
                with self.subTest(args=args):
                    opened.reset_mock()
                    reply = call("search_kbs", detail="references", term="needle", page_size=5, **args)
                    self.assertEqual(opened.call_count, 0)
                    self.assertEqual((reply["outcome"], reply["diagnostic"]), ("incomplete", "explicit-local-alias-selection-required"))
                    self.assertIn(cause, reply["reason"])
                    self.assertEqual(set(reply["aliases"]), known)
                    following = reply["next_call"]
                    self.assertEqual({name: following["arguments"][name] for name in ("term", "page_size", "detail")},
                                     dict(term="needle", page_size=5, detail="references"))
                    answer = call(following["tool"], **following["arguments"])
                    self.assertNotIn("diagnostic", answer)
                    self.assertEqual({row["kb"] for row in answer["matches"]}, selected)

    def test_a_compact_search_without_sources_keeps_the_size_limit_in_a_long_catalog(self):
        from resource_mcp import result_bytes
        file = self.database("alpha")
        aliases = [f"invented-knowledge-base-{n:04}" for n in range(1500)]
        self.catalog(dict.fromkeys(aliases, file))
        with self.coordinator() as call:
            ask = lambda **args: call("search_kbs", detail="references", **{"term": "needle", **args})  # noqa: E731
            whole = ask(reply_bytes=0)
            total = len(whole["aliases"])
            self.assertGreaterEqual(total, 1500)
            self.assertNotIn("aliases_total", whole)
            for args in (dict(), dict(reply_bytes=SEARCH_LIMIT), dict(reply_bytes=3000)):
                with self.subTest(args=args):
                    reply = ask(**args)
                    count = len(reply["aliases"])
                    self.assertLessEqual(result_bytes(reply), args.get("reply_bytes", 163_840))
                    self.assertEqual((reply["aliases"], reply["aliases_total"]), (whole["aliases"][:count], total))
                    self.assertGreater(count, 0)
                    self.assertEqual(reply["next_call"]["arguments"]["sources"], reply["aliases"])
                    self.assertIn(f"{count} of {total} aliases", reply["reason"])
                    rest = reply["next_lookup"]
                    self.assertEqual(rest, dict(tool="list_kbs", arguments=dict(detail="references")))
            # The names of the caller stay in the next call, and a request text above the limit is not repeated.
            named = ask(sources=[aliases[7], aliases[7]], reply_bytes=SEARCH_LIMIT)
            self.assertEqual(named["next_call"]["arguments"]["sources"], [aliases[7]])
            long = ask(term="x" * 30000, reply_bytes=SEARCH_LIMIT)
            self.assertLessEqual(result_bytes(long), SEARCH_LIMIT)
            self.assertEqual((long["aliases"], long["aliases_total"]), ([], total))
            self.assertNotIn("next_call", long)
            self.assertIn("reply_bytes 0 sets no limit", long["reason"])

    def test_the_text_of_sources_states_the_two_details(self):
        text = mcp_catalog.TOOL_ARGUMENTS["search_kbs"]["sources"]
        self.assertIn("With detail full, an empty or missing list selects every alias", text)
        self.assertIn("a call without a name searches nothing", text)

    def search_pages(self, call, arguments):
        result = []
        seen = set()
        offset = 0
        args = arguments
        while True:
            page = call("search_kbs", **args)
            current = page["page"]
            self.assertEqual(current["offset"], offset)
            for identity in identities(page["matches"]):
                self.assertNotIn(identity, seen)
                seen.add(identity)
            result.extend(page["matches"])
            if not current["has_more"]:
                return result, page
            self.assertTrue(current["snapshot"])
            self.assertGreater(current["next_offset"], offset)
            offset = current["next_offset"]
            args = dict(arguments, snapshot=current["snapshot"], offset=offset)

    def test_multibyte_cut_order_parity_partial_and_source_pin_recovery(self):
        locators = [f"§{n}" if n < 3 else f"§{n}" + ('棚"\\' * 170) for n in range(45)]
        main = self.database("fixture", len(locators), locators=locators)
        self.catalog({"fixture": main, "lost": self.project / "lost.sqlite3"})
        args = dict(sources=["fixture"], term="needle", kinds=["statement"], page_size=20)
        before = self.state()
        with self.coordinator() as call:
            full, _ = self.search_pages(call, args)
            compact, _ = self.search_pages(call, dict(args, detail="references", reply_bytes=SEARCH_LIMIT))
            self.assertEqual(len(full), len(locators))
            self.assertEqual(identities(full), identities(compact))
            first = call("search_kbs", **dict(args, detail="references", reply_bytes=SEARCH_LIMIT))
            self.assertLess(len(first["matches"]), 20)
            self.assertEqual(first["page"]["page_size"], 20)
            following = call("search_kbs", **dict(args, detail="references", offset=len(first["matches"]),
                                                  snapshot=first["page"]["snapshot"]))
            almost = dict(first, matches=first["matches"] + following["matches"][:1])
            almost["page"] = dict(first["page"], next_offset=len(almost["matches"]))
            duplicated = {"content": [{"type": "text", "text": wire(almost).decode()}],
                          "structuredContent": {"result": almost}, "isError": False}
            self.assertGreater(len(wire(duplicated)), SEARCH_LIMIT)
            self.assertEqual(first["page"]["next_offset"], len(first["matches"]))
            self.assertEqual(len(identities(compact)), len(set(identities(compact))))
            for filter_change in ({"detail": "full"}, {"page_size": 5}, {"term": "other"},
                                  {"kinds": ["passage"]}, {"sources": ["lost"]}):
                with self.subTest(change=filter_change), self.assertRaisesRegex(ValueError, "snapshot"):
                    call("search_kbs", **(dict(args, detail="references") | {
                        "offset": first["page"]["next_offset"], "snapshot": first["page"]["snapshot"],
                    } | filter_change))
            partial = call("search_kbs", **(dict(args, detail="references") | {"sources": ["fixture", "lost"]}))
            self.assertEqual(partial["outcome"], "incomplete")
            self.assertIsNone(partial["page"]["snapshot"])
            self.assertEqual(partial["page"]["next_offset"], len(partial["matches"]))
            self.assertEqual(partial["page"]["continuation"], "unavailable")
            rest = call("search_kbs", **(dict(args, detail="references") | {
                "sources": ["fixture", "lost"], "offset": partial["page"]["next_offset"]}))
            self.assertEqual(rest["page"]["order"], "not checked")
            self.assertEqual(identities(partial["matches"] + rest["matches"]), identities(full)[:40])
            self.assertTrue(partial["matches"])
            self.assertEqual(self.state(), before)
            expansion = compact[-1]["expand"]
            source = call(expansion["tool"], **expansion["arguments"])["result"]
            self.assertEqual(source["locator"], locators[-1])
            self.assertIn("fixture needle", source["statement_text"])
            with closing(sqlite3.connect(main)) as db:
                db.execute("UPDATE source_statement SET statement_text='fixture needle updated' "
                           "WHERE statement_id='item-044'")
                db.commit()
            with self.assertRaisesRegex(ValueError, "revision"):
                call(expansion["tool"], **expansion["arguments"])
            replay, _ = self.search_pages(call, dict(args, detail="references"))
            self.assertEqual(identities(replay), identities(compact))
            recovered = replay[-1]["expand"]
            self.assertIn("updated", call(recovered["tool"], **recovered["arguments"])["result"]["statement_text"])
        ((_, result_bytes),) = self.public([("search_kbs", dict(args, detail="references", reply_bytes=SEARCH_LIMIT))])
        self.assertLessEqual(result_bytes, SEARCH_LIMIT)

    def test_projection_expands_the_exact_passage_fact_media_and_discovery_page(self):
        path = self.database("fixture")
        with closing(sqlite3.connect(path)) as db:
            for schema in ("ontology.sql", "media_reference.sql", "discovery.sql"):
                db.executescript((ROOT / "kb" / schema).read_text())
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator,summary) "
                       "VALUES('P1','section','item-000','Paragraph 2','Passage summary')")
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                           "VALUES(?,'fixture','hasLabel',?,'literal','en','asserted','P1')",
                           [("F1", "fixture evidence"), ("F10", "neighboring evidence")])
            db.execute("INSERT INTO media_reference(media_reference_id,provider,record_id,revision,canonical_uri,"
                       "media_type,mime_type,title,observed_at,source_statement_id,locator_json) "
                       "VALUES('Media1','fixture','record','A','urn:fixture:media','drawing','image/png',"
                       "'Fixture drawing','2026-01-01','item-000',?)", (json.dumps({"page": 2}),))
            db.execute("INSERT INTO media_segment(segment_id,media_reference_id,segment_type,page_number,text) "
                       "VALUES('segment','Media1','figure',2,'Fixture drawing section')")
            db.execute("INSERT INTO discovery_source(source_id,edition_id,source_kind,discovery_status,text_status,"
                       "ocr_status,updated_at) VALUES('manual','edition','pdf','complete','verified','none','2026-01-01')")
            db.executemany("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,"
                           "locator,page_number,content,discovery_status,text_status,ocr_status,created_at) "
                           "VALUES(?,'manual','edition',?,'pdf',?,?,?,'complete','verified','none','2026-01-01')",
                           [(f"page-{n:03}", "0" * 64, f"Page {n}", n,
                             "Distinct late physical passage" if n == 101 else "Earlier page")
                            for n in range(1, 102)])
            db.commit()
        self.catalog({"fixture": path})
        specs = [
            ("passage", "P1", "P1"),
            ("fact", "F1", "F1"),
            ("media", "Fixture drawing", "Media1"),
            ("discovery", "Distinct late physical passage", "page-101"),
        ]
        before = self.state()
        for kind, term, identifier in specs:
            with self.subTest(kind=kind):
                ((result, size),) = self.public([("search_kbs", dict(
                    detail="references", sources=["fixture"], term=term, kinds=[kind]))])
                self.assertLessEqual(size, SEARCH_LIMIT)
                ref = next(row for row in result["matches"] if row["id"] == identifier)
                self.assertNotIn("record", ref)
                pointer = ref["expand"]
                ((read, _),) = self.public([(pointer["tool"], pointer["arguments"])])
                source = read["result"]
                self.assertEqual(read["kb"], "fixture")
                if kind == "passage":
                    self.assertEqual((source["passage_id"], source["statement_id"], source["locator"]),
                                     ("P1", "item-000", "Paragraph 2"))
                elif kind == "fact":
                    self.assertEqual(source["fact_id"], "F1")
                elif kind == "media":
                    self.assertEqual(source["media_reference_id"], "Media1")
                    self.assertEqual(source["segments"][0]["text"], "Fixture drawing section")
                else:
                    record, = source["records"]
                    self.assertEqual(record["discovery_id"], "page-101")
                    self.assertIn("Distinct late physical passage", record["content"])
        self.assertEqual(self.state(), before)

    def test_exact_row_too_large_and_pages_past_400(self):
        huge = self.database("huge", locator='棚"\\' * 7000)
        boundary = self.database("many", count=432)
        self.catalog({"huge": huge, "many": boundary})
        request = dict(detail="references", sources=["huge"], term="item-000", mode="exact", kinds=["statement"],
                       reply_bytes=SEARCH_LIMIT)
        ((result, size),) = self.public([("search_kbs", request)])
        self.assertLessEqual(size, SEARCH_LIMIT)
        self.assertEqual(result["diagnostic"], "reference-envelope-limit")
        self.assertEqual(result["blocked_reference"]["id"], "item-000")
        self.assertEqual(result["page"]["offset"], 0)
        self.assertIsNone(result["page"]["next_offset"])
        self.assertEqual(result["next_lookup"]["tool"], "statement_source")

        args = dict(detail="references", sources=["many"], term="needle", kinds=["statement"], page_size=20)
        with self.coordinator() as call:
            first = call("search_kbs", **args)
            snapshot = first["page"]["snapshot"]
            last = call("search_kbs", **dict(args, offset=400, snapshot=snapshot))
            preceding = call("search_kbs", **dict(args, offset=399, snapshot=snapshot))
            self.assertTrue(last["page"]["has_more"])
            self.assertEqual(last["page"]["total"], 432)
            self.assertEqual(identities(preceding["matches"][1:]), identities(last["matches"][:-1]))
            matches, final = self.search_pages(call, args)
            self.assertEqual(len(set(identities(matches))), 432)
            expected = {("many", "statement", f"item-{n:03}", None) for n in range(432)}
            self.assertEqual(set(identities(matches)), expected)
            larger, _ = self.search_pages(call, dict(args, page_size=100))
            self.assertEqual(identities(larger), identities(matches))
            self.assertFalse(final["page"]["has_more"])
            with self.assertRaisesRegex(ValueError, "offset"):
                call("search_kbs", **dict(args, offset=-1, snapshot=snapshot))

    def test_record_read_gap_does_not_repeat_ranked_results(self):
        from catalog_search import resolve

        self.catalog({"fixture": self.database("fixture", count=6)})
        args = dict(detail="references", sources=["fixture"], term="needle", kinds=["statement"], page_size=3)

        def selective_read(key, *rest):
            if key[2] == "item-001":
                raise ValueError("fixture record read gap")
            return resolve(key, *rest)

        with self.coordinator() as call:
            with patch("catalog_search.resolve", side_effect=selective_read):
                first = call("search_kbs", **args)
                self.assertEqual(first["outcome"], "incomplete")
                self.assertEqual([row["id"] for row in first["matches"]], ["item-000", "item-002"])
                self.assertEqual([(row["id"], row["offset"]) for row in first["gaps"]], [("item-001", 1)])
                page = first["page"]
                self.assertEqual(page["next_offset"], 3)
                second = call("search_kbs", **dict(args, offset=page["next_offset"], snapshot=page["snapshot"]))
                self.assertEqual([row["id"] for row in second["matches"]], ["item-003", "item-004", "item-005"])
                self.assertFalse(second["page"]["has_more"])
                pointer = second["matches"][-1]["expand"]
                self.assertEqual(call(pointer["tool"], **pointer["arguments"])["result"]["statement_id"], "item-005")
            recovered = call("search_kbs", **args)
            self.assertEqual([row["id"] for row in recovered["matches"]], ["item-000", "item-001", "item-002"])

    def test_wire_budget_with_no_exact_lookup_cannot_skip_a_rank(self):
        base = dict(outcome="complete", page=dict(offset=400, snapshot="pin", has_more=True, next_offset=402))
        rows = [
            dict(kb="fixture", kind="statement", id="a", expand=dict(
                tool="statement_source", arguments=dict(kb="fixture", id="a", source_revision="x" * 64))),
            dict(kb="fixture", kind="statement", id="b"),
        ]
        with self.assertRaisesRegex(ValueError, "too small for a compact page diagnostic"):
            compact_page(base, rows, "matches", wire_limit=1, diagnostic_tool="search_kbs")
        reply = compact_page(base, rows, "matches", wire_limit=500, diagnostic_tool="search_kbs")
        self.assertEqual(reply["outcome"], "incomplete")
        self.assertEqual(reply["diagnostic"], "reference-envelope-limit")
        self.assertEqual(reply["page"]["offset"], 400)
        self.assertIsNone(reply["page"].get("next_offset"))
        self.assertNotIn("next_lookup", reply)
        self.assertEqual(reply["matches"], [])
        rows[0] = dict(rows[0], expand=None, id="a" * 1400)
        retry = compact_page(base, rows, "matches", wire_limit=1000, diagnostic_tool="search_kbs")
        self.assertEqual(retry["outcome"], "incomplete")
        self.assertEqual(retry["page"]["offset"], 400)
        self.assertEqual(retry["page"]["continuation"], "unavailable")
        self.assertTrue(retry["page"]["has_more"])
        self.assertIsNone(retry["page"]["next_offset"])
        self.assertEqual(retry["next_lookup"]["action"], "retry the same page with a larger reply_bytes")

    def test_tiny_inventory_diagnostic_keeps_exact_alias_and_recovers_same_offset(self):
        self.catalog({name: self.database(name) for name in ("alpha", "beta")})
        args = dict(detail="references", aliases=["alpha", "beta"], limit=1)
        before = self.state()
        tiny, retry, independent, impossible = self.public([
            ("list_kbs", dict(args, reply_bytes=400)),
            ("list_kbs", dict(args, offset=0, reply_bytes=INVENTORY_LIMIT)),
            ("list_kbs", dict(args, aliases=["beta"], reply_bytes=INVENTORY_LIMIT)),
            ("list_kbs", dict(args, reply_bytes=1)),
        ], errors=(4,))
        diagnostic, size = tiny
        self.assertLessEqual(size, 400)
        self.assertEqual(diagnostic["diagnostic"], "reference-envelope-limit")
        self.assertEqual(diagnostic["blocked_reference"]["kb"], "alpha")
        self.assertEqual(diagnostic["page"]["offset"], 0)
        self.assertIsNone(diagnostic["page"].get("next_offset"))
        self.assertNotIn("next_lookup", diagnostic)
        self.assertEqual(diagnostic["aliases"], [])
        self.assertEqual([row["kb"] for row in retry[0]["aliases"]], ["alpha"])
        self.assertEqual(retry[0]["page"]["next_offset"], 1)
        self.assertEqual([row["kb"] for row in independent[0]["aliases"]], ["beta"])
        self.assertIn("too small for a compact page diagnostic", impossible[0])
        self.assertEqual(self.state(), before)

    def test_compact_impact_keeps_paths_order_and_snapshot(self):
        fixture = self.database("fixture", count=26, body="fixture needle " + "棚" * 350)
        with closing(sqlite3.connect(fixture)) as db:
            relationships = [(f"item-{n:03}", "depends_on", "item-000") for n in range(1, 26)]
            relationships.append(("item-000", "depends_on", "item-001"))
            db.executemany("INSERT INTO statement_relationship VALUES(?,?,?,'fixture',NULL,NULL)", relationships)
            db.commit()
        self.catalog({"fixture": fixture})
        options = dict(kb="fixture", kind="statement", id="item-000", relations=["depends_on"], as_of="2026-01-01")
        full, compact = self.public([("impact", options), ("impact", dict(options, detail="references", limit=10,
                                                                                reply_bytes=SEARCH_LIMIT))])
        self.assertLessEqual(compact[1], SEARCH_LIMIT)
        self.assertLess(compact[1], full[1])
        self.assertEqual(compact[0]["kb"], "fixture")
        self.assertEqual(compact[0]["result"]["page"]["limit"], 10)
        self.assertTrue(compact[0]["result"]["dependents"])
        all_rows = []
        page = compact[0]["result"]
        with self.coordinator() as call:
            while True:
                all_rows.extend(page["dependents"])
                offset = page["page"]["next_offset"]
                if offset is None:
                    break
                self.assertEqual(offset, len(all_rows))
                snapshot = page["page"]["snapshot"]
                with self.assertRaisesRegex(ValueError, "snapshot|restart"):
                    call("impact", **dict(options, detail="references", limit=10, as_of="2026-01-02",
                                          offset=offset, snapshot=snapshot))
                page = call("impact", **dict(options, detail="references", limit=10, reply_bytes=SEARCH_LIMIT,
                                                offset=offset, snapshot=snapshot))["result"]
        self.assertEqual(identities(full[0]["result"]["dependents"]), identities(all_rows))
        self.assertEqual(wire([row["path"] for row in full[0]["result"]["dependents"]]),
                         wire([row["path"] for row in all_rows]))

    def test_stage_impact_checks_exact_root_revision_and_page_completeness(self):
        root = dict(kb="fixture", kind="resource", id="root", revision=1,
                    source_revision="catalog-new")
        pin = dict(kb="fixture", kind="resource", id="root", revision=1,
                   source_revision="catalog-old", resource_sha256="a" * 64)
        roots = {("fixture", "resource", "root", 1, "catalog-old"): pin}

        def run(root_revision, *, total_complete=True, unavailable=None, page_returned=None, fail=False):
            @contextmanager
            def coordinator(*args, **kwargs):
                def call(context, tool, parameters):
                    if tool == "list_kbs":
                        return {"aliases": [{"kb": "fixture", "availability": "available",
                                             "revision": "catalog-new", "impact_kinds": ["resource"]}]}
                    if tool == "get":
                        return {"kb": "fixture", "source_revision": "catalog-new",
                                "result": {"id": "root", "rev": 1}}
                    if tool == "impact":
                        if fail:
                            raise ValueError("snapshot moved")
                        page = {"offset": 0, "limit": 20, "snapshot": "snapshot-1", "has_more": False}
                        if page_returned is not None:
                            page["returned"] = page_returned
                        return {"kb": "fixture", "result": {
                            "root": dict(root, source_revision=root_revision), "dependents": [],
                            "unavailable": unavailable if unavailable is not None else [],
                            "total": 0, "total_complete": total_complete, "page": page,
                        }}
                    raise AssertionError(tool)
                yield call, {}

            with patch("mcp_catalog.coordinator", side_effect=coordinator):
                return operations.stage_kb_impacts(self.store, roots)

        changes, impacts = run("catalog-new")
        self.assertEqual(changes[0]["unknown"], False)
        self.assertEqual(impacts[0]["result"]["outcome"], "complete")
        for kwargs in (
            {"root_revision": "catalog-old"},
            {"root_revision": "catalog-new", "total_complete": False},
            {"root_revision": "catalog-new", "unavailable": [{"id": "missing"}]},
            {"root_revision": "catalog-new", "page_returned": 1},
            {"root_revision": "catalog-new", "fail": True},
        ):
            changes, impacts = run(**kwargs)
            self.assertTrue(changes[0]["unknown"])
            self.assertTrue(changes[0]["root_changed"])
            if impacts:
                self.assertEqual(impacts[0]["result"]["outcome"], "incomplete")

    def test_stage_impact_compares_provision_content_hash_separately(self):
        resource = {"id": "root", "rev": 1, "kind": "protocol", "goal": "whole resource"}
        content = "source provision text"
        pin = dict(kb="fixture", kind="resource", id="root", revision=1,
                   source_revision="catalog-old", content_sha256=digest(content), sha256="b" * 64)
        roots = {("fixture", "resource", "root", 1, "catalog-old"): pin}
        calls = []

        @contextmanager
        def coordinator(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append(tool)
                if tool == "list_kbs":
                    return {"aliases": [{"kb": "fixture", "availability": "available",
                                         "revision": "catalog-new", "impact_kinds": ["resource"]}]}
                if tool == "get":
                    return {"kb": "fixture", "source_revision": "catalog-new", "result": resource}
                if tool == "source":
                    return {"kb": "fixture", "source_revision": "catalog-new",
                            "result": {"id": "root", "rev": 1, "text": content}}
                raise AssertionError(tool)
            yield call, {}

        with patch("mcp_catalog.coordinator", side_effect=coordinator):
            changes, impacts = operations.stage_kb_impacts(self.store, roots)
        self.assertEqual(calls, ["list_kbs", "get", "source"])
        self.assertEqual(changes, [])
        self.assertEqual(impacts, [])

    def test_impact_cap_counts_catalog_wrapper_and_both_mcp_values(self):
        path = self.database("fixture", 2, locators=["root", "p"])
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO statement_relationship VALUES('item-001','depends_on','item-000',"
                       "'fixture',NULL,NULL)")
            db.commit()
        self.catalog({"fixture": path})
        arguments = dict(kb="fixture", kind="statement", id="item-000", relations=["depends_on"],
                         detail="references", reply_bytes=SEARCH_LIMIT)
        with self.coordinator() as call:
            normal = call("impact", **arguments)
        self.assertEqual(len(normal["result"]["dependents"]), 1)

        def encoded_size(result):
            return len(wire({"content": [{"type": "text", "text": wire(result).decode()}],
                             "structuredContent": {"result": result}, "isError": False}))
        # Tune one locator so the projected inner object can fit while the
        # duplicated transport representation with its KB wrapper cannot.
        inner_size = encoded_size(normal["result"])
        locator = "p" * (1 + (SEARCH_LIMIT - inner_size) // 2)
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE document_section SET locator=? WHERE section_id='section-001'", (locator,))
            db.commit()
        ((result, size),) = self.public([("impact", arguments)])
        self.assertLessEqual(size, SEARCH_LIMIT)
        self.assertEqual(result["result"]["diagnostic"], "reference-envelope-limit")
        self.assertEqual(result["result"]["blocked_reference"]["id"], "item-001")
        (tiny, tiny_size), = self.public([("impact", dict(arguments, reply_bytes=500))])
        self.assertLessEqual(tiny_size, 500)
        self.assertEqual(tiny["kb"], "fixture")
        diagnostic = tiny["result"]
        self.assertEqual(diagnostic["diagnostic"], "reference-envelope-limit")
        self.assertEqual(diagnostic["page"]["offset"], 0)
        self.assertIsNone(diagnostic["page"].get("next_offset"))
        self.assertNotIn("next_lookup", diagnostic)
        self.assertEqual(diagnostic["dependents"], [])
        (recovered, _), = self.public([("impact", dict(arguments, offset=0, reply_bytes=0))])
        self.assertEqual([row["id"] for row in recovered["result"]["dependents"]], ["item-001"])

    def test_shared_envelope_packer_reports_oversize_without_truncating(self):
        prior = dict(detail="references", outcome="complete", page=dict(
            offset=2, limit=8, snapshot="fixture", has_more=True, next_offset=None))
        alias = dict(kb="exact-alias", locator='棚"\\' * 9000)
        result = compact_page(prior, [alias], "aliases", wire_limit=INVENTORY_LIMIT, diagnostic_tool="list_kbs")
        self.assertEqual(result["diagnostic"], "reference-envelope-limit")
        self.assertEqual(result["blocked_reference"]["kb"], "exact-alias")
        self.assertEqual(result["page"]["offset"], 2)
        # The page continues with the reference after the blocked one.
        self.assertEqual((result["page"]["next_offset"], result["page"]["snapshot"]), (3, "fixture"))

    def evidence_fixture(self, *, extra_statements=()):
        path = self.database("fixture", 0)
        rows = [
            ("exact", "Exact source provision", "applicable"),
            ("synonym-result", "Pinned project synonym supplies this provision", "applicable"),
            ("lexical-result", "The narrow lexical provision applies under these conditions", "applicable"),
            ("wrong-fit", "The compatible assembly text mentions the fit", "other-scope"),
            ("eligible-fit", "The compatible assembly text confirms the fit", "applicable"),
            ("conflict-a", "Confirmed provision A", "applicable"),
            ("conflict-b", "Confirmed provision B", "applicable"),
        ]
        terms = [
            ("project synonym", "synonym-result"),
            ("authored exact alias", "exact"),
            ("conflict alias", "conflict-a"),
            ("conflict alias", "conflict-b"),
        ]
        with closing(sqlite3.connect(path)) as db:
            db.executemany(STATEMENT, [(key, "section", content, scope)
                                      for key, content, scope in [*rows, *extra_statements]])
            db.executemany("INSERT INTO term_alias(label,language,statement_id,source_section_id) "
                           "VALUES(?,'en',?,'section')", terms)
            db.commit()
        self.assertEqual(build_index(path)["status"], "ready")
        self.catalog({"fixture": path, "unavailable": self.project / "missing.sqlite3"})
        return path

    def measured_evidence(self, operation, specifications, aliases=("fixture",), *, extras=None,
                          procedure_revision=None, search_pages=None):
        events = []
        raw_coordinator = mcp_catalog.coordinator

        @contextmanager
        def observed(*args, **kwargs):
            with raw_coordinator(*args, **kwargs) as (call, proof):
                def checked(context, tool, parameters):
                    key = (parameters.get("mode"), parameters.get("term"), parameters.get("offset", 0))
                    if tool == "search_kbs" and search_pages is not None and key in search_pages:
                        identifiers, next_offset = search_pages[key]
                        alias, = parameters["sources"]
                        revision = next(row["revision"] for row in events[0][2]["aliases"] if row["kb"] == alias)
                        page = dict(offset=key[2], snapshot="review-pages", has_more=next_offset is not None)
                        if next_offset is not None:
                            page["next_offset"] = next_offset
                        data = dict(outcome="complete", page=page,
                                    sources=[dict(kb=alias, revision=revision, outcome="complete")],
                                    matches=[dict(kb=alias, kind=parameters["kind"], id=identifier, revision=None,
                                                  source_revision=revision) for identifier in identifiers])
                    else:
                        data = call(context, tool, parameters)
                    events.append((tool, parameters, data))
                    return data
                yield checked, proof

        contract = dict(operation=operation, term="fixture", source="synthetic provision",
                        aliases=list(aliases))
        contract.update(extras or {})
        if specifications is not None:
            contract["evidence_requirements"] = specifications
        with (patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)),
              patch.object(mcp_catalog, "coordinator", side_effect=observed)):
            result = operations.evidence(contract, {}, store=self.store,
                                         procedure_revision=procedure_revision)
        return result, events

    def item(self, **fields):
        specification = dict(kb="fixture", kind="statement",
                             matching={"scope": "applicable", "edition_id": "edition"})
        specification.update(fields)
        return specification

    def test_scoped_duties_link_generated_follow_ups_to_registered_evidence(self):
        for name, interface, initial, extra, condition, source in (
            ("meter", "tap", "measure", "isolate", "exposure", "corrosion record"),
            ("joint", "rail", "support", "restrain", "mating_faces", "section drawing"),
            ("cabinet", "module", "operate", "remove", "assembly_direction", "service path")):
            with self.subTest(case=name):
                req = dict(input=dict(functional_duties=[dict(function=extra, interface=interface)]),
                           conditions={"function": initial, "interface": interface, condition: name},
                           questions=[dict(id="base", evidence_requirement="base", question="Initial duty?")])
                groups = [dict(id="base", question_id="base", scope=interface, affects=initial),
                          dict(id=source, question_id="verify-" + condition, scope=interface, affects=extra),
                          dict(id="other", question_id="outside", scope="different", affects=initial)]
                active = dict(investigation=dict(required_groups=groups, decision_type="design"))
                context, _ = operations.prepare_functional_context(req, active, {}, {})
                self.assertEqual([q["evidence_requirement"] for q in context["questions"]], ["base", source])
                self.assertEqual(context["follow_up"][0]["evidence_requirement"], source)
                self.assertEqual(len(context["question_coverage"]), 2)
                rows = [dict(id=k, status="PASS", provisions=[dict(pin={"id": k, "locator": name})])
                        for k in ("base", source)]
                operations.record_functional_question_coverage(context, dict(required_evidence=rows[:1]))
                self.assertEqual([g["evidence_requirement"] for g in context["scoped_gaps"]], [source])
                operations.record_functional_question_coverage(context, dict(required_evidence=rows))
                self.assertFalse(context["scoped_gaps"])
                self.assertNotIn("gap", context["question_coverage"][-1])
                self.assertEqual(context["question_coverage"][-1]["evidence_pins"], [rows[-1]["provisions"][0]["pin"]])

    def test_explicit_alias_mapping_uses_only_the_listed_target(self):
        calls = []
        provision = dict(pin=dict(kb="fixture-local", kind="statement", id="S1", revision=1,
                                  source_revision="r1", edition_id="edition", locator="Section 2"),
                         content="local provision", content_sha256="a" * 64)

        def call(_context, tool, args):
            calls.append((tool, args))
            self.assertEqual(args["sources"], ["fixture-local"])
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s1", "has_more": False},
                    "sources": [{"kb": "fixture-local", "revision": "r1", "outcome": "complete"}],
                    "matches": [{"kb": "fixture-local", "kind": "statement", "id": "S1",
                                 "revision": 1, "source_revision": "r1"}]}

        spec = self.item(kb="requested", term="local provision",
                         alias_map={"requested": "fixture-local"})
        with patch.object(operations, "read_provision", return_value=provision):
            result = operations.recall_required_item(
                call, "source-scope", spec,
                {"fixture-local": {"availability": "available", "revision": "r1"}},
            )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["alias_mapping"],
                         {"requested": "requested", "selected": "fixture-local", "explicit": True})
        self.assertEqual([args["mode"] for _, args in calls], ["exact", "phrase"])

    def test_alias_mapping_to_unlisted_target_stays_unavailable(self):
        calls = []
        result = operations.recall_required_item(
            lambda *args: calls.append(args), "source-scope",
            self.item(kb="requested", alias_map={"requested": "not-in-inventory"}),
            {"fixture-local": {"availability": "available", "revision": "r1"}},
        )
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["lookup_status"], "alias_unavailable")
        self.assertEqual(result["requested_alias"], "requested")
        self.assertEqual(calls, [])

    def phase_lookup(self, answers, *, spec=None, prior=(), trace=None, **fields):
        """Look up one requirement. `answers` gives for each search mode the claims by record ID, or a page or an error."""
        calls = []

        def call(_context, tool, args):
            calls.append("related" if (args["mode"], args["term"]) == ("exact", "near term") else args["mode"])
            if trace is not None:
                trace.append((tuple(args["sources"]), args["kind"], args["mode"], args["term"],
                              args.get("offset", 0), args.get("snapshot")))
            answer = answers.get((args["mode"], args["term"], args.get("offset", 0)),
                                 answers.get(calls[-1], {}))
            if isinstance(answer, Exception):
                raise answer
            page = answer if "matches" in answer else dict(matches=[
                dict(kb="fixture", kind="statement", id=key, revision=1, source_revision="r1") for key in answer])
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s1", "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], **page}

        def read(_call, hit, _spec, _revision):
            if trace is not None:
                trace.append(("read", hit["id"], hit["revision"]))
            claim = next(rows[hit["id"]] for rows in answers.values() if isinstance(rows, dict) and hit["id"] in rows)
            if isinstance(claim, Exception):
                raise claim
            return dict(pin=dict(kb="fixture", kind="statement", id=hit["id"], revision=hit["revision"], source_revision="r1",
                                 edition_id="edition", locator=hit["id"]), content="v", content_sha256="a" * 64, claim=claim)

        with patch.object(operations, "read_provision", side_effect=read):
            row = operations.recall_required_item(
                call, "load", self.item(**dict({"term": "load", "claim_field": "value"}, **(spec or {}))),
                {"fixture": {"availability": "available", "revision": "r1"}}, prior=prior, **fields)
        return row, calls

    def test_all_terms_reach_the_late_contrary_record_with_optional_pins(self):
        contrary = dict(kb="fixture", kind="statement", id="B", revision=1, source_revision="r1")
        for metadata in ([{"id": "terms", "revision": 2, "locator": "One"}],
                         [{"id": "terms"}], []):
            for value, expected_status in ((25, "CONFLICT"), (10, "PASS")):
                with self.subTest(metadata=metadata, value=value):
                    trace = []
                    row, _ = self.phase_lookup({
                        ("exact", "load", 0): {"A": 10},
                        ("exact", "weight", 0): {"A": 10},
                        ("exact", "payload", 0): {"C": 10},
                        ("phrase", "force", 0): {"matches": [], "page": {
                            "offset": 0, "snapshot": "s1", "has_more": True, "next_offset": 10}},
                        ("phrase", "force", 10): {"matches": [contrary], "page": {
                            "offset": 10, "snapshot": "s1", "has_more": False}},
                        "claims": {"B": value},
                    }, trace=trace, spec=dict(exact_aliases=["weight"], related_terms=["near term"],
                        synonyms=[dict(term="payload", **({"pin": metadata[0]} if metadata else {})),
                                  {"term": "force"}], follow_pages=True))
                    self.assertEqual((row["status"], row["contradiction_coverage"]), (expected_status, "COMPLETE"))
                    self.assertEqual([entry[3:] for entry in trace if entry[:3] == (("fixture",), "statement", "phrase")],
                                     [(term, 0, None) for term in ("load", "weight", "near term", "payload", "force")]
                                     + [("force", 10, "s1")])
                    self.assertEqual([entry for entry in trace if entry[0] == "read"],
                                     [("read", "A", 1), ("read", "C", 1), ("read", "B", 1)])
                    self.assertEqual([(item["pin"]["id"], item["claim"]) for item in row["provisions"]],
                                     [("A", 10), ("C", 10), ("B", value)])
                    self.assertEqual([item["term"] for item in row["provisions"][0]["matched_terms"]],
                                     ["weight", "load"])

    def test_a_later_phase_shows_a_contradiction_of_an_earlier_phase(self):
        row, calls = self.phase_lookup({"exact": {"A": 10}, "phrase": {"B": 25}})
        self.assertEqual((row["status"], calls, [item["claim"] for item in row["provisions"]]), ("CONFLICT", ["exact", "phrase"], [10, 25]))
        self.assertEqual(row["contradiction_coverage"], "COMPLETE")

    def test_named_investigation_only_skips_word_search_for_the_requested_record(self):
        synonym = dict(term="project name", pin=dict(id="register", revision=2, locator="section 1"))
        for key, route, fallback in (
                ("A", dict(exact_aliases=["alternate"]), "exact"),
                ("B", dict(synonym=synonym), "exact"),
                ("C", dict(related_terms=["near term"]), "related")):
            with self.subTest(record_id=key, route=route):
                spec = dict(record_id=key, discovery_leads=True, **route)
                answers = {"exact": {key: 10}, "related": {key: 10}, "phrase": {"other": 25}}
                row, calls = self.phase_lookup(answers, spec=spec)
                self.assertEqual(row["status"], "PASS")
                self.assertEqual(calls, ["exact"])
                missing = dict(spec, record_id="absent")
                row, calls = self.phase_lookup(answers, spec=missing)
                self.assertEqual((row["status"], calls), ("CONFLICT", ["exact", fallback, "phrase", "phrase"]))
                row, calls = self.phase_lookup(dict(answers, phrase=OSError("missing")), spec=missing)
                self.assertEqual((row["status"], row["contradiction_coverage"]), ("UNKNOWN", "OPEN"))
                self.assertEqual([p["pin"]["id"] for p in row["provisions"]], [key])

    def test_named_investigation_keeps_bibliography_and_contradictions(self):
        answers = {"exact": {"A": 10, "source": 25}, "phrase": {}}
        for required in (False, True):
            with self.subTest(required=required):
                spec = dict(record_id="A", discovery_leads=True, bibliography=["source"],
                            require_bibliography=required)
                row, calls = self.phase_lookup(answers, spec=spec)
                self.assertEqual(calls, ["exact", "phrase", "exact"] if required else ["exact", "exact"])
                self.assertEqual(row["status"], "CONFLICT")
                self.assertEqual([p["pin"]["id"] for p in row["provisions"]], ["A", "source"])

    def test_a_required_bibliography_without_a_source_id_verifies_nothing(self):
        row, _ = self.phase_lookup({"exact": {"A": 10}, "phrase": {}}, spec=dict(require_bibliography=True))
        self.assertEqual((row["status"], row["reason"]), ("UNKNOWN", "required bibliography names no source ID"))
        self.assertEqual([item["pin"]["id"] for item in row["provisions"]], ["A"])
        row, _ = self.phase_lookup({"exact": {"A": 10}, "phrase": {"B": 25}}, spec=dict(require_bibliography=True))
        self.assertEqual(row["status"], "CONFLICT")

    def test_a_phase_that_did_not_run_has_a_name_and_a_reason(self):
        row, calls = self.phase_lookup({"exact": {"A": 10}}, spec=dict(related_terms=["near term"]))
        self.assertEqual((row["status"], calls, row["contradiction_coverage"]),
                         ("PASS", ["exact", "related", "phrase", "phrase"], "COMPLETE"))
        self.assertNotIn("phases_not_run", row)

    def test_an_incomplete_phase_keeps_the_result_open_and_does_not_hide_a_contradiction(self):
        failed, unread = OSError("disk"), OSError("unreadable record")
        incomplete_source = {"matches": [
            dict(kb="fixture", kind="statement", id="A", revision=1, source_revision="r1")],
            "sources": [{"kb": "fixture", "revision": "r1", "outcome": "incomplete"}]}
        for name, answers, status, claims, phase, reason in (
                ("later search fails", {"exact": {"A": 10}, "phrase": failed}, "UNKNOWN", [10], "fts", "catalogue search read failed"),
                ("first search fails", {"exact": failed, "phrase": {"B": 25}}, "UNKNOWN", [25], "authored-alias",
                 "catalogue search read failed"),
                ("unreadable hit", {"exact": {"A": 10, "X": unread}, "phrase": {"B": 25}}, "CONFLICT", [10, 25], "authored-alias",
                 "applicable source coverage is incomplete"),
                ("local source query incomplete", {"exact": incomplete_source, "claims": {"A": 10},
                                                    "phrase": {"B": 25}},
                 "CONFLICT", [10, 25], "authored-alias", "source coverage incomplete: fixture"),
                ("page without an end", {"exact": {"matches": [], "page": {"offset": 0, "snapshot": "s1", "has_more": True,
                                                                           "next_offset": 10}}, "phrase": {"B": 25}},
                 "UNKNOWN", [25], "authored-alias", "applicable source coverage is incomplete")):
            with self.subTest(name):
                row, calls = self.phase_lookup(answers)
                self.assertEqual((row["status"], calls), (status, ["exact", "phrase"]))
                self.assertEqual([item["claim"] for item in row["provisions"]], claims)
                gap, = row["phases_incomplete"]
                self.assertEqual((gap["method"], gap["reason"], row["contradiction_coverage"]), (phase, reason, "OPEN"))
                self.assertTrue(row["next_lookup"])

    def test_a_changed_source_stops_the_lookup_and_names_each_later_phase(self):
        changed = {"matches": [], "sources": [{"kb": "fixture", "revision": "r2", "outcome": "complete"}]}
        row, calls = self.phase_lookup({"exact": changed, "phrase": {"B": 25}})
        self.assertEqual((row["status"], calls, row["next_lookup"]["tool"]), ("UNKNOWN", ["exact"], "list_kbs"))
        self.assertEqual([item["method"] for item in row["phases_incomplete"] + row["phases_not_run"]], ["authored-alias", "fts"])
        self.assertEqual({item["reason"] for item in row["phases_incomplete"] + row["phases_not_run"]}, {"source coverage lost: fixture"})

    def test_a_receipt_of_an_earlier_version_gets_the_phases_that_it_did_not_read(self):
        def earlier(**fields):
            return dict(id="load", status="PASS", provisions=[dict(content_sha256="a" * 64, pin=dict(
                kb="fixture", kind="statement", id="A", revision=1, source_revision="r1", edition_id="edition", locator="A"))], **fields)

        for fields, status, expected in (({}, "CONFLICT", ["exact", "phrase"]),
                                         ({"contradiction_coverage": "COMPLETE"}, "CONFLICT", ["exact", "phrase"])):
            prior = list(operations.prior_evidence(dict(evidence=dict(required_evidence=[earlier(**fields)]))))
            row, calls = self.phase_lookup({"exact": {"A": 10}, "phrase": {"B": 25}}, prior=prior)
            self.assertEqual((row["status"], calls), (status, expected))

    def test_related_term_runs_after_exact_miss_and_reads_exact_source(self):
        calls = []
        provision = dict(pin=dict(kb="fixture", kind="statement", id="S2", revision=1,
                                  source_revision="r1", edition_id="edition", locator="Section 3"),
                         content="related method", content_sha256="b" * 64)

        def call(_context, tool, args):
            calls.append((tool, args))
            if args["term"] == "bearing method":
                matches = [{"kb": "fixture", "kind": "statement", "id": "S2", "revision": 1,
                            "source_revision": "r1"}]
            else:
                matches = []
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "s1", "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                    "matches": matches}

        spec = self.item(record_id="absent", related_terms=["bearing method"])
        with patch.object(operations, "read_provision", return_value=provision):
            result = operations.recall_required_item(
                call, "method", spec, {"fixture": {"availability": "available", "revision": "r1"}},
            )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual([attempt["method"] for attempt in result["attempts"]], ["exact-id", "related-term", "fts"])
        self.assertEqual(calls[1][1]["term"], "bearing method")

    def test_project_reporting_lookup_recovers_original_and_applies_pinned_order(self):
        from harness import comparison, workflow_usage
        from time import perf_counter
        (self.project / ".engineering-skills").mkdir(mode=0o700)
        (self.project / "_local").mkdir(mode=0o700)
        config = self.project / ".engineering-skills/capture.json"
        config.write_text('{"enabled":true,"path":"_local/events.md"}')
        config.chmod(0o600)
        (self.project / "_local/events.md").touch(mode=0o600)
        for alias, project, reader, purpose, locator, first, second in (
            ("testbook","firmware","developer","Diagnose the regression","Test checklist 6","log","impact"),
            ("handover","station","operator","Hand over the pump","Handover form 8","result","next"),
            ("service","station","technician","Locate the pump fault","Service guide 4","next","result")):
            with self.subTest(case=alias):
                source = self.database(alias, 0, locator=locator)
                self.catalog({alias:source})
                form = json.dumps([first,second])
                scope = dict(project=project, reader=reader, purpose=purpose, medium="markdown",
                             procedure_revision="R1")
                request = dict(request_id=alias, report_use=dict(scope, delegated=True), original_request=purpose)
                lookup_calls = []
                started = []
                def lookup(selected):
                    self.assertEqual(selected, scope)
                    started.append(perf_counter())
                    spec = self.item(kb=alias, bibliography=["original"], require_bibliography=True,
                                     claim_field="statement_text")
                    response, calls = self.measured_evidence("search", {"source-scope":spec}, aliases=(alias,))
                    lookup_calls.append(calls)
                    row, = response["required_evidence"]
                    if row["status"] != "PASS":
                        self.assertFalse(row["provisions"])
                        return dict(status="missing original",examples=[])
                    provision, = row["provisions"]
                    pin = provision["pin"]
                    self.assertEqual((pin["id"],pin["locator"],pin["edition_id"]), ("original",locator,"edition"))
                    self.assertEqual(provision["claim"],form)
                    idea = dict(id=alias,source=pin["kb"],revision=pin["source_revision"],locator=pin["locator"],
                                current=True,permitted=True,benefit="prioritize the reader's first check",
                                requires="two recorded observations",limitations="this procedure only",
                                cost="no new measurement",section_order=json.loads(provision["claim"]))
                    return dict(status="complete",examples=[idea],preferred=alias,rationale=purpose)

                step = dict(operation="read-provision",request_id=alias,attempt_id="original",
                            expected_effect=dict(target=alias,artifact_revision="R1",checks={"location":locator}))
                self.assertEqual(build_index(source)["status"],"ready")
                missing = comparison.select_report_choice(request["report_use"],lookup=lookup)
                self.assertEqual(missing["discovery"],"missing original")
                self.assertNotIn("choice",missing)
                fault = operations.record_direct_result(self.store,step,None,elapsed_s=perf_counter()-started[-1])
                self.assertEqual(fault["status"],"UNKNOWN")
                with closing(sqlite3.connect(source)) as db:
                    db.execute(STATEMENT,("original","section",form,"applicable"))
                    db.commit()
                self.assertEqual(build_index(source)["status"],"ready")
                facts = (dict(log="Build 8 rejected the input.",impact="Import stopped.") if project=="firmware"
                         else dict(result="Gauge 2 read 5 bar.",next="Check the intake."))
                def investigate(task):
                    return dict(task,work_revision="R1",sections=[
                        dict(id=k,kind="answer",data=dict(question=k+"?",answers=[v],locator="test record"))
                        for k,v in facts.items()])
                def ordinary(path,revision,work):
                    path.write_text("\n".join(facts[k] for k in work["report_choice"]["section_order"]))
                    return dict(scope=scope,revision=revision)
                directory = self.project / alias
                directory.mkdir()
                receipt = comparison.investigate_and_compare(request,directory/"report.md",investigate,ordinary,
                                                              revision="R1",lookup=lookup)
                chosen = receipt["report_choice"]
                self.assertEqual(chosen["basis"],"trial",receipt)
                self.assertTrue(receipt["comparable"],receipt)
                self.assertEqual(len(lookup_calls),2)
                for key in ("current","pipeline"):
                    body = Path(receipt[key]["path"]).read_text()
                    self.assertLess(body.index(facts[first]),body.index(facts[second]))
                observed = dict(target=alias,artifact_revision="R1",values=dict(location=chosen["ideas"][0]["locator"]),
                                evidence=chosen["ideas"][0]["revision"])
                done = operations.record_direct_result(self.store,dict(step,attempt_id="restored"),observed,
                    elapsed_s=receipt["preparation_s"],retry_of=fault["event_id"])
                self.assertEqual(done["status"],"VERIFIED")
                metrics = workflow_usage.report(self.store,self.store.snapshot(),request_id=alias)
                self.assertEqual(metrics["diagnostic_coverage"]["completion"],"observed")
                self.assertEqual(metrics["diagnostic_coverage"]["interventions"],"UNKNOWN")
                self.assertEqual(metrics["event_links"][-1]["evidence_digest"],digest(observed["evidence"]))
                self.assertEqual(metrics["operations"]["recoveries"],1)
                self.assertEqual(metrics["operations"]["attempts"],2)
                adopted = dict(id=alias,scope=scope,status="adopted",rationale=purpose,
                               section_order=chosen["section_order"],sources=chosen["ideas"])
                again = comparison.select_report_choice(scope,[adopted],lookup)
                self.assertEqual(again["basis"],"project")
                self.assertEqual(len(lookup_calls),2)

    def test_inventory_mappings_and_later_sources_through_the_local_catalog(self):
        for alias, topic, original, later, location in (
            ("manual", "revision", "Edition 7", "Correction sheet 4", "Title page"),
            ("plant", "pressure", "Set point 5 bar", "Maximum 6 bar", "Valve data"),
            ("drawings", "joint", "Drill the pilot", "Inspect the exit", "Detail 3")):
            with self.subTest(topic=topic):
                path = self.database(alias, 0, locator=location)
                with closing(sqlite3.connect(path)) as db:
                    db.executemany(STATEMENT, [(key, "section", content, "applicable")
                                               for key, content in (("primary", original), ("later", later))])
                    db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) "
                               "VALUES(?,'en','primary','section')", (topic,))
                    db.commit()
                self.assertEqual(build_index(path)["status"], "ready")
                self.catalog({alias: path})
                spec = self.item(kb="local", alias_map={"local": alias}, term="absent",
                                 related_terms=[topic], bibliography=["later"], require_bibliography=True)
                first, calls = self.measured_evidence("search", {"source-scope": spec}, aliases=(alias,))
                row, = first["required_evidence"]
                self.assertEqual(row["status"], "PASS", row)
                self.assertEqual(row["alias_mapping"]["selected"], alias)
                self.assertEqual([x["content"] for x in row["provisions"]], [original, later])
                self.assertEqual([x["pin"]["locator"] for x in row["provisions"]], [location, location])
                self.assertEqual(sum(name == "list_kbs" for name, *_ in calls), 1)
                provision = row["provisions"][0]
                prior = dict(obligation="source-scope", pin=provision["pin"], content_sha256=provision["content_sha256"])
                result, calls = self.measured_evidence("search", {"source-scope": spec}, aliases=(alias,),
                                                       extras={"prior_evidence": [prior]})
                self.assertEqual([p["pin"]["id"] for p in result["required_evidence"][0]["provisions"]],
                                 ["primary", "later"])
                self.assertEqual(sum(name == "statement_source" for name, *_ in calls), 2)
                rejected = dict(spec, bibliography=["absent-record"])
                partial, _ = self.measured_evidence("search", {"source-scope": rejected}, aliases=(alias,))
                missing, = partial["required_evidence"]
                self.assertEqual(missing["status"], "UNKNOWN")
                self.assertEqual(missing["provisions"][0]["pin"]["id"], "primary")
                self.assertEqual(missing["next_lookup"]["arguments"]["term"], "absent-record")

    def test_alias_failures_leave_the_independent_source_readable(self):
        self.evidence_fixture()
        for bad in (self.item(kb="manual", alias_map={"manual": "unavailable"}, term="absent"),
                    self.item(kb="restricted", alias_map={"restricted": "private"}, record_id="exact"),
                    self.item(kb="obsolete", alias_map={"obsolete": "fixture"}, record_id="wrong-fit"),
                    self.item(kb="recursive", alias_map={"recursive": "b", "b": "recursive"}, term="loop"),
                    self.item(kb="malformed", alias_map={"malformed": ["fixture"]}, term="alias"),
                    self.item(record_id="miss", related_terms=[""])):
            with self.subTest(spec=bad):
                result, calls = self.measured_evidence(
                    "search", {"source-scope": bad, "keep": self.item(record_id="exact")},
                    aliases=("fixture", "unavailable"))
                failed, kept = result["required_evidence"]
                self.assertNotEqual(failed["status"], "PASS")
                self.assertEqual(kept["status"], "PASS")
                self.assertEqual(kept["provisions"][0]["pin"]["id"], "exact")
                self.assertFalse(any(args.get("sources") != ["fixture"] for name, args, _ in calls
                                     if name == "search_kbs"))

    def test_multiple_synonym_inputs_preserve_search_terms(self):
        spec = dict(synonym={"term": "warm", "pin": {"id": "glossary"}},
                    synonyms=[{"term": "cold"}, {"term": "hot"}])
        phases = list(operations.requirement_phases(spec))
        self.assertEqual([row[1] for row in phases if row[0] in ("synonym", "pinned-synonym")],
                         ["warm", "cold", "hot"])

    def test_synonym_input_diagnostics_and_distinct_pins(self):
        terms, gaps, notices = operations.synonym_inputs(dict(
            synonym={"term": "warm", "pin": {"id": "first"}},
            synonyms=[{"term": "warm", "pin": {"locator": "second"}},
                      {"term": "warm", "pin": {"id": "first"}},
                      {}, {"term": "cold"}]))
        self.assertEqual(list(terms), ["warm", "cold"])
        self.assertEqual(terms["warm"], [{"id": "first"}, {"locator": "second"}])
        self.assertEqual(terms["cold"], [])
        self.assertEqual(gaps[0]["path"], "synonyms[2].term")
        self.assertTrue(notices)
        _, gaps, _ = operations.synonym_inputs({"synonym": [{"term": "wrong key"}]})
        self.assertEqual(gaps[0]["path"], "synonym")

    def test_multiple_terms_read_actual_provisions_and_isolate_invalid_inputs(self):
        source = self.evidence_fixture(extra_statements=[
            ("support", "10 N", "applicable"), ("alternate", "10 N", "applicable"),
            ("contrary", "25 N", "applicable"), ("outside", "500 N", "other-scope"),
        ])
        terms = ["load", "weight", "near term", "payload", "force"]
        pages = {(mode, term, 0): ([], None) for mode in ("exact", "phrase") for term in terms}
        pages.update({("exact", "load", 0): (["support"], None), ("exact", "weight", 0): (["support"], None),
                      ("exact", "payload", 0): (["alternate"], None),
                      ("phrase", "force", 0): (["outside"], 10),
                      ("phrase", "force", 10): (["contrary"], None)})
        expected = [("exact", term, 0, None) for term in ("weight", "load", "near term", "payload", "force")]
        expected += [("phrase", term, 0, None) for term in terms] + [("phrase", "force", 10, "review-pages")]

        def verify(first_synonym, malformed=False):
            synonyms = [{"term": "force"}, {"term": "weight", "pin": {"id": "local terms"}}]
            if malformed:
                synonyms.insert(0, {"term": "\x00"})
            result, events = self.measured_evidence("search", {
                "source-scope": self.item(term="load", exact_aliases=["weight"], related_terms=["near term"],
                                          synonym=first_synonym, synonyms=synonyms, follow_pages=True,
                                          claim_field="statement_text"),
                "independent": self.item(record_id="exact"),
            }, search_pages=pages)
            row, sibling = result["required_evidence"]
            self.assertEqual(sibling["status"], "PASS")
            self.assertEqual([(args["mode"], args["term"], args.get("offset", 0), args.get("snapshot"))
                              for tool, args, _ in events if tool == "search_kbs" and args["term"] in terms], expected)
            self.assertEqual([args["id"] for tool, args, _ in events if tool == "statement_source"],
                             ["support", "alternate", "outside", "contrary", "exact"])
            self.assertEqual([item["pin"]["id"] for item in row["provisions"]], ["support", "alternate", "contrary"])
            self.assertEqual(row["rejected"][0]["identity"][2], "outside")
            self.assertEqual([(match["term"], match["method"]) for match in row["provisions"][0]["matched_terms"]],
                             [("weight", "authored-alias"), ("load", "authored-alias"), ("weight", "synonym")])
            return row

        for pin in ({"id": "terms", "revision": 2, "locator": "One"}, {"id": "terms"}, None):
            with self.subTest(pin=pin):
                synonym = {"term": "payload"}
                if pin is not None:
                    synonym["pin"] = pin
                row = verify(synonym)
                self.assertEqual((row["status"], row["contradiction_coverage"]), ("CONFLICT", "COMPLETE"))
                self.assertEqual(row["provisions"][1]["matched_terms"][0]["synonym_pins"], [pin] if pin else [])
        row = verify({"term": "payload"}, malformed=True)
        self.assertEqual((row["status"], row["contradiction_coverage"]), ("CONFLICT", "OPEN"))
        self.assertEqual(row["phases_incomplete"][0]["path"], "synonyms[0].term")
        with closing(sqlite3.connect(source)) as db:
            db.execute("UPDATE source_statement SET statement_text='10 N' WHERE statement_id='contrary'")
            db.commit()
        self.assertEqual(build_index(source)["status"], "ready")
        self.assertEqual(verify({"term": "payload"})["status"], "PASS")

    def test_multiple_terms_preserve_distinct_revisions_of_one_record(self):
        hits = [dict(kb="fixture", kind="statement", id="A", revision=revision, source_revision="r1")
                for revision in (1, 2)]
        row, _ = self.phase_lookup({
            ("exact", "load", 0): {"matches": hits[:1]},
            ("phrase", "force", 0): {"matches": hits[1:]},
            "claims": {"A": 10},
        }, spec=dict(synonyms=[{"term": "force"}]))
        self.assertEqual(row["status"], "PASS")
        self.assertEqual([(item["pin"]["id"], item["pin"]["revision"]) for item in row["provisions"]],
                         [("A", 1), ("A", 2)])

    def test_related_terms_limit_and_duplicate_searches(self):
        for count in (0, 7, 8, 9, 201):
            terms = [f"condition {n}" for n in range(count)]
            self.assertEqual([row[1] for row in operations.requirement_phases(dict(related_terms=terms))], terms)
        phases = list(operations.requirement_phases(dict(term="cold", exact_aliases=["warm"],
                                                         related_terms=["cold", "warm", "hot", "hot"])))
        self.assertEqual(phases, [("authored-alias", "warm", None), ("authored-alias", "cold", None),
                                  ("related-term", "hot", None), ("fts", "cold", None)])
        for count in (0, 1, 2, 201):
            synonyms = [f"synonym {index}" for index in range(count)]
            terms = ["cold", "warm", "hot", *synonyms]
            trace = []
            row, _ = self.phase_lookup({
                ("exact", "cold", 0): {"A": 10},
                ("phrase", terms[-1], 0): {"B": 25},
            }, trace=trace, spec=dict(term="cold", exact_aliases=["warm"],
                related_terms=["cold", "warm", "hot", "hot"],
                synonyms=[{"term": term} for term in synonyms]))
            with self.subTest(count=count):
                self.assertEqual([entry[3] for entry in trace
                                  if entry[:3] == (("fixture",), "statement", "phrase")], terms)
                self.assertEqual((row["status"], row["contradiction_coverage"]), ("CONFLICT", "COMPLETE"))


    def test_a_question_priority_keeps_the_pinned_requirement_order(self):
        self.evidence_fixture()
        match = {"scope": "applicable", "edition_id": "edition", "quantity": "force", "unit": "N",
                 "conditions": "load case A"}
        requirements = {name: self.item(record_id=record, claim_field="value", matching=match)
                        for name, record in (("source-scope", "exact"), ("later-source", "conflict-a"))}
        claims = [dict(evidence_requirement=name, field="value", quantity="force", unit="N", conditions="load case A")
                  for name in requirements]
        groups = [dict(id=name, question_id=question, scope="applicable", permitted_uses=["check"], affects=affects)
                  for name, question, affects in (("source-scope", "Q-A", "carry load"),
                                                  ("later-source", "Q-B", "other duty"))]
        conditions = {"function": "carry load", "interface": "applicable"}
        contract = dict(operation="load-lookup", role="independent-technical-reviewer", entry="review.py",
                        owner="fixture-owner", source="fixture source", term="fixture", aliases=["fixture"],
                        conditions=conditions, checks=["result"], cases=[], evidence_requirements=requirements,
                        investigation=dict(id="INV", question_id="Q-INV", claims=claims, required_groups=groups))
        script = base64.b64encode(b'import json\nprint(json.dumps({"result": 1}))\n').decode()
        snapshot = dict(files={"review.py": script}, contract=contract, host=registry.host())
        revision = digest(snapshot)
        with self.store.transaction() as state:
            state["stages"][revision] = snapshot
            state["active"]["load-lookup"] = revision

        def provision(_call, hit, _source, source_revision):
            pin = dict(kb=hit["kb"], kind=hit["kind"], id=hit["id"], revision=hit["revision"],
                       source_revision=source_revision, edition_id="edition", locator="Section 2")
            return dict(pin=pin, content="v", content_sha256="a" * 64, claim=4.0)

        request = dict(request_id="priority", input={"object": "x"}, conditions=conditions,
                       questions=[dict(id="Q-A", question="Which load?", evidence_requirement="source-scope")])
        with patch.object(operations, "read_provision", side_effect=provision), \
                patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)):
            job = operations.prepare(self.store, "load-lookup", request)
            self.assertEqual([row["id"] for row in job["evidence"]["required_evidence"]], sorted(requirements))
            result = operations.run(self.store, "priority")
        self.assertEqual(result["status"], "VERIFIED", result.get("gap"))

    def test_real_evidence_consumer_exact_authored_synonym_and_fts(self):
        self.evidence_fixture()
        pin = {"id": "project-name-register", "revision": "A", "locator": "Section 4"}
        tests = [
            ("exact", self.item(record_id="exact", term="narrow lexical provision",
                                synonym={"term": "project synonym", "pin": pin}),
             ["exact-id", "pinned-synonym", "fts", "fts"], 3),
            ("exact", self.item(exact_aliases=["authored exact alias"], term="narrow lexical provision"),
             ["authored-alias", "authored-alias", "fts", "fts"], 2),
            ("synonym-result", self.item(record_id="missing", term="narrow lexical provision",
                                         synonym={"term": "project synonym", "pin": pin}),
             ["exact-id", "pinned-synonym", "fts", "fts"], 2),
            ("lexical-result", self.item(record_id="missing", term="narrow lexical provision",
                                         synonym={"term": "missing synonym", "pin": pin}),
             ["exact-id", "pinned-synonym", "fts", "fts"], 1),
        ]
        before = self.state()
        # Each phase runs, so a provision that only a later phase finds enters the comparison.
        for identifier, specification, methods, count in tests:
            with self.subTest(methods=methods, identifier=identifier):
                result, calls = self.measured_evidence("search", {"source-scope": specification,
                                                                   "optional": {"required": False}})
                self.assertEqual(result["evidence_status"], "PASS")
                evidence, = result["required_evidence"]
                self.assertEqual(evidence["status"], "PASS", evidence)
                self.assertEqual([attempt["method"] for attempt in evidence["attempts"]], methods)
                self.assertEqual(sum(row["read_provisions"] for row in evidence["attempts"]), count)
                self.assertEqual((len(evidence["provisions"]), evidence["contradiction_coverage"]), (count, "COMPLETE"))
                provision = evidence["provisions"][0]
                self.assertEqual((provision["pin"]["id"], provision["pin"]["edition_id"],
                                  provision["pin"]["locator"]), (identifier, "edition", "Section 2"))
                self.assertTrue(provision["content"])
                self.assertEqual([tool for tool, _, _ in calls[:2]], ["list_kbs", "search_kbs"])
                self.assertEqual(calls[0][1], dict(detail="references", aliases=["fixture"], reply_bytes=0))
                self.assertEqual(sum(tool == "search_kbs" for tool, _, _ in calls), len(methods))
                self.assertEqual(sum(tool == "statement_source" for tool, _, _ in calls), count)
                self.assertIn("optional", result["supporting_evidence"])
                for attempt in evidence["attempts"]:
                    if attempt["method"] == "pinned-synonym":
                        self.assertEqual(attempt["synonym_pin"], pin)
        typed = {"source-scope": self.item(record_id="exact")}
        mixed, events = self.measured_evidence("search", typed, extras={"require_search": True, "term": "provision"})
        self.assertEqual(mixed["evidence_status"], "PASS")
        self.assertEqual(mixed["search"]["outcome"], "complete")
        self.assertTrue(mixed["search"]["matches"])
        self.assertEqual(sum(name == "search_kbs" for name, _, _ in events), 2)
        self.assertTrue(operations.required_pins({"require_search": True, "evidence_requirements": typed}, mixed))
        self.assertEqual(self.state(), before)

    def test_required_evidence_scope_conflict_and_independent_recovery(self):
        self.evidence_fixture()
        requirements = {
            "pinned load definition": self.item(record_id="exact"),
            "drawing revision": self.item(record_id="wrong-fit", term="compatible assembly"),
            "governing check": self.item(exact_aliases=["conflict alias"], claim_field="statement_text"),
        }
        original = self.state()
        result, calls = self.measured_evidence("check load case", requirements)
        rows = {row["id"]: row for row in result["required_evidence"]}
        self.assertEqual(result["evidence_status"], "CONFLICT")
        self.assertEqual(rows["pinned load definition"]["status"], "PASS")
        self.assertEqual(rows["drawing revision"]["status"], "PASS")
        self.assertEqual(rows["drawing revision"]["provisions"][0]["pin"]["id"], "eligible-fit")
        self.assertIn("scope", rows["drawing revision"]["rejected"][0]["reason"])
        self.assertEqual(rows["governing check"]["status"], "CONFLICT")
        self.assertEqual({row["pin"]["id"] for row in rows["governing check"]["provisions"]},
                         {"conflict-a", "conflict-b"})
        self.assertEqual([tool for tool, _, _ in calls].count("list_kbs"), 1)
        restored = dict(requirements, **{"governing check": self.item(record_id="conflict-a")})
        self.assertEqual(self.measured_evidence("check load case", restored)[0]["evidence_status"], "PASS")
        for missing in restored:
            with self.subTest(missing=missing):
                abbreviated = {key: value for key, value in restored.items() if key != missing}
                short, _ = self.measured_evidence("check load case", abbreviated)
                self.assertEqual(short["evidence_status"], "UNKNOWN")
                self.assertEqual(short["missing_required_evidence"], [missing])
                self.assertEqual(
                    {row["id"] for row in short["required_evidence"] if row["status"] == "PASS"},
                    set(restored) - {missing},
                )
        self.assertEqual(self.state(), original)

    def test_missing_source_and_negative_coverage_stay_distinct(self):
        self.evidence_fixture()
        operation = "compare bearing clearance"
        keys = ("drawing callout", "applicable part", "sourced tolerance")
        requirements = {key: self.item(record_id="exact") for key in keys}
        result, calls = self.measured_evidence(operation, requirements)
        self.assertEqual(result["evidence_status"], "PASS")
        self.assertEqual([row["id"] for row in result["required_evidence"]], list(keys))
        self.assertEqual([row["attempts"][0]["method"] for row in result["required_evidence"]],
                         ["exact-id"] * len(keys))
        self.assertEqual([tool for tool, _, _ in calls].count("search_kbs"), 1)
        self.assertEqual([tool for tool, _, _ in calls].count("statement_source"), 1)
        unspecified, _ = self.measured_evidence(operation, None)
        self.assertEqual(unspecified["evidence_status"], "UNKNOWN")
        self.assertEqual(unspecified["missing_required_evidence"], list(keys))
        for omitted in keys:
            with self.subTest(omitted=omitted):
                affected = {key: value for key, value in requirements.items() if key != omitted}
                result, _ = self.measured_evidence(operation, affected)
                self.assertEqual(result["missing_required_evidence"], [omitted])
        absent = self.item(record_id="not-present")
        result, _ = self.measured_evidence("search", {"source-scope": absent})
        self.assertEqual(result["required_evidence"][0]["status"], "ABSENT")
        result, _ = self.measured_evidence("search", {"source-scope": dict(absent, require_bibliography=True)})
        self.assertEqual(result["required_evidence"][0]["status"], "UNKNOWN")
        unresolved = dict(absent, kb="unavailable")
        result, calls = self.measured_evidence("search", {"source-scope": unresolved},
                                               aliases=("fixture", "unavailable"))
        self.assertEqual(result["required_evidence"][0]["status"], "UNKNOWN")
        self.assertIn("unavailable", result["required_evidence"][0]["reason"])
        self.assertEqual([tool for tool, _, _ in calls], ["list_kbs"])

    def test_missing_required_bibliography_blocks_negative_and_recovers(self):
        source = self.evidence_fixture()
        missing = self.item(record_id="not-present", bibliography=["late-bibliography"])
        independent = self.item(record_id="exact")

        def collect(required):
            result, _ = self.measured_evidence("search", {
                "source-scope": dict(missing, require_bibliography=required),
                "independent": independent,
            })
            rows = {row["id"]: row for row in result["required_evidence"]}
            self.assertEqual(rows["independent"]["status"], "PASS")
            return rows["source-scope"]

        blocked = collect(True)
        self.assertEqual(blocked["status"], "UNKNOWN")
        lookup = blocked["next_lookup"]
        self.assertEqual(lookup["tool"], "search_kbs")
        self.assertEqual(lookup["arguments"]["sources"], ["fixture"])
        self.assertEqual(lookup["arguments"]["term"], "late-bibliography")
        self.assertEqual(lookup["arguments"]["mode"], "exact")
        self.assertEqual(collect(False)["status"], "ABSENT")

        with closing(sqlite3.connect(source)) as db:
            db.execute(STATEMENT, ("late-bibliography", "section", "Restored bibliography", "applicable"))
            db.commit()
        self.assertEqual(build_index(source)["status"], "ready")
        restored = collect(True)
        self.assertEqual(restored["status"], "PASS")
        self.assertEqual([item["pin"]["id"] for item in restored["provisions"]], ["late-bibliography"])

    def test_required_bibliography_follows_alias_and_reverified_provision(self):
        self.evidence_fixture()
        alias_spec = self.item(exact_aliases=["authored exact alias"])
        first, _ = self.measured_evidence("search", {"source-scope": alias_spec})
        provision, = first["required_evidence"][0]["provisions"]
        prior = dict(obligation="source-scope", pin=provision["pin"],
                     content_sha256=provision["content_sha256"])
        required = self.item(exact_aliases=["authored exact alias"], bibliography=["conflict-a"],
                             require_bibliography=True)
        for prior_evidence in ([], [prior]):
            with self.subTest(reused_prior=bool(prior_evidence)):
                result, calls = self.measured_evidence(
                    "search", {"source-scope": required},
                    extras={"prior_evidence": prior_evidence},
                )
                row, = result["required_evidence"]
                self.assertEqual(row["status"], "PASS", row)
                self.assertEqual([attempt["method"] for attempt in row["attempts"]],
                                 ["authored-alias", "fts", "bibliography"])
                self.assertEqual({pin["id"] for pin in (item["pin"] for item in row["provisions"])},
                                 {"exact", "conflict-a"})
                self.assertEqual(sum(tool == "search_kbs" for tool, _, _ in calls), 3)

    def test_investigation_uses_typed_disposition_for_operation_and_report(self):
        self.evidence_fixture()
        requirements = {
            "source-scope": self.item(record_id="exact", claim_field="value",
                                       matching={"scope": "applicable", "edition_id": "edition",
                                                 "quantity": "force", "unit": "N",
                                                 "conditions": "load case A"}),
            "later-source": self.item(record_id="conflict-a", claim_field="value",
                                       matching={"scope": "applicable", "edition_id": "edition",
                                                 "quantity": "force", "unit": "N",
                                                 "conditions": "load case A"}),
        }
        investigation = {
            "id": "INV-LOAD-1", "question_id": "Q-INV-LOAD",
            "required_groups": [
                {"id": "source-scope", "question_id": "Q-LOAD-A", "scope": "applicable",
                 "permitted_uses": ["check the load operation"], "affects": "load verification"},
                {"id": "later-source", "question_id": "Q-LOAD-B", "scope": "applicable",
                 "permitted_uses": ["check the load operation"], "affects": "load verification"},
            ],
            "claims": [
                {"evidence_requirement": "source-scope", "field": "value", "quantity": "force",
                 "unit": "N", "conditions": "load case A"},
                {"evidence_requirement": "later-source", "field": "value", "quantity": "force",
                 "unit": "N", "conditions": "load case A"},
            ],
        }

        source_values = {"exact": 4.0, "conflict-a": 5.0}

        def exact_provision(_call, hit, _spec, source_revision):
            return dict(
                pin=dict(kb=hit["kb"], kind=hit["kind"], id=hit["id"], revision=hit["revision"],
                         source_revision=source_revision, edition_id="edition", locator="Section 2"),
                content="typed source value", content_sha256=("a" if hit["id"] == "exact" else "b") * 64,
                claim=source_values[hit["id"]],
            )

        with patch.object(operations, "read_provision", side_effect=exact_provision):
            result, _ = self.measured_evidence(
                "search", requirements, extras={"investigation": investigation},
                procedure_revision="procedure-R4",
            )
        parent = result["investigation"]
        self.assertEqual(parent["procedure_revision"], "procedure-R4")
        self.assertEqual(parent["disposition"]["status"], "CONFLICT", parent)
        self.assertEqual(parent["disposition"]["conflicts"][0]["values"], [4.0, 5.0])
        contract = {"evidence_requirements": requirements, "investigation": investigation}
        with self.assertRaisesRegex(ValueError, "investigation evidence coverage or disposition"):
            operations.required_pins(contract, result)
        source_values["conflict-a"] = 4.0
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            matching, _ = self.measured_evidence(
                "search", requirements, extras={"investigation": investigation},
                procedure_revision="procedure-R4",
            )
        self.assertEqual(matching["investigation"]["disposition"]["status"], "PASS")
        self.assertTrue(operations.required_pins(contract, matching))
        source_values["conflict-a"] = 5.0
        questions = [
            {"id": "Q-LOAD-A", "question": "What does source A state?",
             "evidence_requirement": "source-scope"},
            {"id": "Q-LOAD-B", "question": "What does source B state?",
             "evidence_requirement": "later-source"},
        ]
        report_result = reporting.report({
            "request_id": "INV-LOAD-1", "original_request": "Compare the two load values.",
            "sections": [], "questions": questions,
            "required_evidence": result["required_evidence"], "investigation": parent,
            "procedure_revision": "procedure-R4",
        })
        self.assertIn("Investigation INV-LOAD-1: CONFLICT", report_result["markdown"])
        self.assertIn("Material conflict", report_result["markdown"])
        self.assertFalse(report_result["gaps"])

        partial_requirements = dict(requirements, **{
            "later-source": self.item(record_id="unavailable", claim_field="value",
                                       matching={"scope": "applicable", "edition_id": "edition",
                                                 "quantity": "force", "unit": "N",
                                                 "conditions": "load case A"}),
        })
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            partial, _ = self.measured_evidence(
                "search", partial_requirements, extras={"investigation": investigation},
                procedure_revision="procedure-R4",
            )
        self.assertEqual([row["id"] for row in partial["investigation"]["children"]], ["source-scope"])
        self.assertEqual([row["id"] for row in partial["investigation"]["missing_groups"]], ["later-source"])
        self.assertEqual(partial["investigation"]["disposition"]["status"], "UNKNOWN")
        partial_report = reporting.report({
            "request_id": "INV-LOAD-1", "original_request": "Report the partial investigation.",
            "sections": [], "investigation": partial["investigation"],
        })
        self.assertIn("Missing evidence group later-source", partial_report["markdown"])
        self.assertFalse(partial_report["gaps"])

    def test_typed_decision_routes_research_and_separates_method_from_numeric_transfer(self):
        self.evidence_fixture()
        requirements = {
            "source-scope": self.item(record_id="exact"),
            "numeric-a": self.item(record_id="exact", claim_field="value",
                                    matching={"scope": "applicable", "edition_id": "edition",
                                              "quantity": "opening", "unit": "mm", "conditions": "view A"}),
            "numeric-b": self.item(record_id="conflict-a", claim_field="value",
                                    matching={"scope": "applicable", "edition_id": "edition",
                                              "quantity": "opening", "unit": "mm", "conditions": "view A"}),
            "method": self.item(record_id="exact", claim_field="statement_text",
                                 matching={"scope": "applicable", "edition_id": "edition",
                                           "quantity": "joining method", "unit": "text", "conditions": "view A"}),
            "method-b": self.item(record_id="conflict-a", claim_field="statement_text",
                                   matching={"scope": "applicable", "edition_id": "edition",
                                             "quantity": "joining method", "unit": "text", "conditions": "view A"}),
        }
        investigation = {
            "id": "INV-RECON-1", "question_id": "Q-ROOF", "decision_type": "reconstruction",
            "required_groups": [
                {"id": "source-scope", "question_id": "Q-SOURCE", "scope": "applicable",
                 "permitted_uses": ["confirm source scope"]},
                {"id": "numeric-a", "question_id": "Q-OPENING-A", "scope": "applicable",
                 "permitted_uses": ["bound the opening"], "affects": "opening size"},
                {"id": "numeric-b", "question_id": "Q-OPENING-B", "scope": "applicable",
                 "permitted_uses": ["bound the opening"], "affects": "opening size"},
                {"id": "method", "question_id": "Q-JOINT", "scope": "applicable",
                 "permitted_uses": ["compare joining methods"], "affects": "joinery choice"},
                {"id": "method-b", "question_id": "Q-JOINT-B", "scope": "applicable",
                 "permitted_uses": ["compare joining methods"], "affects": "joinery choice"},
            ],
            "claims": [
                {"evidence_requirement": "numeric-a", "field": "value", "quantity": "opening",
                 "unit": "mm", "conditions": "view A", "use": "numeric", "permitted_use": "bound the opening",
                 "impact": "opening size"},
                {"evidence_requirement": "numeric-b", "field": "value", "quantity": "opening",
                 "unit": "mm", "conditions": "view A", "use": "numeric", "permitted_use": "bound the opening",
                 "impact": "opening size"},
                {"evidence_requirement": "method", "field": "statement_text", "quantity": "joining method",
                 "unit": "text", "conditions": "view A", "use": "method_only",
                 "permitted_use": "compare joining methods", "impact": "joinery choice"},
                {"evidence_requirement": "method-b", "field": "statement_text", "quantity": "joining method",
                 "unit": "text", "conditions": "view A", "use": "method_only",
                 "permitted_use": "compare joining methods", "impact": "joinery choice"},
            ],
        }

        method_texts = {"exact": "The source describes a pegged lap joint.",
                        "conflict-a": "The source describes a scarf joint."}

        def exact_provision(_call, hit, spec, source_revision):
            value = (method_texts[hit["id"]] if spec.get("claim_field") == "statement_text"
                     else {"exact": 4.0, "conflict-a": 5.0}[hit["id"]])
            return dict(pin=dict(kb=hit["kb"], kind=hit["kind"], id=hit["id"], revision=hit["revision"],
                                 source_revision=source_revision, edition_id="edition", locator="Sheet 1"),
                        content="synthetic provision", content_sha256=("a" if hit["id"] == "exact" else "b") * 64,
                        claim=value)

        with patch.object(operations, "read_provision", side_effect=exact_provision):
            result, _ = self.measured_evidence(
                "search", requirements, extras={"investigation": investigation}, procedure_revision="procedure-R1")
        parent = result["investigation"]
        self.assertEqual(parent["decision_type"], "reconstruction")
        self.assertEqual(parent["disposition"]["status"], "CONFLICT")
        self.assertEqual(parent["transfer"]["numeric"]["status"], "WITHHELD")
        self.assertEqual(parent["transfer"]["method"]["status"], "WITHHELD")
        self.assertTrue(parent["method_conflicts"])
        self.assertIn("The source describes a pegged lap joint.",
                      reporting.investigation_summary(parent))
        method_texts["conflict-a"] = method_texts["exact"]
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            matching_method, _ = self.measured_evidence(
                "search", requirements, extras={"investigation": investigation}, procedure_revision="procedure-R1")
        self.assertEqual(matching_method["investigation"]["transfer"]["numeric"]["status"], "WITHHELD")
        self.assertEqual(matching_method["investigation"]["transfer"]["method"]["status"], "AVAILABLE")
        comparison_investigation = dict(investigation, decision_type="comparative")
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            compared, _ = self.measured_evidence(
                "search", requirements, extras={"investigation": comparison_investigation},
                procedure_revision="procedure-R1")
        self.assertEqual(compared["investigation"]["research_procedure"]["mode"], "compare_groups")
        self.assertEqual(len(compared["investigation"]["research_procedure"]["required_group_ids"]), 5)
        factual_investigation = {
            "id": "INV-FACT-1", "question_id": "Q-OPENING", "decision_type": "factual",
            "required_groups": [{"id": "source-scope", "question_id": "Q-SOURCE", "scope": "applicable",
                                 "permitted_uses": ["read the exact source"]}],
            "claims": [{"evidence_requirement": "source-scope", "field": "value", "quantity": "opening",
                        "unit": "mm", "conditions": "view A", "use": "numeric",
                        "permitted_use": "read the exact source"}],
        }
        factual_requirement = self.item(record_id="exact", claim_field="value", matching={
            "scope": "applicable", "edition_id": "edition", "quantity": "opening", "unit": "mm",
            "conditions": "view A"})
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            factual, _ = self.measured_evidence(
                "search", {"source-scope": factual_requirement},
                extras={"investigation": factual_investigation}, procedure_revision="procedure-R1")
        self.assertEqual(factual["investigation"]["research_procedure"]["mode"], "short_path")
        self.assertEqual(factual["investigation"]["research_procedure"]["required_group_ids"], ["source-scope"])

        routed = {}
        for decision_type in ("documentary", "reconstruction", "failure", "design"):
            declaration = dict(investigation, decision_type=decision_type)
            evidence = [dict(row) for row in matching_method["required_evidence"]]
            evidence[1]["rejected"] = [dict(reason="revision outside requested scope", next_action="read the cited revision")]
            evidence[1]["next_lookup"] = dict(tool="get", id="exact")
            evidence[1]["status"] = "UNKNOWN"
            evidence[1]["reason"] = "requested revision is not covered"
            result = {"required_evidence": evidence}
            operations.investigation_result({"investigation": declaration,
                                             "evidence_requirements": requirements}, result, "procedure-R1")
            handoff = result["investigation"]["evidence_handoff"][1]
            self.assertEqual(handoff["question_id"], "Q-OPENING-A")
            self.assertEqual(handoff["coverage"], "INCOMPLETE")
            self.assertTrue(handoff["claim_ids"]["numeric"] or handoff["claim_ids"]["method"])
            self.assertEqual(handoff["rejected"][0]["reason"], "revision outside requested scope")
            self.assertEqual(handoff["next_lookup"]["tool"], "get")
            routed[decision_type] = result["investigation"]["research_procedure"]["mode"]
        self.assertEqual(len(set(routed.values())), 4, routed)
        self.assertEqual(routed, {
            "documentary": "trace_claims_and_contrary_evidence",
            "reconstruction": "reconcile_target_evidence",
            "failure": "compare_expected_and_observed_effects",
            "design": "compare_feasible_alternatives",
        })

        missing_method = dict(requirements, **{
            "method-b": self.item(record_id="not-present", claim_field="statement_text",
                                  matching={"scope": "applicable", "edition_id": "edition",
                                            "quantity": "joining method", "unit": "text", "conditions": "view A"}),
        })
        with patch.object(operations, "read_provision", side_effect=exact_provision):
            incomplete, _ = self.measured_evidence(
                "search", missing_method, extras={"investigation": investigation},
                procedure_revision="procedure-R1")
        self.assertEqual(incomplete["investigation"]["transfer"]["method"]["status"], "WITHHELD")

    def test_exact_provision_rejects_mismatched_registered_units(self):
        hit = dict(kb="fixture", kind="resource", id="load-record", revision=1,
                   source_revision="catalog-r1")
        specification = dict(
            kb="fixture", kind="resource", claim_field="value",
            matching={"scope": "applicable", "quantity": "force", "unit": "N",
                      "conditions": "load case A"},
        )
        calls = []

        def exact_call(_context, tool, arguments):
            calls.append((tool, arguments))
            record = dict(id="load-record", rev=1, scope="applicable", quantity="force",
                          unit="N", conditions="load case A", value=4.0,
                          statement_text="Recorded load value.")
            if tool == "get":
                return dict(kb="fixture", source_revision="catalog-r1", result=record)
            if tool == "source":
                return dict(kb="fixture", source_revision="catalog-r1",
                            result={"citation": {"edition_id": "edition", "locator": "Section 2"}})
            self.fail(f"unexpected tool {tool}")

        provision = operations.read_provision(exact_call, hit, specification, "catalog-r1")
        self.assertEqual(provision["claim"], 4.0)
        self.assertEqual([tool for tool, _ in calls], ["get", "source"])
        wrong_unit_call = exact_call

        def mismatched_call(context, tool, arguments):
            reply = wrong_unit_call(context, tool, arguments)
            if tool == "get":
                reply["result"]["unit"] = "mm"
            return reply

        with self.assertRaisesRegex(ValueError, "incompatible unit"):
            operations.read_provision(mismatched_call, hit, specification, "catalog-r1")
        # A record without an access scope does not count as local.
        specification["matching"]["access"] = "local"
        with self.assertRaisesRegex(ValueError, "^incompatible access: the record states no access_scope$"):
            operations.read_provision(exact_call, hit, specification, "catalog-r1")

        def local_call(context, tool, arguments):
            reply = exact_call(context, tool, arguments)
            if tool == "get":
                reply["result"]["access_scope"] = "local"
            return reply

        self.assertEqual(operations.read_provision(local_call, hit, specification, "catalog-r1")["claim"], 4.0)

    def test_question_maps_through_required_provision_to_answer_or_missing(self):
        self.evidence_fixture()
        answered, _ = self.measured_evidence(
            "search", {"roof-joint": self.item(record_id="exact", claim_field="statement_text")},
        )
        questions = [{"id": "Q-ROOF-JOINT", "question": "What does the target sheet state?",
                      "evidence_requirement": "roof-joint"}]
        evidence_row = next(row for row in answered["required_evidence"] if row["id"] == "roof-joint")
        results, sections = reporting.answers_from_evidence(questions, answered["required_evidence"],
                                                            procedure_revision="procedure-R1")
        self.assertEqual(results[0]["status"], "ANSWERED")
        self.assertEqual(results[0]["answer"], evidence_row["provisions"][0]["claim"])
        self.assertEqual(results[0]["source"], "edition, Section 2")
        self.assertEqual(sections[0]["data"]["answers"], [results[0]["answer"]])

        missing, _ = self.measured_evidence(
            "search", {"roof-joint": self.item(record_id="not-present", claim_field="statement_text")},
        )
        unresolved, missing_sections = reporting.answers_from_evidence(questions, missing["required_evidence"])
        self.assertEqual(unresolved[0]["status"], "ABSENT")
        self.assertIn("complete applicable lookup", unresolved[0]["reason"])
        self.assertEqual(missing_sections, [])

    def test_unclassified_exact_read_failure_keeps_sibling_and_incomplete_coverage(self):
        calls = []
        response = {
            "outcome": "complete",
            "page": {"offset": 0, "snapshot": "snapshot-a", "has_more": False},
            "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
            "matches": [
                {"kb": "fixture", "kind": "statement", "id": "bad", "revision": 1,
                 "source_revision": "r1", "metadata": {}},
                {"kb": "fixture", "kind": "statement", "id": "good", "revision": 1,
                 "source_revision": "r1", "metadata": {}},
            ],
        }
        provision = dict(pin=dict(kb="fixture", kind="statement", id="good", revision=1,
                                  source_revision="r1", edition_id="edition", locator="Section 2"),
                         content="eligible sibling", content_sha256="c" * 64)

        def call(context, tool, args):
            calls.append((tool, args))
            self.assertEqual(tool, "search_kbs")
            return response

        def read(_call, hit, _spec, _revision):
            if hit["id"] == "bad":
                raise ValueError("unexpected reader failure with no classifier keyword")
            return provision

        with patch.object(operations, "read_provision", side_effect=read):
            result = operations.recall_required_item(
                call, "source-scope", self.item(exact_aliases=["narrow"]),
                {"fixture": {"availability": "available", "revision": "r1"}},
            )
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual([row["pin"] for row in result["provisions"]], [provision["pin"]])
        self.assertEqual(result["rejected"][0]["failure_code"], "unclassified-provision-read-error")
        self.assertEqual(result["rejected"][0]["operation"], "read_provision")
        self.assertEqual(result["next_lookup"], {
            "tool": "statement_source",
            "arguments": {"kb": "fixture", "id": "bad", "source_revision": "r1"},
        })
        self.assertEqual(len(calls), 2)

    def test_required_evidence_continuation_preserves_first_valid_cursor(self):
        calls = []
        pages = [
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-a",
                                                "has_more": True, "next_offset": 17},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
             "matches": []},
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-b",
                                                "has_more": False, "next_offset": None},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
             "matches": []},
        ]

        def call(context, tool, args):
            calls.append((tool, args))
            self.assertEqual(tool, "search_kbs")
            return pages.pop(0) if pages else {"outcome": "complete",
                "page": {"offset": 0, "snapshot": "snapshot-c", "has_more": False},
                "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []}

        result = operations.recall_required_item(
            call, "source scope", self.item(record_id="missing", exact_aliases=["later alias"]),
            {"fixture": {"availability": "available", "revision": "r1"}},
        )
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["next_lookup"], {
            "tool": "search_kbs",
            "arguments": {"detail": "references", "sources": ["fixture"], "term": "missing",
                          "kind": "statement", "mode": "exact", "page_size": 10, "reply_bytes": 0,
                          "offset": 17, "snapshot": "snapshot-a"},
        })
        self.assertEqual(len(calls), 3)

    def test_partial_page_claim_survives_retry_and_conflicts_with_later_page(self):
        spec = self.item(term="narrow", claim_field="claim")
        claim_a = dict(pin=dict(kb="fixture", kind="statement", id="A", revision=1,
                                source_revision="r1", edition_id="edition", locator="A"),
                       content="claim A", content_sha256="a" * 64, claim="A")
        claim_b = dict(pin=dict(kb="fixture", kind="statement", id="B", revision=1,
                                source_revision="r1", edition_id="edition", locator="B"),
                       content="claim B", content_sha256="b" * 64, claim="B")
        responses = [
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-a",
                                                  "has_more": True, "next_offset": 10},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
             "matches": [{"kb": "fixture", "kind": "statement", "id": "A", "revision": 1,
                          "source_revision": "r1"}]},
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-c", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
            {"outcome": "complete", "page": {"offset": 10, "snapshot": "snapshot-a", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
             "matches": [{"kb": "fixture", "kind": "statement", "id": "B", "revision": 1,
                          "source_revision": "r1"}]},
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-b", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
        ]
        calls = []

        def call(context, tool, args):
            calls.append((tool, args))
            return responses.pop(0)

        def read(_call, hit, _spec, _revision):
            return {"A": claim_a, "B": claim_b}[hit["id"]]

        with patch.object(operations, "read_provision", side_effect=read):
            first = operations.recall_required_item(
                call, "source-scope", spec, {"fixture": {"availability": "available", "revision": "r1"}},
            )
            prior_lookup = {"request_id": "same-id", "searches": first["searches"]}
            prior = [{"obligation": "source-scope", "pin": claim_a["pin"],
                      "content_sha256": claim_a["content_sha256"]}]
            second = operations.recall_required_item(
                call, "source-scope", spec, {"fixture": {"availability": "available", "revision": "r1"}},
                prior=prior, prior_lookup=prior_lookup,
            )
        self.assertEqual(first["status"], "UNKNOWN")
        self.assertEqual([row["pin"] for row in first["provisions"]], [claim_a["pin"]])
        self.assertEqual(second["status"], "CONFLICT")
        self.assertEqual({row["claim"] for row in second["provisions"]}, {"A", "B"})
        self.assertEqual([(args["mode"], args.get("offset", 0)) for tool, args in calls if tool == "search_kbs"],
                         [("exact", 0), ("phrase", 0), ("exact", 10)])

    def test_completed_conflict_remains_conflict_when_retry_skips_phase(self):
        spec = self.item(term="A", claim_field="claim")
        provision_a = dict(pin=dict(kb="fixture", kind="statement", id="A", revision=1,
                                    source_revision="r1", edition_id="edition", locator="A"),
                           content="claim A", content_sha256="a" * 64, claim="A")
        provision_b = dict(pin=dict(kb="fixture", kind="statement", id="B", revision=1,
                                    source_revision="r1", edition_id="edition", locator="B"),
                           content="claim B", content_sha256="b" * 64, claim="B")
        calls = []

        def call(context, tool, parameters):
            calls.append((tool, parameters))
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-a",
                                                              "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                    "matches": [{"kb": "fixture", "kind": "statement", "id": "A", "revision": 1,
                                 "source_revision": "r1"},
                                {"kb": "fixture", "kind": "statement", "id": "B", "revision": 1,
                                 "source_revision": "r1"}]}

        with patch.object(operations, "read_provision", side_effect=lambda _c, hit, _s, _r:
                          {"A": provision_a, "B": provision_b}[hit["id"]]):
            first = operations.recall_required_item(
                call, "source-scope", spec, {"fixture": {"availability": "available", "revision": "r1"}},
            )
            prior = [{"obligation": "source-scope", "pin": row["pin"],
                      "content_sha256": row["content_sha256"]} for row in first["provisions"]]
            second = operations.recall_required_item(
                call, "source-scope", spec, {"fixture": {"availability": "available", "revision": "r1"}},
                prior=prior,
                prior_lookup={"searches": first["searches"]},
            )
        self.assertEqual(first["status"], "CONFLICT")
        self.assertEqual(second["status"], "CONFLICT")
        self.assertEqual(len(calls), 2)

    def test_continuation_rejects_a_different_returned_snapshot(self):
        spec = self.item(record_id="missing")
        args = {"detail": "references", "sources": ["fixture"], "term": "missing",
                "kind": "statement", "mode": "exact", "page_size": 10, "reply_bytes": SEARCH_LIMIT}

        def call(context, tool, parameters):
            return {"outcome": "complete", "page": {"offset": 10, "snapshot": "snapshot-b",
                                                              "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                    "matches": []}

        result = operations.recall_required_item(
            call, "source-scope", spec, {"fixture": {"availability": "available", "revision": "r1"}},
            prior_lookup={"request_id": "same-id", "searches": [
                dict(method="exact-id", exact_id="missing", arguments=args, source_revision="r1",
                     cursor=dict(offset=10, snapshot="snapshot-a", reply_bytes=SEARCH_LIMIT),
                     cursor_page=dict(offset=0, snapshot="snapshot-a", has_more=True, next_offset=10))]},
        )
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIn("coverage", result["reason"])

    def test_completed_requirement_phase_is_not_queried_again(self):
        calls = []
        first = {"detail": "references", "sources": ["fixture"], "term": "first alias",
                 "kind": "statement", "mode": "exact", "page_size": 10, "reply_bytes": SEARCH_LIMIT}

        def call(context, tool, args):
            calls.append((tool, args))
            return {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-b",
                                                        "has_more": False},
                    "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                    "matches": []}

        result = operations.recall_required_item(
            call, "source-scope", self.item(exact_aliases=["first alias", "second alias"]),
            {"fixture": {"availability": "available", "revision": "r1"}},
            prior_lookup={"searches": [dict(method="authored-alias", arguments=first,
                                              source_revision="r1", coverage_complete=True)]},
        )
        self.assertEqual(result["status"], "ABSENT")
        self.assertEqual([(args["mode"], args["term"]) for _, args in calls],
                         [("exact", "second alias"), ("phrase", "first alias"), ("phrase", "second alias")])

    def test_required_evidence_invalid_cursor_stays_incomplete_without_followup(self):
        invalid_offsets = (0, -1, True, None, 1.5)
        for following in invalid_offsets:
            with self.subTest(next_offset=following):
                calls = []

                def call(context, tool, args):
                    calls.append((tool, args))
                    return {"outcome": "complete",
                            "page": {"offset": 0, "snapshot": "snapshot-a", "has_more": True,
                                     "next_offset": following},
                            "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                            "matches": []}

                result = operations.recall_required_item(
                    call, "source scope", self.item(record_id="missing"),
                    {"fixture": {"availability": "available", "revision": "r1"}},
                )
                self.assertEqual(result["status"], "UNKNOWN")
                self.assertEqual(result["next_lookup"]["arguments"], {
                    "detail": "references", "sources": ["fixture"], "term": "missing",
                    "kind": "statement", "mode": "exact", "page_size": 10, "reply_bytes": 0,
                })
                self.assertEqual(len(calls), 1)

    def test_same_id_prepare_resumes_real_evidence_cursor_across_three_pages(self):
        import base64
        from harness import registry

        contract = {
            "operation": "search", "role": "independent-technical-reviewer", "entry": "review.py",
            "owner": "fixture-owner", "source": "fixture source", "term": "fixture",
            "aliases": ["fixture"], "conditions": {}, "checks": ["result"], "cases": [],
            "evidence_requirements": {"source-scope": self.item(record_id="missing")},
        }
        snapshot = {"files": {"review.py": base64.b64encode(b'print(1)\n').decode()},
                    "contract": contract, "host": registry.host()}
        revision = digest(snapshot)
        with self.store.transaction() as state:
            state["stages"][revision] = snapshot
            state["active"]["search"] = revision

        request = {"request_id": "same-retry", "input": {"term": "fixture"},
                   "questions": [{"id": "Q-SOURCE", "question": "What does the fixture source establish?",
                                  "evidence_requirement": "source-scope"}]}
        pages = [
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-a",
                                                  "has_more": True, "next_offset": 10},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
            {"outcome": "complete", "page": {"offset": 10, "snapshot": "snapshot-a",
                                                  "has_more": True, "next_offset": 20},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
            {"outcome": "complete", "page": {"offset": 20, "snapshot": "snapshot-a",
                                                  "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
        ]
        calls = []

        @contextmanager
        def catalogue(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, parameters))
                if tool == "list_kbs":
                    if not pages:
                        raise OSError("private inventory error detail")
                    return {"aliases": [{"kb": "fixture", "availability": "available", "revision": "r1"}]}
                self.assertEqual(tool, "search_kbs")
                return pages.pop(0)
            yield call, {}

        with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
            first = operations.prepare(self.store, "search", request)
            second = operations.prepare(self.store, "search", request)
            third = operations.prepare(self.store, "search", request)
            valid_evidence = self.store.snapshot()["jobs"]["same-retry"]["evidence"]
            fourth = operations.prepare(self.store, "search", request)
            calls_before_report = len(calls)
            report = reporting.report({"request_id": "same-retry", "sections": []}, store=self.store)
            calls_after_report = len(calls)

        self.assertEqual((first["status"], second["status"], third["status"]),
                         ("BLOCKED", "BLOCKED", "BLOCKED"))
        searches = [args for tool, args in calls if tool == "search_kbs"]
        self.assertEqual(len(searches), 3)
        self.assertEqual([args.get("offset", 0) for args in searches], [0, 10, 20])
        self.assertEqual([args.get("snapshot") for args in searches], [None, "snapshot-a", "snapshot-a"])
        self.assertEqual(calls.count(("list_kbs", dict(detail="references", aliases=["fixture"], reply_bytes=0))), 4)
        self.assertEqual(fourth["evidence"], valid_evidence)
        self.assertIn("prior receipt retained", fourth["gap"])
        self.assertNotIn("private inventory", fourth["gap"])
        self.assertEqual(calls_after_report, calls_before_report)
        self.assertEqual([row["id"] for row in report["question_results"]], ["Q-SOURCE"])
        self.assertEqual(report["question_results"][0]["status"], "ABSENT")
        self.assertEqual(report["question_results"][0]["evidence_requirement"], "source-scope")
        saved = self.store.snapshot()["jobs"]["same-retry"]
        row = saved["evidence"]["required_evidence"][0]
        self.assertEqual([attempt["page"]["offset"] for snapshot in row["history"]
                          for attempt in snapshot["attempts"]], [0, 10])
        self.assertEqual(row["attempts"][0]["page"]["offset"], 20)
        self.assertEqual(saved["evidence_receipt_digest"], digest(saved["evidence"]))

        for scenario in ("uninterrupted", "one term", "two terms", "persistent failure", "changed pin",
                         "metadata only", "stale snapshot", "legacy receipt", "altered receipt",
                         "revoked access", "source revision"):
            with self.subTest(scenario=scenario):
                pins = [{"id": "terms"}, {"locator": "Section 5"}]
                spec = self.item(term="load", synonyms=[dict(term=term, pin=pin)
                                 for term, pin in zip(("payload", "force"), pins)], claim_field="value",
                                 matching=dict(scope="applicable", edition_id="edition", unit="N"))
                requirements = {"source-scope": spec, "independent": self.item(record_id="exact")}

                def register(requirements):
                    version = dict(snapshot, contract=dict(contract, evidence_requirements=requirements))
                    revision = digest(version)
                    with self.store.transaction() as state:
                        state["stages"][revision] = version
                        state["active"]["search"] = revision
                    return revision

                revision = register(requirements)
                ident = "retry-" + scenario.replace(" ", "-")
                request = dict(request_id=ident, input={"term": "fixture", "case": scenario})
                events, location = [], {"support": "Support", "contrary": "Contrary", "exact": "Independent"}
                selected_source = "r1"
                retrying = False

                @contextmanager
                def catalogue(*_args, **_kwargs):
                    def call(_context, tool, parameters):
                        if tool == "list_kbs":
                            availability = "denied" if retrying and scenario == "revoked access" else "available"
                            return {"aliases": [dict(kb="fixture", availability=availability, revision=selected_source)]}
                        if tool == "statement_source":
                            identifier = parameters["id"]
                            return dict(kb="fixture", source_revision=selected_source,
                                        result=dict(statement_id=identifier, edition_id="edition",
                                                    locator=location[identifier], statement_text=identifier,
                                                    scope="applicable", unit="N",
                                                    value=25 if identifier == "contrary" else 10))
                        self.assertEqual(tool, "search_kbs")
                        term, mode = parameters["term"], parameters["mode"]
                        offset, seen_snapshot = parameters.get("offset", 0), parameters.get("snapshot")
                        events.append((mode, term, offset, seen_snapshot))
                        if retrying and scenario == "stale snapshot" and seen_snapshot == "force-r1":
                            raise ValueError("search snapshot changed; restart at offset 0")
                        if retrying and scenario == "persistent failure" and (mode, term, offset) == ("phrase", "payload", 10):
                            raise OSError("the payload page is unreadable")
                        changed_snapshot = retrying and scenario == "stale snapshot" and term == "force"
                        token = f"{term}-{'new' if changed_snapshot else selected_source}"
                        page = dict(offset=offset, snapshot=token, has_more=False)
                        ids = {"load": ["support"], "exact": ["exact"]}.get(term, [])
                        paginate = mode == "phrase" and (term == "force" or term == "payload" and scenario != "one term")
                        if mode == "phrase" and term == "payload" and scenario == "one term":
                            ids = ["support"]
                        if paginate and offset == 0:
                            page.update(has_more=True, next_offset=10 if term == "payload" else 20)
                            ids = ["support"]
                        elif paginate:
                            ids = ["contrary"] if term == "force" else []
                        matches = [dict(kb="fixture", kind="statement", id=key, revision=1,
                                        source_revision=selected_source) for key in ids]
                        return dict(outcome="complete", page=page, matches=matches,
                                    sources=[dict(kb="fixture", revision=selected_source, outcome="complete")])
                    yield call, {}

                with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
                    if scenario == "uninterrupted":
                        spec["follow_pages"] = True
                        register(requirements)
                    elif scenario == "one term":
                        # The payload is present under multiple terms. Only the force phrase needs a cursor.
                        requirements["source-scope"] = dict(spec, synonyms=spec["synonyms"][1:],
                                                            exact_aliases=["payload"])
                        register(requirements)
                        spec = requirements["source-scope"]
                    first_run = operations.prepare(self.store, "search", request)
                    initial, independent = first_run["evidence"]["required_evidence"]
                    self.assertEqual(independent["status"], "PASS")
                    if scenario == "uninterrupted":
                        self.assertEqual((initial["status"], initial["contradiction_coverage"]), ("CONFLICT", "COMPLETE"))
                        uninterrupted = [(row["pin"], row["claim"], row["matched_terms"])
                                         for row in initial["provisions"]]
                        continue
                    self.assertEqual((initial["status"], initial["contradiction_coverage"]), ("UNKNOWN", "OPEN"))
                    self.assertEqual([gap["term"] for gap in initial["phases_incomplete"]],
                                     ["force"] if scenario == "one term" else ["payload", "force"])
                    if scenario == "changed pin":
                        location["support"] = "New support locator"
                    if scenario == "source revision":
                        selected_source = "r2"
                    if scenario == "metadata only":
                        spec["synonyms"][1]["pin"] = {"id": "new grounds for the wording"}
                        current_revision = register(requirements)
                        self.assertNotEqual(current_revision, revision)
                    if scenario in {"legacy receipt", "altered receipt"}:
                        with self.store.transaction() as state:
                            job = state["jobs"][ident]
                            row = job["evidence"]["required_evidence"][0]
                            row["status"] = "PASS"
                            row["contradiction_coverage"] = "COMPLETE"
                            if scenario == "legacy receipt":
                                row.pop("searches")
                                job["evidence_receipt_digest"] = digest(job["evidence"])
                    events.clear()
                    retrying = True
                    second_run = operations.prepare(self.store, "search", request)
                    resumed, independent = second_run["evidence"]["required_evidence"]
                    if scenario == "revoked access":
                        self.assertEqual(resumed["status"], "UNKNOWN")
                        self.assertEqual(events, [])
                        self.assertEqual(resumed["provisions"], [])
                        continue
                    self.assertEqual(independent["status"], "PASS")
                    if scenario in {"changed pin", "metadata only", "legacy receipt", "altered receipt", "source revision"}:
                        self.assertIn(("phrase", "force", 0, None), events)
                        self.assertNotIn(("phrase", "force", 20, "force-r1"), events)
                        self.assertEqual(resumed["status"], "UNKNOWN")
                        events.clear()
                        third_run = operations.prepare(self.store, "search", request)
                        resumed = third_run["evidence"]["required_evidence"][0]
                    if scenario == "stale snapshot":
                        self.assertIn(("phrase", "force", 0, None), events)
                        # The restarted phrase saves a fresh cursor. No stale prefix can support the conclusion.
                        third_run = operations.prepare(self.store, "search", request)
                        resumed = third_run["evidence"]["required_evidence"][0]
                    if scenario in {"two terms", "persistent failure", "one term"}:
                        expected_cursors = [("phrase", "payload", 10, "payload-r1"),
                                            ("phrase", "force", 20, "force-r1")]
                        self.assertEqual(events, expected_cursors[1:] if scenario == "one term" else expected_cursors)
                    self.assertEqual(resumed["status"], "CONFLICT")
                    self.assertEqual(resumed["contradiction_coverage"],
                                     "OPEN" if scenario == "persistent failure" else "COMPLETE")
                    observed = [(row["pin"], row["claim"], row["matched_terms"]) for row in resumed["provisions"]]
                    self.assertEqual([(pin["id"], claim) for pin, claim, _ in observed],
                                     [(pin["id"], claim) for pin, claim, _ in uninterrupted])
                    if scenario in {"two terms", "stale snapshot", "legacy receipt", "altered receipt"}:
                        self.assertEqual(observed, uninterrupted)
                    if scenario == "persistent failure":
                        self.assertEqual([gap["term"] for gap in resumed["phases_incomplete"]], ["payload"])
                    else:
                        self.assertFalse(resumed.get("phases_incomplete"))
                    if scenario == "metadata only":
                        self.assertEqual(observed[1][2][0]["synonym_pins"], [spec["synonyms"][1]["pin"]])
                    if scenario == "changed pin":
                        self.assertEqual(observed[0][0]["locator"], "New support locator")
                    if scenario == "source revision":
                        self.assertEqual({pin["source_revision"] for pin, _, _ in observed}, {"r2"})

    def test_late_catalogue_failure_retains_required_evidence_without_pass(self):
        contract = {"operation": "search", "term": "fixture", "source": "fixture source",
                    "aliases": ["fixture"], "require_search": True,
                    "evidence_requirements": {"source-scope": self.item(record_id="missing")}}

        @contextmanager
        def catalogue(*args, **kwargs):
            def call(context, tool, parameters):
                if tool == "list_kbs":
                    return {"aliases": [{"kb": "fixture", "availability": "available", "revision": "r1"}]}
                return {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-a",
                                                              "has_more": False},
                        "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}],
                        "matches": []} if parameters.get("kind") else (_ for _ in ()).throw(
                            OSError("later catalogue read failed"))
            yield call, {}

        with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
            result = operations.evidence(contract, {}, store=self.store)
        self.assertEqual(result["required_evidence"][0]["status"], "ABSENT")
        self.assertEqual(result["evidence_status"], "UNKNOWN")
        self.assertEqual(result["search"]["outcome"], "incomplete")
        self.assertEqual(result["catalog_gaps"], ["later catalogue read failed"])

    def test_prepare_reuses_only_integrity_checked_same_session_lookup_cursor(self):
        spec = self.item(record_id="missing", exact_aliases=["later alias"])
        contract = {"operation": "search", "term": "fixture", "source": "synthetic",
                    "aliases": ["fixture"], "evidence_requirements": {"target": spec}}
        request = {"request_id": "prior", "input": {"object": "roof target", "input_revision": "R1"},
                   "conditions": {"view": "whole target"}}
        first_args = {"detail": "references", "sources": ["fixture"], "term": "missing",
                      "kind": "statement", "mode": "exact", "page_size": 10, "reply_bytes": 0}
        page = {"offset": 0, "snapshot": "snapshot-a", "has_more": True, "next_offset": 17}
        attempt = {"method": "exact-id", "arguments": first_args, "page": page,
                   "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}]}
        search = dict(method="exact-id", exact_id="missing", arguments=first_args, source_revision="r1",
                      coverage_complete=False, provision_digests=[], page_signatures=[],
                      cursor={"offset": 17, "snapshot": "snapshot-a", "reply_bytes": SEARCH_LIMIT},
                      cursor_page=page)
        evidence = {"required_evidence": [{"id": "target", "status": "UNKNOWN", "attempts": [attempt],
                                           "searches": [search],
                                           "next_lookup": {"tool": "search_kbs", "arguments": dict(
                                               first_args, offset=17, snapshot="snapshot-a")}}]}
        prior = dict(request_id="prior", operation="search", project=self.store.key, actor=self.store.actor,
                     session=self.store.session, status="BLOCKED", request=dict(request),
                     revision="method-R1", input_digest=digest(request["input"]),
                     evidence_contract_digest=digest(contract), evidence=evidence)
        prior["fingerprint"] = digest([self.store.key, self.store.session, "search", prior["request"]])
        prior["evidence_receipt_digest"] = digest(evidence)
        state = self.store.snapshot()
        state["jobs"]["prior"] = prior
        other_page = {"offset": 0, "snapshot": "snapshot-other", "has_more": True, "next_offset": 23}
        other_attempt = dict(attempt, page=other_page)
        other_evidence = {"required_evidence": [{"id": "target", "status": "UNKNOWN",
                                                    "attempts": [other_attempt],
                                                    "searches": [dict(search, cursor_page=other_page, cursor=dict(
                                                        offset=23, snapshot="snapshot-other", reply_bytes=SEARCH_LIMIT))],
                                                    "next_lookup": {"tool": "search_kbs", "arguments": dict(
                                                        first_args, offset=23, snapshot="snapshot-other")}}]}
        other_request = dict(prior["request"], request_id="other")
        other = dict(prior, request_id="other", request=other_request, evidence=other_evidence,
                     fingerprint=digest([self.store.key, self.store.session, "search", other_request]),
                     evidence_receipt_digest=digest(other_evidence))
        state["jobs"]["other"] = other
        cursors = operations.prior_lookup_receipts(
            self.store, state, "search", request, "method-R1", digest(contract),
        )
        self.assertEqual(cursors["target"]["request_id"], "prior")
        self.assertEqual(cursors["target"]["searches"][0]["source_revision"], "r1")
        self.assertEqual(cursors["target"]["searches"][0]["cursor"]["offset"], 17)
        state["jobs"].pop("other")

        calls = []
        responses = [
            {"outcome": "complete", "page": {"offset": 17, "snapshot": "snapshot-a", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-b", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
            {"outcome": "complete", "page": {"offset": 0, "snapshot": "snapshot-c", "has_more": False},
             "sources": [{"kb": "fixture", "revision": "r1", "outcome": "complete"}], "matches": []},
        ]

        def call(context, tool, args):
            calls.append((tool, args))
            return responses.pop(0)

        resumed = operations.recall_required_item(
            call, "target", spec, {"fixture": {"availability": "available", "revision": "r1"}},
            prior_lookup=cursors["target"],
        )
        self.assertEqual(calls[0][1].get("offset"), 17)
        self.assertEqual(calls[0][1].get("snapshot"), "snapshot-a")
        self.assertEqual(calls[0][1]["reply_bytes"], SEARCH_LIMIT)
        self.assertEqual(resumed["attempts"][0]["continued_from"], "prior")
        self.assertEqual(resumed["status"], "ABSENT")

        altered = dict(state)
        altered["jobs"] = dict(state["jobs"])
        altered["jobs"]["prior"] = dict(prior, fingerprint="0" * 64)
        self.assertEqual(operations.prior_lookup_receipts(
            self.store, altered, "search", request, "method-R1", digest(contract),
        ), {})
        changed_receipt = dict(state)
        changed_receipt["jobs"] = dict(state["jobs"])
        changed_receipt["jobs"]["prior"] = dict(prior, evidence=dict(evidence, tampered=True))
        self.assertEqual(operations.prior_lookup_receipts(
            self.store, changed_receipt, "search", request, "method-R1", digest(contract),
        ), {})

    def test_pinned_resource_uses_exact_get_and_source_after_prior_validation(self):
        source_revision = "a" * 64
        calls = []
        resource = dict(id="R-PINNED", rev=1, kind="protocol", title="Pinned procedure",
                        goal="Verify the fixture", scope="applicable", source="S-PINNED",
                        citation={"edition_id": "edition", "locator": "Section 2", "url": "urn:fixture"},
                        steps=[], checklist=[], checks=[], branches={})
        source = dict(citation=resource["citation"], indexed_paraphrase="Verify the fixture procedure.")

        @contextmanager
        def observed(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, parameters))
                if tool == "list_kbs":
                    return {"aliases": [dict(kb="fixture", availability="available", revision=source_revision,
                                              tools=["get", "source"])],
                            "coverage": "complete", "page": {"snapshot": "fixture", "has_more": False}}
                if tool == "get":
                    return dict(kb="fixture", source_revision=source_revision, result=resource)
                if tool == "source":
                    return dict(kb="fixture", source_revision=source_revision, result=source)
                if tool == "search_kbs":
                    return {"outcome": "complete", "page": {"offset": 0, "snapshot": "fixture", "has_more": False},
                            "sources": [dict(kb="fixture", revision=source_revision, outcome="complete")],
                            "matches": [dict(kb="fixture", kind="resource", id="R-PINNED", revision=1,
                                              source_revision=source_revision, metadata={})]}
                raise AssertionError(tool)
            yield call, {}

        spec = {"resource-pin": dict(kb="fixture", kind="resource", record_id="R-PINNED", revision=1,
                                      matching={"scope": "applicable", "edition_id": "edition"})}
        contract = dict(operation="search", term="fixture", source="synthetic", aliases=["fixture"],
                        evidence_requirements=spec)
        with (patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)),
              patch.object(mcp_catalog, "coordinator", side_effect=observed)):
            result = operations.evidence(contract, {}, store=self.store)
        evidence = next(row for row in result["required_evidence"] if row["id"] == "resource-pin")
        self.assertEqual(evidence["status"], "PASS", evidence)
        self.assertEqual(evidence["attempts"][0]["method"], "pinned-exact")
        self.assertEqual([tool for tool, _ in calls].count("get"), 1)
        self.assertEqual([tool for tool, _ in calls].count("source"), 1)
        self.assertEqual([tool for tool, _ in calls].count("search_kbs"), 0)

        calls.clear()
        with (patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)),
              patch.object(mcp_catalog, "coordinator", side_effect=observed)):
            with_bibliography = dict(spec["resource-pin"], bibliography=["R-PINNED"], require_bibliography=True,
                                     synonyms=[{"term": "similar"}])
            result = operations.evidence(dict(contract, evidence_requirements={"resource-pin": with_bibliography}),
                                         {}, store=self.store)
        row = next(item for item in result["required_evidence"] if item["id"] == "resource-pin")
        self.assertEqual(row["status"], "PASS")
        self.assertEqual([attempt["method"] for attempt in row["attempts"]], ["pinned-exact", "bibliography"])
        self.assertEqual([args["term"] for tool, args in calls if tool == "search_kbs"], ["R-PINNED"])

        calls.clear()
        changed = dict(spec["resource-pin"], revision=2)
        contract["evidence_requirements"] = {"resource-pin": changed}
        with (patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)),
              patch.object(mcp_catalog, "coordinator", side_effect=observed)):
            result = operations.evidence(contract, {}, store=self.store)
        evidence = next(row for row in result["required_evidence"] if row["id"] == "resource-pin")
        self.assertEqual(evidence["status"], "UNKNOWN")
        self.assertEqual(evidence["next_lookup"]["tool"], "get")
        self.assertEqual([tool for tool, _ in calls].count("search_kbs"), 0)
        self.assertEqual([tool for tool, _ in calls].count("get"), 1)

    def test_linked_statement_controls_passage_scope_and_withdrawal(self):
        path = self.database("fixture", 2)
        with closing(sqlite3.connect(path)) as db:
            db.executescript((ROOT / "kb/ontology.sql").read_text())
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator,summary) "
                       "VALUES('P1','section','item-000','Paragraph 2','Passage summary')")
            db.commit()
        self.catalog({"fixture": path})
        passage = dict(kb="fixture", kind="passage", record_id="P1",
                       matching={"scope": "fixture", "edition_id": "edition", "locator": "Paragraph 2"})
        independent = dict(kb="fixture", kind="statement", record_id="item-001")
        spec = {"source-scope": passage, "independent": independent}

        def collect(specifications):
            result, _ = self.measured_evidence("search", specifications)
            return result, {row["id"]: row for row in result["required_evidence"]}

        result, rows = collect(spec)
        self.assertEqual(result["evidence_status"], "PASS")
        provision, = rows["source-scope"]["provisions"]
        self.assertEqual(provision["pin"]["locator"], "Paragraph 2")
        self.assertEqual(provision["provision_pin"]["id"], "item-000")

        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE source_statement SET scope='outside' WHERE statement_id='item-000'")
            db.commit()
        result, rows = collect(spec)
        self.assertEqual(result["evidence_status"], "UNKNOWN")
        self.assertIn("scope", rows["source-scope"]["rejected"][0]["reason"])
        self.assertEqual(rows["independent"]["status"], "PASS")

        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE source_statement SET scope='fixture',status='withdrawn' WHERE statement_id='item-000'")
            db.commit()
        unscoped = dict(spec, **{"source-scope": dict(passage, matching={"edition_id": "edition"})})
        result, rows = collect(unscoped)
        self.assertEqual(result["evidence_status"], "UNKNOWN")
        self.assertIn("withdrawn", rows["source-scope"]["rejected"][0]["reason"])
        self.assertEqual(rows["independent"]["status"], "PASS")

        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE source_statement SET status='active' WHERE statement_id='item-000'")
            db.commit()
        result, _ = collect(spec)
        self.assertEqual(result["evidence_status"], "PASS")

    def test_operation_evidence_policy_and_independent_mcp_permissions(self):
        baseline = {
            "status": [], "inventory": [], "search": ["source-scope"],
            "dependency-expansion": ["resource-pin"], "compatibility": ["resource-pin"],
            "cad-ifc-section": ["model-pin"], "cad-projection": ["model-pin"],
            "cad-fit": ["model-pin", "feature-limit"], "plan": ["planning-input"],
            "prepare": ["procedure-pin"], "report": ["report-records"],
        }
        for operation, required in baseline.items():
            with self.subTest(operation=operation):
                policy = operations.evidence_policy(operation)
                self.assertEqual(policy["required"], required)
                self.assertFalse(set(required) & set(policy["supporting"]))
        with patch.object(mcp_catalog, "coordinator", side_effect=AssertionError("unexpected catalog read")):
            for operation in ("status", "inventory"):
                result = operations.evidence({"operation": operation}, {}, store=self.store)
                self.assertEqual(result["evidence_status"], "PASS")
                self.assertEqual(result["required_evidence"], [])
        self.evidence_fixture()
        control(self.store, "/eng_sk_mcp disable engineering-knowledge")
        ((message, _),) = self.public([("list_kbs", {"detail": "references", "aliases": ["fixture"]})], errors=(1,))
        self.assertIn("disabled", message)
        result, _ = self.measured_evidence("search", {"source-scope": self.item(record_id="exact")})
        self.assertEqual(result["evidence_status"], "PASS")
        control(self.store, "/eng_sk_skills disable knowledge-search")
        with self.assertRaisesRegex(ValueError, "disabled: knowledge-search"):
            self.measured_evidence("search", {"source-scope": self.item(record_id="exact")})
        control(self.store, "/eng_sk_skills enable knowledge-search")
        self.assertEqual(self.measured_evidence("search", {"source-scope": self.item(record_id="exact")})[0]
                         ["evidence_status"], "PASS")
