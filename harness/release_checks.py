"""Read-only checks for owner-approved documentation and a proposed release."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat


HUMAN_BEGIN = b"<!-- BEGIN HUMAN-ONLY -->"
HUMAN_END = b"<!-- END HUMAN-ONLY -->"
EDITABLE = re.compile(rb"<!-- (BEGIN|END) AGENT-EDITABLE id=([a-z0-9][a-z0-9.-]*) -->")
MARKER_TEXT = re.compile(rb"<!--.*(?:HUMAN[- ]ONLY|AGENT[- ]EDITABLE)", re.I)
HEADING = re.compile(rb"#{1,6} [^\r\n]+")
LINE_END = re.compile(rb"\r\n|\r|\n")
SHA256 = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
RELEASE_ENTRY = re.compile(r"## (?:\[([0-9.]+)\]|([0-9.]+))(?: - ([0-9]{4}-[0-9]{2}-[0-9]{2}))?")


def _require(check, reason):
    if not check:
        raise ValueError(reason)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def readme_policy(root):
    """Read the exact owner-private approval separately from tracked README bytes."""
    path = Path(root) / ".engineering-skills" / "readme-edit-approval.json"
    try:
        directory = path.parent.stat()
        _require(path.parent.resolve() == path.parent and directory.st_uid == os.getuid()
                 and not directory.st_mode & 0o077, "README edit approval is unavailable")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == directory.st_uid
                     and not info.st_mode & 0o077, "README edit approval is unavailable")
            raw = stream.read()
            fingerprint = lambda item: (item.st_dev, item.st_ino, item.st_mode, item.st_size,
                                        item.st_mtime_ns, item.st_ctime_ns)
            _require(fingerprint(path.lstat()) == fingerprint(info), "README edit approval changed while reading")
        approval = json.loads(raw, object_pairs_hook=_unique)
    except FileNotFoundError:
        raise ValueError("the owner protects the entire README without an edit approval") from None
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("README edit approval is unavailable") from None
    return approval, _sha(raw)


def _unique(items):
    result = {}
    for key, value in items:
        _require(key not in result, "README edit approval repeats a field")
        result[key] = value
    return result


def _readme_map(raw):
    """Keep protected bytes and marker lines in a separate immutable stream."""
    protected, order, bodies = [], [], {}
    human = None
    editable = None
    for line in raw.splitlines(keepends=True):
        plain = line.rstrip(b"\r\n")
        if plain == HUMAN_BEGIN:
            _require(human is None and editable is None and not order, "README human-only boundary is invalid")
            human = "inside"
        elif plain == HUMAN_END:
            _require(human == "inside", "README human-only boundary is invalid")
            human = "closed"
        elif marker := EDITABLE.fullmatch(plain):
            action, raw_id = marker.groups()
            ident = raw_id.decode("ascii")
            _require(human == "closed", "README editable section lies outside the owner-approved layout")
            if action == b"BEGIN":
                _require(editable is None and ident not in bodies, "README editable sections repeat or overlap")
                editable = ident
                order.append(ident)
                bodies[ident] = []
            else:
                _require(editable == ident, "README editable section boundaries disagree")
                editable = None
        else:
            _require(not MARKER_TEXT.search(plain), "README protection marker is malformed")
            if editable is not None:
                bodies[editable].append(line)
                continue
        protected.append(line)
    _require(human == "closed" and editable is None, "README protection boundaries are absent or unclosed")
    return protected, order, {name: b"".join(lines) for name, lines in bodies.items()}


def _heading_anchor(body):
    prefix, headings = [], []
    for line in body.splitlines(keepends=True):
        if HEADING.fullmatch(line.rstrip(b"\r\n")):
            headings.append(line.rstrip(b"\r\n"))
        if not headings:
            prefix.append(line)
    _require(bool(headings), "README editable section lacks its approved heading")
    heading = headings[0]
    level = len(heading.partition(b" ")[0])
    _require(all(len(item.partition(b" ")[0]) > level for item in headings[1:]),
             "README editable section contains another section at its level")
    return prefix, heading


def check_owner_readme(baseline, candidate, confirmed_pair):
    """Check the exact bytes that an interactive owner approved for this Git attempt."""
    approved = (_sha(baseline), _sha(candidate))
    _require(confirmed_pair == approved, "the owner did not confirm these exact README bytes")
    return _sha("".join(approved).encode("ascii"))


def check_readme(baseline, candidate, approval):
    """Compare the exact base and proposed staged bytes under an explicit owner grant."""
    if baseline == candidate:
        return
    _require(type(approval) is dict and approval.keys() == {"version", "baseline_sha256", "sections", "editable"}
             and type(approval["version"]) is int and approval["version"] == 1 and isinstance(approval["baseline_sha256"], str)
             and SHA256.fullmatch(approval["baseline_sha256"]), "README edit approval is invalid")
    _require(_sha(baseline) == approval["baseline_sha256"], "README baseline changed since owner approval")
    names = approval["sections"]
    editable = approval["editable"]
    _require(type(names) is dict and all(isinstance(value, str) and HEADING.fullmatch(value.encode())
                                        for value in names.values())
             and type(editable) is list and all(isinstance(value, str) for value in editable)
             and len(editable) == len(set(editable)) and set(editable) <= names.keys(),
             "README approved section identities are invalid")
    outside, order, base_blocks = _readme_map(baseline)
    updated_outside, updated_order, updated_blocks = _readme_map(candidate)
    _require(outside == updated_outside and order == updated_order and set(order) == names.keys(),
             "README protected content or section boundaries changed")
    for ident in order:
        original, revised = base_blocks[ident], updated_blocks[ident]
        heading = names[ident].encode()
        original_anchor, revised_anchor = _heading_anchor(original), _heading_anchor(revised)
        _require(original_anchor == revised_anchor and original_anchor[1] == heading,
                 "README section heading or identity changed")
        if original != revised:
            _require(ident in editable, "README edit exceeds the approved section scope")
            _require(set(LINE_END.findall(original)) == set(LINE_END.findall(revised)),
                     "README section line endings changed")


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
