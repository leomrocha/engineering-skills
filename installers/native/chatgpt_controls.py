"""Generate static ChatGPT command guidance and a local terminal handoff."""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from harness.checks import check_warning, record_stop
from harness import commands
from installers.native.command_skills import yaml_string


PLUGIN = "engineering-controls"
ARCHIVE = f"{PLUGIN}.zip"
ARCHIVE_LIMIT = 100 * 1024 * 1024
DESCRIPTION = "Engineering Skills command guidance and operator handoff to the local terminal."
HANDOFF = (
    "Show the requested action, effect and public ID placeholder. When the operator selects an action, "
    "return one exact slash command line with the selected public arguments. The operator pastes the "
    "line into `eng_sk menu`, reviews its local scope and confirms the change. Use `AWAITING LOCAL ACTION` "
    "after proposing a command and `LOCAL STATE UNKNOWN` for current state without local evidence. "
    "A redacted receipt records a past result. Keep project paths, confirmation digests, credentials, "
    "registration records and private output in the local terminal."
)


def slash_examples(name, catalogue):
    seen = set()
    for example in commands.examples(name, catalogue=catalogue):
        line = example["line"]
        if line.startswith("/") and line not in seen:
            seen.add(line)
            yield example


def skill_guidance(name, catalogue):
    rows = []
    for example in slash_examples(name, catalogue):
        action = example["line"]
        suffix = " Use the terminal registration form for records." if example["action"] == "add" else ""
        if name in {"skills", "mcp", "providers", "services", "models"} and example["argument"]:
            placeholder = action.replace(example["argument"], "ID", 1)
            rows.append(f'- `{placeholder}` — {example["summary"]} Example: `{action}`.{suffix}')
        else:
            rows.append(f'- `{action}` — {example["summary"]}{suffix}')
    return rows


def workspace_skill(name, catalogue):
    family = catalogue[name]
    description = family["menu_choices"] + " Operator approval takes place in the local terminal."
    identifier = family["slash"].removeprefix("/")
    if not re.fullmatch(r"eng_sk_[a-z][a-z0-9_]*", identifier) or len(PLUGIN + ":" + identifier) > 64:
        raise ValueError(f"unsupported portable skill name: {identifier}")
    if not description.strip() or len(description) > 1024:
        raise ValueError(f"unsupported portable description length: {identifier}")
    lines = ["---", f"name: {identifier}", f"description: {yaml_string(description)}", "---",
             "", f"# {identifier}", "", HANDOFF, "", *skill_guidance(name, catalogue), ""]
    return identifier, ("\n".join(lines)).encode("utf-8")


def command_card(catalogue=None):
    catalogue = commands.FAMILIES if catalogue is None else catalogue
    lines = [
        "# Engineering Skills command card", "", HANDOFF, "",
        "Open the terminal in the project directory and run `eng_sk menu`. If the wrapper is unavailable, "
        "use the Engineering Skills checkout path in place of `ENGINEERING_SKILLS` below.", "",
        "```sh",
        'uv run --offline --no-sync --no-cache --project "ENGINEERING_SKILLS" python -B "ENGINEERING_SKILLS/scripts/eng_sk.py" menu',
        "```", "",
        "The local control handler makes zero model requests. Chat model use is UNKNOWN without measurement.",
    ]
    for name, family in catalogue.items():
        lines.extend(("", f'## {family["slash"]}', "", *skill_guidance(name, catalogue)))
    return "\n".join((*lines, ""))


def write_archive(path, members):
    seen = set()
    with ZipFile(path, "x", ZIP_DEFLATED) as archive:
        for relative, content in members:
            if relative in seen:
                raise ValueError(f"duplicate portable archive member: {relative}")
            seen.add(relative)
            name = PurePosixPath(relative)
            valid_skill = (len(name.parts) == 3 and name.parts[0] == "skills"
                           and re.fullmatch(r"eng_sk_[a-z][a-z0-9_]*", name.parts[1])
                           and name.parts[2] == "SKILL.md")
            if name.is_absolute() or name.as_posix() != relative or not (relative == "plugin.json" or valid_skill):
                raise ValueError(f"invalid portable archive member: {relative}")
            member = ZipInfo(relative, (1980, 1, 1, 0, 0, 0))
            member.compress_type = ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            archive.writestr(member, content)
    if path.stat().st_size > ARCHIVE_LIMIT:
        # TODO: the code after this check must handle the missing value
        check_warning(False, "portable plugin archive exceeds 100 MiB")


def build(destination, *, root=ROOT):
    destination = destination.absolute()
    if (destination.exists() or destination.is_symlink() or destination.is_relative_to(root)
            or destination.parent.resolve() != destination.parent):
        raise ValueError("use a new direct output directory outside the Engineering Skills checkout")
    manifest = json.loads((root / "engineering-package.json").read_bytes())
    catalogue = commands.load(root / "contracts/engineering-commands.json")
    skills = dict(workspace_skill(name, catalogue) for name in catalogue)
    if len(skills) != len(catalogue) or set(skills) != set(manifest["command_skills"]):
        raise ValueError("portable skill names differ from the runtime command skill list")
    plugin = dict(name=PLUGIN, version=manifest["version"], description=DESCRIPTION)
    encoded_plugin = (json.dumps(plugin, indent=2) + "\n").encode()
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "portable"
        stage.mkdir()
        members = {"plugin.json": encoded_plugin}
        for name, content in skills.items():
            relative = f"skills/{name}/SKILL.md"
            path = stage / "workspace" / relative
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
            members[relative] = content
        write_archive(stage / ARCHIVE, members.items())
        (stage / f"{PLUGIN}.md").write_text(command_card(catalogue), encoding="utf-8")
        stage.rename(destination)
    return dict(archive=str(destination / ARCHIVE), card=str(destination / f"{PLUGIN}.md"),
                workspace=str(destination / "workspace/skills"), skills=len(skills))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.destination)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        record_stop(exc)
        parser.exit(2, f"ChatGPT controls: {exc}\n")


if __name__ == "__main__":
    main()
