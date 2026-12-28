"""Trace Python dependencies without starting a project process."""
import json
from pathlib import Path
import tempfile
import unittest

from harness import software_inventory as inventory
from harness.knowledge_retrieval import investigate
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]


class SoftwareInventory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = Store(self.root)

    def put(self, path, source):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source)
        return file

    def trace(self, files, symbol, **extra):
        return inventory.read(self.store, dict(files=files, symbol=symbol, **extra))

    def test_trace_normal_knowledge_command_from_actual_sources(self):
        files = ["scripts/eng_sk.py", "harness/cli.py", "harness/interface.py", "harness/acquisition.py", "tests/test_acquisition.py"]
        row = inventory.read(Store(ROOT), dict(files=files, symbol="harness.acquisition.run",
                                               command="/eng_sk_knowledge search"))
        self.assertEqual(row["declaration"]["handler"], "knowledge")
        self.assertIn("scripts.eng_sk", row["affected"])
        self.assertIn("scripts/eng_sk.py", row["packaged"])
        self.assertTrue(any(e["source"] == "harness.cli.control" and e["target"] == row["symbol"]
                            and e["relation"] == "return call" for e in row["edges"]))
        self.assertTrue(any(name.endswith("test_real_caller_explicit_agent") for name in row["tests"]))
        self.assertIn("no revision-bound", row["execution"])

    def test_mutation_through_a_second_import_invalidates_the_module_receiver(self):
        self.put("target.py", "def read(): pass\n")
        self.put("caller.py", "import target as first, target as second\n"
                 "second.read = print\ndef invoke(): return first.read()\n")
        view = self.trace(["target.py", "caller.py"], "target.read")
        self.assertNotIn("caller.invoke", view["affected"])
        self.assertTrue(any(row.get("reason") == "imported module may have been modified"
                            for row in view["unknown"]))

    def test_cyclic_imports_and_indirect_test_use_shared_impact(self):
        self.put("a.py", "import b\ndef start():\n    return b.step()\n")
        self.put("b.py", "import a\ndef step():\n    return a.start()\n")
        self.put("tests/test_path.py", "from a import start\ndef test_start():\n    start()\n")
        result = self.trace(["a.py", "b.py", "tests/test_path.py"], "b.step")
        self.assertEqual(set(result["affected"]), {"a.start", "b.step", "tests.test_path.test_start"})
        self.assertEqual(result["tests"], ["tests.test_path.test_start"])
        self.assertTrue(all(edge["evidence"] in {"extracted", "inferred"} for edge in result["edges"]))

    def test_dynamic_dispatch_remains_unknown_and_ambiguous_names_remain_distinct(self):
        self.put("a.py", "def target():\n    return 3\ndef route(obj, key):\n    return getattr(obj, key)()\n")
        self.put("b.py", "def target():\n    return 2\n")
        ambiguous = self.trace(["a.py", "b.py"], "target")
        self.assertEqual(ambiguous["options"], ["a.target", "b.target"])
        scoped = self.trace(["a.py", "b.py"], "a.target")
        self.assertEqual(scoped["affected"], ["a.target"])
        self.assertTrue(any(row.get("relation") == "dynamic call" and row["source"] == "a.route"
                            for row in scoped["unknown"]))

    def test_installation_and_source_digests_are_independent(self):
        source = self.put("scripts/eng_sk.py", "def entry():\n    return True\n")
        self.put("engineering-package.json", json.dumps(dict(files=["scripts/eng_sk.py"])))
        runtime = ".engineering-skills/runtime/fixture"
        copy = self.put(runtime + "/scripts/eng_sk.py", source.read_text())
        self.put(".engineering-skills/binding.json", json.dumps(dict(code_binding_version=1,
            runtime_path=runtime, code_sha256={"scripts/eng_sk.py": digest(copy.read_bytes())})))
        before = self.trace(["scripts/eng_sk.py"], "entry")
        self.assertEqual(before["installed"]["paths"]["scripts/eng_sk.py"], "matches selected source")
        copy.write_text("invalid drift")
        drift = self.trace(["scripts/eng_sk.py"], "entry")
        self.assertEqual(drift["revision"], before["revision"])
        self.assertEqual(drift["installed"]["paths"]["scripts/eng_sk.py"], "changed installed file")
        source.write_text("def entry():\n    return False\n")
        stale = self.trace(["scripts/eng_sk.py"], "entry", revision=before["revision"])
        self.assertEqual(stale["status"], "stale inventory revision")

    def test_source_boundary_and_independent_file(self):
        source = self.put("clean.py", "def entry():\n    return True\n")
        (self.root / "link.py").symlink_to(source)
        result = self.trace(["clean.py", "link.py", "../outside.py"], "entry")
        self.assertEqual(result["symbol"], "clean.entry")
        self.assertNotIn("link.py", result["files"])
        self.assertNotIn("../outside.py", result["files"])

    def test_investigation_only_uses_software_inventory_for_software(self):
        self.put("clean.py", "def entry():\n    return True\n")
        scope = dict(software_inventory=dict(files=["clean.py"], symbol="clean.entry"))
        result = investigate(self.store, dict(scope=scope, discipline="software", revision="test"))
        self.assertEqual(result["software_inventory"]["symbol"], "clean.entry")
        blocked = investigate(self.store, dict(scope=scope, discipline="mechanical", revision="test"))
        self.assertNotIn("software_inventory", blocked)
