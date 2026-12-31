"""Generic I2 capability checks using source entry points and synthetic artifacts."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from harness import capabilities, cli, operations, registry
from harness.cli import control
from harness.state import Store, digest
from installers.multiclient.adapter.bind_runtime import tree_hash
from test_planning import pump
import test_stage_integration


ROOT = Path(__file__).resolve().parents[1]
INTERFACE = dict(type="length", object="fixture-A", version="R1", units="mm",
                 view="front", datum="D1", frame="F1")
FAMILIES = {
    "status", "installed-inventory", "catalog-search", "catalog-dependency-expansion",
    "catalog-record-read", "catalog-meaning-read",
    "pinned-compatibility", "cad-ifc-reader", "cad-projection-reader", "cad-fit-reader",
    "planning", "planned-operation", "report-rendering", "part-end",
}
CAD = "cad-ocs-engineering"
MODELING = ("existing-model", "parameter-change", "script", "service", "guided-skill")
TEST_OPERATION = "dependency-expansion"
CATALOG_PINS = {
    "source-scope": {"id": "source", "revision": "A"},
    "resource-pin": {"id": "resource", "revision": "B"},
}


class CapabilityRegistrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        isolated = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                              XDG_STATE_HOME=str(self.root / "state"))
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop("ENGINEERING_SKILLS_BINDING", None)
        os.environ.pop("ENGINEERING_SKILLS_RUNTIME", None)
        self.store = Store(self.project)

    def cli(self, *args, data=None, expected=0):
        proc = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/eng_sk.py", *args],
            cwd=self.project, input=json.dumps(data), text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(proc.returncode, expected, (proc.stderr or proc.stdout)[:800])
        return json.loads(proc.stderr if expected == 2 else proc.stdout)

    def files(self):
        return {p.relative_to(self.root).as_posix(): digest(p.read_bytes())
                for p in self.root.rglob("*") if p.is_file()}

    def inventory(self):
        return {row["id"]: row for row in self.cli("inspect")["capabilities"]}

    def assert_status(self):
        self.assertEqual(self.cli("control", "/eng_sk_status")["scope"], "project")

    def activate(self, operation=TEST_OPERATION):
        script = self.project / "measure.py"
        script.write_text(
            "import json, sys\n"
            "with open(sys.argv[1]) as source:\n"
            "    record = json.load(source)\n"
            "print(json.dumps({'length': record['length']}))\n"
        )
        contract = dict(operation=operation, entry=script.name, owner="author",
                        source="synthetic fixture", role="mechanical-engineer", term="length",
                        conditions={"unit": "mm"}, checks=["length"],
                        cases=[dict(input={"length": 2}, expected={"length": 2})])
        revision = self.cli("stage", data=contract)["revision"]
        self.cli("activate", operation, revision, "--reviewer", "independent-reviewer")
        return revision

    def write(self, name, data):
        file = self.project / name
        file.write_text(json.dumps(data))
        file.chmod(0o600)
        return file

    def registered_reader(self, *, empty=False):
        skill = self.project / ".agents/skills" / CAD
        skill.parent.mkdir(parents=True, exist_ok=True)
        if empty:
            skill.mkdir()
            (skill / "package-manifest.json").write_text(json.dumps(
                dict(skill=CAD, version="1", files={})))
        else:
            test_stage_integration.Integration.fixture_package(self).parent.rename(skill)
        self.write("skills-lock.json", {"skills": {CAD: {
            "sourceType": "local", "source": "synthetic fixture",
            "tree_sha256": tree_hash(skill),
        }}})
        return skill / "package-manifest.json"

    def activate_projection(self, manifest):
        result = self.cli("stage-cad", "cad-projection", "--manifest", manifest)
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.cli("activate", "cad-projection", result["revision"], "--reviewer", "Independent fixture reviewer")

    def composition(self, **overrides):
        interface = dict(INTERFACE, type="resource-reference")
        return dict(producer="catalog-search", consumer="catalog-dependency-expansion",
                    output=interface, input={**interface, **overrides})

    def test_inspect_preserves_state_and_reports_published_capabilities(self):
        revision = self.activate()
        with self.store.transaction() as state:
            state["jobs"]["fixture-job"] = {"status": "PENDING"}
        before = self.files()
        expected = self.store.snapshot()
        result = self.cli("inspect")
        self.assertEqual(result["active"], {TEST_OPERATION: revision})
        self.assertEqual(result["history"], expected["history"])
        self.assertEqual(result["jobs"], {"fixture-job": "PENDING"})
        self.assertTrue(result["policy"]["harness"])
        self.assertEqual({row["id"] for row in result["capabilities"]}, FAMILIES)
        for row in result["capabilities"]:
            self.assertIs(type(row["available"]), bool)
            self.assertGreater(row["revision"], 0)
            self.assertTrue(row["reason"])
            self.assertTrue(row["entry_point"])
        self.assertEqual(self.files(), before)

    def test_execute_routes_selected_read_only_entry_points(self):
        status = self.cli("execute", "status", data={"request_id": "status-route", "input": {}})
        self.assertEqual(status["scope"], "project")
        self.assertEqual(status, self.cli("control", "/eng_sk_status"))

        inventory = self.cli("execute", "inventory", data={"request_id": "inventory-route", "input": {}})
        self.assertEqual(inventory, self.cli("control", "/eng_sk_skills list"))

    def test_discovery_uses_manifest_and_static_metadata_only(self):
        manifest = json.loads((ROOT / "engineering-package.json").read_text())
        with (
            patch.object(capabilities, "availability", side_effect=AssertionError("verified availability")),
            patch.object(operations, "evidence", side_effect=AssertionError("catalog query")),
            patch.object(operations, "route", side_effect=AssertionError("loaded procedure")),
            patch.object(registry, "invoke", side_effect=AssertionError("ran procedure")),
        ):
            entries = capabilities.load()
        self.assertEqual(set(entries), FAMILIES)
        for entry in entries.values():
            path = capabilities.ENTRY_POINTS[entry["entry_point"]][0]
            self.assertIn(path, manifest["files"])
            self.assertTrue((ROOT / path).is_file())
        cad_access = {"cad-ifc-reader": "project-runner", "cad-projection-reader": "trusted-control",
                      "cad-fit-reader": "project-runner"}
        for name, access in cad_access.items():
            self.assertNotIn("stage-cad", entries[name]["entry_point"])
            self.assertEqual(entries[name]["constraints"]["access"], access)
        for path in ("harness/capabilities.py", "contracts/capabilities.json"):
            self.assertIn(path, manifest["files"])

    def test_schema_rejects_each_missing_or_invalid_field(self):
        document = json.loads((ROOT / "contracts/capabilities.json").read_text())
        leaf = next(row for row in document["capabilities"] if row["id"] == "catalog-search")
        bad = dict(id="/wrong", revision=True, operation="bad name", trigger="", constraints={"access": "write"},
                   owner_profile="unknown-owner", inputs=[], outputs=[], components=["unknown-skill"],
                   evidence="source-scope", prerequisites=["unknown-step"], entry_point="external command",
                   checks=[], invalidation_keys=["input revision"])
        for field in leaf:
            for operation in ("missing", "invalid"):
                with self.subTest(field=field, failure=operation):
                    row = deepcopy(leaf)
                    if operation == "missing":
                        del row[field]
                    else:
                        row[field] = bad[field]
                    with self.assertRaisesRegex(ValueError, "capability"):
                        capabilities.load(dict(version=1, capabilities=[row]))
        for broken in (
            dict(leaf, entry_point="eng_sk control /eng_sk_status"),
            dict(leaf, evidence=[]),
        ):
            with self.assertRaisesRegex(ValueError, "capability catalog-search"):
                capabilities.load(dict(version=1, capabilities=[broken]))
        self.assertIn("catalog-search", capabilities.load(document))

    def test_registry_rejects_omitted_entry_point_components(self):
        omitted = (("catalog-search", "knowledge-search"),
                   ("cad-fit-reader", "cad-ocs-engineering"),
                   ("cad-fit-reader", "feature-tolerances"))
        original = json.loads((ROOT / "contracts/capabilities.json").read_text())
        for capability_id, component in omitted:
            with self.subTest(capability=capability_id, component=component):
                damaged = deepcopy(original)
                row = next(item for item in damaged["capabilities"] if item["id"] == capability_id)
                row["components"].remove(component)
                with self.assertRaisesRegex(ValueError, capability_id) as error:
                    capabilities.load(damaged)
                self.assertIn(component, str(error.exception))
                self.assertIn(component, capabilities.load(original)[capability_id]["components"])
                self.assert_status()

    def test_composition_honors_the_producer_stage_constraint(self):
        document = json.loads((ROOT / "contracts/capabilities.json").read_text())
        producer = next(row for row in document["capabilities"] if row["id"] == "catalog-search")
        producer["constraints"]["detail"] = "manufacture"
        entries = capabilities.load(document)
        before = self.files()
        with patch.object(capabilities, "load", return_value=entries):
            options = dict(input_types=("catalog-query",), evidence=CATALOG_PINS,
                           links=[self.composition()])
            outline = capabilities.resolve(self.store, TEST_OPERATION, stage={"detail": "outline"}, **options)
            self.assertIsNone(outline["selected"])
            self.assertEqual(outline["withheld"][-1]["status"], "BLOCKED")
            self.assertIn("catalog-search", outline["withheld"][-1]["reason"])
            direct = capabilities.resolve(self.store, "status", stage={"detail": "outline"})
            self.assertEqual(direct["selected"]["id"], "status")
            manufacture = capabilities.resolve(self.store, TEST_OPERATION,
                                               stage={"detail": "manufacture"}, **options)
            self.assertEqual(manufacture["selected"]["kind"], "composition")
        self.assertEqual(self.files(), before)

    def test_dependency_graph_rejects_damage_and_accepts_a_diamond(self):
        entry = capabilities.load()["status"]
        def make(name, *deps):
            return dict(entry, id=name, prerequisites=list(deps))
        a, b, c, d = (make("root", "branch-b", "branch-c"), make("branch-b", "leaf"),
                     make("branch-c", "leaf"), make("leaf"))
        def load(rows):
            return capabilities.load(dict(version=1, capabilities=rows))

        invalid = (
            ([a, b, c, d, dict(d)], "duplicate"),
            ([a, b, c, make("leaf", "missing")], "unknown capability dependency"),
            ([a, b, c, make("leaf", "root")], "dependency cycle"),
            ([a, b, c, make("leaf", "leaf")], "dependency cycle"),
        )
        for rows, reason in invalid:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ValueError, reason):
                    load(rows)
                self.assertEqual(capabilities.dependency_order(load([a, b, c, d])),
                                 ["leaf", "branch-b", "branch-c", "root"])

    def test_dependency_order_reads_a_chain_of_any_length(self):
        entries = {f"c{index}": dict(prerequisites=[f"c{index + 1}"] if index < 3000 else []) for index in range(3001)}
        self.assertEqual(capabilities.dependency_order(entries), list(reversed(entries)))
        for last, reason in (("c0", "capability dependency cycle at c0"), ("zz", "c3000: unknown capability dependency zz")):
            entries["c3000"]["prerequisites"] = [last]
            with self.assertRaisesRegex(ValueError, reason):
                capabilities.dependency_order(entries)

    def test_missing_and_stale_reader_leave_status_then_restore_cad(self):
        unavailable = self.inventory()
        self.assertFalse(unavailable["cad-projection-reader"]["available"])
        self.assertFalse(unavailable["cad-fit-reader"]["available"])
        self.assert_status()

        empty = self.registered_reader(empty=True)
        metadata_only = self.inventory()
        self.assertFalse(metadata_only["cad-projection-reader"]["available"])
        self.assertFalse(metadata_only["cad-fit-reader"]["available"])
        self.assertEqual(metadata_only["status"], unavailable["status"])
        empty.unlink()
        empty.parent.rmdir()

        manifest = self.registered_reader()
        verified = self.inventory()
        self.assertTrue(verified["cad-fit-reader"]["available"])
        self.assertFalse(verified["cad-projection-reader"]["available"])
        self.activate_projection(manifest)
        active = self.inventory()
        self.assertTrue(active["cad-projection-reader"]["available"])
        self.assertEqual(active["status"], unavailable["status"])

        dependency = manifest.parent / "scripts/cad_review.py"
        original = dependency.read_bytes()
        dependency.write_bytes(original + b"\n# Changed fixture dependency\n")
        invalid = self.inventory()
        self.assertFalse(invalid["cad-fit-reader"]["available"])
        self.assertEqual(invalid["cad-projection-reader"], active["cad-projection-reader"])
        self.assertEqual(invalid["status"], active["status"])
        dependency.write_bytes(original)
        self.assertEqual(self.inventory(), active)

    def test_fit_permission_is_independent_of_projection_and_status(self):
        self.activate_projection(self.registered_reader())
        initial = self.inventory()
        self.assertTrue(initial["cad-fit-reader"]["available"])
        control(self.store, "/eng_sk_skills disable feature-tolerances")
        blocked = self.inventory()
        self.assertFalse(blocked["cad-fit-reader"]["available"])
        self.assertIn("feature-tolerances", blocked["cad-fit-reader"]["reason"])
        self.assertEqual(blocked["cad-projection-reader"], initial["cad-projection-reader"])
        self.assertEqual(blocked["status"], initial["status"])
        self.assertIsNone(capabilities.resolve(self.store, "cad-fit", evidence={
            "model-pin": {"id": "geometry", "revision": "A"},
            "feature-limit": {"id": "limit", "revision": "B"},
        })["selected"])
        control(self.store, "/eng_sk_skills enable feature-tolerances")
        self.assertEqual(self.inventory(), initial)

    def test_procedure_eligibility_rejects_host_digest_and_quarantine(self):
        revision = self.activate("compatibility")
        original = self.store.snapshot()
        for failure, reason in (("hash", "changed procedure manifest"),
                                ("host", "incompatible host"),
                                ("quarantine", "no eligible procedure")):
            with self.subTest(failure=failure):
                broken = deepcopy(original)
                if failure == "hash":
                    broken["stages"][revision]["contract"]["owner"] = "untested"
                elif failure == "host":
                    snapshot = broken["stages"].pop(revision)
                    snapshot["host"] = {"host": "synthetic-incompatible"}
                    broken["active"]["compatibility"] = digest(snapshot)
                    broken["stages"][digest(snapshot)] = snapshot
                else:
                    broken["quarantine"].append(revision)
                inventory = {row["id"]: row for row in capabilities.inventory(self.store, broken)}
                self.assertFalse(inventory["pinned-compatibility"]["available"])
                self.assertIn(reason, inventory["pinned-compatibility"]["reason"])
                self.assertTrue(inventory["status"]["available"])
                self.assertTrue(self.inventory()["pinned-compatibility"]["available"])

    def test_real_verified_result_precedes_source_and_rejects_stale_input(self):
        revision = self.activate()
        data = {"length": 2, "input_versions": {"drawing": "R1"}}
        conditions = {"unit": "mm"}
        request = dict(request_id="verified-length", input=data, conditions=conditions)
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            prepared = operations.prepare(self.store, TEST_OPERATION, request)
            self.assertEqual(prepared["status"], "PENDING")
            result = operations.run(self.store, request["request_id"])
        self.assertEqual((result["status"], result["revision"]), ("VERIFIED", revision))
        before = self.files()
        with patch.object(registry, "invoke", side_effect=AssertionError("resolution executed a procedure")):
            answers = []
            for versions in ({"drawing": "R1"}, {"drawing": "R2"}, {"drawing": "R1"}):
                answers.append(capabilities.resolve(
                    self.store, TEST_OPERATION, input_data=data, conditions=conditions,
                    input_versions=versions, input_types=("resource-reference",), evidence=CATALOG_PINS,
                ))
            self.assertEqual([answer["selected"]["kind"] for answer in answers],
                             ["verified-result", "existing-function", "verified-result"])
            self.assertIn("input version differs: drawing", answers[1]["withheld"][0]["reason"])
            self.assertEqual(self.files(), before)

    def test_rejected_engineering_verdict_is_not_a_reusable_capability(self):
        revision = self.activate()
        data = {"length": 2, "input_versions": {"drawing": "R1"},
                "object": "fixture", "stage": "design", "input_revision": "R1"}
        conditions = {"unit": "mm"}
        with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
            prepared = operations.prepare(
                self.store, TEST_OPERATION,
                dict(request_id="rejected-length", input=data, conditions=conditions,
                     questions=[{"id": "Q-1", "question": "Does the fixture fit?",
                                 "evidence_requirement": "fit-evidence"}]),
            )
            self.assertEqual(prepared["status"], "PENDING")
            self.assertEqual(prepared["request"]["questions"][0]["id"], "Q-1")
            result = operations.run(self.store, "rejected-length")
        self.assertEqual((result["status"], result["revision"]), ("VERIFIED", revision))
        rejected_output = {"operation": "purpose", "result": {
            "engineering_verdict": "FAIL", "purposes": {"fixture": {"state": "FAIL"}}}}
        with self.store.transaction() as state:
            rejected = state["jobs"]["rejected-length"]
            rejected["engineering_verdict"] = "PASS"
            rejected["result"] = rejected_output
            rejected["output_digest"] = digest(rejected_output)
            candidate = dict(rejected, request_id="later-request", reuse=None)
        self.assertTrue(operations.rejected_result(candidate))
        self.assertIsNone(operations.reuse_candidate(self.store, self.store.snapshot(), candidate))
        comparison = operations.compare_reuse_candidates(self.store, self.store.snapshot(), candidate)
        self.assertIn({"id": "rejected-length",
                       "reason": "recorded engineering verdict rejects result reuse"},
                      comparison["excluded"])
        current_state = self.store.snapshot()
        _, eligibility, reason = operations.result_recall(
            self.store, current_state, candidate, operations.job_recall_scope(candidate),
        )
        self.assertEqual((eligibility, reason),
                         ("STALE", "recorded engineering verdict rejects result reuse"))
        resolution = capabilities.resolve(
            self.store, TEST_OPERATION, input_data=data, conditions=conditions,
            input_versions=data["input_versions"], input_types=("resource-reference",), evidence=CATALOG_PINS,
        )
        self.assertEqual(resolution["selected"]["kind"], "existing-function")
        self.assertEqual(resolution["withheld"][0]["status"], "BLOCKED")
        self.assertIn("recorded engineering verdict", resolution["withheld"][0]["reason"])
        successful_output = {"operation": "purpose", "result": {
            "purposes": {"fixture": {"state": "PASS"}}}}
        with self.store.transaction() as state:
            state["jobs"]["rejected-length"]["result"] = successful_output
            state["jobs"]["rejected-length"]["output_digest"] = digest(successful_output)
        candidate["result"] = successful_output
        candidate["output_digest"] = digest(successful_output)
        self.assertFalse(operations.rejected_result(candidate))
        _, eligibility, _ = operations.result_recall(
            self.store, self.store.snapshot(), candidate, operations.job_recall_scope(candidate),
        )
        self.assertEqual(eligibility, "ELIGIBLE")
        self.assertEqual(
            operations.reuse_candidate(self.store, self.store.snapshot(), candidate)["request_id"],
            "rejected-length",
        )
        successful = capabilities.resolve(
            self.store, TEST_OPERATION, input_data=data, conditions=conditions,
            input_versions=data["input_versions"], input_types=("resource-reference",), evidence=CATALOG_PINS,
        )
        self.assertEqual(successful["selected"]["kind"], "verified-result")

    def test_explicit_rejected_assumption_and_stage_objection_block_reuse(self):
        candidate = {"result": {"engineering_verdict": "PASS", "assumptions": [
            {"id": "bearing-capacity", "state": "REJECTED"},
        ]}}
        self.assertTrue(operations.rejected_result(candidate))
        ref = {"project": "P", "route_id": "R", "route_revision": 1,
               "stage_id": "S", "artifact_revision": 1, "authorization_event_id": "A"}
        candidate = {"stage_ref": ref, "result": {"engineering_verdict": "PASS"}}
        state = {"decision_events": {
            "A": {"sequence": 1, "record": {
                "event_id": "A", "project": "P", "route_id": "R", "route_revision": 1,
                "stage_id": "S", "artifact_revision": 1, "disposition": "authorize",
            }},
            "O": {"sequence": 2, "record": {
                "event_id": "O", "project": "P", "route_id": "R", "route_revision": 1,
                "stage_id": "S", "artifact_revision": 1, "disposition": "object",
            }},
        }}
        self.assertTrue(operations.rejected_result(candidate, state))
        self.assertFalse(operations.rejected_result(candidate, {"decision_events": {}}))
        newer = deepcopy(state)
        newer["decision_events"]["A2"] = {"sequence": 3, "record": {
            "event_id": "A2", "project": "P", "route_id": "R", "route_revision": 1,
            "stage_id": "S", "artifact_revision": 1, "disposition": "authorize",
        }}
        self.assertFalse(operations.rejected_result(candidate, newer))

    def test_prepare_selects_registered_read_only_operation_before_helper_search(self):
        with patch.object(operations, "evidence", side_effect=AssertionError("helper search ran")):
            result = operations.prepare(
                self.store, "status", dict(request_id="registered-status", input={}),
            )
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["capability"]["id"], "status")
        self.assertEqual(result["capability"]["access"], "read-only")
        self.assertNotIn("capability_resolution", result)
        self.assertNotIn("registered-status", self.store.snapshot()["jobs"])

    def test_prepare_derives_catalog_query_type_from_real_search_input(self):
        self.assertEqual(operations.capability_input_types(
            "search", {"term": "bearing fit", "sources": ["fixture"]}), ("catalog-query",))
        self.assertEqual(operations.capability_input_types(
            "search", {"term": "bearing fit"}), ())
        from contextlib import contextmanager

        calls = []

        @contextmanager
        def coordinator(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, parameters))
                if tool == "list_kbs":
                    return {"aliases": [{"kb": "fixture", "revision": "catalog-R1",
                                         "availability": "available"}]}
                if tool == "search_kbs":
                    return {"outcome": "complete", "sources": [{"kb": "fixture", "revision": "catalog-R1",
                                                                    "outcome": "complete"}], "matches": []}
                raise AssertionError(tool)
            yield call, {}

        with patch("mcp_catalog.coordinator", side_effect=coordinator):
            result = operations.prepare(self.store, "search", {
                "request_id": "catalog-query-input", "input": {
                    "term": "bearing fit", "sources": ["fixture"],
                },
            })
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["capability"]["id"], "catalog-search")
        self.assertEqual(result["capability_resolution"]["selected"]["id"], "catalog-search")
        self.assertEqual(result["search"]["outcome"], "complete")
        self.assertEqual([tool for tool, _ in calls], ["list_kbs", "search_kbs"])
        self.assertEqual(calls[1][1]["term"], "bearing fit")
        pin = result["capability_resolution"]["selected"]
        self.assertEqual(pin["status"], "PASS")

    def test_prepare_selects_typed_registered_catalog_operation(self):
        evidence = {
            "evidence_status": "PASS",
            "required_evidence": [{"id": "resource-pin", "status": "PASS",
                                   "provisions": [{"pin": {"id": "R-TEST", "revision": 1}}]}],
            "search": {"outcome": "complete", "sources": [], "matches": []},
        }
        request = dict(request_id="typed-impact", input={
            "kb": "fixture", "kind": "resource", "id": "R-TEST", "revision": 1,
            "input_types": ["resource-reference"],
        }, conditions={})
        with patch.object(operations, "evidence", return_value=evidence):
            result = operations.prepare(self.store, "dependency-expansion", request)
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["capability"]["id"], "catalog-dependency-expansion")
        self.assertEqual(result["capability"]["entry_point"], "catalog impact")
        self.assertEqual(result["capability_resolution"]["status"], "PASS")
        self.assertNotIn("typed-impact", self.store.snapshot()["jobs"])

    def test_execute_dispatches_fully_pinned_read_only_catalog_operations(self):
        from contextlib import contextmanager

        payload = {"kb": "fixture", "kind": "resource", "id": "R-TEST", "revision": 1}
        capability = {"id": "catalog-dependency-expansion", "access": "read-only",
                      "entry_point": "catalog impact"}
        calls = []

        @contextmanager
        def coordinator(*args, **kwargs):
            def call(context, tool, parameters):
                calls.append((tool, parameters))
                return {"result": {"nodes": []}}
            yield call, {}

        request = {"request_id": "execute-impact", "input": payload, "conditions": {}}
        with patch("mcp_catalog.coordinator", side_effect=coordinator), \
             patch("harness.cli.sys.stdin", StringIO(json.dumps(request))):
            result = cli.invoke(self.store, SimpleNamespace(action="execute", operation="dependency-expansion"))
        self.assertEqual(result["result"], {"result": {"nodes": []}})
        self.assertEqual(calls, [("impact", {"kb": "fixture", "kind": "resource",
                                             "id": "R-TEST", "rev": 1})])
        calls.clear()
        continued = {"request_id": "execute-impact-page-2", "input": dict(payload, snapshot="impact-page-1")}
        with patch("mcp_catalog.coordinator", side_effect=coordinator), \
             patch("harness.cli.sys.stdin", StringIO(json.dumps(continued))):
            cli.invoke(self.store, SimpleNamespace(action="execute", operation="dependency-expansion"))
        self.assertEqual(calls, [("impact", {"kb": "fixture", "kind": "resource",
                                             "id": "R-TEST", "rev": 1,
                                             "snapshot": "impact-page-1"})])

        compatibility = {"id": "pinned-compatibility", "access": "read-only",
                         "entry_point": "eng_sk evaluate"}
        evaluation_input = {"kb": "fixture", "id": "R-TEST", "revision": 1,
                            "snapshot": "snapshot-R1", "scope": "fit", "facts": {"diameter": 100}}
        resource = {"id": "R-TEST", "rev": 1, "kind": "resource", "scope": "fit", "goal": "fit"}
        catalog_calls = []

        @contextmanager
        def evaluation_catalog(*args, **kwargs):
            def call(context, tool, parameters):
                catalog_calls.append((tool, parameters))
                if tool == "list_kbs":
                    return {"aliases": [{"kb": "fixture", "revision": "catalog-R1",
                                         "availability": "available"}]}
                if tool == "get":
                    return {"result": resource}
                if tool == "discover":
                    return {"result": [resource]}
                if tool == "select":
                    return {"result": [{"id": "R-TEST", "rev": 1, "outcome": "PASS"}]}
                if tool == "evaluate":
                    return {"result": {"id": "R-TEST", "rev": 1, "outcome": "PASS"}}
                raise AssertionError(tool)
            yield call, {}

        compatibility_request = {"request_id": "execute-compatibility", "input": evaluation_input,
                                "conditions": {}}
        with patch("mcp_catalog.coordinator", side_effect=evaluation_catalog), \
             patch("harness.cli.sys.stdin", StringIO(json.dumps(compatibility_request))):
            result = cli.invoke(self.store, SimpleNamespace(action="execute", operation="compatibility"))
        self.assertEqual(result["status"], "PASS", result)
        self.assertTrue(result["applicable"])
        self.assertEqual(catalog_calls[1], ("get", {"kb": "fixture", "id": "R-TEST",
                                                     "rev": 1, "snapshot": "snapshot-R1",
                                                     "source_revision": "catalog-R1"}))
        self.assertEqual(catalog_calls[-1], ("evaluate", {"kb": "fixture", "id": "R-TEST",
                                                           "rev": 1, "snapshot": "snapshot-R1",
                                                           "scope": "fit", "facts": {"diameter": 100},
                                                           "source_revision": "catalog-R1"}))

    def execute(self, action, operation, request_id, data, **fields):
        request = dict(request_id=request_id, input=data, **fields)
        with patch.object(sys, "stdin", StringIO(json.dumps(request))):
            return cli.invoke(self.store, SimpleNamespace(action=action, operation=operation))

    def test_execute_runs_registered_plan_and_report_commands_without_an_effect(self):
        report = dict(request_id="answer-1", original_request="Report the length", sections=[dict(
            kind="answer", data=dict(question="Length", locator="fixture", answers=["2 mm"]))])
        self.write("case.json", pump())
        cases = (("plan", pump()), ("plan", {"case": "case.json"}), ("report", report))
        with patch.object(operations, "evidence", side_effect=AssertionError("helper search ran")):
            for index, (operation, data) in enumerate(cases):
                with self.subTest(operation=operation, index=index):
                    before = self.store.snapshot()
                    preview = self.execute("prepare", operation, f"{operation}-{index}", data)
                    self.assertEqual(preview["status"], "AVAILABLE")
                    self.assertIn(f"eng_sk execute {operation}", preview["next"])
                    result = self.execute("execute", operation, f"{operation}-{index}", data)
                    self.assertEqual(self.store.snapshot(), before)
                    direct = (cli.plan_request(self.store, data) if operation == "plan"
                              else cli.render_report(self.store, data))
                    self.assertEqual(digest(result), digest(direct))
            self.assertIn("2 mm", result["markdown"])
            for operation, data, fields, gap in (
                ("plan", {}, {}, "missing inputs: planning-case"),
                ("plan", pump(), {"conditions": {"unit": "mm"}}, "accepts only a request ID and input"),
                ("report", dict(report, sections=[]), {}, "missing inputs: evidence-records"),
                ("prepare", dict(operation="absent", request={}), {}, "missing evidence: procedure-pin"),
            ):
                with self.subTest(gap=gap):
                    blocked = self.execute("execute", operation, "blocked-" + digest(gap)[:8], data, **fields)
                    self.assertEqual(blocked["status"], "BLOCKED")
                    self.assertIn(gap, blocked["gap"])
                    self.assertIn("eng_sk execute " + operation, blocked["next"])
            control(self.store, "/eng_sk_skills disable engineering-discussion")
            denied = self.execute("execute", "plan", "denied-plan", pump())
        self.assertEqual(denied["status"], "BLOCKED")
        self.assertIn("engineering-discussion", denied["gap"])

    def test_execute_prepare_queues_the_nested_request_and_repeats_without_a_new_invocation(self):
        self.activate("measure-length")
        nested = dict(request_id="length-1", input={"length": 3}, conditions={"unit": "mm"})
        data = dict(operation="measure-length", request=nested)
        with patch.object(operations, "evidence", return_value={}), \
             patch.object(registry, "invoke", wraps=registry.invoke) as invoke:
            preview = self.execute("prepare", "prepare", "outer", data)
            self.assertEqual(preview["status"], "AVAILABLE")
            self.assertEqual(self.store.snapshot()["jobs"], {})
            queued = self.execute("execute", "prepare", "outer", data)
            self.assertEqual((queued["request_id"], queued["status"]), ("length-1", "PENDING"))
            self.assertEqual(set(self.store.snapshot()["jobs"]), {"length-1"})
            self.assertEqual(invoke.call_count, 0)
            for _ in range(2):
                done = self.execute("execute", "measure-length", "length-1", nested["input"],
                                    conditions=nested["conditions"])
                self.assertEqual((done["status"], done["result"]), ("VERIFIED", {"length": 3}))
            self.assertEqual(invoke.call_count, 1)

    def test_fallback_precedence_generic_stage_and_modeling_order(self):
        self.activate()
        before = self.files()
        with self.subTest(case_id="I2-G-precedence-1"):
            candidates = [
                dict(id=kind, kind=kind, status="PASS", reason=f"Eligible fixture {kind}")
                for kind in ("composition", "parameterized-procedure", "existing-function", "verified-result")
            ]
            result = capabilities.select(candidates)
            self.assertEqual(result["selected"], candidates[-1])
            self.assertEqual(result["reason"], candidates[-1]["reason"])
            self.assertEqual(result["withheld"], [])
            self.assertEqual(result["alternatives"], list(reversed(candidates[:-1])))
            self.assertEqual(self.files(), before)
        for input_types, conditions, expected in (
            (("resource-reference",), {"unit": "mm"}, "existing-function"),
            (("catalog-query",), {"unit": "mm"}, "parameterized-procedure"),
            (("catalog-query",), {}, "composition"),
        ):
            with self.subTest(route=expected):
                result = capabilities.resolve(
                    self.store, TEST_OPERATION, conditions=conditions, input_types=input_types,
                    evidence=CATALOG_PINS, links=[self.composition()],
                )
                self.assertEqual(result["selected"]["kind"], expected)
                self.assertTrue(result["reason"])
        stopped = capabilities.resolve(
            self.store, TEST_OPERATION, conditions={"unit": "mm"}, stage={"stopped": True},
            input_types=("resource-reference",), evidence=CATALOG_PINS,
        )
        self.assertIsNone(stopped["selected"])
        self.assertTrue(all(row["status"] == "BLOCKED" for row in stopped["withheld"]))
        candidates = [
            dict(id="detailed", kind="existing-function", status="PASS", detail="manufacture"),
            dict(id="outline", kind="parameterized-procedure", status="PASS", detail="outline",
                 stop_condition="Stop at external dimensions", stage_constraints={"exterior-only": True}),
        ]
        stage = {"detail": "outline", "stop_condition": "Stop at external dimensions",
                 "constraints": {"exterior-only": True}}
        self.assertEqual(capabilities.select(candidates, stage=stage)["selected"]["id"], "outline")
        self.assertEqual(self.files(), before)
        routes = [dict(kind=kind, id=kind, status="PASS", reason="fixture applicability")
                  for kind in reversed(MODELING)]
        for kind in MODELING:
            selected = capabilities.select(routes, modeling=True)["selected"]
            self.assertEqual(selected["id"], kind)
            selected["status"] = "BLOCKED"
        self.assertIsNone(capabilities.select(routes, modeling=True)["selected"])

    def test_composition_mismatches_unknown_evidence_and_recovery(self):
        before = self.files()
        changes = dict(type="image", object="fixture-B", version="R2", units="in",
                       view="side", datum="D2", frame="F2")

        def resolve(link):
            return capabilities.resolve(self.store, TEST_OPERATION, input_types=("catalog-query",),
                                        evidence=CATALOG_PINS, links=[link])

        self.assertEqual(resolve(self.composition())["selected"]["kind"], "composition")
        for field, value in changes.items():
            with self.subTest(mismatch=field):
                control_before = capabilities.resolve(self.store, "status")
                incompatible = resolve(self.composition(**{field: value}))
                self.assertIsNone(incompatible["selected"])
                self.assertEqual(incompatible["withheld"][-1]["status"], "BLOCKED")
                comparison = capabilities.compatibility(INTERFACE, dict(INTERFACE, **{field: value}))
                self.assertEqual(comparison["mismatched"], [field])
                self.assertEqual(resolve(self.composition())["selected"]["kind"], "composition")
                self.assertEqual(capabilities.resolve(self.store, "status"), control_before)
        missing = self.composition()
        del missing["input"]["datum"]
        self.assertEqual(resolve(missing)["withheld"][-1]["status"], "UNKNOWN")
        self.assertEqual(capabilities.compatibility(missing["output"], missing["input"])["missing"], ["datum"])
        self.assertEqual(resolve(self.composition())["selected"]["kind"], "composition")
        for field in ("type", "units"):
            result = capabilities.compatibility(INTERFACE, dict(INTERFACE, **{field: " "}))
            self.assertEqual(result["status"], "UNKNOWN")
            self.assertIn(field, result["missing"])
        no_route = capabilities.resolve(self.store, "new-interpretation", owner="mechanical-engineer")
        self.assertEqual(no_route["status"], "UNKNOWN")
        self.assertIsNone(no_route["selected"])
        self.assertEqual(no_route["owner_profile"], "mechanical-engineer")
        disconnected = capabilities.resolve(self.store, TEST_OPERATION, input_types=("different-input",),
                                            evidence=CATALOG_PINS, links=[self.composition()])
        self.assertIsNone(disconnected["selected"])
        self.assertEqual(self.files(), before)
        self.assert_status()
        status = capabilities.resolve(self.store, "status")
        self.assertEqual(status["selected"]["kind"], "existing-function")
        self.assertIsNone(status["owner_profile"])
        self.assertIsNone(capabilities.resolve(self.store, "inventory")["owner_profile"])
        unresolved = capabilities.resolve(self.store, "search")
        self.assertEqual(unresolved["status"], "UNKNOWN")
        self.assertIn("source-scope", unresolved["withheld"][0]["reason"])
        resolved = capabilities.resolve(self.store, "search", input_types=("catalog-query",), evidence={"source-scope": {
            "id": "source", "revision": "A",
        }})
        self.assertEqual(resolved["selected"]["id"], "catalog-search")

    def test_explicit_plan_binding_and_legacy_alternative_through_cli(self):
        request = pump()
        before = self.files()
        legacy = self.cli("plan", data=request)
        step = request["routes"][0]["stages"][0]
        step["operation"] = "compatibility"
        step["capability"] = {
            "id": "pinned-compatibility", "revision": 1,
            "evidence": {"resource-pin": {"id": "section-boundary", "revision": "D1"}},
        }
        bound = self.cli("plan", data=request)
        for key in ("project", "request_id", "revision", "purpose", "decision", "stop_condition"):
            self.assertEqual(bound["request"][key], legacy["request"][key])
        self.assertEqual([row["id"] for row in bound["alternatives"]],
                         [row["id"] for row in legacy["alternatives"]])
        self.assertEqual(bound["alternatives"][0]["stages"][0]["capability"], step["capability"])
        self.assertEqual(bound["alternatives"][0]["stages"][0]["stop_condition"],
                         legacy["alternatives"][0]["stages"][0]["stop_condition"])
        self.assertEqual(bound["alternatives"][1], legacy["alternatives"][1])
        for failure in ("id", "revision", "evidence", "unbound-method"):
            with self.subTest(failure=failure):
                altered = deepcopy(request)
                altered_step = altered["routes"][0]["stages"][0]
                binding = altered_step["capability"]
                if failure == "unbound-method":
                    del altered_step["operation"]
                else:
                    binding[failure] = {
                        "id": "unregistered", "revision": 99,
                        "evidence": {"resource-pin": {"id": "section-boundary", "revision": "stale"}},
                    }[failure]
                rejected = self.cli("plan", data=altered)
                self.assertEqual(rejected["alternatives"], [bound["alternatives"][1]])
                self.assertIn("sections", rejected["unavailable"][0]["prerequisite"])
                self.assertEqual(self.cli("plan", data=request), bound)
        self.assertEqual(self.files(), before)

    def test_i1_routes_retain_owner_reader_and_evidence(self):
        cases = (
            ("Report status of the engineering tests", None, [], "status receipts"),
            ("Which engineering skills are installed?", None, [], "installed inventory"),
            ("Check structural load case in the IFC drawing", "structural-engineer", ["cad-expert"],
             "IFC geometry and load evidence"),
            ("Compare this bearing clearance with the attached drawing", "mechanical-engineer", ["drawing"],
             "drawing and feature-specific limit"),
            ("Please search the project archive", None, [], "project archive"),
        )
        before = self.files()
        for prompt, owner, readers, evidence in cases:
            with self.subTest(prompt=prompt):
                result = self.cli("hook", data=dict(hook_event_name="UserPromptSubmit", prompt=prompt))
                context = result["hookSpecificOutput"]["additionalContext"]
                decision = json.loads(context.rsplit("Routing decision: ", 1)[1])
                self.assertEqual((decision["owner_profile"], decision["readers"],
                                  decision["evidence_obligation"]), (owner, readers, evidence))
                if evidence == "project archive":
                    self.assertIn("read-only", decision["next_action"])
        self.assertEqual(self.files(), before)
