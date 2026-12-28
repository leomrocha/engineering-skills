"""Source spans, skill ownership and evidence limits for native project inventory."""

from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

from project_coherence import absent, compare_claims, feature_status, hook_stage, navigation, proof_status
from project_extract import extract
from skillcheck import check_text


class Extractors(unittest.TestCase):
    def test_markdown_front_matter_fenced_heading_and_original_bytes(self):
        raw = ("---\r\nname: Vérification\r\n---\r\n"
               "## Portée\r\n[Guide](guide.md#début)\r\n"
               "````bash\r\n## Exemple\r\n```\r\n````\r\n## Suite\r\n").encode()
        result = extract("docs/index.md", raw)
        self.assertIn("markdown-it-py", result["parser"])
        records = result["records"]
        self.assertEqual([row["anchor"] for row in records if row["kind"] == "document-section"], ["portée", "suite"])
        meta = next(row for row in records if row["kind"] == "front-matter")
        self.assertEqual(meta["role"], "metadata")
        first = next(row for row in records if row.get("anchor") == "portée")["location"]
        self.assertEqual(raw[first["start_byte"]:first["end_byte"]], "## Portée\r\n".encode())
        self.assertEqual((first["start_line"], first["end_line"]), (4, 4))
        edge, = result["links"]
        self.assertEqual((edge["target"], edge["fragment"]), ("docs/guide.md", "début"))
        example, = [row for row in records if row["kind"] == "embedded-source"]
        self.assertEqual(example["role"], "example")
        self.assertEqual(example["language"], "bash")
        self.assertEqual(result["status"], "partial")
        fallback = extract("docs/index.md", raw, qualified=())
        self.assertEqual(fallback["parser"], "stdlib-markdown")
        self.assertEqual([row["anchor"] for row in fallback["records"] if row["kind"] == "document-section"],
                         ["portée", "suite"])

    def test_native_hook_declarations_keep_host_and_original_event_spans(self):
        def declarations(name):
            raw = (ROOT / name).read_bytes()
            rows = [r for r in extract(name, raw)["records"] if r["kind"] == "hook-declaration"]
            for row in rows:
                loc = row["location"]
                self.assertEqual(raw[loc["start_byte"]:loc["end_byte"]].decode().strip('"\''), row["event"])
                self.assertEqual(row["runtime_evidence"], "unknown")
            return [(row.get("host"), row["event"]) for row in rows]

        self.assertCountEqual(declarations("installers/native/activate_local.py"), [
            ("codex", "PostToolUse"), ("codex", "Stop"), ("claude", "PostToolUse"),
            ("claude", "PostToolUseFailure"), ("claude", "Stop")])
        self.assertCountEqual(declarations("installers/native/build.py"),
                              [(None, "SessionStart"), (None, "UserPromptSubmit")])
        config = extract("hooks/hooks.json", b'{"hooks":{"PostToolUseFailure":[]}}')
        self.assertEqual([r["event"] for r in config["records"] if r["kind"] == "hook-declaration"],
                         ["PostToolUseFailure"])

    def test_native_structured_and_malformed_inputs(self):
        data = extract("contracts/example.json", b'{"id":"sample","script":"kb/run.py","credential":"private value"}')
        self.assertEqual(data["links"][0]["target"], "kb/run.py")
        self.assertNotIn("private value", str(data))
        self.assertEqual(data["status"], "complete")
        for path, body in (("x.json", b'{"id":"a","id":"b"}'), ("x.yaml", b"id: a\nid: b\n"),
                           ("x.toml", b'id="a"\nid="b"'), ("x.py", b"def broken("), ("x.json", b"\xff")):
            with self.subTest(path=path):
                partial = extract(path, body)
                self.assertNotEqual(partial["status"], "complete")
                self.assertTrue(partial["gaps"])
        sibling = extract("x.toml", b'[tool]\nname="valid"')
        self.assertEqual(sibling["records"][0]["fields"]["name"], "valid")
        self.assertEqual(extract("x.bin", b"")["status"], "unsupported")

    def test_uv_lock_has_pinned_metadata_and_no_inferred_dependency_claims(self):
        raw = b'version = 1\nrevision = 3\nrequires-python = ">=3.12"\n[[package]]\nname = "one"\n'
        result = extract("uv.lock", raw)
        self.assertEqual((result["language"], result["parser"], result["status"]), ("uv-lock", "stdlib-tomllib", "partial"))
        record, = result["records"]
        self.assertEqual(record["fields"], {"version": 1, "revision": 3, "requires-python": ">=3.12"})
        self.assertEqual((record["location"]["start_byte"], record["location"]["end_byte"]), (0, len(raw)))
        self.assertEqual(result["links"], [])
        malformed = extract("uv.lock", b'version = [')
        self.assertEqual(malformed["records"], [])
        self.assertTrue(malformed["gaps"])

    def test_language_ast_and_shell_literal_coverage(self):
        source = "from harness import commands as catalogue\r\ndef pérennité():\r\n    return catalogue.parse('é')\r\n".encode()
        records = extract("harness/fixture.py", source)["records"]
        imported = next(row for row in records if row["kind"] == "python-import")
        self.assertEqual(imported["bindings"], [{"name": "commands", "alias": "catalogue"}])
        definition = next(row for row in records if row["kind"] == "python-definition")["location"]
        self.assertEqual(source[definition["start_byte"]:definition["end_byte"]], "def pérennité():\r\n    return catalogue.parse('é')".encode())
        cases = [
            ("scripts/test.sh", b"cat <<EOF\nrm bogus\nEOF\nprintf hi\n", 2),
            ("kb/test.sql", b"CREATE TABLE x(id INT); SELECT id FROM x;", 2),
            ("tools/test.ts", b"export interface Data { id: string }\nfunction make() { return 1 }", 2),
            ("tools/test.js", b"function run() { return 1 }", 1),
        ]
        for path, content, count in cases:
            with self.subTest(path=path):
                result = extract(path, content)
                self.assertEqual(result["status"], "partial")
                self.assertEqual(len([row for row in result["records"] if row["role"] != "literal"]), count)
        shell = extract(*cases[0][:2])
        literal, = [row for row in shell["records"] if row["role"] == "literal"]
        self.assertEqual(literal["location"]["start_line"], 2)

    def test_sqlite_static_forms_retain_exact_source_positions(self):
        cases = (
            (b"-- Schema\r\nPRAGMA foreign_keys = ON;\r\n", "sqlite-pragma", b"PRAGMA foreign_keys = ON;"),
            (b'PRAGMA main.table_info("record");', "sqlite-pragma", b'PRAGMA main.table_info("record");'),
            (b"CREATE TABLE record (id INTEGER PRIMARY KEY) WITHOUT ROWID, STRICT;", "sqlite-table-option",
             b"WITHOUT ROWID, STRICT"),
            (b"CREATE TABLE a(id INTEGER PRIMARY KEY) WITHOUT ROWID;\nCREATE TABLE b(id INTEGER, key TEXT NOT NULL);",
             "sqlite-column", b", key TEXT NOT NULL"),
        )
        for raw, syntax, expected in cases:
            with self.subTest(syntax=syntax, raw=raw):
                result = extract("schema.sql", raw)
                entry, = [row for row in result["records"] if row.get("syntax") == syntax]
                place = entry["location"]
                self.assertEqual(raw[place["start_byte"]:place["end_byte"]], expected)
                self.assertFalse(any(gap["reason"] == "invalid or unsupported dialect syntax" for gap in result["gaps"]))

    def test_sqlite_unsupported_and_ambiguous_forms_keep_gaps(self):
        for raw in (b"PRAGMA foreign_keys =;", b"CREATE TABLE a(id INTEGER PRIMARY KEY) STRICT, STRICT;",
                    b"CREATE TABLE a(id INTEGER PRIMARY KEY) WITHOUT ROWID, WITHOUT ROWID;",
                    b"CREATE TABLE a(id INTEGER, key TEXT NOT NULL);",
                    b"SELECT 'PRAGMA foreign_keys=ON;'; WITHOUT ROWID;"):
            with self.subTest(raw=raw):
                result = extract("schema.sql", raw)
                self.assertTrue(any(gap["reason"] == "invalid or unsupported dialect syntax" for gap in result["gaps"]))
                self.assertFalse(any(row.get("syntax", "").startswith("sqlite-") for row in result["records"]))

    def test_python_encoding_cookie_and_bom_keep_original_byte_spans(self):
        cases = [
            ("# coding: latin-1\r\ndef café():\r\n    return 'é'".encode("latin-1"),
             "def café():\r\n    return 'é'".encode("latin-1")),
            ("def café():\n    return 'é'".encode("utf-8-sig"), "def café():\n    return 'é'".encode()),
            ("def café():\r    return 'é'".encode(), "def café():\r    return 'é'".encode()),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                result = extract("fixture.py", body)
                self.assertEqual(result["status"], "complete")
                row, = result["records"]
                span = row["location"]
                self.assertEqual(body[span["start_byte"]:span["end_byte"]], expected)

    def test_invalid_python_encoding_retains_extraction_gap_without_false_span(self):
        result = extract("bad.py", b"# coding: no-such-codec\ndef bogus():\n    pass\n")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["parser"], "python-ast")
        self.assertEqual(result["records"], [])
        self.assertIn("SyntaxError", result["gaps"][0]["reason"])

    def test_duplicate_skill_script_resolves_by_owner_and_cross_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            skills = {}
            for owner in ("alpha", "beta"):
                skill = root / "skills" / owner / "SKILL.md"
                script = skill.parent / "scripts" / "bind.py"
                script.parent.mkdir(parents=True)
                script.write_text("import argparse\np=argparse.ArgumentParser()\np.add_argument('--" + owner + "')\n")
                skill.write_text("`SKILL_DIR/scripts/bind.py --" + owner + "`")
                skills[owner] = skill
            for order in (("alpha", "beta"), ("beta", "alpha")):
                for owner in order:
                    skill = skills[owner]
                    self.assertFalse(check_text(skill.read_text(), root, skill_file=skill))
            self.assertEqual(check_text(skills["alpha"].read_text(), root), [("owner", "SKILL_DIR/scripts/bind.py")])
            self.assertFalse(check_text("`skills/beta/scripts/bind.py --beta`", root, skill_file=skills["alpha"]))
            self.assertEqual(check_text("`SKILL_DIR/scripts/bind.py --beta`", root, skill_file=skills["alpha"]),
                             [("option", "SKILL_DIR/scripts/bind.py --beta")])

    def test_package_route_heading_ignores_nested_fence_marker(self):
        spec = importlib.util.spec_from_file_location("project_package_fixture", ROOT / "scripts" / "package.py")
        package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package)
        body = "## Réalité\r\n````txt\r\n```\r\n## Fake\r\n`````\r\n## Fin\r\n".encode()
        sections = package.route_section_rows({"id": "test"}, body)
        self.assertEqual(set(sections), {"full", "réalité", "fin"})
        row = sections["réalité"]
        source = body[row["start_byte"]:row["end_byte"]]
        self.assertIn(b"## Fake\r\n", source)
        self.assertEqual(row["sha256"], sha256(source).hexdigest())


class Coherence(unittest.TestCase):
    @staticmethod
    def reference(ident, revision="a"):
        return dict(project="fixture", owner="inventory", kind="file", id=ident, revision=revision,
                    digest=sha256(revision.encode()).hexdigest())

    def test_navigation_keeps_source_gaps_and_stale_bindings(self):
        index = self.reference("index")
        guide = self.reference("guide")
        files = {
            "docs/index.md": dict(reference=index, extraction=extract(
                "docs/index.md", b"# Index\n[Guide](guide.md#run)\n[Missing](missing.md)\n")),
            "docs/guide.md": dict(reference=guide, extraction=extract("docs/guide.md", b"## Run\n")),
        }
        original = repr(files)
        report = navigation(files, {"status": "scoped"}, expected=[
            dict(path="docs/guide.md", reference=self.reference("guide", "old")),
        ])
        self.assertEqual(repr(files), original)
        self.assertEqual(report["links"][0]["expansion"]["reference"], guide)
        self.assertEqual(report["links"][0]["expansion"]["location"]["start_line"], 1)
        self.assertEqual({row["code"]: row["result"] for row in report["findings"]},
                         {"stale-reference": "FAIL", "document-link": "UNKNOWN"})
        self.assertNotIn("docs/missing.md", str(report))

    def test_exhaustive_negative_disabled_capture_and_host_gap(self):
        ref = self.reference("window")
        scope, kind, window = "host-session", "ack", "run-1"
        coverage = dict(scope=scope, kind=kind, window=window, coverage="complete", detects=True, reference=ref)
        self.assertEqual(absent([], [dict(coverage, capture=True)], scope, kind, window)["result"], "FAIL")
        self.assertEqual(absent([], [dict(coverage, capture=False)], scope, kind, window)["result"], "UNKNOWN")
        self.assertEqual(absent([], [dict(coverage, capture=True, detects=False)], scope, kind, window)["result"], "UNKNOWN")
        receipts = [dict(scope=scope, stage=stage, observed=True, reference=self.reference(stage))
                    for stage in ("declared", "packaged", "installed", "active", "registered", "invoked")]
        self.assertEqual(hook_stage(receipts, scope)["next_stage"], "host_acknowledged")
        self.assertEqual(hook_stage(receipts, "different-session")["next_stage"], "declared")

    def test_feature_use_and_implementation_need_their_own_evidence(self):
        ref = self.reference("artifact")
        coverage = dict(scope="project", window="revision-a", coverage="complete", capture=True,
                        detects=True, reference=self.reference("coverage"))
        report = feature_status(dict(reference=ref), [], [dict(coverage, kind="implementation")],
                                "project", "revision-a")
        self.assertEqual(report["implementation"]["result"], "FAIL")
        self.assertEqual(report["observed_use"]["result"], "UNKNOWN")
        self.assertEqual(report["rationale"]["result"], "UNKNOWN")
        observations = [dict(scope="project", window="revision-a", kind="implementation", reference=ref)]
        report = feature_status(dict(reference=ref), observations, [dict(coverage, kind="runtime_use")],
                                "project", "revision-a")
        self.assertEqual(report["implementation"]["result"], "PASS")
        self.assertEqual(report["observed_use"]["result"], "FAIL")

    def test_coherence_through_inventory_cli_and_action_mcp(self):
        from unittest.mock import patch
        from harness import project_inventory
        from harness.state import Store, private

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "project"
            project.mkdir()
            env = dict(os.environ, XDG_STATE_HOME=str(root / "state"))
            make = lambda *args: subprocess.run(args, cwd=project, env=env, text=True, capture_output=True,
                                                check=True, timeout=30)
            make("git", "init", "-q")
            (project / "index.md").write_text("# Index\n[Guide](guide.md#run)\n[Missing](missing.md)\n[Private](hidden/secret.md)\n")
            guide = project / "guide.md"
            guide.write_text("## Run\n")
            (project / "hidden").mkdir()
            (project / "hidden/secret.md").write_text("# Private\n")
            make("git", "add", "index.md", "guide.md", "hidden/secret.md")
            with patch.dict(os.environ, {"XDG_STATE_HOME": env["XDG_STATE_HOME"]}):
                store = Store(project)
                private(store.base)
                policy = store.base / "project-graph-policy.json"
                policy.write_text(json.dumps(dict(version=1, include=["."], exclude=["hidden"])))
                policy.chmod(0o600)
                project_inventory.refresh(store, "a" * 64)
            cli = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py")]
            command = [*cli, "project-inventory", "--mode", "coherence", "--path", "index.md"]
            output = json.loads(make(*command).stdout)
            link, = output["links"]
            self.assertEqual(link["expansion"]["location"]["start_line"], 1)
            self.assertEqual(link["expansion"]["next"]["arguments"]["path"], "guide.md")
            self.assertEqual(output["findings"][0]["result"], "UNKNOWN")
            self.assertNotIn("hidden/secret.md", json.dumps(output))
            first = json.loads(make(*command, "--limit", "1").stdout)
            cursor = first["next"]["arguments"]["after"]
            second = json.loads(make(*command, "--limit", "1", "--after", cursor).stdout)
            self.assertFalse(second["has_more"])
            self.assertEqual(sum(len(row["links"]) + len(row["findings"]) for row in (first, second)), 2)
            payload = [
                dict(jsonrpc="2.0", id=1, method="initialize"),
                dict(jsonrpc="2.0", method="notifications/initialized"),
                dict(jsonrpc="2.0", id=2, method="tools/call",
                     params=dict(name="eng_sk_project_inventory", arguments=dict(mode="coherence", path="index.md"))),
            ]
            response = subprocess.run([*cli, "mcp"], cwd=project, env=env, text=True, capture_output=True,
                                      input="\n".join(map(json.dumps, payload)) + "\n", timeout=30, check=True)
            data = json.loads(response.stdout.splitlines()[-1])["result"]["structuredContent"]
            self.assertEqual(data["links"], output["links"])
            guide.write_text("## Changed\n")
            stale = json.loads(make(*command).stdout)
            self.assertTrue(any(row["code"] == "stale-reference" and row["result"] == "FAIL" for row in stale["findings"]))
            self.assertFalse(stale["links"])

    def test_conflict_requires_matching_conditions_and_current_supports(self):
        row = dict(reference=self.reference("old"), subject="shaft", predicate="diameter", scope="test",
                   version="drawing-1", conditions={"temperature": "20 degC"}, cardinality="single",
                   valid_from="2026-01-01", valid_until="2027-01-01", value=12, unit="mm")
        comparison = dict(row, reference=self.reference("new"), value="0.012", unit="m")
        self.assertEqual(compare_claims(row, comparison)["result"], "PASS")
        self.assertEqual(compare_claims(row, dict(comparison, value="0.013"))["result"], "CONFLICT")
        self.assertEqual(compare_claims(row, dict(comparison, conditions={}))["result"], "NOT_APPLICABLE")
        self.assertEqual(compare_claims(row, dict(comparison, valid_until=None))["result"], "UNKNOWN")
        from project_coherence import pin
        supports = [dict(reference=row["reference"], origin="old"), dict(reference=comparison["reference"], origin="new")]
        result = proof_status(supports, {pin(comparison["reference"])})
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["needs_review"], [row["reference"]])


if __name__ == "__main__":
    unittest.main()
