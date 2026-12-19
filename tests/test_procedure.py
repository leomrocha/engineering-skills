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
from harness import operations, procedure, registry  # noqa: E402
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
            changed = dict(request, request_id="other", input=dict(length=2, unit="in"))
            self.assertEqual(
                operations.prepare(self.store, "length", changed)["status"], "BLOCKED"
            )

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

        def evidence(contract, data):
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
