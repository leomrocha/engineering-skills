"""Offline compiler and helper registration through the ordinary operator launchers."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import capabilities, operations, procedure, registry  # noqa: E402
from harness.state import Store, digest  # noqa: E402


class Procedure(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        home = Path(workspace.name).resolve()
        self.project = home / "model"
        self.project.mkdir()
        state = patch.dict(os.environ, XDG_STATE_HOME=str(home / "private"))
        state.start()
        self.addCleanup(state.stop)
        os.environ.pop("ENGINEERING_SKILLS_BINDING", None)
        self.store = Store(self.project)

    def cli(self, *args, data=None, code=0, script="eng_sk"):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / (script + ".py")), *args],
            capture_output=True,
            text=True,
            cwd=self.project,
            input=json.dumps(data),
        )
        self.assertEqual(
            result.returncode, code, result.stderr[:500] + result.stdout[:300]
        )
        return json.loads(result.stderr if code == 2 else result.stdout)

    def test_late_method_visibility_loss_preserves_the_permitted_procedure_view(self):
        from harness import method_publication

        goal = "project inventory"
        prior = procedure.find(self.store, goal, record=False)
        row = dict(kind="resource-method", id="withheld-method", revision=1, digest=digest("withheld-method"),
                   operation="private:method", goal=goal, conditions={}, absent=[], steps=[],
                   method={"scope": "withheld scope"})
        candidate = dict(row=row, key=digest(procedure.reference(row)), names=[goal],
                         availability={"active": True, "available": True, "reason": "verified method"},
                         authority={"state": "PERMITTED", "reason": "initial read grant"},
                         evidence={"id": row["id"]}, current=lambda: False)
        before = self.store.snapshot()
        with patch.object(method_publication, "consumer_candidate", return_value=candidate):
            checked = procedure.find(self.store, goal, record=False)
            before_record = procedure.find(self.store, goal, record=True)
        self.assertEqual(checked, prior)
        self.assertEqual(before_record, prior)
        self.assertEqual(self.store.snapshot(), before)
        self.assertNotIn("withheld", json.dumps(checked))

    def test_cad_catalogue_and_reader_availability_are_independent(self):
        self.assertEqual(
            procedure.cad_availability(self.store, "cad-purpose"),
            dict(
                catalogue="MISSING_CATALOGUE",
                registrations=[],
                reader="MISSING_DEPENDENCY",
            ),
        )
        catalogue = self.project / "operations.json"
        guided = dict(
            id="guided",
            kind="skill",
            methods=[dict(name="purpose", probe="guided")],
        )
        reader = dict(id="reader", kind="cad-review")
        custom = dict(
            id="custom",
            kind="skill",
            methods=[dict(name="purpose", probe="cad-review")],
        )
        guided_row = dict(name="purpose", usable=True, resource="guided")
        reader_row = dict(
            name="purpose",
            usable=False,
            resource="reader",
            reader_status="MISSING_DEPENDENCY",
        )
        custom_row = dict(name="purpose", usable=True, resource="custom")
        cases = [
            ([guided], [guided_row], "UNREGISTERED", []),
            (
                [guided, reader],
                [guided_row, reader_row],
                "MISSING_DEPENDENCY",
                [reader_row],
            ),
            (
                [guided, reader, custom],
                [guided_row, reader_row, custom_row],
                "AVAILABLE",
                [reader_row, custom_row],
            ),
        ]
        for resources, rows, status, registrations in cases:
            with self.subTest(status=status):
                catalogue.write_text(
                    json.dumps(dict(resources=resources, operations=rows))
                )
                result = procedure.cad_availability(
                    self.store, "cad-purpose", catalogue="operations.json"
                )
                self.assertEqual(result["catalogue"], status)
                self.assertEqual(result["registrations"], registrations)
        self.assertEqual(result["reader"], "MISSING_DEPENDENCY")
        self.assertEqual(
            procedure.cad_availability(self.store, "cad-not-implemented")["reader"],
            "MISSING_ALGORITHM",
        )

    def test_project_index_resolution_and_revalidation(self):
        (self.project / "indexes").mkdir()
        (self.project / "work").mkdir()
        index = self.project / "indexes/design.md"
        source = self.project / "work/tractor-workflow.md"
        outside = self.project.parent / "other.md"
        outside.write_text("Tractor layout workflow\n")
        index.write_text(
            "# Tractor index\n[workflow](../work/tractor-workflow.md#layout-procedure)\n"
            "[outside](../../other.md)\n"
        )
        source.write_text(
            "# Layout procedure\n1. Review the layout before constructing parts.\n"
        )
        contract = dict(
            term="tractor",
            source="project index",
            require_method=True,
            retrieval=dict(
                subject="tractor", scope="layout", project_indexes=["indexes/design.md"]
            ),
        )
        data = {}
        with patch("mcp_catalog.coordinator", side_effect=OSError("catalogue offline")):
            result = operations.evidence(contract, data, project=self.project)
            self.assertEqual(result["catalog_gaps"], ["catalogue offline"])
            self.assertEqual(len(result["project_gaps"]), 1)
            (doc,) = result["relevance"]["records"]
            self.assertEqual(doc["path"], "work/tractor-workflow.md")
            self.assertEqual(doc["passages"][0]["locator"], "L2")
            self.assertEqual(doc["sha256"], digest(source.read_bytes()))
            job = dict(
                request=dict(input=data),
                evidence_digest=operations.required_pins(contract, result),
            )
            operations.revalidate(job, contract, project=self.project)
            source.write_text(
                "# Layout procedure\n1. Issue the layout after reviewing candidate arrangements.\n"
            )
            with self.assertRaisesRegex(ValueError, "required knowledge changed"):
                operations.revalidate(job, contract, project=self.project)

    def test_project_passages_resolve_nested_sections_and_line_ranges(self):
        (self.project / "index.md").write_text(
            "[section](tractor.md#layout-procedure)\n"
            "[range](tractor.md#L10-L14)\n"
            "[missing](tractor.md#missing)\n"
            "[out of bounds](tractor.md#L10-L40)\n"
            "[discussion](notes/tractor.md#layout)\n"
        )
        source = self.project / "tractor.md"
        source.write_text(
            "# Tractor\n"
            "## Layout procedure\n"
            "### Layout comparison\n"
            "1. Compare layouts.\n"
            "### Layout check\n"
            "1. Check layout axle spacing.\n"
            "## Work order\n"
            "1. Compare layout clearances.\n"
            "2. Review layout envelopes.\n"
            "3. Check layout wheel positions.\n"
            "4. Check layout service space.\n"
            "5. Review the layout drawing.\n"
            "6. Record the layout checks.\n"
            "7. Record layout alternatives.\n"
            "8. Issue the layout for review.\n"
        )
        (self.project / "notes").mkdir()
        (self.project / "notes/tractor.md").write_text(
            "# Layout\nNo workflow exists.\n"
        )
        contract = dict(
            term="tractor",
            source="fixture",
            require_method=True,
            retrieval=dict(
                subject="tractor", scope="layout", project_indexes=["index.md"]
            ),
        )
        with patch("mcp_catalog.coordinator", side_effect=OSError("catalogue offline")):
            read = Path.read_bytes
            sizes = []

            def measure(path):
                raw = read(path)
                if path == source:
                    sizes.append(len(raw))
                return raw

            with patch.object(Path, "read_bytes", measure):
                result = operations.evidence(contract, {}, project=self.project)
            self.assertEqual(sizes, [source.stat().st_size])
            records = {
                doc["fragment"]: [passage["locator"] for passage in doc["passages"]]
                for doc in result["relevance"]["records"]
            }
            self.assertEqual(
                records,
                {
                    "layout-procedure": ["L4", "L6"],
                    "L10-L14": ["L10", "L11", "L12", "L13", "L14"],
                },
            )
            self.assertEqual(
                [gap["fragment"] for gap in result["project_gaps"]],
                ["missing", "L10-L40"],
            )
            (self.project / "index.md").write_text(
                "[discussion](notes/tractor.md#layout)\n"
            )
            result = operations.evidence(contract, {}, project=self.project)
            self.assertFalse(result["relevance"]["applicable"])
            with self.assertRaisesRegex(ValueError, "no applicable method"):
                operations.required_pins(contract, result)

    def test_document_fragments_share_only_current_valid_sources(self):
        source = self.project / "a.md"
        index = self.project / "index.md"
        query = dict(subject="layout", scope="layout", project_indexes=["index.md"])
        link = self.project / "alias.md"
        link.symlink_to(source)
        for bad in ("missing", "L1-L40", "L50"):
            index.write_text(f"[bad](a.md#{bad}) [one](a.md#layout) [two](alias.md#L1-L2)")
            source.write_text(f"# Layout\n{bad}\n")
            with patch.object(procedure, "markdown_sections", wraps=procedure.markdown_sections) as parse:
                docs, gaps = procedure.project_documents(self.project, query)
            self.assertEqual(parse.call_count, 2)
            self.assertEqual([x["fragment"] for x in gaps], [bad])
            self.assertEqual([x["sha256"] for x in docs[1:]], [digest(source.read_bytes())] * 2)
        for bad in (b"\xff", b"\x80", b"\xfe"):
            source.write_bytes(bad)
            docs, gaps = procedure.project_documents(self.project, query)
            self.assertEqual((len(docs), len(gaps)), (1, 3))
        source.write_text("# Layout\nrestored")
        self.assertEqual(len(procedure.project_documents(self.project, query)[0]), 3)

    def test_changed_file_invalidates_the_previous_parse_within_a_lookup(self):
        source = self.project / "a.md"
        (self.project / "index.md").write_text("[one](a.md#layout) [two](a.md#L1-L2)")
        query = dict(subject="layout", scope="layout", project_indexes=["index.md"])
        bounds = procedure.passage_bounds
        original = b"# Layout\nfirst"
        for replacement in (b"# Layout\nsecond", b"# Layout\nthird", b"# Layout\nfourth"):
            source.write_bytes(original)
            def change(fragment, *args):
                if fragment == "layout":
                    other = self.project / "replacement.md"
                    other.write_bytes(replacement)
                    other.replace(source)
                return bounds(fragment, *args)
            with patch.object(procedure, "passage_bounds", change):
                docs, gaps = procedure.project_documents(self.project, query)
            self.assertEqual(gaps, [])
            self.assertEqual([x["sha256"] for x in docs[1:]], [digest(original), digest(replacement)])

    def test_numbered_layout_reference_requires_a_procedure_section(self):
        index = self.project / "index.md"
        source = self.project / "tractor-workflow.md"
        source.write_text(
            "# Tractor workflow\n"
            "## Existing inputs and modeling basis\n"
            "7. **Existing layout references:** the tyre outside diameter is 466 mm.\n"
            "## Sequential workflow\n"
            "### Stage 1 — Lay out the tractor wheel axes\n"
            "1. Compare layout clearances with the tyre dimensions.\n"
            "2. **Existing layout references:** the tread width is 222 mm.\n"
        )
        contract = dict(
            term="tractor",
            source="fixture",
            require_method=True,
            retrieval=dict(
                subject="tractor", scope="layout", project_indexes=["index.md"]
            ),
        )
        with patch("mcp_catalog.coordinator", side_effect=OSError("catalogue offline")):
            index.write_text("[Existing layout](tractor-workflow.md#L3)\n")
            result = operations.evidence(contract, {}, project=self.project)
            self.assertEqual(result["project_gaps"], [])
            self.assertEqual(result["project_documents"][1]["passages"], [])
            with self.assertRaisesRegex(ValueError, "no applicable method"):
                operations.required_pins(contract, result)
            index.write_text(
                "[Layout procedure](tractor-workflow.md#sequential-workflow)\n"
            )
            result = operations.evidence(contract, {}, project=self.project)
            (document,) = result["relevance"]["records"]
            self.assertEqual([row["locator"] for row in document["passages"]], ["L6"])
            self.assertTrue(operations.required_pins(contract, result))

    def test_common_method_survives_missing_project_index(self):
        contract = dict(
            term="tractor",
            source="fixture",
            require_method=True,
            retrieval=dict(
                subject="tractor",
                scope="layout",
                decision_terms=["product breakdown"],
                project_indexes=["missing.md"],
            ),
        )

        record = dict(
            id="product-layout",
            rev=1,
            kind="protocol",
            title="Product breakdown",
            scope="layout",
            goal="Compare product layouts",
            steps=[dict(action="List product functions")],
        )

        def query(_, name, args):
            if name == "list_kbs":
                return [{"kb": "engineering"}]
            if name == "get":
                return {"result": record}
            if name == "source":
                return {"result": {"citation": dict(edition_id="E1", locator="P2")}}
            if name in {"discover", "select", "evaluate"}:
                decision = dict(id=record["id"], rev=record["rev"], outcome="PASS")
                return {"result": decision if name == "evaluate" else [decision]}
            matches = []
            if args["term"] == "product breakdown":
                matches.append(
                    dict(
                        kb="engineering",
                        kind="resource",
                        id="product-layout",
                        revision=1,
                        record=record,
                    )
                )
            return dict(
                outcome="complete",
                sources=[dict(kb="engineering", revision="one", outcome="complete")],
                matches=matches,
                page=dict(offset=0, has_more=False, snapshot="S"),
            )

        with patch("mcp_catalog.coordinator") as catalogue:
            catalogue.return_value.__enter__.return_value = (query, None)
            result = operations.evidence(contract, {}, project=self.project)
        self.assertEqual(len(result["project_gaps"]), 1)
        self.assertTrue(result["relevance"]["applicable"])
        self.assertEqual(result["relevance"]["records"][0]["source"], "catalogue")
        self.assertTrue(operations.required_pins(contract, result))
        contract["retrieval"]["require_full_coverage"] = True
        with self.assertRaisesRegex(ValueError, "coverage is incomplete"):
            operations.required_pins(contract, result)

    def test_discovery_and_existing_helper(self):
        folder = self.project / "scripts"
        folder.mkdir()
        raw = b'import sys, json\nprint(json.dumps({"result":json.load(open(sys.argv[1]))["length"]}))'
        (folder / "length.py").write_bytes(raw)
        (folder / "unused.py").write_text("raise SystemExit(2)")
        request = dict(
            request_id="first",
            input=dict(length=2, unit="mm"),
            conditions={"frame": "local"},
        )
        with patch.object(
            operations,
            "evidence",
            return_value={"search": dict(outcome="complete", sources=[])},
        ):
            for key, value, unit in (
                ("first", 2, "mm"),
                ("next", 3, "mm"),
                ("other", 2, "in"),
            ):
                operations.prepare(
                    self.store,
                    "length",
                    dict(request, request_id=key, input=dict(length=value, unit=unit)),
                )
        inspection = self.cli("inspect", "first", script="eng_sk_procedure")
        self.assertEqual(inspection["matching_requests"], ["first", "next"])
        self.assertEqual(inspection["candidates"][0]["entry"], "scripts/length.py")
        spec = dict(
            owner="engineer",
            role="mechanical-engineer",
            decision="Reuse length under the confirmed frame.",
            conditions=request["conditions"],
            expected={"result": 2},
            helper=dict(
                source="Fixture revision A",
                entry="scripts/length.py",
                files={"scripts/length.py": digest(raw)},
                require_input={"unit": "mm"},
            ),
        )
        receipt = self.cli("stage", "first", data=spec, script="eng_sk_procedure")
        self.assertEqual(receipt["status"], "REVIEW_REQUIRED")
        self.assertEqual(self.cli("inspect")["active"], {})
        (folder / "length.py").write_text("raise SystemExit(3)")
        with self.assertRaisesRegex(ValueError, "changed helper"):
            procedure.stage(self.store, "first", spec)
        with self.assertRaisesRegex(ValueError, "independent"):
            registry.activate(
                self.store, "length", receipt["revision"], None, "engineer"
            )
        registry.activate(self.store, "length", receipt["revision"], None, "reviewer")
        with patch.object(operations, "evidence", return_value={}):
            self.assertEqual(
                operations.prepare(self.store, "length", request)["status"], "PENDING"
            )
            self.assertEqual(
                operations.run(self.store, "first")["result"], {"result": 2}
            )
            captured = {}

            def resolve_capability(store, operation, **kwargs):
                captured.update(kwargs)
                return {"status": "UNKNOWN", "selected": None}

            with patch.object(capabilities, "resolve", side_effect=resolve_capability):
                inspection = procedure.inspect(self.store, "first")
            self.assertEqual(captured["owner"], "mechanical-engineer")
            self.assertEqual(captured["input_versions"], {})
            self.assertEqual(inspection["next"], "resolve capability applicability before execution")
            changed = dict(request, request_id="other", input=dict(length=2, unit="in"))
            self.assertEqual(
                operations.prepare(self.store, "length", changed)["status"], "BLOCKED"
            )

    def test_stage_refuses_applicable_existing_capability(self):
        request = dict(request_id="existing", input={}, conditions={})
        with self.store.transaction() as state:
            state["jobs"]["existing"] = dict(
                request_id="existing", operation="status", session=self.store.session,
                status="BLOCKED", request=request,
            )
        view = dict(revision=None, errors=[], capability_resolution={
            "status": "PASS", "selected": {"kind": "existing-function", "id": "status"},
        })
        with patch.object(procedure, "inspect", return_value=view):
            with self.assertRaisesRegex(ValueError, "reuse applicable capability status"):
                procedure.stage(self.store, "existing", {})

    def test_inspect_does_not_apply_read_only_capability_to_extra_input(self):
        request = dict(request_id="status-extra", input={"unknown": True}, conditions={})
        with self.store.transaction() as state:
            state["jobs"]["status-extra"] = dict(
                request_id="status-extra", operation="status", session=self.store.session,
                project=self.store.key, actor=self.store.actor, status="BLOCKED", request=request,
            )
        inspection = procedure.inspect(self.store, "status-extra")
        self.assertIsNone(inspection["capability_resolution"]["selected"])
        self.assertEqual(inspection["capability_resolution"]["status"], "UNKNOWN")

    def test_inspection_names_each_notice_of_the_project_documents(self):
        (self.project / "index.md").write_text(
            "# Shaft inputs\n1. Measure the shaft for release.\n")
        request = dict(request_id="shaft", conditions={}, input=dict(
            retrieval=dict(subject="shaft", scope="release", project_indexes=["index.md"])))
        with patch("mcp_catalog.coordinator", side_effect=OSError("catalogue offline")):
            operations.prepare(self.store, "shaft-release", request)
        notice, = procedure.inspect(self.store, "shaft")["project_notices"]
        self.assertEqual((notice["path"], notice["heading"], notice["lines"]), ("index.md", "Shaft inputs", ["L2"]))
        with self.store.transaction() as state:
            del state["jobs"]["shaft"]["evidence"]
        self.assertEqual(procedure.inspect(self.store, "shaft")["project_notices"], [])

    def test_compiled_resource(self):
        source = dict(
            id="Q",
            rev=1,
            kind="equation",
            scope="time",
            goal="duration",
            citation=dict(statement_id="x", edition_id="e", locator="sec. 1"),
            calculation=dict(
                op="reciprocal",
                inputs=[dict(field="steps", unit="steps/h")],
                factor=60,
                unit="min",
                output="period",
            ),
        )

        def evidence(contract, data, *, project=None, store=None, procedure_revision=None):
            if "resource" not in contract:
                return dict(search=dict(sources=[], outcome="complete"))
            from resource_model import evaluate

            evaluation = evaluate(source, data)
            return dict(
                applicable=evaluation["outcome"] == "PASS",
                resource=source,
                evaluation=evaluation,
                criteria={"scope": "time"},
            )

        def request(key, value, unit="steps/h"):
            return dict(
                request_id=key,
                conditions={"method": "fixture"},
                input=dict(
                    scope="time", facts=dict(steps=dict(value=value, unit=unit))
                ),
            )

        pin = dict(id="Q", rev=1, kb="engineering", snapshot="example", scope="time")
        spec = dict(
            resource=pin,
            owner="compiler",
            role="simulation-expert",
            conditions={"method": "fixture"},
            decision="No script for this method",
            expected={"calculation.value": 10.0},
        )
        with patch.object(operations, "evidence", side_effect=evidence):
            self.assertEqual(
                operations.prepare(self.store, "duration", request("a", 6))["status"],
                "BLOCKED",
            )
            with self.assertRaisesRegex(ValueError, "unexpected result"):
                procedure.stage(
                    self.store, "a", dict(spec, expected={"calculation.value": 8})
                )
            with self.assertRaisesRegex(ValueError, "unexpected development"):
                procedure.stage(self.store, "a", dict(spec, code="raise SystemExit(3)"))
            receipt = procedure.stage(self.store, "a", spec)
            registry.activate(
                self.store, "duration", receipt["revision"], None, "verifier"
            )
            for key, steps, expected in (("a", 6, 10), ("b", 12, 5)):
                operations.prepare(self.store, "duration", request(key, steps))
                result = operations.run(self.store, key)
                self.assertEqual(result["result"]["calculation"]["value"], expected)
                self.assertEqual(result["revision"], receipt["revision"])
            self.assertEqual(
                operations.prepare(self.store, "duration", request("c", 12, "Hz"))[
                    "status"
                ],
                "BLOCKED",
            )
            source["citation"]["edition_id"] = "new"
            self.assertIn(
                "changed since compilation",
                operations.prepare(self.store, "duration", request("d", 6))["gap"],
            )
            with self.store.transaction() as state:
                self.assertFalse(state["attempts"])
                self.assertEqual(len(state["stages"]), 1)


if __name__ == "__main__":
    unittest.main()
