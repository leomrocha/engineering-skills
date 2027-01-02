"""Write and verify disposable discovery fixtures for the eng_sk_help skill."""

import argparse
import os
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from installers.native.build import json_file

from harness import commands
from harness.cli import control, prompt_hook
from harness.state import Store
from installers.native import command_skills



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


class GeneratedCommandSkills(unittest.TestCase):
    def test_all_canonical_entries_match_command_examples_and_policy(self):
        manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
        artifacts = command_skills.verify(ROOT, manifest)
        self.assertEqual(len(artifacts), 2 * len(commands.FAMILIES))
        self.assertEqual(len(manifest["command_skills"]), len(commands.FAMILIES))
        self.assertTrue(set(manifest["command_skills"]).isdisjoint(
            item["id"] for item in manifest["components"]
        ))
        skill_names = set()
        for family in commands.FAMILIES:
            name = commands.slash(family).removeprefix("/")
            file = artifacts[f"skills/{name}/SKILL.md"].decode()
            metadata = artifacts[f"skills/{name}/agents/openai.yaml"].decode()
            skill_name = file.splitlines()[1].removeprefix("name: ")
            self.assertEqual(skill_name, name.replace("_", "-"))
            self.assertRegex(skill_name, r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
            self.assertLessEqual(len(skill_name), 64)
            self.assertNotIn(skill_name, skill_names)
            skill_names.add(skill_name)
            self.assertIn(f'display_name: "{name}"', metadata)
            self.assertIn("policy:\n  allow_implicit_invocation: false", metadata)
            self.assertIn("Downstream usage varies." if family in ("dreamon", "knowledge")
                          else "Terminal: 0 model requests.", metadata)
            self.assertIn("Chat model use is UNKNOWN", file)
            for example in commands.examples(family):
                with self.subTest(line=example["line"]):
                    self.assertIn(f'`{example["line"]}` — {example["summary"]}', file)
        harness = artifacts["skills/eng_sk_harness/SKILL.md"].decode()
        for verb in ("on", "off", "status"):
            self.assertIn(f"`eng_sk /eng_sk_harness {verb}`", harness)

    def test_missing_stale_and_duplicate_generated_entries_are_rejected(self):
        manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "contracts").mkdir()
            (root / "contracts/engineering-commands.json").write_bytes(commands.PATH.read_bytes())
            for relative, data in command_skills.generated_files(root).items():
                file = root / relative
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
            duplicate = dict(manifest, components=[
                *manifest["components"], {"id": "eng_sk_help"},
            ])
            with self.assertRaisesRegex(ValueError, "collides.*eng_sk_help"):
                command_skills.verify(root, duplicate)
            yaml = root / "skills/eng_sk_help/agents/openai.yaml"
            yaml.write_text("changed metadata", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "generated command skill differs"):
                command_skills.verify(root, manifest)
            yaml.unlink()
            with self.assertRaisesRegex(ValueError, "command skill directories"):
                command_skills.verify(root, manifest)

    def test_an_ordinary_sentence_with_the_words_of_a_control_is_no_control(self):
        for prompt in ("Engineering status of the pump station: the second pump leaks.", "Engineering harness design for the wire loom",
                       "Engineering plan for the new hall", "VPN check off the list, now the firewall"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(commands.malformed_natural_family(prompt))
                self.assertIsNone(commands.similar_control(prompt))
        for prompt, family in (("ENGINEERING HARNESS UNKNOWN", "harness"), ("VPN CHECK OFF now", "vpn"), ("engineering harness of", "harness")):
            self.assertEqual(commands.malformed_natural_family(prompt), family)
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, XDG_STATE_HOME=str(Path(work).resolve() / "state")):
            project = Path(work).resolve() / "project"
            project.mkdir()
            store = Store(project)

            def hook(prompt):
                return prompt_hook(store, dict(hook_event_name="UserPromptSubmit", prompt=prompt))

            text = hook("Engineering status report")["hookSpecificOutput"]["additionalContext"]
            self.assertIn("This text starts like a control of the family status and is no control. /eng_sk_help status lists", text)
            self.assertEqual(hook("ENGINEERING HARNESS UNKNOWN")["decision"], "block")
            control(store, "/eng_sk_hook off")
            self.assertEqual(hook("Engineering status report"), {})

    def test_prompt_origin_controls_preview_and_discussion_stays_inert(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with (patch.dict(os.environ, XDG_STATE_HOME=str(root / "state"), HOME=str(root)),
                  patch("harness.operations.local_models.classify_detailed", return_value=None),
                  patch("harness.disclosure._runtime", side_effect=ValueError("fixture has no private storage"))):
                store = Store(root)
                event = dict(hook_event_name="UserPromptSubmit")
                original_state = store.snapshot()
                for prompt in (
                    '"/eng_sk_harness off"',
                    "LLM usage has increased",
                ):
                    with self.subTest(prompt=prompt):
                        self.assertEqual(prompt_hook(store, dict(event, prompt=prompt)), {})
                for prompt, expected in (
                    ("Show the example `/eng_sk_harness off`.",
                     dict(purpose="display", access="read-only", action="Show the example `/eng_sk_harness off`.")),
                    ("Example configuration:\n/eng_sk_harness off", None),
                    ("VPN check failed yesterday",
                     dict(purpose="answer question", question="VPN check failed yesterday", checks=["check failed yesterday"])),
                ):
                    with (self.subTest(prompt=prompt), patch("harness.cli.control") as apply_control,
                          patch("harness.operations.run") as execute, patch("harness.providers.invoke") as model):
                        reply = prompt_hook(store, dict(event, prompt=prompt))
                        self.assertEqual(set(reply), {"hookSpecificOutput"})
                        text = reply["hookSpecificOutput"]["additionalContext"]
                        self.assertNotIn("Routing decision: ", text)
                        if expected is None:
                            self.assertTrue(text.startswith("Message access: "), text)
                            access = json.loads(text.removeprefix("Message access: "))
                            self.assertEqual(access["status"], "unavailable")
                            self.assertNotIn("expand", access)
                        else:
                            self.assertTrue(text.startswith("Writer instructions: "), text)
                            writer, _ = json.JSONDecoder().raw_decode(text.removeprefix("Writer instructions: "))
                            response, = writer["responses"]
                            self.assertEqual({key: response[key] for key in expected}, expected)
                        apply_control.assert_not_called()
                        execute.assert_not_called()
                        model.assert_not_called()
                        self.assertEqual(store.snapshot(), original_state)
                for prompt, family in (
                    ("/eng_sk_harness unknown", "harness"),
                    ("ENGINEERING HARNESS UNKNOWN", "harness"),
                    ("VPN CHECK OFF now", "vpn"),
                ):
                    result = prompt_hook(store, dict(event, prompt=prompt))
                    self.assertEqual(result["decision"], "block")
                    self.assertIn(f"/eng_sk_help {family}", result["reason"])
                for prompt in ("/eng_sk_harness off", "ENGINEERING HARNESS OFF"):
                    with patch("harness.providers.invoke") as model:
                        result = prompt_hook(store, dict(event, prompt=prompt))
                        self.assertEqual(json.loads(result["reason"])["status"], "PREVIEW")
                        model.assert_not_called()
                self.assertFalse(store.base.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=LAYOUTS, required=True)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(write_discovery_fixture(args.destination, args.fixture))
