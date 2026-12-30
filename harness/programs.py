"""Find the programs of this computer and keep the result in `.engineering-skills/programs.json` of a project.

The table `tool.engineering-skills.programs` of `pyproject.toml` names the recommended programs. The index of `man -k .` gives
each other installed program. The check warns and continues. It installs nothing and uses the standard library only, so the
session start and the project setup can run this file as a separate process.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

PACKAGE = Path(__file__).resolve().parents[1]
RESULT = Path(".engineering-skills/programs.json")
# `jq(1)` on macOS and `jq (1)` on Linux.
PAGE_NAME = re.compile(r"([^\s,()]+) ?\(([^()\s]+)\)")
LIBRARY = re.compile(r'"([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?(?:[<>=!~;][^"]*)?"\]?,?[ \t]*#[ \t]*(.+)')


def warn(text):
    print(f"WARNING programs: {text}", file=sys.stderr)


def system(release=Path("/etc/os-release")):
    """Return `macos`, `debian` for Debian and Ubuntu, or the ID of another Linux distribution."""
    if sys.platform == "darwin":
        return "macos"
    try:
        rows = dict(line.split("=", 1) for line in release.read_text().splitlines() if "=" in line)
    except OSError:
        return sys.platform
    ids = [word for key in ("ID", "ID_LIKE") for word in rows.get(key, "").strip("\"'").split()]
    return "debian" if {"debian", "ubuntu"} & set(ids) else ids[0] if ids else sys.platform


def output(*command):
    """Return the output and the error output of a command, or an empty text."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        warn(f"{command[0]}: {error}")
        return ""
    return (done.stdout + done.stderr).decode("utf-8", "replace")


def man_pages(text):
    """Return the name and the description of each command of sections 1 and 8 in the output of `man -k .`."""
    found = {}
    for line in text.splitlines():
        names, mark, description = line.partition(" - ")
        if mark:
            for name, section in PAGE_NAME.findall(names):
                if section in ("1", "8"):
                    found.setdefault(name, description.strip())
    return found


def recommended(package=PACKAGE):
    """Return the table of the recommended programs."""
    try:
        with (package / "pyproject.toml").open("rb") as file:
            return tomllib.load(file)["tool"]["engineering-skills"]["programs"]
    except (OSError, KeyError, ValueError) as error:
        warn(f"pyproject.toml gives no table of programs: {error}")
        return {}


def libraries(package=PACKAGE):
    """Return each library of `pyproject.toml` with its purpose, the comment of its line."""
    try:
        text = (package / "pyproject.toml").read_text(encoding="utf-8")
    except OSError as error:
        warn(str(error))
        return {}
    return {name: purpose.strip() for name, purpose in LIBRARY.findall(text)}


def version_of(path, run=output):
    """Return the version line of a program, or None, and the form `gnu` or `bsd` of its options."""
    text = ""
    for option in ("--version", "-v"):
        text += run(path, option)
        line = next((line.strip() for line in text.splitlines() if re.search(r"\d+\.\d+", line)), None)
        if line:
            break
    return line, "gnu" if "GNU" in text else "bsd"


def package_version(package=PACKAGE):
    try:
        return json.loads((package / "engineering-package.json").read_bytes())["version"]
    except (OSError, KeyError, ValueError):
        return "unknown"


def scan(package=PACKAGE, *, which=shutil.which, run=output, name=None):
    """Return the system, the installed programs and the absent programs of the table."""
    name = name or system()
    result = dict(version=package_version(package), system=name, told=False, programs={}, absent={})
    table = recommended(package)
    for key, row in table.items():
        program, instead = row["program"], row.get("instead")
        if not (path := which(program)):
            command = row.get("install", {}).get(name, f"pyproject.toml records no installation command for {name}")
            result["absent"][key] = dict(work=row["work"], install=command, **({"instead": instead} if instead else {}))
            continue
        version, form = version_of(path, run)
        example = row["example"]
        result["programs"][key] = dict(program=program, work=row["work"], version=version, table=True,
                                       example=example[form] if isinstance(example, dict) else example)
    if which("man"):
        for page, description in sorted(man_pages(run("man", "-k", ".")).items()):
            if page not in table and which(page):
                result["programs"][page] = dict(program=page, work=description, example=f"man {page}")
    else:
        warn("man is absent; the result holds the programs of pyproject.toml only")
    return result


def read(project):
    """Return the stored result, or None for an absent or a damaged file."""
    try:
        value = json.loads((Path(project) / RESULT).read_bytes())
        return value if {"version", "programs", "absent"} <= value.keys() else None
    except (OSError, ValueError, AttributeError):
        return None


def write(project, result):
    target = Path(project) / RESULT
    try:
        target.parent.mkdir(exist_ok=True)
        part = target.with_name(f"{target.name}.{os.getpid()}")
        part.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        part.replace(target)
    except OSError as error:
        warn(f"{target} stays unchanged: {error}")


def check(project, *, told=True):
    """Check the programs and store the result. `told` states that the caller shows the absent programs to the user."""
    result = dict(scan(), told=told)
    write(project, result)
    return result


def absent_rows(result):
    return [dict(name=name, work=row["work"], install=row["install"]) for name, row in result["absent"].items()]


def start_text(project):
    """Give a new session the absent programs one time. Without a current result, start the check as a separate process."""
    result = read(project)
    if result is None or result["version"] != package_version():
        try:
            subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), str(project), "--untold"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
        except OSError as error:
            warn(str(error))
        return ""
    if result.get("told") or not result["absent"]:
        return ""
    write(project, dict(result, told=True))
    rows = "; ".join(f"{row['name']} ({row['work']}): `{row['install']}`" for row in absent_rows(result))
    return (f"\nAbsent programs that pyproject.toml recommends: {rows}. Ask the user to install them. Install none yourself. "
            "After an installation, `eng_sk programs` repeats the check.")


def main(arguments):
    """`programs.py PROJECT [--untold | --no-save]` checks the programs. `--no-save` prints the absent programs."""
    project, options = Path(arguments[0]), arguments[1:]
    if "--no-save" in options:
        print(json.dumps(absent_rows(scan())))
    else:
        check(project, told="--untold" not in options)


if __name__ == "__main__":
    main(sys.argv[1:])
