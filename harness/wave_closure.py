"""One owner-authorized Wave 11 round through the ordinary project CLI."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import stat

from . import dreamon, policy
from .state import Store, digest, encode, private, project_root, require, save, unique_object


SEQUENCE = "engineering-skills-wave-11"
WAVE = 11
STATE = "wave11-closure"
HEX = re.compile(r"[0-9a-f]{64}")
REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SESSION = re.compile(r"[A-Za-z0-9._:-]{1,128}")
AUTH_FIELDS = {"version", "sequence", "wave", "project", "actor", "receiver", "revision", "runtime_sha256", "approval"}
BOUND_FILES = ("harness/cli.py", "harness/dreamon_milestone.py", "harness/dreamon_run.py", "harness/wave_closure.py")


def _file(path, limit):
    require(path.resolve() == path, "closure evidence must be a direct owner file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and not info.st_mode & 0o077 and info.st_size <= limit, "closure evidence unavailable")
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "closure evidence exceeds its bound")
    return raw


def runtime_pin(store):
    selected = store.project / ".engineering-skills/binding.json"
    loaded = Path(__file__).resolve().parents[1]
    require(project_root() == store.project
            and os.environ.get("ENGINEERING_SKILLS_BINDING") == str(selected)
            and os.environ.get("ENGINEERING_SKILLS_RUNTIME") == str(loaded), "closure requires the loaded project runtime")
    raw = selected.read_bytes()
    value = json.loads(raw, object_pairs_hook=unique_object)
    require(store.project / value["runtime_path"] == loaded and value["code_binding_version"] == 1
            and all(digest((loaded / file).read_bytes()) == value["code_sha256"].get(file) for file in BOUND_FILES),
            "closure runtime code changed")
    return digest(raw)


def guards(store):
    """Check the live scope before any reservation, execution or delivery."""
    state = store.snapshot()
    current = policy.resolve(store, state)
    require(current["harness"] and "local" in current["locations"], "closure requires current local harness access")
    require(not any(row["auto"] for row in dreamon.settings(state).values())
            and state.get("dreamon_stages", {}).get("automatic_full") is False,
            "closure requires both automatic-run settings off")
    from .dreamon_run import AREAS, options

    require(all(not options(state, area)["propose"] and not options(state, area)["implement"] for area in AREAS),
            "closure review requires proposal and implementation disabled")
    return current["revision"]


def authorization(store):
    folder = store.base / STATE
    require(folder.resolve() == folder and folder.is_dir() and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077, "closure owner directory unavailable")
    raw = _file(folder / "authorization.json", 16384)
    value = json.loads(raw, object_pairs_hook=unique_object)
    require(type(value) is dict and value.keys() == AUTH_FIELDS and value["version"] == 1
            and (value["sequence"], value["wave"], value["project"], value["actor"], value["receiver"]) ==
                (SEQUENCE, WAVE, store.key, store.actor, store.session)
            and isinstance(value["receiver"], str) and SESSION.fullmatch(value["receiver"])
            and isinstance(value["runtime_sha256"], str) and HEX.fullmatch(value["runtime_sha256"])
            and isinstance(value["revision"], str) and REVISION.fullmatch(value["revision"])
            and isinstance(value["approval"], str) and SESSION.fullmatch(value["approval"]),
            "closure authorization does not match the project, owner or verified receiver")
    require(value["runtime_sha256"] == runtime_pin(store), "closure authorized another runtime")
    return dict(project_path=str(store.project), receiver=store.session, actor=store.actor,
                authorization_sha256=digest(raw), runtime_sha256=value["runtime_sha256"],
                approval=value["approval"], revision=value["revision"], policy=guards(store))


def check(bound):
    """Re-open the exact live authorization before a dependent effect."""
    store = Store(bound["project_path"], session=bound["receiver"])
    require(authorization(store) == bound, "closure authorization, receiver or permission changed")
    return store


def inbox(store, ident):
    require(type(ident) is str and HEX.fullmatch(ident), "invalid closure delivery identity")
    return store.base / STATE / "inbox" / (ident + ".json")


class Receiver:
    """An atomic owner-private inbox is dispatch evidence, and requires a separate acknowledgment."""

    def __init__(self, store, bound):
        self.store = store
        self.bound = bound
        self.recipient_id = bound["receiver"]

    def __call__(self, public):
        check(self.bound)
        path = inbox(self.store, public["delivery_id"])
        private(path.parent)
        raw = encode(public)
        if path.exists() or path.is_symlink():
            require(_file(path, 8 * 1024 * 1024) == raw, "different closure delivery already exists")
        else:
            save(path, raw)
        return digest(raw)


def acknowledge(store, receipt_id, payload_sha256, bound):
    from . import dreamon_milestone as milestone
    from .dreamon_run import database

    check(bound)
    require(isinstance(payload_sha256, str) and HEX.fullmatch(payload_sha256), "invalid received report digest")
    request = milestone.Milestone(SEQUENCE, WAVE, bound["revision"], closure=bound)
    with dreamon.only_run(store, "project"), closing(database(store, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = milestone.read(db, request.key(store))
        require(row is not None and row.get("closure") == bound
                and row["phase"] in ("dispatched", "acknowledged", "complete"), "closure report was not dispatched")
        delivery = dict(row["delivery"])
        require(delivery["id"] == receipt_id and delivery["recipient"] == store.session
                and delivery["sha256"] == payload_sha256
                and digest(_file(inbox(store, receipt_id), 8 * 1024 * 1024)) == payload_sha256,
                "closure acknowledgment does not match the received bytes")
        if row["phase"] == "dispatched":
            delivery["state"] = "acknowledged"
            milestone.advance(db, row, phase="acknowledged", delivery=delivery)
        return row


def command(store, words, *, host=None):
    """Parse only the canonical ordinary CLI closure option. It never accepts a loop."""
    from . import dreamon_milestone as milestone
    from . import dreamon_run

    parser = argparse.ArgumentParser(prog="eng_sk /eng_sk_dreamon run --wave-11")
    parser.add_argument("phase", choices=("reserve", "dispatch", "recover", "status", "acknowledge", "complete"))
    parser.add_argument("--delivery")
    parser.add_argument("--sha256")
    parser.add_argument("--report")
    parser.add_argument("--evidence")
    options = parser.parse_args(words)
    used = {name for name in ("delivery", "sha256", "report", "evidence") if getattr(options, name) is not None}
    expected = {"acknowledge": {"delivery", "sha256"}, "complete": {"report", "evidence"}}.get(options.phase, set())
    require(used == expected, "closure operation arguments differ")
    bound = authorization(store)
    request = milestone.Milestone(SEQUENCE, WAVE, bound["revision"], resume=options.phase == "recover",
                                  reserve_only=options.phase == "reserve", closure=bound)
    if options.phase in ("reserve", "dispatch", "recover"):
        return dreamon_run.command(store, ["run"], manual=True, milestone_request=request, deliver=Receiver(store, bound),
                                   host=None if options.phase == "reserve" else host)
    if options.phase == "acknowledge":
        return acknowledge(store, options.delivery, options.sha256, bound)
    require((store.project / dreamon_run.DATABASE).is_file(), "closure reservation unavailable")
    with closing(dreamon_run.database(store, False)) as db:
        row = milestone.read(db, request.key(store))
    require(row is not None and row.get("closure") == bound, "closure reservation unavailable")
    if options.phase == "complete":
        return milestone.complete(store, row, Path(options.report).absolute(), Path(options.evidence).absolute())
    return row
