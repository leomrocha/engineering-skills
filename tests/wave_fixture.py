"""Read the owner-private Phase 1 release-wave manifest without changing artifacts."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile


WAVE_ENV = "ENGINEERING_SKILLS_PHASE1_WAVE"
DIGEST = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
ARCHIVES = ("baseline_archive", "candidate_archive")
DIRECTORIES = ("candidate_runtime", "project", "home", "state_root")
STAGE_FILES = ("baseline_receipt", "upgrade_receipt", "upgrade_rollback_receipt")
STAGE_DIRECTORIES = ("baseline_runtime", "baseline_stage", "upgrade_stage")


def absolute_path(value, field):
    if not isinstance(value, str) or not Path(value).is_absolute() or ".." in Path(value).parts:
        raise ValueError(f"{field}: expected an absolute path without parent traversal")
    return Path(value)


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require_private_path(path, root, field):
    if path == root or not path.is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"{field}: expected a direct path inside the owner-private wave root")


def read_path(record, field, *, directory=False, required=True, symlink=False, private_root=None):
    if record.get(field) is None and not required:
        return None
    path = absolute_path(record.get(field), field)
    if private_root is not None:
        require_private_path(path, private_root, field)
    exists = path.is_dir() if directory else path.is_file()
    if not exists or (not symlink and path.is_symlink()):
        expected = "directory" if directory else "regular file"
        raise ValueError(f"{field}: expected an existing {expected}: {path}")
    return path


def verify_digest(path, pin, field):
    if not isinstance(pin, str) or DIGEST.fullmatch(pin) is None:
        raise ValueError(f"{field}: expected a SHA-256 digest")
    if file_digest(path) != pin:
        raise ValueError(f"{field}: digest differs")


def artifact_digest(path):
    if path.is_file():
        return file_digest(path)
    from installers.multiclient.adapter.bind_runtime import tree_hash

    return tree_hash(path)


def load_wave(*, required=()):
    """Return a validated manifest or None when the variable is absent.

    Callers name the lifecycle fields they need. The producer can omit later
    stage receipts until their stage runs. Paths in the returned mapping are
    Path objects. Archive, builder and available native artifact pins are checked.
    """
    if WAVE_ENV not in os.environ:
        return None
    path = read_path({WAVE_ENV: os.environ[WAVE_ENV]}, WAVE_ENV)
    record = json.loads(path.read_bytes())
    if not isinstance(record, dict) or type(record.get("version")) is not int or record["version"] != 1:
        raise ValueError("Phase 1 wave: expected manifest version 1")
    commit = record.get("source_commit")
    if not isinstance(commit, str) or COMMIT.fullmatch(commit) is None:
        raise ValueError("source_commit: expected a full commit ID")
    for field in ARCHIVES:
        record[field] = read_path(record, field)
        verify_digest(record[field], record.get(f"{field}_sha256"), field)
    root = read_path({"private_root": record.get("private_root", str(path.parent))},
                     "private_root", directory=True)
    info = root.stat()
    if root.resolve() != root or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("private_root: expected a direct path to an owner-private directory")
    for field in DIRECTORIES:
        private_root = root if field in ("project", "home", "state_root") else None
        record[field] = read_path(record, field, directory=True, private_root=private_root)
    project = record["project"]
    checkout = Path(__file__).resolve().parents[1]
    if project == checkout or checkout.is_relative_to(project) or (
            project.is_relative_to(checkout) and not project.is_relative_to(checkout / "tmp")):
        raise ValueError("project: expected a disposable project outside the source checkout or inside its tmp folder")
    record["private_root"] = root
    record["interpreter"] = read_path(record, "interpreter", symlink=True)
    for fields, directory in ((STAGE_FILES, False), (STAGE_DIRECTORIES, True)):
        for field in fields:
            private_root = root if field != "baseline_runtime" else None
            record[field] = read_path(record, field, directory=directory, required=field in required,
                                      private_root=private_root)
    if record.get("upgrade_preflight_receipt") is not None:
        field = "upgrade_preflight_receipt"
        require_private_path(absolute_path(record[field], field), root, field)
    activation = record.get("session_activation")
    if activation is not None:
        if not isinstance(activation, dict):
            raise ValueError("session_activation: expected an activation record")
        field = "session_activation.stage"
        require_private_path(absolute_path(activation.get("stage"), field), root, field)
    build = record.get("candidate_build")
    if not isinstance(build, dict):
        raise ValueError("candidate_build: expected the builder result")
    archive = record["candidate_archive"]
    receipt = read_path(build, "receipt")
    expected = f"{record['candidate_archive_sha256']}  {archive.name}\n"
    if (absolute_path(build.get("archive"), "candidate_build.archive") != archive
            or build.get("sha256") != record["candidate_archive_sha256"]
            or receipt != archive.with_name(archive.name + ".sha256")
            or receipt.read_text(encoding="utf-8") != expected):
        raise ValueError("candidate_build: builder receipt does not match the candidate archive")
    manifest = record["candidate_runtime"] / "engineering-package.json"
    with ZipFile(archive) as package:
        raw = package.read("engineering-package.json")
        packaged = json.loads(raw)
        files = packaged["files"]
        if (len(files) != len(set(files)) or sorted(package.namelist()) != sorted(files)
                or any(not name or Path(name).is_absolute() or ".." in Path(name).parts
                       or Path(name).as_posix() != name for name in files)):
            raise ValueError("candidate_archive: unexpected or unsafe member")
        if (read_path({"manifest": str(manifest)}, "manifest").read_bytes() != raw
                or build.get("version") != packaged["version"] or build.get("files") != len(files)):
            raise ValueError("candidate_build: archive manifest or runtime manifest differs")
        for name in files:
            member = record["candidate_runtime"] / name
            if member.resolve() != member or not member.is_file():
                raise ValueError(f"candidate_runtime: missing or indirect member: {name}")
            with package.open(name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != file_digest(member):
                    raise ValueError(f"candidate_runtime: member differs: {name}")
    native = record.get("native_artifacts")
    if native is not None:
        if not isinstance(native, dict):
            raise ValueError("native_artifacts: expected named artifact pins")
        for name, artifact in native.items():
            field = f"native_artifacts.{name}"
            if not isinstance(artifact, dict):
                raise ValueError(f"{field}: expected artifact path and digest")
            target = absolute_path(artifact.get("path"), field)
            if target.is_symlink() or not (target.is_file() or target.is_dir()):
                raise ValueError(f"{field}: expected an existing file or directory")
            pin = artifact.get("sha256")
            if not isinstance(pin, str) or DIGEST.fullmatch(pin) is None or artifact_digest(target) != pin:
                raise ValueError(f"{field}: digest differs or is invalid")
            artifact["path"] = target
    for field in required:
        if not record.get(field):
            raise ValueError(f"{field}: missing required wave input")
    return record
