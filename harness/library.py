"""Read, check, list, resolve, complete, pack, import and stage one subject library.

A library is a manifest and the files that it names. Its presence gives no right. `receive` writes the files of an archive
in a folder of the project and starts nothing. `stage` runs the test cases of one procedure through harness/registry.py and
stores an inactive revision. A procedure runs for a request after `eng_sk activate`. No function changes a permission or
activates a revision. The form of the manifest stands in docs/libraries.md.
"""

import base64
from contextlib import closing
from functools import cached_property, lru_cache
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import tempfile
import tokenize
from types import SimpleNamespace
import unicodedata
from zipfile import BadZipFile, ZipFile, is_zipfile
import zlib

from . import flags, procedure, registry
from .capabilities import EXPECTED_ERRORS, IDENTIFIER
from .checks import check_warning
from .registry import boolean, distinct, line, lines, ordinals, quoted, reference_revision
from .state import ACCESS_VALUE, digest, require, unique_object
from kb.database import open_database

FORMAT = 1
MANIFEST = "engineering-library.json"  # The manifest in the root of an archive.
FOLDER = "engineering-libraries"  # The manifests of a project.
IMPORTED = "imported"  # The folder in FOLDER with the libraries that `receive` wrote: ID/DIGEST16.
PACKAGE = "engineering-package.json"
KINDS = ("procedure", "rule", "knowledge", "terminology", "grammar", "example", "check", "reference", "skill", "profile")
PHASES = ("use", "check", "build")
DATABASES = (".sqlite", ".sqlite3", ".db")
RESERVED = {".engineering-skills", ".git", "__pycache__", "node_modules"}
# A client can read a file with one of these names in each folder of a project. Capital letters do not count.
INSTRUCTIONS = {"agents.md", "agents.override.md", "claude.md", "claude.local.md", "gemini.md"}
AUTHORITY = "A library gives no permission. Stage and activate a procedure before a run."
REVIEW = ("The program finds paths, access values and email addresses. It finds no name of a person, a project or a client. "
          "Read the files of the archive before you share it.")
SHA256 = re.compile(r"[0-9a-f]{64}")
# Each compression method of an archive reports a damaged entry with its own error.
DAMAGED = (BadZipFile, zlib.error, lzma.LZMAError, struct.error, EOFError, RuntimeError, NotImplementedError, OSError)


# Field checks. Each one gets a value and its place.

def identifier(value, place):
    require(isinstance(value, str) and IDENTIFIER.fullmatch(value),
            f"{place}: expected lower-case letters, digits and single hyphens")


def one_of(allowed):
    def check(value, place):
        require(isinstance(value, str) and value in allowed, f"{place}: expected one of {', '.join(allowed)}")
    return check


def file_path(value, place):
    try:
        registry.relative(value, "path", suffixes=None)
    except ValueError as error:
        raise ValueError(f"{place}: {error}") from None
    require(value != MANIFEST, f"{place}: the name {MANIFEST} belongs to the manifest of an archive")


def identifiers(value, place):
    distinct(value, place)
    for index, item in enumerate(value):
        identifier(item, f"{place}[{index}]")


def sha256(value, place):
    require(isinstance(value, str) and SHA256.fullmatch(value), f"{place}: expected a SHA-256 digest in lower case")


# An object: the required fields and the optional fields. A list with one object: a list of such objects.
RIGHTS = ({}, dict(license=line, path=file_path, statement=line))
SOURCE = (dict(id=line), dict(revision=reference_revision, locator=line))
BASE = (dict(library=identifier, member=identifier), dict(version=line, digest=sha256))
MEMBER = (dict(id=identifier, kind=one_of(KINDS), path=file_path),
          dict(phase=one_of(PHASES), optional=boolean, rights=RIGHTS, sources=[SOURCE], base=BASE))
REQUIREMENT = (dict(library=identifier),
               dict(versions=distinct, members=identifiers, phase=one_of(PHASES), optional=boolean, reason=line))
INTERFACE = (dict(id=line), dict(revisions=ordinals))
FIELDS = dict(version=line, title=line, subjects=lines, requires=[REQUIREMENT], interfaces=[INTERFACE], rights=RIGHTS,
              sources=[SOURCE])
STATED = ("format_version", "id", "members", "files", *FIELDS)


def problem(place, error):
    """Split a message into its place and its rule. The message can name a place inside the given one."""
    text = str(error)
    if text.startswith(place + ": "):
        return dict(place=place, rule=text[len(place) + 2:])
    if text.startswith(place):
        inner, _, rule = text.partition(": ")
        return dict(place=inner, rule=rule)
    return dict(place=place, rule=text)


def cause(error):
    """The text of an error without the path of this computer that a system error holds."""
    return error.strerror if isinstance(error, OSError) and error.strerror else str(error)


def reduced(value, form, place, found):
    """Return the fields of a value that have the form. `found` receives each wrong place and each unknown field."""
    if callable(form):
        form(value, place)
        return value
    if isinstance(form, list):
        require(type(value) is list, f"{place}: expected a list of objects")
        rows = []
        for index, item in enumerate(value):
            try:
                rows.append(reduced(item, form[0], f"{place}[{index}]", found))
            except ValueError as error:
                found["problems"].append(problem(f"{place}[{index}]", error))
        return rows
    required, optional = form
    require(type(value) is dict, f"{place}: expected an object")
    for name in required:
        require(name in value, f"{place}.{name}: missing field")
    result = {}
    for name, item in value.items():
        if name not in required and name not in optional:
            found["unknown"].append(f"{place}.{quoted(name)}")
        elif name in required:
            result[name] = reduced(item, required[name], f"{place}.{name}", found)
        else:
            try:
                result[name] = reduced(item, optional[name], f"{place}.{name}", found)
            except ValueError as error:
                found["problems"].append(problem(f"{place}.{name}", error))
    return result


def unstated(value, form, place):
    """Name each optional field of an object, or of each object of a list, that the manifest does not state."""
    if isinstance(form, list):
        return [name for index, item in enumerate(value) for name in unstated(item, form[0], f"{place}[{index}]")]
    return [f"{place}.{name}" for name in form[1] if name not in value]


def read_member(value, place, known, found):
    """Return the row of one member. A wrong value in `id`, `kind` or `path` makes this member invalid. A wrong value in
    another field removes this field only."""
    own, invalid = dict(problems=[], unknown=found["unknown"]), None
    try:
        stated = reduced(value, MEMBER, place, own)
        if stated["id"] in known:
            invalid = dict(place=f"{place}.id", rule=f"repeated value {stated['id']}")
        if "rights" in value and "rights" not in stated:
            stated["rights"] = {}  # The member states own rights, so the rights of the library do not replace them.
    except ValueError as error:
        invalid = problem(place, error)
        stated = {name: value[name] for name in ("id", "kind", "path") if type(value) is dict and type(value.get(name)) is str}
    found["problems"].extend(own["problems"])
    if invalid:
        found["problems"].append(invalid)
        found["stops"].append(invalid)
    row = {name: stated.get(name) for form in MEMBER for name in form}
    # Most members have no base, so its absence is no missing item.
    row.update(absent=[name for name in (*MEMBER[0], *MEMBER[1])
                       if name != "base" and name not in (value if type(value) is dict else ())], invalid=bool(invalid))
    for name in ("rights", "sources", "base"):
        if name in stated:
            form = MEMBER[1][name]
            row["absent"].extend(unstated(stated[name], form, name))
    wrong = {item["place"] for item in own["problems"]}
    row["absent"] = [name for name in row["absent"] if f"{place}.{name}" not in wrong]
    return row


def read(raw):
    """Return the checked manifest. A ValueError names the rule that makes the complete library unreadable."""
    try:
        stated = json.loads(raw, object_pairs_hook=unique_object)
        require(type(stated) is dict, "expected a JSON object")
        ident = digest(stated)
    except RecursionError:
        raise ValueError("the JSON text has too many levels") from None
    except UnicodeError:
        raise ValueError("the file holds no valid Unicode text") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"no readable JSON: {error}") from None
    version = stated.get("format_version")
    require(type(version) is int and version == FORMAT,
            f"format_version: this program reads format {FORMAT}, and the manifest states {quoted(version)}")
    require("id" in stated, "id: missing field")
    identifier(stated["id"], "id")
    members = stated.get("members")
    require(type(members) is list and members, "members: expected a list with at least one member")
    found = dict(problems=[], stops=[], unknown=[quoted(name) for name in stated if name not in STATED])
    fields, absent = {}, []
    for name, form in FIELDS.items():
        fields[name] = None
        if name not in stated:
            absent.append(name)
            continue
        try:
            fields[name] = reduced(stated[name], form, name, found)
            if not callable(form):
                absent.extend(unstated(fields[name], form, name))
        except ValueError as error:
            found["problems"].append(problem(name, error))
    wrong, rows = {item["place"] for item in found["problems"]}, []
    absent = [name for name in absent if name not in wrong]
    for index, value in enumerate(members):
        rows.append(read_member(value, f"members[{index}]", {row["id"] for row in rows if not row["invalid"]}, found))
    files = {}
    if "files" not in stated:
        absent.append("files")
    elif type(stated["files"]) is not dict:
        found["stops"].append(dict(place="files", rule="expected an object"))
        found["problems"].append(found["stops"][-1])
    else:
        for name, value in stated["files"].items():
            place = f"files[{quoted(name)}]"
            try:
                file_path(name, place)
                sha256(value, place)
                files[name] = value
            except ValueError as error:
                found["stops"].append(problem(place, error))
                found["problems"].append(found["stops"][-1])
    return dict(id=stated["id"], digest=ident, **fields, members=rows, files=files, absent=absent, problems=found["problems"],
                stops=found["stops"], unknown_fields=found["unknown"], stated=stated, raw=raw)


# Places of the files of a library. `size_digest` and `content` give None for an absent file and raise ValueError for a
# file that the place refuses.

class Folder:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def place(self, name):
        path = self.root / name
        try:
            actual = path.resolve()
        except (OSError, RuntimeError):
            raise ValueError("the link has no end") from None
        require(actual.is_relative_to(self.root), "the link leaves the folder of the library")
        return path if path.is_file() else None

    def present(self, name):
        path = self.place(name)
        if path is None:
            return None
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def content(self, name):
        path = self.place(name)
        return None if path is None else path.read_bytes()

    def direct(self, name):
        """True for a file without a link in its path."""
        path = self.root / name
        return path.resolve() == path

    def names(self):
        return []


class Archive:
    def __init__(self, path):
        self.archive = ZipFile(path)
        self.entries = {}
        for entry in self.archive.infolist():
            if not entry.is_dir():
                self.entries.setdefault(entry.filename, []).append(entry)

    def entry(self, name):
        found = self.entries.get(name)
        if found is None:
            return None
        require(len(found) == 1, "the archive holds this path more than one time")
        require(not stat.S_ISLNK(found[0].external_attr >> 16), "the archive holds a link in place of the file")
        return found[0]

    def present(self, name):
        entry = self.entry(name)
        if entry is None:
            return None
        try:
            with self.archive.open(entry) as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()
        except DAMAGED as error:
            raise ValueError(f"the archive entry is not readable: {quoted(str(error))}") from None

    def content(self, name):
        entry = self.entry(name)
        try:
            return None if entry is None else self.archive.read(entry)
        except DAMAGED as error:
            raise ValueError(f"the archive entry is not readable: {quoted(str(error))}") from None

    def direct(self, name):
        return True

    def names(self):
        return [name for name in self.entries if name != MANIFEST]


# Find the manifests.

def package_paths(package_root):
    path = package_root / PACKAGE
    names = json.loads(path.read_bytes()).get("libraries", []) if path.is_file() else []
    require(type(names) is list, f"{PACKAGE}: libraries: expected a list of paths")
    return names


def candidate(origin, root, name):
    """Read one manifest file below a root. An unreadable one gives its reason."""
    row = dict(origin=origin, manifest=name, folder=Folder(root))
    try:
        if origin != "imported":  # `imported` gives the name MANIFEST.
            file_path(name, "manifest")
        raw = row["folder"].content(name)
        require(raw is not None, "the file is absent")
        row["library"] = read(raw)
    except (ValueError, OSError) as error:
        row["reason"] = cause(error)
    return row


def sources(store, package_root):
    """Return each manifest of the package and of the project, with its origin, its folder and its content or a reason."""
    try:
        rows = [candidate("package", package_root, name) if isinstance(name, str)
                else dict(origin="package", manifest=quoted(name), reason="expected a path") for name in package_paths(package_root)]
    except ValueError as error:
        rows = [dict(origin="package", manifest=PACKAGE, reason=str(error))]
    folder = store.project / FOLDER
    if folder.is_dir():
        rows.extend(candidate("project", store.project, f"{FOLDER}/{path.name}") for path in sorted(folder.glob("*.json"))
                    if not path.name.startswith("."))
    return rows


def imported(store, path):
    """Read one library that `receive` wrote. Its folder is its root, and `manifest` is relative to the project.
    The folder names the ID and the digest. A manifest that differs from them is no import, and the row gives the reason."""
    row = dict(candidate("imported", path.parent, MANIFEST), manifest=path.relative_to(store.project).as_posix(), path=path)
    place = f"{path.parent.parent.name}/{path.parent.name}"
    found = "library" in row and f"{row['library']['id']}/{row['library']['digest'][:16]}"
    if found and found != place:
        del row["library"]
        row["reason"] = (f"the manifest changed after the import: it is {found}, and its folder is {place}. Remove the manifest "
                         f"and repeat the import. Keep a changed definition in an own library of the project")
    return row


def imports(store):
    """Return the imported libraries. They are candidates: `sources` does not hold them, so nothing selects one by itself."""
    return [imported(store, path) for path in sorted((store.project / FOLDER / IMPORTED).glob(f"*/*/{MANIFEST}"))
            if not any(part.startswith(".") for part in path.parts[-3:])]


def libraries(store, package_root, *, candidates=False):
    """Return the readable libraries in the order of ID, version, origin and manifest, and the unreadable manifests.

    Two manifests with one digest are one library. `also_in` names the further ones. `candidates` adds the imports."""
    kept, unreadable = {}, []
    rows = sources(store, package_root) + (imports(store) if candidates else [])
    for row in rows:
        if "library" not in row:
            unreadable.append({name: row[name] for name in ("manifest", "origin", "reason")})
    for row in sorted((row for row in rows if "library" in row), key=lambda row: (
            row["library"]["id"], row["library"]["version"] or "", row["origin"] == "imported", row["origin"], row["manifest"])):
        first = kept.setdefault(row["library"]["digest"], row)
        if first is not row:
            first.setdefault("also_in", []).append(dict(manifest=row["manifest"], origin=row["origin"]))
    return list(kept.values()), unreadable


def manifest_root(name):
    """Return (origin, root, path) of a manifest file: the project, the package that registers it, or its own folder.
    The place of a link decides before the place of its target, as in the catalogue."""
    actual, stated = Path(name).resolve(), Path(os.path.abspath(name))
    for path in (stated, actual):
        if path.resolve() != actual:  # The text a/../b names another file when a is a link.
            continue
        if path.parent.name == FOLDER and actual.is_relative_to(path.parent.parent.resolve()):
            return "project", path.parent.parent, path
        for parent in path.parents:
            try:
                if path.relative_to(parent).as_posix() in package_paths(parent) and actual.is_relative_to(parent.resolve()):
                    return "package", parent, path
            except (OSError, ValueError, AttributeError):
                continue
    return "path", actual.parent, actual


def locate(store, name, package_root):
    """Return one library for an ID, a manifest path or an archive path."""
    path = Path(name)
    if path.is_file():
        if is_zipfile(path) or path.suffix.lower() == ".zip":
            try:
                archive = Archive(path)
                raw = archive.content(MANIFEST)
            except DAMAGED as error:
                raise ValueError(f"unreadable archive: {quoted(str(error))}") from None
            require(raw is not None, f"the archive holds no {MANIFEST}")
            return dict(origin="archive", manifest=MANIFEST, folder=archive, library=read(raw))
        origin, root, path = manifest_root(path)
        if path.name == MANIFEST and path.parent.parent.parent == store.project / FOLDER / IMPORTED:
            row = imported(store, path)
            require("library" in row, f"{row['manifest']}: {row.get('reason')}")
            return row
        return dict(origin=origin, manifest=path.relative_to(root).as_posix(), folder=Folder(root), path=path,
                    library=read(path.read_bytes()))
    require(IDENTIFIER.fullmatch(name), "expected a library ID, an existing manifest or an existing archive")
    rows, unreadable = libraries(store, package_root)
    found = [row for row in rows if row["library"]["id"] == name]
    if not found:
        rows = imports(store)
        found = [row for row in rows if "library" in row and row["library"]["id"] == name]
        unreadable += [row for row in rows if "library" not in row]
    if not found:
        others = "".join(f". Unreadable: {row['manifest']} ({row['origin']}): {row['reason']}" for row in unreadable)
        raise ValueError(f"unknown library. List the IDs with: scripts/package.py library catalogue{others}")
    places = "; ".join(f"{row.get('path') or row['folder'].root / row['manifest']} "
                       f"(version {row['library']['version'] or 'not stated'}, {row['origin']})" for row in found)
    require(len(found) == 1, f"{len(found)} different libraries have this ID. Give one manifest path: {places}")
    return found[0]


# Files and states.

def contract_of(folder, name):
    """Return the contract of a procedure member, or None for an absent file."""
    raw = folder.content(name)
    if raw is None:
        return None
    try:
        contract = json.loads(raw, object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise ValueError(f"{name}: the contract is no readable JSON object") from None
    require(type(contract) is dict, f"{name}: the contract is no readable JSON object")
    dependencies = contract.get("dependencies", [])
    require(type(dependencies) is list, f"{name}: dependencies: expected a list of paths")
    require("entry" in contract, f"{name}: entry: missing field")
    for place, value in (("entry", contract["entry"]), *((f"dependencies[{i}]", v) for i, v in enumerate(dependencies))):
        try:
            registry.relative(value)
        except ValueError as error:
            raise ValueError(f"{name}: {place}: {error}") from None
    return contract


def needed(library, folder):
    """Yield (member, its files, its rights file, reason of an invalid member) for each member."""
    for member in library["members"]:
        rights = member["rights"] if member["rights"] is not None else library["rights"]
        licence = (rights or {}).get("path")
        if member["invalid"]:
            yield member, [], None, "the manifest states a wrong value for this member"
            continue
        files, reason = [member["path"]], None
        if member["kind"] == "procedure":
            try:
                contract = contract_of(folder, member["path"])
                if contract is not None:
                    files += [contract["entry"], *contract.get("dependencies", [])]
            except (ValueError, OSError) as error:
                reason = cause(error)
        yield member, list(dict.fromkeys(files)), licence, reason


def file_row(library, folder, name):
    stated = library["files"].get(name)
    row = dict(path=name, state=None, stated=stated, present=None)
    try:
        row["present"] = folder.present(name)
    except (ValueError, OSError) as error:
        return dict(row, state="refused", reason=cause(error))
    row["state"] = ("absent" if row["present"] is None else "no_digest" if stated is None
                    else "match" if row["present"] == stated else "changed")
    return row


def worst(states):
    for state, name in (("refused", "invalid"), ("absent", "absent"), ("changed", "changed"), ("no_digest", "no_digest")):
        if state in states:
            return name
    return "complete"


def database(name):
    return Path(name).suffix.lower() in DATABASES


def check(row, own_paths):
    """Compare each file with its stated digest. Nothing of the library runs, and an archive stays closed on the disk.
    Without `own_paths` the reply holds no search for private text."""
    library, folder = row["library"], row["folder"]
    states, members, usable, problems = {}, [], [], list(library["problems"])
    stops = list(library["stops"])  # The problems that stop an archive.

    def state(name):
        if name not in states:
            states[name] = file_row(library, folder, name)
        return states[name]

    for member, files, licence, reason in needed(library, folder):
        rows = [state(name) for name in dict.fromkeys([*files, *([licence] if licence else [])])]
        rights = member["rights"] if member["rights"] is not None else library["rights"]
        result = "invalid" if reason else worst([item["state"] for item in rows])
        # A defect of the licence text leaves the content of the member usable.
        content = "invalid" if reason else worst([states[name]["state"] for name in files])
        members.append(dict(id=member["id"], kind=member["kind"], state=result, files=rows,
                            rights="stated" if rights else "absent"))
        if reason and not member["invalid"]:
            stops.append(dict(place=f"members[{member['id']}]", rule=reason))
            problems.append(stops[-1])
        if content in ("complete", "no_digest"):
            usable.append(member["id"])
    others = [file_row(library, folder, name) for name in library["files"] if name not in states]
    everything = [*states.values(), *others]
    refused = [dict(place=f"files[{item['path']}]", rule=item["reason"]) for item in everything if "reason" in item]
    problems += refused
    stops += refused
    unlisted = sorted(name for name in folder.names() if name not in library["files"])
    complete = all(item["state"] == "complete" for item in members) and all(item["state"] == "match" for item in others)
    result = dict(status="COMPLETE" if complete else "INCOMPLETE", id=library["id"], version=library["version"],
                  digest=library["digest"], members=members, usable=usable, other_files=others, absent=library["absent"],
                  problems=problems, stops=stops, unlisted=unlisted)
    if own_paths is None:
        return result
    findings, digests = private_findings(row["manifest"], library["raw"], own_paths), {}
    if not findings:  # An escape sequence of JSON can hide a text.
        findings = [dict(item, line=None) for item in private_findings(row["manifest"], manifest_bytes(library), own_paths)]
    licences = licence_paths(library)
    for item in everything:
        if item["present"] and not database(item["path"]):
            found = private_findings(item["path"], folder.content(item["path"]), own_paths, licence=item["path"] in licences)
            digests.update((finding["path"], item["present"]) for finding in found)
            findings += found
    # The code of a finding changes with the content of its file. A path of this computer has no code.
    findings = [dict(item, accept=None if item["rule"] == OWN else
                     digest([item, digests.get(item["path"], library["digest"])])[:16]) for item in findings]
    return dict(result, private=findings)


def licence_paths(library):
    return {rights["path"] for rights in (library["rights"], *(member["rights"] for member in library["members"]))
            if type(rights) is dict and "path" in rights}


def manifest_bytes(library):
    """The manifest of an archive. Two manifests with one digest give the same bytes."""
    return (json.dumps(library["stated"], ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


# Private text.

WEB_ADDRESS = re.compile(r'https?://[^\s"<>]+', re.I)
# A home folder stands in the root, below a mount point or in an address with another scheme than http.
HOME_PATH = re.compile(
    r"(?<![\w.}])/(?:(?:(?:Volumes|mnt|media|net|nfs|export|srv|var|usr|run|cygdrive|System)\\?/(?:[^\s/\"'<>]+/){0,8})?"
    r"(?:Users|home)\\?/[^\s/\"'<>]|[A-Za-z]\\?/Users\\?/[^\s/\"'<>]|root/|private/)|\bfile:/"
    r"|(?<=\w)://[^\s\"'<>]*?/(?:Users|home)/[^\s/\"'<>]|(?<![\w.}])/(?:mnt|var\\?/log)\\?/[^\s/\"'<>]", re.ASCII)
DRIVE_PATH = re.compile(r"(?<!\w)(?:[A-Z]:(?:\\[^\s\"']|/\w)|(?i:[a-z]:\\{1,2}users\\)|[a-z]:\\{1,2}\w{2,}[\w.-]*(?:\\|\.\w))")
# A share of a server: \\server\share, and the same text with escape sequences. \\u00e9\\u00e9 is an escaped letter.
SHARE_PATH = re.compile(r"(?<![\w\\])(?:\\{2}(?!u[0-9a-fA-F]{4})[\w$-][\w.$-]+\\[\w$][\w.$-]+"
                        r"|\\{4}(?!u[0-9a-fA-F]{4})[\w$-][\w.$-]+\\{2}[\w$][\w.$-]+)")
CLOUD_KEY = re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")
ADDRESS_PASSWORD = re.compile(r"://[\w.%+${}-]*:([^\s/\"'<>@?#]+)@[\w\[${]")
LOCAL = "the path of a home folder or of this computer"
OWN = "the path of this project or of your home folder"
# A value that names a type or a variable is no access value.
TYPE_NAMES = {"string", "str", "bytes", "int", "integer", "number", "float", "bool", "boolean", "object", "array", "any"}
VARIABLE = re.compile(r"\$\{[^}]*\}|\$[A-Z_][A-Z0-9_]*|\{\{?[^{}]*\}\}?|<[^<>]*>|%\(\w+\)s|\*+|\.{3}")
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]*\w@(?!\d+x\.)[^\W_](?:[\w-]*\.)+[^\W\d_]{2,}")
KEY = re.compile(r"(?:sk|pk|rk)-", re.I)
KEY_FILE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")


def own_places(project):
    """The real paths of the project and of the home folder of the user. A path of one part is no private value."""
    places = set()
    for path in (Path(project), Path.home()):
        places.update(str(item) for item in (path, path.resolve()) if len(item.parts) > 2)
    return sorted(places)


def quoted_parts(text):
    """Return the (start, end, is a text) of each comment and text of a Python source, or None."""
    found = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in (tokenize.COMMENT, tokenize.STRING, tokenize.FSTRING_MIDDLE):
                found.append((token.start, token.end, token.type != tokenize.COMMENT))
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    return found


def access_value(match, text, number, parts):
    """True when a match of ACCESS_VALUE holds a value. A grammar rule, a program variable or a common word holds none."""
    found = match.group()
    lead = found.lower()
    if KEY.match(found):
        key = re.match(r"[\w-]+", text[match.start():]).group()
        return len(key) >= 12 and any(character.isdigit() for character in key)
    if lead.startswith("bearer") and not re.match(r"bearer[\\\"']*\s*[=:]", lead):
        value = re.match(r"\S*", text[match.end() - 1:]).group()
        return len(value) >= 12 and any(character.isdigit() for character in value)
    if "authorization" in lead or not re.search(r"[=:]", lead):
        return True
    split = max(found[:-1].rfind(sign) for sign in "=:") + 1
    if found[-1] in "=:":  # The forms ::= and == of a grammar and of a program.
        return False
    given = re.match(r"([\w${}<>%() .-]*?)(?:[\\\"',;)\]|?#]|\s*=|\s*$)", text[match.end() - 1:])
    if given and given[1].strip().lower() in TYPE_NAMES:  # The value of token: str = "value" stands after the type.
        return bool(re.match(r"[^,;)]*=\s*[\"']+[^\s\"']", text[match.end() - 1 + len(given[1]):]))
    if re.search(r"[\"']", found[split:]):
        variable = VARIABLE.match(text, match.end() - 1)
        return not (variable and re.match(r"[\\\"']", text[variable.end():]))
    value = re.match(r"[^\s,;)\]}]*", text[match.end() - 1:]).group()
    if value[:1] in ("{", "[", "<", "$", "(", "|") or value.lower() in ("true", "false", "null", "none"):
        return False
    if parts is None:
        return True
    start, end = (number, match.start()), (number, match.end())
    return any(first <= start and end <= last for first, last, _ in parts)


def drive_path(text, number, parts):
    """True when a line holds a path with a drive letter. A line break in a quoted text such as "A:\\nthe" is no path."""
    last = quotes = 0
    for match in DRIVE_PATH.finditer(text):
        start = match.start()
        quotes += text.count('"', last, start) - text.count('\\"', last, start)
        last = start
        # The letters n, r, t, b and f after one backslash can form an escape sequence.
        escape = re.compile(r"\\[nrtbf](?![A-Za-z]+\\)[\w-]*").match(text, start + 2)
        quoted_text = quotes % 2 if parts is None else any(
            first <= (number, start) < end for first, end, is_text in parts if is_text)
        if not escape or not quoted_text:
            return True
        after = text[escape.end():escape.end() + 2]
        if re.match(r"\.\w", after) or len(escape[0]) > 2 and start and text[start - 1] in "\"'" and after[:1] == text[start - 1]:
            return True
    return False


def private_findings(path, raw, own_paths, *, licence=False):
    """Name each private text of one file with its path, line and rule. A finding never holds the text itself."""
    places = [re.compile(re.escape(place) + r"(?![\w-])") for place in own_paths]
    python = path.endswith(".py")
    found = []

    def add(number, rule):
        row = dict(path=path, line=number, rule=rule)
        if row not in found:
            found.append(row)

    if EMAIL.search(path):
        path = EMAIL.sub("...", path)
        add(None, "the name of the file holds an email address")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    elif b"\0" in raw:
        for place in own_paths:
            if any(place.encode(form) in raw for form in ("utf-8", "utf-16-le")):
                add(None, OWN)
        return found
    else:
        text = raw.decode("utf-8", errors="replace")
    parts = quoted_parts(text) if python else None
    for number, row in enumerate(text.split("\n"), 1):
        plain = WEB_ADDRESS.sub(lambda match: " " * len(match.group()), row)
        if any(place.search(row) for place in places):
            add(number, OWN)
        elif HOME_PATH.search(plain) or SHARE_PATH.search(plain) or drive_path(plain, number, parts):
            add(number, LOCAL)
        if (KEY_FILE.search(row) or CLOUD_KEY.search(row) or any(access_value(match, row, number, parts) for match in ACCESS_VALUE.finditer(row))
                or any(not VARIABLE.fullmatch(match[1]) for match in ADDRESS_PASSWORD.finditer(row))):
            add(number, "an access value")
        if not licence and EMAIL.search(plain):
            add(number, "an email address")
    return found


# Commands.

def summary(row):
    library = row["library"]
    kinds = [member["kind"] for member in library["members"]]
    return dict(id=library["id"], version=library["version"], title=library["title"], subjects=library["subjects"],
                digest=library["digest"], origin=row["origin"], manifest=row["manifest"],
                members={kind: kinds.count(kind) for kind in KINDS if kind in kinds},
                requires=None if library["requires"] is None else [item["library"] for item in library["requires"]],
                absent=library["absent"], problems=library["problems"],
                **({"also_in": row["also_in"]} if "also_in" in row else {}))


def subject_words(value):
    """The words of a subject. A combining mark stays in its word."""
    return "".join(character if unicodedata.category(character)[0] in "LMN" else " "
                   for character in unicodedata.normalize("NFKC", value).casefold()).split()


def catalogue(store, package_root, subject=None, *, limit=None, after=None):
    """List the libraries of the package and of the project, and the imports. Without a limit the reply holds every row."""
    found, unreadable = libraries(store, package_root, candidates=True)
    rows = [summary(row) for row in found]
    subjects = sorted({name for row in rows for name in row["subjects"] or ()})
    if subject is not None:
        words = set(subject_words(subject))
        # TODO: the code after this check must handle the missing value
        check_warning(words, "--subject: expected a word")
        rows = [row for row in rows if any(words <= set(subject_words(name)) for name in row["subjects"] or ())]
    revision = digest([rows, unreadable])
    command = ["scripts/package.py", "library", "catalogue", *(["--subject", subject] if subject is not None else [])]
    start, end, following = procedure.page(len(rows), revision, command, limit, after)
    status = "PARTIAL" if following else "NO_MATCH" if subject is not None and not rows else "COMPLETE"
    return dict(status=status, total=len(rows), revision=revision, libraries=rows[start:end], unreadable=unreadable,
                subjects=subjects, next=following)


def registered(state, folder, contract):
    """Return the stored revisions with the same contract and the same files."""
    names = [contract["entry"], *contract.get("dependencies", [])]
    contents = {name: folder.content(name) for name in names}
    if None in contents.values():
        return []
    files = {name: base64.b64encode(raw).decode() for name, raw in contents.items()}
    return [dict(revision=revision, active=state["active"].get(contract.get("operation")) == revision)
            for revision, snapshot in state["stages"].items()
            if type(snapshot) is dict and snapshot.get("contract") == contract and snapshot.get("files") == files]


def describe_procedure(store, folder, name):
    """Return the statements of a contract. The manifest repeats none of them."""
    contract = contract_of(folder, name)
    if contract is None:
        return None
    try:
        found = procedure.statement(dict(contract=contract, files={}))
    except (*EXPECTED_ERRORS, AttributeError) as error:
        return dict(operation=contract.get("operation"), defects=[f"unreadable contract: {error}"])
    result = dict(operation=contract.get("operation"),
                  **{field: found["fields"][field] for field in ("goal", "inputs", "outputs", "interface")},
                  source=contract.get("source"), absent=found["absent"])
    if found["defects"]:
        result["defects"] = found["defects"]
    try:
        result["registered"] = registered(store.snapshot(), folder, contract)
    except (*EXPECTED_ERRORS, AttributeError) as error:
        result.update(registered=None, registered_reason=f"unreadable journal: {error}")
    return result


def rights_table(folder, name):
    """True when a database states the rights of each edition itself."""
    path = isinstance(folder, Folder) and database(name) and folder.place(name)
    if not path:
        return False
    try:
        with closing(open_database(path, 'ro')) as connection:
            return any(row[1] == "rights_json" for row in connection.execute("PRAGMA table_info(src_edition_evidence)"))
    except sqlite3.Error:
        return False


def base_state(store, package_root, base):
    """Compare the base that a project variant states with the libraries of this computer, the imports included."""
    rows = [row for row in (*sources(store, package_root), *imports(store))
            if "library" in row and row["library"]["id"] == base["library"]]
    found = [dict(version=row["library"]["version"], digest=row["library"]["digest"], origin=row["origin"],
                  manifest=row["manifest"], member=any(
                      member["id"] == base["member"] and not member["invalid"] for member in row["library"]["members"]))
             for row in rows]
    state = ("absent" if not found else "unknown" if "digest" not in base else
             "present" if any(row["member"] and row["digest"] == base["digest"] for row in found) else "other")
    return dict(state=state, found=found)


def show(store, name, package_root):
    """Return the complete statements of one library."""
    row = locate(store, name, package_root)
    library, folder, members = row["library"], row["folder"], []
    problems = list(library["problems"])
    for member in library["members"]:
        item = dict({key: value for key, value in member.items() if key != "invalid" and (key != "base" or value)},
                    identity=None if member["id"] is None else f"{library['id']}/{member['id']}")
        if member["base"]:
            item["base_state"] = base_state(store, package_root, member["base"])
        if member["invalid"]:
            members.append(dict(item, state="invalid"))
            continue
        if member["rights"] is None and library["rights"]:
            item.update(rights=library["rights"], rights_from="library",
                        absent=[name for name in member["absent"] if name != "rights"])
        try:
            if member["kind"] == "procedure":
                item["procedure"] = describe_procedure(store, folder, member["path"])
            if rights_table(folder, member["path"]):
                item["rights_in"] = "src_edition_evidence.rights_json"
        except (ValueError, OSError) as error:
            item["state"] = "invalid"
            problems.append(dict(place=f"members[{member['id']}]",
                                 rule=cause(error)))
        members.append(item)
    return dict(summary(row), **{name: library[name] for name in ("requires", "interfaces", "rights", "sources", "files",
                                                                "unknown_fields")},
                members=members, problems=problems, authority=AUTHORITY)


def show_check(store, name, package_root):
    row = locate(store, name, package_root)
    result = check(row, own_places(store.project))
    result.pop("stops")
    return dict(result, **({"also_in": row["also_in"]} if "also_in" in row else {}))


# Required libraries.

INTERFACE_ONLY = "interface only"  # A library names an interface of another library and states no requirement on it.


def usable_phase(value):
    return value if value in PHASES else "use"


class Provider:
    """One library that can meet a requirement. It reads the files of its members one time."""

    def __init__(self, row, also_in=()):
        self.row, self.library = row, row["library"]
        self.id, self.version, self.digest = (self.library[name] for name in ("id", "version", "digest"))
        self.also_in = list(also_in)
        self.interfaces = {}

    def place(self):
        return dict(version=self.version, digest=self.digest, origin=self.row["origin"], manifest=self.row["manifest"])

    @cached_property
    def members(self):
        """One row for each member: its use, its state as in `check`, its defects and its files without a digest."""
        library, folder, files, rows = self.library, self.row["folder"], {}, []
        for stated, (member, names, licence, reason) in zip(library["stated"]["members"], needed(library, folder)):
            stated = stated if type(stated) is dict else {}
            for name in (*names, *([licence] if licence else [])):
                if name not in files:
                    files[name] = file_row(library, folder, name)
            states = {name: files[name]["state"] for name in names}
            rows.append(dict(
                id=member["id"], kind=member["kind"], path=member["path"], valid=not member["invalid"],
                default=stated.get("optional") is not True, phase=usable_phase(stated.get("phase")),
                state="invalid" if reason else worst([files[name]["state"] for name in (*names, *([licence] if licence else []))]),
                defects=[reason] if reason else [": ".join([name, state, *([files[name]["reason"]] if state == "refused" else [])])
                                                 for name, state in states.items() if state in ("refused", "absent", "changed")],
                no_digest=[name for name, state in states.items() if state == "no_digest"]))
        return rows

    @cached_property
    def by_id(self):
        return {row["id"]: index for index, row in reversed(list(enumerate(self.members))) if row["valid"]}

    def interface(self, member):
        """The interface that the contract of a procedure states, or None, and the rule that a stated interface breaks."""
        if member["path"] not in self.interfaces:
            contract, wrong = contract_of(self.row["folder"], member["path"]), None
            try:
                found = procedure.statement(dict(contract=contract, files={}))["fields"]["interface"]
            except (*EXPECTED_ERRORS, AttributeError):
                found = None
            stated = (contract or {}).get("definition", {})
            if found is None and (type(stated) is not dict or "interface" in stated):
                try:
                    registry.definition(dict(definition=dict(interface=stated["interface"]) if type(stated) is dict else stated))
                except ValueError as error:
                    wrong = str(error)
            self.interfaces[member["path"]] = found, wrong
        return self.interfaces[member["path"]]


def stated_rows(library, name, form):
    """Yield (place, stated row, readable row or None, wrong places, unknown places) for each row of a list."""
    stated = library["stated"].get(name)
    for index, item in enumerate(stated if type(stated) is list else ()):
        place, found = f"{name}[{index}]", dict(problems=[], unknown=[])
        try:
            row = reduced(item, form, place, found)
        except ValueError as error:
            row = None
            found["problems"].append(problem(place, error))
        yield place, item, row, found["problems"], found["unknown"]


def requirements(library, phases):
    """Return the requirements of one library, and each gap of its statements: (place, reason, changes the result)."""
    rows, gaps = [], []
    for name in ("requires", "interfaces"):
        gaps += [(item["place"], item["rule"], True) for item in library["problems"] if item["place"] == name]
    if "requires" not in library["stated"]:
        gaps.append(("requires", "the manifest does not state this field", False))
    for place, item, row, wrong, unknown in stated_rows(library, "requires", REQUIREMENT):
        gaps += [(name, "this version does not read the field", False) for name in unknown]
        if row is None:
            use = type(item) is not dict or item.get("optional") is not True and usable_phase(item.get("phase")) in phases
            gaps += [(entry["place"], entry["rule"], use) for entry in wrong]
            continue
        gaps += [(entry["place"], entry["rule"], False) for entry in wrong if entry["place"] == f"{place}.reason"]
        phase = row.get("phase") or "use"
        rows.append(dict(
            {"from": library["id"]}, **{field: row.get(field) for form in REQUIREMENT for field in form}, interfaces={},
            left_out=f"phase {phase}" if phase not in phases else "optional" if row.get("optional") else None,
            unread=[entry for entry in wrong if entry["place"] != f"{place}.reason"]))
    for place, _, row, wrong, unknown in stated_rows(library, "interfaces", INTERFACE):
        gaps += [(name, "this version does not read the field", False) for name in unknown]
        if row is None:
            gaps += [(entry["place"], entry["rule"], True) for entry in wrong]
            continue
        owner, _, member = row["id"].partition("/")
        if not (IDENTIFIER.fullmatch(owner) and IDENTIFIER.fullmatch(member)):  # A statement on another object.
            gaps += [(entry["place"], entry["rule"], False) for entry in wrong]
            continue
        found = [item for item in rows if item["library"] == owner]
        found = [item for item in found if member in (item["members"] or ())] or found
        if not found:
            found = [dict({"from": library["id"]}, library=owner, versions=None, members=None, phase=None, optional=None,
                          reason=None, interfaces={}, left_out=INTERFACE_ONLY, unread=[])]
            rows += found
        if "revisions" not in row and not wrong:
            gaps.append((f"{place}.revisions", "the manifest does not state this field", False))
        for item in found:
            item["interfaces"].setdefault(member, []).extend(row.get("revisions", ()))
            item["unread"] = item["unread"] + wrong
    return rows, gaps


def either(values):
    return " or ".join(map(str, values))


def compare(need, provider):
    """Compare one requirement with one provider: `reasons` against it, `facts` that nobody states, needed members."""
    reasons, facts, wanted = [], [], []
    if need["versions"] and provider.version is None:
        facts.append(("version", f"version not stated, required {either(need['versions'])}"))
    elif need["versions"] and provider.version not in need["versions"]:
        reasons.append(f"version {provider.version}, required {either(need['versions'])}")
    for name in dict.fromkeys([*(need["members"] or ()), *need["interfaces"]]):
        if name in provider.by_id:
            wanted.append(provider.by_id[name])
        else:
            reasons.append(f"member {name}: absent")
    if not need["members"]:
        wanted += [index for index, row in enumerate(provider.members) if row["default"] and row["phase"] in need["phases"]
                   and index not in wanted]
    for index in wanted:
        row = provider.members[index]
        reasons += [f"member {row['id'] or index}: {text}" for text in row["defects"]]
    for name, revisions in need["interfaces"].items():
        member = provider.members[provider.by_id[name]] if name in provider.by_id else None
        if member is None or member["defects"] or not revisions:
            continue
        if member["kind"] != "procedure":
            reasons.append(f"member {name}: the kind {member['kind']} has no interface, required revision {either(revisions)}")
            continue
        found, wrong = provider.interface(member)
        if wrong:
            facts.append((f"interface revision of {name}",
                          f"interface of {name} not readable: {wrong}. Required revision {either(revisions)}"))
        elif found is None:
            facts.append((f"interface revision of {name}",
                          f"interface revision of {name} not stated, required {either(revisions)}"))
        elif found["revision"] not in revisions and "supports" not in found:
            facts.append((f"interface.supports of {name}", f"interface revision {found['revision']} of {name}, required "
                          f"{either(revisions)}, supported revisions not stated"))
        elif not set(revisions) & {found["revision"], *found.get("supports", ())}:
            reasons.append(f"interface revision {found['revision']} of {name}, supported "
                           f"{either(found['supports'])}, required {either(revisions)}")
    digests = [(f"digest of {name}", f"{name}: no digest") for index in wanted for name in provider.members[index]["no_digest"]]
    return dict(reasons=reasons, facts=facts, digests=digests, wanted=set(wanted))


def components(graph):
    """Return the sets of nodes that reach each other, each one before the sets that it reaches. No recursion."""
    finished, seen = [], set()
    for start in graph:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(graph[start]))]
        while stack:
            node, following = stack[-1]
            child = next((item for item in following if item not in seen), None)
            if child is None:
                finished.append(node)
                stack.pop()
            else:
                seen.add(child)
                stack.append((child, iter(graph[child])))
    back = {node: [] for node in graph}
    for node, children in graph.items():
        for child in children:
            back[child].append(node)
    groups, seen = [], set()
    for start in reversed(finished):
        if start in seen:
            continue
        seen.add(start)
        group = [start]
        for node in group:  # The list grows during the loop.
            for item in back[node]:
                if item not in seen:
                    seen.add(item)
                    group.append(item)
        groups.append(sorted(group))
    return groups


def shortest(graph, start):
    """Return the shortest path from a node to each node that it reaches. Of two equal lengths, the first text wins."""
    before, order = {start: None}, [start]
    for node in order:  # The list grows during the loop.
        for child in sorted(graph.get(node, ())):
            if child not in before:
                before[child] = node
                order.append(child)

    def path(node):
        steps = []
        while node is not None:
            steps.append(node)
            node = before[node]
        return steps[::-1]
    return order, path


def units_and_cycles(graph, rank):
    """Return the units, each one after the units that it needs, and the shortest cycle through each dependency."""
    groups, reached, cycles = components(graph), {}, {}
    bit = {node: 1 << index for index, node in enumerate(graph)}
    for group in reversed(groups):
        mask = 0
        for node in group:
            mask |= bit[node]
            for child in graph[node]:
                mask |= reached.get(child, 0)
        reached.update(dict.fromkeys(group, mask))
        inside = {node: [child for child in graph[node] if child in group] for node in group} if len(group) > 1 else {
            group[0]: [child for child in graph[group[0]] if child == group[0]]}
        back = {node: [] for node in group}
        for node, children in inside.items():
            for child in children:
                back[child].append(node)
        for node in group:
            path = shortest(inside, node)[1] if back[node] else None
            for last in back[node]:
                steps = path(last)
                first = min(range(len(steps)), key=lambda index: rank[steps[index]])
                steps = steps[first:] + steps[:first]
                cycles[tuple(steps)] = [*steps, steps[0]]
    groups.sort(key=lambda group: (reached[group[0]].bit_count(), group))
    return groups, sorted(cycles.values(), key=lambda steps: (len(steps), [rank[node] for node in steps]))


def problem_text(item):
    return " ".join([item["text"], *item["reasons"]])


class Resolver:
    """The search for the required libraries of one library. It follows necessary choices only."""

    def __init__(self, store, package_root, name, use, phases):
        self.store, self.package_root, self.phases = store, package_root, {"use", *phases}
        self.rows, self.unreadable = libraries(store, package_root)
        self.explicit, self.found, self.stated, self.compared, self.known = {}, {}, {}, {}, {}
        for row in self.rows:
            self.known.setdefault(row["library"]["id"], []).append(row)
        self.given = self.select(name)
        self.used = [(value, self.option(value)) for value in use]
        self.pins = {self.given.id: [("LIBRARY", self.given)]}
        for _, provider in self.used:
            if all(provider.digest != other.digest for _, other in self.pins.get(provider.id, ())):
                self.pins.setdefault(provider.id, []).append(("--use", provider))
        self.followed = {provider.id for _, provider in self.used}
        self.root = dict({"from": None}, library=self.given.id, versions=None, members=None, interfaces={},
                         phases=self.phases, unread=[])
        self.same = {}
        for library in (*(row["library"] for row in self.rows), *(row.library for row in self.explicit.values())):
            for member in library["members"]:
                if not member["invalid"]:
                    self.same.setdefault(member["id"], set()).add(library["id"])

    def root_of(self, origin):
        return self.package_root if origin == "package" else self.store.project

    def local(self, row):
        """Return the provider of one local library. Of equal manifests, the place with the fewest defects."""
        places = [dict(origin=row["origin"], manifest=row["manifest"]), *row.get("also_in", ())]
        found = [Provider(row, places[1:])]
        for index, place in enumerate(places[1:], 1):
            if not any(member["defects"] for member in found[0].members):
                break
            other = candidate(place["origin"], self.root_of(place["origin"]), place["manifest"])
            if other.get("library", {}).get("digest") == found[0].digest:
                found.append(Provider(other, places[:index] + places[index + 1:]))
        return min(found, key=lambda provider: sum(bool(member["defects"]) for member in provider.members))

    def select(self, name, *, chosen=False):
        """Return the library that an argument names. A path stays the place of its library."""
        path = Path(name).is_file()
        rows = [row for row in self.rows if not path and name == row["library"]["digest" if chosen and SHA256.fullmatch(name)
                                                                               else "id"]]
        if chosen and not path and SHA256.fullmatch(name):
            given = self.candidate(name, rows)
            if given:
                return given
            require(rows, f"no local library has the digest {name}")
        if len(rows) == 1:
            return next(item for item in self.providers(rows[0]["library"]["id"])
                        if item.digest == rows[0]["library"]["digest"])
        row = locate(self.store, name, self.package_root)  # A path, or the message for an ID without one library.
        known = next((item for item in self.rows if item["library"]["digest"] == row["library"]["digest"]), None)
        places = [] if known is None else [dict(origin=known["origin"], manifest=known["manifest"]), *known.get("also_in", ())]
        folder = row["folder"].root if isinstance(row["folder"], Folder) else None
        return self.give(Provider(row, [place for place in places if (Path(self.root_of(place["origin"])).resolve(),
                                                                      place["manifest"]) != (folder, row["manifest"])]))

    def give(self, provider):
        provider = self.explicit.setdefault(provider.digest, provider)
        self.found.pop(provider.id, None)
        return provider

    @cached_property
    def imports(self):
        return [row for row in imports(self.store) if "library" in row]

    def candidate(self, wanted, rows):
        """Return the import with a digest, or None when a library outside the imports has it with as few defects."""
        def defects(provider):
            return sum(bool(member["defects"]) for member in provider.members)

        found = [Provider(row) for row in self.imports if row["library"]["digest"] == wanted]
        if not found:
            return None
        if wanted in self.explicit:
            return self.explicit[wanted]
        best = min(found, key=defects)
        return self.give(best) if not rows or defects(best) < defects(self.local(rows[0])) else None

    def option(self, value):
        """Return the library of one `--use`. The message of a refusal names this value."""
        try:
            return self.select(value, chosen=True)
        except (ValueError, OSError) as error:
            shown = "".join(quoted(value[start:start + 60]) for start in range(0, len(value), 60))  # Complete, on one line.
            raise ValueError(f"--use {shown}: {cause(error)}") from None

    def providers(self, ident):
        """Return the libraries of this computer and of the arguments with one ID."""
        if ident not in self.found:
            rows = [row for row in self.explicit.values() if row.id == ident]
            rows += [self.local(row) for row in self.known.get(ident, ()) if row["library"]["digest"] not in self.explicit]
            self.found[ident] = sorted(rows, key=lambda row: (row.version or "", row.row["origin"], row.row["manifest"], row.digest))
        return self.found[ident]

    def requirements(self, provider):
        if provider.digest not in self.stated:
            rows, gaps = requirements(provider.library, self.phases)
            for row in rows:
                row["phases"] = self.phases
                row["follow"] = row["left_out"] is None or row["left_out"] == "optional" and row["library"] in self.followed
                if row["follow"]:
                    row["left_out"] = None
                # An optional requirement binds only a library that it brings alone. See `added`.
                row["binding"] = not row["optional"] and (row["follow"] or row["left_out"] == INTERFACE_ONLY)
            self.stated[provider.digest] = rows, gaps
        return self.stated[provider.digest]

    def compare(self, need, provider):
        key = id(need), id(provider)  # Both objects stay in this resolver.
        if key not in self.compared:
            self.compared[key] = compare(need, provider)
        return self.compared[key]

    def solve(self, pins):
        """Return the solution in which an optional requirement also binds the library that it brings alone."""
        solution = self.follow(pins, frozenset())
        added = self.added(solution)
        return self.follow(pins, added) if added else solution

    def added(self, solution):
        """Name each library of `--use` that optional requirements alone bring and that differs from one of them. Another
        library stays in the combination without its `--use`, so its `--use` changes no result."""
        rows = [need for provider in solution["visited"].values() for need in self.requirements(provider)[0] if need["follow"]]
        differs = set()
        for need in rows:
            if need["optional"] and need["library"] not in differs:
                found = [self.compare(need, pin) for _, pin in solution["pins"][need["library"]]]
                if need["unread"] or any(row["reasons"] or row["facts"] or row["digests"] for row in found):
                    differs.add(need["library"])
        added = set()
        for ident in differs:
            graph = {}
            for need in rows:
                if not (need["optional"] and need["library"] == ident):
                    graph.setdefault(need["from"], []).append(need["library"])
            if ident not in shortest(graph, self.given.id)[0]:
                added.add(ident)
        return frozenset(added)

    def binds(self, need, added):
        return need["binding"] or need["follow"] and need["library"] in added

    def follow(self, pins, added):
        """Follow each requirement whose library has one possible provider. The order of the files decides nothing."""
        fits, needs, visited, waiting = {}, {}, {self.given.id: self.given}, {}

        def reach(ident):
            if ident not in fits:
                fits[ident] = [row for row in self.providers(ident) if all(row.digest == pin.digest for _, pin in pins.get(ident, ()))]
                needs[ident] = []
                for need in waiting.pop(ident, ()):
                    bind(need)

        def bind(need):
            needs[need["library"]].append(need)
            fits[need["library"]] = [row for row in fits[need["library"]] if not self.compare(need, row)["reasons"]]

        reach(self.given.id)
        level = [self.given]
        while level:
            touched = set()
            for provider in level:
                for need in self.requirements(provider)[0]:
                    if need["follow"]:
                        reach(need["library"])
                        touched.add(need["library"])
                    if self.binds(need, added):
                        if need["library"] in fits:
                            bind(need)
                            touched.add(need["library"])
                        else:
                            waiting.setdefault(need["library"], []).append(need)
            # The complete level binds before a choice, so the order inside a level has no effect.
            level = [fits[ident][0] for ident in sorted(touched) if ident not in visited and len(fits[ident]) == 1]
            visited.update((provider.id, provider) for provider in level)
        graph = {ident: {need["library"] for need in self.requirements(provider)[0] if need["follow"]}
                 for ident, provider in visited.items()}
        order, path = shortest(graph, self.given.id)
        solution = dict(pins=pins, added=added, fits=fits, needs=needs, visited=visited, order=order, path=lru_cache(None)(path))
        solution["states"] = {ident: self.state(solution, ident) for ident in order}
        return solution

    def state(self, solution, ident):
        """Return `met`, `choice`, `absent`, `not_met` or `conflict` for one required library."""
        fits = solution["fits"][ident]
        if fits:
            return "met" if len(fits) == 1 else "choice"
        needs, pins = solution["needs"][ident], solution["pins"].get(ident, ())
        versions = [set(need["versions"]) for need in needs if need["versions"]]
        versions += [{pin.version} for _, pin in pins if pin.version is not None]
        if versions and not set.intersection(*versions):
            return "conflict"
        if not self.providers(ident):
            return "absent"
        alone = all(any(not self.compare(need, row)["reasons"] for row in self.providers(ident)) for need in needs)
        return "conflict" if alone else "not_met"

    def way(self, solution, need):
        return [*solution["path"](need["from"]), need["library"]]

    def named(self, solution, ident):
        """Return each requirement on one library for the explanation, the arguments of the command included."""
        rows = [dict(path=self.way(solution, need), stated_by="interfaces" if need["left_out"] == INTERFACE_ONLY else "requires",
                     **{name: need[name] for name in ("versions", "members", "interfaces")}) for need in solution["needs"][ident]]
        return rows + [dict(path=[ident] if name == "LIBRARY" else None, stated_by=name, digest=pin.digest,
                            versions=None if pin.version is None else [pin.version])
                       for name, pin in solution["pins"].get(ident, ())]

    def against(self, solution, ident, field):
        """Name each reason or each absent fact of the providers of one library."""
        rows = solution["fits"][ident] if field == "facts" else self.providers(ident)
        found = []
        for row in rows:
            place = f"{row.row['origin']} {row.row['manifest']}"
            for need in solution["needs"][ident]:
                found += [f"{place}: {text if field == 'reasons' else text[1]} (required by {need['from']})"
                          for text in self.compare(need, row)[field]]
            if field == "reasons":
                found += [f"{place}: {name} names another library with this ID"
                          for name, pin in solution["pins"].get(ident, ()) if pin.digest != row.digest]
        return list(dict.fromkeys(found))

    def outcome(self, solution):
        """Return the result word, the problems and the missing items of one solution."""
        problems, missing, words = [], {}, set()

        def lacks(field, ident, affects):
            missing.setdefault((field, ident), dict(field=field, id=ident, affects=affects))

        def add(library, kind, text, reasons, needs=()):
            problems.append(dict(library=library, kind=kind, text=text, needs=list(needs), reasons=reasons))
            if kind in ("absent", "not_met", "conflict"):
                problems[-1]["candidates"] = [
                    dict(version=row["library"]["version"], digest=row["library"]["digest"], manifest=row["manifest"])
                    for row in self.imports if row["library"]["id"] == library]
            words.add(dict(conflict="CONFLICT", absent="FAIL", not_met="FAIL", unknown="UNKNOWN", choice="INCONCLUSIVE")[kind])

        texts = dict(conflict="The requirements on {} disagree.", absent="No local library has the ID {}.",
                     not_met="No local library {} meets the requirements.", choice="{} libraries with the ID {} fit. "
                     "Choose one with --use.")
        own = self.compare(self.root, self.given)
        for ident in solution["order"]:
            state, needs = solution["states"][ident], solution["needs"][ident]
            ways = [" > ".join(self.way(solution, need)) for need in needs] or [ident]
            defects = [f"{self.given.row['origin']} {self.given.row['manifest']}: {text}" for text in own["reasons"]
                       ] if ident == self.given.id else []
            if state in ("absent", "not_met", "conflict"):
                add(ident, state, texts[state].format(ident),
                    list(dict.fromkeys([*defects, *self.against(solution, ident, "reasons")])), self.named(solution, ident))
                if state != "conflict":
                    lacks("library", ident, "; ".join(ways))
                continue
            if defects:
                add(ident, "not_met", f"A needed member of {ident} is not usable.", defects)
                lacks("library", ident, ident)
            facts = self.against(solution, ident, "facts")
            if state == "choice":
                add(ident, "choice", texts[state].format(len(solution["fits"][ident]), ident), facts, self.named(solution, ident))
                words.update(["UNKNOWN"] if facts else [])
            elif facts:
                add(ident, "unknown", f"The library {ident} does not state a fact that a requirement needs.", facts,
                    self.named(solution, ident))
            for row in solution["fits"][ident]:
                for need in [*needs, *([self.root] if row.digest == self.given.digest else [])]:
                    found = self.compare(need, row)
                    for field, _ in (*found["facts"], *found["digests"]):
                        lacks(field, ident, " > ".join(self.way(solution, need) if need["from"] else [ident]))
        for ident in solution["order"]:
            if ident not in solution["visited"]:
                continue
            rows, gaps = self.requirements(solution["visited"][ident])
            unread = [(entry["place"], entry["rule"], need["library"] in solution["states"] and self.binds(need, solution["added"]))
                      for need in rows for entry in need["unread"]]
            gaps = list(dict.fromkeys([*gaps, *unread]))
            for place, _, _ in gaps:
                lacks(place, ident, f"the required libraries of {ident}")
            wrong = list(dict.fromkeys(f"{place}: {rule}" for place, rule, counts in gaps if counts))
            if wrong:
                add(ident, "unknown", f"The program cannot read a requirement of {ident}.", wrong)
        gone = [ident for ident, state in solution["states"].items() if state in ("absent", "not_met")]
        for row in self.unreadable if gone else ():
            lacks("readable manifest", row["manifest"], f"the search for {', '.join(gone)}")
        result = next((word for word in ("CONFLICT", "FAIL", "UNKNOWN", "INCONCLUSIVE") if word in words), "PASS")
        return result, problems, list(missing.values())

    def choices(self, solution, ident, shared):
        """Return the result of the combination with each library that fits, and the problems that are not in `shared`."""
        rows = []
        for provider in solution["fits"][ident]:
            result, problems, _ = self.outcome(self.solve({**solution["pins"], ident: [("--use", provider)]}))
            rows.append(dict(provider.place(), result=result,
                             problems=[text for text in map(problem_text, problems) if text not in shared]))
        return rows

    def requirement(self, solution, need):
        """Return the reply row of one requirement."""
        ident, state = need["library"], "left_out"
        chosen = solution["fits"].get(ident, ()) if solution["states"].get(ident) == "met" else ()
        if chosen and not (need["left_out"] or "").startswith("phase"):
            found = self.compare(need, chosen[0])
            state = "not_met" if found["reasons"] else "unknown" if found["facts"] or need["unread"] else "met"
        elif need["follow"] or need["left_out"] == INTERFACE_ONLY and ident in solution["states"]:
            state = solution["states"][ident]
        providers = []
        for row in self.providers(ident):
            found = self.compare(need, row)
            unread = [f"{entry['place']} of {need['from']}" for entry in need["unread"]]
            providers.append(dict(
                row.place(), state="does_not_fit" if found["reasons"] else "unknown" if found["facts"] or unread else "fits",
                reasons=[*found["reasons"], *(text for _, text in found["facts"])],
                missing=[*(name for name, _ in (*found["facts"], *found["digests"])), *unread]))
        others = {f"{library}/{name}" for name in need["members"] or () for library in self.same.get(name, ()) if library != ident
                  } if state in ("absent", "not_met") else ()
        return dict({name: need[name] for name in ("from", "library", "versions", "members", "phase", "optional", "reason",
                                                   "interfaces")},
                    path=self.way(solution, need), state=state, left_out=need["left_out"], providers=providers,
                    same_member=sorted(others))

    @cached_property
    def journal(self):
        try:
            return self.store.snapshot(), None
        except (*EXPECTED_ERRORS, AttributeError) as error:
            return None, f"unreadable journal: {error}"

    def library(self, provider, paths, wanted):
        """Return the reply row of one library of the combination."""
        members = []
        for index, member in enumerate(provider.members):
            row = dict(id=member["id"], kind=member["kind"], needed=index in wanted, state=member["state"])
            if member["kind"] == "procedure" and not member["defects"]:
                state, reason = self.journal
                row.update(interface=provider.interface(member)[0], registered=None)
                try:
                    if not reason:
                        row["registered"] = registered(state, provider.row["folder"],
                                                       contract_of(provider.row["folder"], member["path"]))
                except (*EXPECTED_ERRORS, AttributeError) as error:
                    reason = f"unreadable journal: {error}"
                if reason:
                    row["registered_reason"] = reason
            members.append(row)
        return dict(id=provider.id, **provider.place(), **(dict(also_in=provider.also_in) if provider.also_in else {}),
                    paths=paths, members=members)

    def reply(self):
        solution = self.solve(self.pins)
        result, problems, missing = self.outcome(solution)
        shared = set(map(problem_text, problems))
        for item in problems:
            if item["kind"] == "choice":
                item["choices"] = self.choices(solution, item["library"], shared)
        combined = {ident: solution["visited"][ident] for ident in solution["order"]
                    if ident == self.given.id or solution["states"][ident] == "met"}
        needs = [need for ident in solution["order"] if ident in solution["visited"]
                 for need in self.requirements(solution["visited"][ident])[0]]
        paths = {ident: [] for ident in combined}
        wanted = {ident: set() for ident in combined}
        wanted[self.given.id] |= self.compare(self.root, self.given)["wanted"]
        graph = {ident: [] for ident in combined}
        for need in needs:
            if need["follow"] and need["library"] in combined:
                paths[need["library"]].append(self.way(solution, need))
                wanted[need["library"]] |= self.compare(need, combined[need["library"]])["wanted"]
                if need["from"] in combined and need["library"] not in graph[need["from"]]:
                    graph[need["from"]].append(need["library"])
        units, cycles = units_and_cycles(graph, {ident: index for index, ident in enumerate(solution["order"])})
        complete = all(state == "met" for state in solution["states"].values())
        return dict(
            id=self.given.id, **self.given.place(),
            flags=flags.flags(result, missing, [dict(id=ident) for unit in units for ident in unit]),
            combination=digest(sorted([ident, row.digest] for ident, row in combined.items())) if complete else None,
            libraries=[self.library(combined[ident], paths[ident] or [[ident]], wanted[ident]) for unit in units for ident in unit],
            requirements=[self.requirement(solution, need) for need in needs], problems=problems, units=units, cycles=cycles,
            unused=[value for value, provider in self.used if provider.id not in solution["states"]],
            unreadable=self.unreadable, authority=AUTHORITY)


def resolve(store, name, package_root, use=(), phases=()):
    """Return the required libraries of one library from the libraries of this computer. It writes and runs nothing."""
    return Resolver(store, package_root, name, use, phases).reply()


def complete(name, *, write=False):
    """Compute `files` of a manifest from its members. Each other field stays as stated."""
    path = Path(name)
    require(path.is_file() and not is_zipfile(path), "expected an existing manifest file")
    path = path.resolve()
    library, folder = read(path.read_bytes()), Folder(manifest_root(name)[1])
    before, files, absent, problems = library["files"], {}, [], list(library["problems"])
    known = True  # False when a member does not tell its files.
    for member, names, licence, reason in needed(library, folder):
        known = known and not reason
        if reason and not member["invalid"]:
            problems.append(dict(place=f"members[{member['id']}]", rule=reason))
        for item in [*names, *([licence] if licence else [])]:
            try:
                present = folder.present(item)
            except (ValueError, OSError) as error:
                problems.append(dict(place=f"files[{item}]",
                                     rule=cause(error)))
                present = None
            if present is None and item not in absent:
                absent.append(item)
            # An absent file keeps its stated digest: another computer can hold it.
            if present or item in before:
                files[item] = present or before[item]
        known = known and not (member["kind"] == "procedure" and member["path"] in absent)
    if not known:
        files = {**before, **files}
    files = dict(sorted(files.items()))
    manifest = dict(library["stated"], files=files)
    changed = digest(manifest) != library["digest"]
    result = dict(manifest=manifest, added=[item for item in files if item not in before],
                  changed=[item for item in files if item in before and files[item] != before[item]],
                  removed=[item for item in before if item not in files], absent=absent, problems=problems, written=False)
    if changed and before and library["version"] is not None:
        result["note"] = (f"version {library['version']} now names other content. Raise the version when the earlier content is "
                          "in use.")
    if write and changed:
        require(path.name != MANIFEST or [part.name for part in path.parents[2:4]] != [IMPORTED, FOLDER],
                "an import keeps its manifest: the folder names its digest. Copy the files into an own library of the project")
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
                stream.flush()
                os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
                os.replace(temporary, path)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        result["written"] = True
    return result


def reserved(name):
    """True for a path in a reserved folder. A file system can ignore capital letters, so they do not count."""
    return not RESERVED.isdisjoint(part.casefold() for part in Path(name).parts)


def selected(row, wanted):
    """Return the library with the members that its owner selects and the files that they need, and the reply fields."""
    library, folder, members, names = row["library"], row["folder"], [], set()
    known = {member["id"] for member in library["members"] if not member["invalid"]}
    unknown = [name for name in dict.fromkeys(wanted) if name not in known]
    absent = f"no valid member has the ID {', '.join(map(quoted, unknown))}"
    require(known.intersection(wanted), absent)
    check_warning(not unknown, absent)
    chosen = [not member["invalid"] and member["id"] in wanted for member in library["members"]]
    for keep, stated, (_, files, licence, _) in zip(chosen, library["stated"]["members"], needed(library, folder)):
        if keep:
            members.append(stated)
            names.update(files, [licence] if licence else [])
    stated = dict(library["stated"], members=members)
    if type(stated.get("files")) is dict:
        stated["files"] = {name: value for name, value in stated["files"].items() if name in names}
    # The own path of the manifest stays out: a finding counts the lines of the manifest that enters the archive.
    return dict(row, manifest=MANIFEST, library=read(manifest_bytes(dict(stated=stated)))), dict(
        members=[member["id"] for keep, member in zip(chosen, library["members"]) if keep],
        omitted=[member["id"] for keep, member in zip(chosen, library["members"]) if not keep])


def build(store, name, destination, package_root, write_archive, accept=(), members=()):
    """Pack the manifest and the files of one library. A refusal names each item with its rule and leaves no file.
    `accept` holds the codes of the findings that the owner of the library read and accepts. `members` holds the IDs of the
    members that the owner selects. Without them the archive holds each member."""
    row, selection = locate(store, name, package_root), {}
    if members:
        row, selection = selected(row, members)
    library, folder = row["library"], row["folder"]
    result = check(row, own_places(store.project))
    stops, left_out, entries = [], [], [(MANIFEST, manifest_bytes(library))]
    # A wrong value in an optional field stays in `problems`. The reader of the archive gets it there too.
    stops += [f"{item['place']}: {item['rule']}" for item in result["stops"]]
    rows = {item["path"]: item for member in result["members"] for item in member["files"]}
    rows.update((item["path"], item) for item in result["other_files"])
    rules = dict(changed="the file differs from its stated digest", absent="the file is absent",
                 no_digest="the manifest states no digest")
    for path, item in sorted(rows.items()):
        if item["state"] == "refused":
            continue  # `problems` names it.
        if item["state"] in rules and not (item["state"] == "absent" and database(path) and item["stated"]):
            stops.append(f"{path}: {rules[item['state']]}")
        elif reserved(path):
            stops.append(f"{path}: the folder is reserved for local files")
        elif database(path):
            left_out.append(dict(path=path, reason="a database stays with its owner. The manifest keeps its digest"))
        elif not folder.direct(path):
            stops.append(f"{path}: the path is a link")
        else:
            raw = folder.content(path)
            if raw is None or digest(raw) != item["stated"]:
                stops.append(f"{path}: {rules['changed']}")
            entries.append((path, raw))
    accepted = [item for item in result["private"] if item["accept"] in accept]
    refused = [item for item in result["private"] if item not in accepted]
    stops += [f"{item['path']}{'' if item['line'] is None else ' line ' + str(item['line'])}: {item['rule']}"
              f"{' (code ' + item['accept'] + ')' if item['accept'] else ''}" for item in refused]
    advice = (". Compute the digests with: scripts/package.py library complete MANIFEST --write"
              if any(item["state"] in ("changed", "no_digest") for item in rows.values()) else "")
    if any(item["accept"] for item in refused):
        advice += ". Read each finding. When its text is not private, add: --accept CODE"
    require(not stops, "no archive. " + "; ".join(stops) + advice)
    receipt = write_archive(destination, entries)
    return dict(archive=str(destination), receipt=receipt["receipt"], sha256=receipt["sha256"], id=library["id"],
                version=library["version"], digest=library["digest"], files=len(entries), left_out=left_out,
                absent=library["absent"], problems=result["problems"], unknown_fields=library["unknown_fields"],
                accepted=accepted, unused_codes=[code for code in accept if code not in {item["accept"] for item in accepted}],
                review=REVIEW, **selection)


# Import and stage.

def publish(root, name, raw):
    """Write one new file below a folder. Return False for an equal present file. A ValueError or OSError leaves it out."""
    path = root / name
    for parent in reversed(path.relative_to(root).parents[:-1]):
        require(not (root / parent).is_symlink(), f"the folder {parent.as_posix()} is a link")
    if not os.path.lexists(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".") as stream:
            stream.write(raw)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            try:
                os.link(stream.name, path)
                return True
            except FileExistsError:  # Another import wrote it now.
                pass
    require(not path.is_symlink() and path.is_file(), "the folder holds a link or a folder at this path")
    require(path.read_bytes() == raw, "the folder holds another file at this path. The import leaves it")
    return False


def exact(library, folder, name):
    """Return the content of one file of a library. A ValueError names the reason when it is absent or changed."""
    raw = folder.content(name)
    require(raw is not None, "the file is absent")
    require(library["files"].get(name) in (None, digest(raw)), "the file differs from its stated digest")
    return raw


def enters(name):
    """Refuse a path that no import writes."""
    parts = Path(name).parts
    require(parts[0].casefold() != MANIFEST, f"the name {MANIFEST} belongs to the manifest")
    require(not reserved(name), "the folder is reserved for local files")
    require(parts[-1].casefold() not in INSTRUCTIONS, "a client can read a file with this name as an instruction of the project")
    require(not database(name), "a database stays with its owner")


def selections(store, library, folder):
    """Return the active revision of the operation of each procedure, or None and the reason of an unreadable journal."""
    try:
        active = store.snapshot()["active"]
        rows = []
        for member in library["members"]:
            if member["invalid"] or member["kind"] != "procedure":
                continue
            try:
                operation = (contract_of(folder, member["path"]) or {}).get("operation")
            except (ValueError, OSError):  # `problems` names it.
                operation = None
            operation = operation if isinstance(operation, str) else None
            rows.append(dict(member=member["id"], operation=operation, active=active.get(operation)))
        return dict(selections=rows)
    except (*EXPECTED_ERRORS, AttributeError) as error:
        return dict(selections=None, selections_reason=f"unreadable journal: {error}")


def receive(store, name, package_root):
    """Write the library of an archive in its own folder of the project. It stays an inactive candidate.

    The manifest comes last, so the catalogue shows no library whose files are still to come. A repeated import writes the
    absent files only."""
    path = Path(name)
    require(path.is_file() and (is_zipfile(path) or path.suffix.lower() == ".zip"),
            "expected an archive of: scripts/package.py library build")
    row = locate(store, name, package_root)
    library, archive = row["library"], row["folder"]
    root = store.project / FOLDER / IMPORTED / library["id"] / library["digest"][:16]
    for place in reversed([root, *root.parents][:4]):
        shown = place.relative_to(store.project).as_posix()
        require(not place.is_symlink(), f"{shown} is a link. The import writes in a folder of the project only")
        require(place.is_dir() or not place.exists(), f"{shown} is no folder")
    folder, left_out, written, present = Folder(root), [], 0, 0
    wanted = {item for _, files, licence, _ in needed(library, archive) for item in (*files, *([licence] if licence else []))}
    wanted |= set(library["files"])
    for item in sorted(wanted):
        try:
            enters(item)
            # A file of an earlier import stays, also when this archive is damaged.
            if file_row(library, folder, item)["state"] == "match" and folder.direct(item):
                present += 1
                continue
            new = publish(root, item, exact(library, archive, item))
            written, present = written + new, present + (not new)
        except (ValueError, OSError) as error:
            left_out.append(dict(path=item, reason=cause(error)))
    try:
        new = publish(root, MANIFEST, manifest_bytes(library))
        written, present = written + new, present + (not new)
    except ValueError as error:
        left_out.append(dict(path=MANIFEST, reason=str(error)))
    place = f"{FOLDER}/{IMPORTED}/{library['id']}/{root.name}/{MANIFEST}"
    result = check(dict(row, manifest=place, folder=folder), None)
    others = [item for item in (*sources(store, package_root), *imports(store))
              if "library" in item and item["library"]["id"] == library["id"] and item["manifest"] != place]
    return dict(
        status="INCOMPLETE" if left_out else result["status"],
        state="unchanged" if not written else "completed" if present else "imported",
        id=library["id"], version=library["version"], digest=library["digest"], manifest=place, members=result["members"],
        usable=result["usable"], left_out=left_out, unlisted=sorted(set(archive.names()) - wanted), problems=result["problems"],
        same_id=[dict(version=item["library"]["version"], digest=item["library"]["digest"], origin=item["origin"],
                      manifest=item["manifest"]) for item in others],
        **selections(store, library, folder), authority=AUTHORITY)


def stage(store, name, member, package_root, use=()):
    """Test one procedure of a library with its own files and store it as an inactive revision of this project."""
    resolver = Resolver(store, package_root, name, use, ())
    provider = resolver.given
    library, folder = provider.library, provider.row["folder"]
    require(member in provider.by_id, f"no valid member has the ID {quoted(member)}")
    row = provider.members[provider.by_id[member]]
    require(row["kind"] == "procedure", f"the member {member} has the kind {row['kind']}. A stage needs a procedure")
    files = {}

    def take(item):
        try:
            require(folder.direct(item), "the path is a link")
            files[item] = exact(library, folder, item)
        except (ValueError, OSError) as error:
            raise ValueError(f"{item}: {cause(error)}") from None

    take(row["path"])
    contract = contract_of(SimpleNamespace(content=files.get), row["path"])
    for item in (contract["entry"], *contract.get("dependencies", [])):
        take(item)
    requirement = resolver.reply()
    try:
        receipt = registry.stage(store, contract, files=files)
    except KeyError as error:
        raise ValueError(f"{row['path']}: {error.args[0]}: missing field") from None
    return dict(receipt, operation=contract["operation"],
                library=dict(id=library["id"], version=library["version"], digest=library["digest"], member=member),
                active=store.snapshot()["active"].get(contract["operation"]),
                requirements=dict(flags=requirement["flags"], problems=requirement["problems"]), authority=AUTHORITY)


def verify_package(package_root, files):
    """Stop the build of the engine when a manifest of the package differs from its files."""
    for name in package_paths(package_root):
        row = candidate("package", package_root, name) if isinstance(name, str) else dict(reason="expected a path")
        require("library" in row, f"{quoted(name)}: {row.get('reason')}")
        library = row["library"]
        result = check(row, [])
        stops = [f"{item['place']}: {item['rule']}" for item in result["problems"]]
        rows = {item["path"]: item for member in result["members"] for item in member["files"]}
        rows.update((item["path"], item) for item in result["other_files"])
        stops += [f"{path}: {item['state']}" for path, item in rows.items() if item["state"] in ("changed", "absent", "no_digest")
                  and not (item["state"] == "absent" and database(path) and item["stated"])]
        stops += [f"{path}: absent from files of {PACKAGE}" for path in (name, *library["files"])
                  if path not in files and not database(path)]
        require(not stops, f"{name}: {'; '.join(stops)}. After a change run: scripts/package.py library complete {name} --write")
