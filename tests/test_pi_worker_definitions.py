"""Validate project-local Pi worker definitions without launching child models."""

from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / ".pi" / "agents"
LUNA_PIN = "39c0a31f15547d286a2e42d57560cf54a9720807e9191bc0700f6a532d944a05"
EXPECTED = {
    "engineering-worker-luna.md": (
        "engineering-worker-luna",
        "openai-codex/gpt-6-luna",
        {"read", "bash", "edit", "write"},
    ),
    "engineering-worker-terra.md": (
        "engineering-worker-terra",
        "openai-codex/gpt-6.1-terra",
        {"read", "bash", "edit", "write"},
    ),
    "engineering-worker-sol.md": (
        "engineering-worker-sol",
        "openai-codex/gpt-6-sol",
        {"read", "bash", "edit", "write"},
    ),
    "engineering-reader-luna.md": (
        "engineering-reader-luna",
        "openai-codex/gpt-6-luna",
        {"read", "bash", "write"},
    ),
    "engineering-reviewer-sol.md": (
        "engineering-reviewer-sol",
        "openai-codex/gpt-6-sol",
        {"read", "bash", "write"},
    ),
}


def installed_pi_package() -> Path | None:
    """Find the installed Pi package from PI_PACKAGE_DIR or the `pi` executable."""
    candidates = []
    configured = os.environ.get("PI_PACKAGE_DIR")
    if configured:
        candidates.append(Path(configured))
    executable = shutil.which("pi")
    if executable:
        candidates.extend(Path(executable).resolve().parents)
    for candidate in candidates:
        for directory in (candidate, *candidate.parents):
            manifest = directory / "package.json"
            if manifest.is_file():
                try:
                    package = json.loads(manifest.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if package.get("name") == "@earendil-works/pi-coding-agent":
                    return directory
    return None


class PiWorkerDefinitionTests(unittest.TestCase):
    def parse_with_installed_pi(self, paths: list[Path]) -> dict[str, dict]:
        package = installed_pi_package()
        if package is None:
            self.skipTest("installed Pi package not found; deterministic Pi parser check unavailable")
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js not found; deterministic Pi parser check unavailable")
        script = r"""
import { pathToFileURL } from 'node:url';
const modulePath = pathToFileURL(process.argv[1]).href;
const { parseFrontmatter } = await import(modulePath);
const files = JSON.parse(process.argv[2]);
const parsed = {};
for (const file of files) {
  const text = await (await import('node:fs/promises')).readFile(file, 'utf8');
  const { frontmatter, body } = parseFrontmatter(text);
  parsed[file] = { frontmatter, body };
}
process.stdout.write(JSON.stringify(parsed));
"""
        result = subprocess.run(
            [node, "--input-type=module", "-e", script,
             str(package / "dist" / "index.js"), json.dumps([str(path) for path in paths])],
            check=True,
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        return json.loads(result.stdout)

    def test_five_expected_definitions_parse_and_match(self) -> None:
        paths = [AGENTS / filename for filename in EXPECTED]
        parsed = self.parse_with_installed_pi(paths)
        self.assertEqual(set(parsed), {str(path) for path in paths})
        for filename, (name, model, tools) in EXPECTED.items():
            with self.subTest(filename=filename):
                entry = parsed[str(AGENTS / filename)]
                fields = entry["frontmatter"]
                self.assertEqual(fields.get("name"), name)
                self.assertTrue(fields.get("description"))
                self.assertEqual(fields.get("model"), model)
                configured = fields.get("tools")
                if isinstance(configured, str):
                    configured = [tool.strip() for tool in configured.split(",") if tool.strip()]
                self.assertIsInstance(configured, list)
                self.assertEqual(len(configured), len(set(configured)), "duplicate configured tools")
                self.assertEqual(set(configured), tools)
                self.assertTrue(entry["body"].strip())

    def test_unrelated_future_agent_does_not_fail_expected_definition_check(self) -> None:
        # The test validates these five required files, not a closed directory inventory.
        self.assertEqual(len(EXPECTED), 5)
        self.assertNotIn("future-engineering-agent.md", EXPECTED)

    def test_coordinator_parses_with_installed_pi(self) -> None:
        path = AGENTS / "engineering-coordinator-sol.md"
        parsed = self.parse_with_installed_pi([path])[str(path)]
        fields = parsed["frontmatter"]
        self.assertEqual(fields.get("name"), "engineering-coordinator-sol")
        self.assertEqual(fields.get("model"), "openai-codex/gpt-6-sol")
        tools = fields.get("tools")
        if isinstance(tools, str):
            tools = [tool.strip() for tool in tools.split(",") if tool.strip()]
        self.assertEqual(len(tools), len(set(tools)))
        self.assertEqual(set(tools), {"read", "bash", "edit", "write", "subagent"})
        self.assertIn("child runtime approval", parsed["body"])

    def test_existing_luna_worker_matches_original_bytes(self) -> None:
        digest = hashlib.sha256((AGENTS / "engineering-worker-luna.md").read_bytes()).hexdigest()
        self.assertEqual(digest, LUNA_PIN)

    def test_reader_and_reviewer_restrict_source_edits_in_prompt(self) -> None:
        for filename in ("engineering-reader-luna.md", "engineering-reviewer-sol.md"):
            text = (AGENTS / filename).read_text(encoding="utf-8")
            with self.subTest(filename=filename):
                self.assertIn("Do not edit source, implementation, configuration or test files.", text)
                self.assertIn('"path": "project-relative/path", "sha256": "64-hex-digest"', text)
                self.assertIn("scripts/eng_sk.py delegate --check", text)
                self.assertIn("assignment restriction", text)


if __name__ == "__main__":
    unittest.main()
