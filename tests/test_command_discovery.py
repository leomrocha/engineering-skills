"""Write and verify disposable discovery fixtures for the eng_sk_help skill."""

import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from installers.native.build import json_file


SKILL_NAME = "eng_sk_help"
PLUGIN_NAME = "eng-sk-discovery"
MARKETPLACE_NAME = "eng-sk-discovery-local"
DESCRIPTION = "Show help for the Engineering Skills discovery test."
DISPLAY_NAME = "eng_sk_help - Engineering Skills discovery test"
HELP_TEXT = "Engineering Skills discovery test: /eng_sk_help shows this help."
LAYOUTS = ("plugin", "project", "portable")


def write_discovery_fixture(destination: Path, layout: str) -> Path:
    """Create one layout in a new directory and return its SKILL.md path."""
    if layout not in LAYOUTS:
        raise ValueError(f"unknown discovery layout: {layout}")
    destination = destination.resolve()
    if destination.is_relative_to(ROOT):
        raise ValueError("use a new fixture directory outside the Engineering Skills checkout")
    destination.mkdir()

    manifest = {"name": PLUGIN_NAME, "version": "0.1.0", "description": DESCRIPTION}
    skill_root = destination
    if layout == "plugin":
        source = f"./plugins/{PLUGIN_NAME}"
        skill_root = destination / source
        json_file(skill_root / ".codex-plugin/plugin.json", manifest)
        json_file(destination / ".agents/plugins/marketplace.json", {
            "name": MARKETPLACE_NAME,
            "owner": {"name": PLUGIN_NAME},
            "plugins": [{"name": PLUGIN_NAME, "source": {"source": "local", "path": source}}],
        })
    elif layout == "project":
        skill_root = destination / ".agents"
    else:
        json_file(destination / "plugin.json", manifest)

    skill = skill_root / "skills" / SKILL_NAME
    (skill / "agents").mkdir(parents=True)
    (skill / "agents/openai.yaml").write_text(
        f"interface:\n  display_name: {DISPLAY_NAME}\n"
        f"  short_description: {DESCRIPTION}\n"
        "policy:\n  allow_implicit_invocation: false\n",
        encoding="utf-8",
    )
    instructions = skill / "SKILL.md"
    instructions.write_text(
        f"---\nname: {SKILL_NAME}\ndescription: {DESCRIPTION}\n---\n\n"
        f"Return only this help text: `{HELP_TEXT}`\n\n"
        "Do not call tools, run commands, or change any state.\n",
        encoding="utf-8",
    )
    return instructions


class CommandDiscoveryFixtures(unittest.TestCase):
    def test_layouts_share_one_explicit_only_help_skill(self):
        skill_files = {"SKILL.md", "agents/openai.yaml"}
        layouts = {
            "plugin": (f"plugins/{PLUGIN_NAME}/skills/{SKILL_NAME}", {
                ".agents/plugins/marketplace.json",
                f"plugins/{PLUGIN_NAME}/.codex-plugin/plugin.json",
            }),
            "project": (f".agents/skills/{SKILL_NAME}", set()),
            "portable": (f"skills/{SKILL_NAME}", {"plugin.json"}),
        }
        with tempfile.TemporaryDirectory() as folder:
            contents = []
            for layout, (relative_path, manifests) in layouts.items():
                with self.subTest(layout=layout):
                    destination = Path(folder) / layout
                    instructions = write_discovery_fixture(destination, layout)
                    self.assertEqual(instructions, destination.resolve() / relative_path / "SKILL.md")
                    self.assertEqual(
                        {file.relative_to(destination).as_posix()
                         for file in destination.rglob("*") if file.is_file()},
                        manifests | {f"{relative_path}/{name}" for name in skill_files},
                    )
                    skill = instructions.read_text(encoding="utf-8")
                    metadata = (instructions.parent / "agents/openai.yaml").read_text(encoding="utf-8")
                    self.assertIn(f"name: {SKILL_NAME}\n", skill)
                    self.assertIn(f"description: {DESCRIPTION}\n", skill)
                    self.assertIn(f"display_name: {SKILL_NAME} ", metadata)
                    self.assertIn("policy:\n  allow_implicit_invocation: false\n", metadata)
                    self.assertIn(HELP_TEXT, skill)
                    self.assertIn("Do not call tools, run commands, or change any state.", skill)
                    contents.append((skill, metadata))
            self.assertEqual(contents, [contents[0]] * len(layouts))

    def test_plugin_marketplace_resolves_the_same_plugin_as_the_portable_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plugin = write_discovery_fixture(root / "plugin", "plugin")
            write_discovery_fixture(root / "portable", "portable")
            marketplace = json.loads((root / "plugin/.agents/plugins/marketplace.json").read_text(encoding="utf-8"))
            [entry] = marketplace["plugins"]
            self.assertEqual(entry["source"]["source"], "local")
            plugin_root = (root / "plugin" / entry["source"]["path"]).resolve()
            self.assertEqual(plugin_root, plugin.parents[2])
            manifest = json.loads((plugin_root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            portable = json.loads((root / "portable/plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest, portable)
            self.assertEqual(set(manifest), {"name", "version", "description"})
            self.assertEqual(entry["name"], manifest["name"])

    def test_fixture_refuses_to_overlay_another_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "fixture"
            instructions = write_discovery_fixture(destination, "plugin")
            original = instructions.read_bytes()
            with self.assertRaises(FileExistsError):
                write_discovery_fixture(destination, "project")
            self.assertEqual(instructions.read_bytes(), original)
            self.assertFalse((destination / ".agents/skills").exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=LAYOUTS, required=True)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(write_discovery_fixture(args.destination, args.fixture))
