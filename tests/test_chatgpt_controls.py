"""Portable command distribution and operator-confirmed terminal handoff regressions."""

from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from harness import commands
from harness.cli import control, menu
from harness.state import Store
from installers.native import chatgpt_controls


class ChatGPTControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        state = self.root / "state"
        env = patch.dict(os.environ, XDG_STATE_HOME=str(state), HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.project)

    def test_archive_individual_entries_and_card_match_catalogue(self):
        result = chatgpt_controls.build(self.root / "output")
        expected = {entry["slash"].removeprefix("/") for entry in commands.FAMILIES.values()}
        self.assertEqual(len(expected), len(commands.FAMILIES))
        with ZipFile(result["archive"]) as archive:
            members = archive.namelist()
            self.assertEqual(len(members), len(set(members)))
            self.assertEqual(set(members), {"plugin.json", *[f"skills/{name}/SKILL.md" for name in expected]})
            manifest = json.loads(archive.read("plugin.json"))
            self.assertEqual(manifest["name"], "engineering-controls")
            for family in commands.FAMILIES:
                name = commands.slash(family).removeprefix("/")
                entry = archive.read(f"skills/{name}/SKILL.md")
                self.assertEqual(entry, (Path(result["workspace"]) / name / "SKILL.md").read_bytes())
                source = entry.decode()
                self.assertIn(f"name: {name}\n", source)
                self.assertIn("AWAITING LOCAL ACTION", source)
                self.assertIn("LOCAL STATE UNKNOWN", source)
                self.assertNotIn(str(self.root), source)
                for example in chatgpt_controls.slash_examples(family, commands.FAMILIES):
                    self.assertIn(example["line"], source)
        card = Path(result["card"]).read_text()
        self.assertIn('ENGINEERING_SKILLS/scripts/eng_sk.py" menu', card)
        self.assertTrue(all(f"## /{name}" in card for name in expected))
        self.assertFalse(self.store.base.exists())

    def test_archive_refuses_path_escape_and_duplicate_members(self):
        for index, paths in enumerate((
            [("../example", b"fixture")],
            [("plugin.json", b"{}"), ("plugin.json", b"{}")],
        )):
            with self.assertRaises(ValueError):
                chatgpt_controls.write_archive(self.root / f"case-{index}.zip", paths)

    def interactive(self, lines):
        output = StringIO()
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("harness.cli.secrets.token_hex", return_value="1357abcd"):
                with patch("builtins.input", side_effect=lines), patch("sys.stdout", output):
                    output.isatty = lambda: True
                    self.assertEqual(menu(self.store), 0)
        return output.getvalue()

    def test_local_handoff_keeps_forced_policy_and_matches_terminal_result(self):
        settings = self.project / ".engineering-skills"
        settings.mkdir()
        (settings / "component-policy.json").write_text(
            '{"components":{"mcp":{"engineering-knowledge":false}}}', encoding="utf-8"
        )
        line = "/eng_sk_mcp enable engineering-knowledge"
        output = self.interactive([line, "apply 1357abcd", "exit"])
        receipt = [json.loads(row) for row in output.splitlines() if row.startswith('{"action":')][-1]
        self.assertEqual(receipt["outcome"], "RESTRICTED")
        self.assertEqual(receipt["scope"], "project")
        self.assertTrue(receipt["requested"])
        self.assertFalse(receipt["effective"])
        self.assertEqual(receipt["policy_reason"], "project component policy")
        self.assertNotIn(str(self.project), json.dumps(receipt))
        direct = control(self.store, line)["entries"][0]
        self.assertEqual((direct["requested"], direct["effective"]),
                         (receipt["requested"], receipt["effective"]))

    def test_injection_cancel_and_missing_terminal_do_not_write_state(self):
        output = self.interactive([
            "/eng_sk_mcp disable engineering-knowledge; true",
            "/eng_sk_mcp disable engineering-knowledge\napply 1357abcd",
            "/eng_sk_mcp disable missing-id",
            "/eng_sk_mcp disable engineering-knowledge", "cancel", "exit",
        ])
        self.assertIn('"outcome": "CANCELLED"', output)
        self.assertFalse(self.store.base.exists())
        with patch("sys.stdin.isatty", return_value=False), patch("builtins.input") as prompt, patch("builtins.print"):
            self.assertEqual(menu(self.store), 0)
            prompt.assert_not_called()
        self.assertFalse(self.store.base.exists())
