"""Read-only checks for a proposed release."""

import json
from pathlib import Path
import re


VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
RELEASE_ENTRY = re.compile(r"## (?:\[([0-9.]+)\]|([0-9.]+))(?: - ([0-9]{4}-[0-9]{2}-[0-9]{2}))?")


def _require(check, reason):
    if not check:
        raise ValueError(reason)


def numeric_version(text):
    """Compare the project's three-part numeric release identity with the lock's normalized form."""
    _require(isinstance(text, str) and VERSION.fullmatch(text), "invalid numeric release version")
    return tuple(int(part) for part in text.split("."))


def version_metadata(root, manifest):
    import tomllib

    public = manifest["version"]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    rows = [row for row in lock["package"] if row["name"] == project["name"]]
    _require(project["name"] == manifest["id"] and project["version"] == public and len(rows) == 1,
             "public package or lock project identity differs")
    locked = rows[0]["version"]
    _require(numeric_version(public) == numeric_version(locked), "lock has a different release version")
    return dict(display_version=public, python_version=project["version"], lock_version=locked)


def released_entry(changelog, version, approved_notes, *, breaking=False):
    """Require one exact, newest-first entry and compare the approved release notes without writing."""
    from datetime import date

    headers = list(re.finditer(r"^## [^\n]+$", changelog, re.M))
    _require(headers and headers[0][0] == "## Unreleased", "changelog must begin with one Unreleased section")
    entries, seen, prior = {}, set(), None
    for index, header in enumerate(headers[1:], 1):
        m = RELEASE_ENTRY.fullmatch(header[0])
        _require(m is not None, "changelog release heading is invalid")
        label = m[1] or m[2]
        order = numeric_version(label)
        _require(order not in seen, "changelog repeats a release version")
        _require(prior is None or order < prior, "changelog release entries are out of order")
        if m[3]:
            date.fromisoformat(m[3])
        seen.add(order)
        prior = order
        end = headers[index + 1].start() if index + 1 < len(headers) else len(changelog)
        entries[label] = changelog[header.end():end].strip()
    _require(version in entries, "changelog has no entry for the exact public release version")
    body = entries[version]
    _require(bool(body), "changelog release entry is empty")
    _require(body == approved_notes.strip(), "existing changelog entry differs from the approved release notes")
    if breaking or re.search(r"^### Breaking changes\s*$", body, re.M | re.I):
        steps = re.search(r"^### Upgrade\s*\n([^#].*)", body, re.M)
        _require(steps is not None and steps[1].strip(), "breaking release needs a reader upgrade action")
    return body


def binding_version(root, path, version):
    """Verify the bound code against the release candidate and the installed files."""
    from installers.multiclient.adapter.bind_runtime import code_digests, read_manifest, sha_file

    path = path.absolute()
    place = Path(".engineering-skills", "binding.json")
    _require(path == root / place and path.resolve() == root.resolve() / place,
             "bound runtime locator is unavailable")
    root, path = root.resolve(), path.resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(data, dict) and data.get("scope") == "project"
             and type(data.get("code_binding_version")) is int and data["code_binding_version"] == 1,
             "expected project code binding version 1")
    _require(data.get("package_version") == version and isinstance(data.get("runtime_path"), str),
             "bound runtime release version differs")
    locator = Path(data["runtime_path"])
    runtime = root / locator
    managed = path.parent / "runtime"
    _require(not locator.is_absolute() and runtime != managed and runtime.is_relative_to(managed)
             and runtime.resolve() == runtime,
             "bound runtime path is unavailable")
    candidate_version, files = read_manifest(root)
    _require(candidate_version == version, "release candidate manifest version differs")
    expected = code_digests(root, files)
    pins = data.get("code_sha256")
    _require(isinstance(pins, dict) and pins.keys() == expected.keys()
             and "contracts/route-sections.json" in expected,
             "bound runtime code coverage differs from release candidate")
    manifest = "engineering-package.json"
    _require(pins[manifest] == expected[manifest], "bound manifest digest differs from release candidate")
    for name, digest in expected.items():
        _require(pins[name] == digest, f"bound code digest differs from release candidate: {name}")
        source = runtime / name
        _require(source.resolve() == source and source.is_file(), f"bound code file is unavailable: {name}")
        _require(sha_file(source) == digest, f"bound code bytes differ from recorded binding: {name}")
    return "verified"
