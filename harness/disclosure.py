"""Bounded delivery of one pinned interpretation to local recall consumers."""

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

from . import policy
from .state import digest, encode, private, require, save

VERSION = "1"
TTL_SECONDS = 900
PAGE_BYTES = 16_384
_VOLATILE_ROOT = Path("/dev/shm")
_TOKEN = re.compile(r"[0-9a-f]{48}")
_REVISIONS = ("jobs", "decision_goals", "decision_records", "decision_rules", "conflict_events", "stages")


def _volatile_root():
    try:
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    except OSError:
        raise ValueError("volatile storage unavailable") from None
    filesystems = {
        Path(row.split()[4]): row.partition(" - ")[2].split()[0] for row in mounts
    }
    preferred = os.environ.get("XDG_RUNTIME_DIR")
    places = [Path(preferred), _VOLATILE_ROOT] if preferred else [_VOLATILE_ROOT]
    for place in places:
        if not place.is_absolute() or place.resolve() != place or not place.is_dir():
            continue
        if place != _VOLATILE_ROOT:
            info = place.stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                continue
        mount = next((path for path in (place, *place.parents) if path in filesystems), None)
        if filesystems.get(mount) == "tmpfs":
            return place
    raise ValueError("volatile storage unavailable")


def _runtime(store, *, create=False):
    # The hook and recall may run in fresh processes. Use only a verified
    # volatile filesystem, independently of the prompt capture setting.
    root = _volatile_root() / f"engineering-skills-{os.getuid()}"
    if create:
        private(root)
    info = root.stat()
    require(root.resolve() == root and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "volatile storage unavailable")
    return root / (digest([store.actor, store.key, store.session]) + ".json")


def _binding(store, state):
    effective = policy.resolve(store, state)
    require(effective["harness"], "harness off")
    return digest([store.actor, store.key, store.session, effective,
                   {key: state.get(key) for key in _REVISIONS}])


def invalidate(store):
    """Retire the previous interpretation when the next prompt arrives."""
    try:
        _runtime(store).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def _expand(token, **fields):
    arguments = dict(operation_version=VERSION, continuation=token, **fields)
    return dict(tool="eng_sk_recall", arguments=arguments)


def _records(payload):
    groups = {}
    for key, value in payload.items():
        name = "goals" if key == "goal_routes" else key
        values = value if isinstance(value, (tuple, list)) else (value,)
        groups[name] = [
            dict(id=f"{name}:{index + 1}", group=name, value=item)
            for index, item in enumerate(values)
        ]
    return groups


def _title(record):
    value = record["value"]
    title = (value.get("title") or value.get("request")) if isinstance(value, dict) else None
    if isinstance(title, str) and len(title.encode()) <= 160:
        return title
    return record["id"]


def render(store, state, payload, render_reply, *, budget, size, initial=None):
    """Return the whole result when it fits, or a scoped recall operation."""
    reply = render_reply(dict(payload))
    if size(reply) <= budget:
        return reply
    groups = _records(payload)
    token = secrets.token_hex(24)
    revision = digest(payload)
    try:
        path = _runtime(store, create=True)
        binding = _binding(store, state)
        save(path, encode(dict(token=token, version=VERSION, binding=binding,
                               expires=int(time.time()) + TTL_SECONDS, revision=revision,
                               groups=groups, cursor_key=secrets.token_hex(32))))
    except (OSError, ValueError):
        token = None

    fields = dict(status="resolution_required" if token else "unavailable",
                  required_before_dependent_action=True, operation_version=VERSION,
                  task_revision=revision)
    if token:
        fields["expand"] = _expand(token)
    if initial is not None:
        projection = dict(initial, operation_version=VERSION, task_revision=revision)
        if token:
            projection["expand"] = fields["expand"]
        else:
            projection["continuation_status"] = "unavailable"
        reply = render_reply(projection)
        if size(reply) <= budget:
            return reply
    core = dict(fields)
    restrictions = dict(constraints=payload["constraints"]) if "constraints" in payload else {}
    if size(render_reply({**core, **restrictions})) <= budget:
        core.update(restrictions)
    for name in ("goals", "unrouted_goals", "constraints", *groups):
        if not token or not groups.get(name):
            continue
        inventory = core.get("inventory", {})
        if name in inventory:
            continue
        rows = groups[name]
        entry = dict(total=len(rows), expand=_expand(token, group=name))
        if size(render_reply(dict(core, inventory={**inventory, name: entry}))) <= budget:
            core["inventory"] = {**inventory, name: entry}
        if name == "goals":
            visible = []
            for row in rows:
                goal = row["value"]
                summary = dict(id=goal.get("goal_id", goal.get("id", row["id"])), title=_title(row),
                               expand=_expand(token, record=row["id"]))
                summary.update({key: goal[key] for key in ("goal_id", "owner_profile", "activity", "mode") if key in goal})
                candidate = dict(core, goal_routes=[*visible, summary])
                if size(render_reply(candidate)) > budget:
                    break
                visible.append(summary)
            if visible:
                core["goal_routes"] = visible
    reply = render_reply(core)
    if size(reply) <= budget:
        return reply
    return render_reply(fields) if size(render_reply(fields)) <= budget else {}


def _read(store):
    path = _runtime(store)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077 and info.st_nlink == 1, "continuation unavailable")
        return json.load(stream)


def _cursor(key, scope, position):
    payload = encode([scope, position])
    mac = hmac.new(bytes.fromhex(key), payload, hashlib.sha256).hexdigest()
    return f"{position[0]}.{position[1]}.{mac}"


def _position(key, scope, after):
    if after is None:
        return 0, 0
    match = re.fullmatch(r"(\d{1,12})\.(\d{1,12})\.[0-9a-f]{64}", after)
    require(match is not None, "invalid continuation cursor")
    position = tuple(map(int, match.groups()))
    require(hmac.compare_digest(after, _cursor(key, scope, position)), "invalid continuation cursor")
    return position


def _reply(status, reason=None):
    reply = dict(status=status, operation_version=VERSION)
    if reason:
        reply["reason"] = reason
    return reply


def _page(saved, token, *, group, record, after):
    groups = saved["groups"]
    if group:
        require(group in groups, "continuation group unavailable")
        rows = groups[group]
    else:
        rows = [row for group_rows in groups.values() for row in group_rows]
    if record:
        rows = [row for row in rows if row["id"] == record]
        require(bool(rows), "continuation record unavailable")
    selection = {key: value for key, value in (("group", group), ("record", record)) if value}
    index, offset = _position(saved["cursor_key"], selection, after)
    require(index < len(rows) or index == offset == len(rows) == 0, "invalid continuation position")

    def page(records, next_index, next_offset=0):
        more = next_index < len(rows)
        result = dict(_reply("FOUND"), task_revision=saved["revision"], encoding="json",
                      records=records, total=len(rows), has_more=more, selection=selection)
        if more:
            cursor = _cursor(saved["cursor_key"], selection, (next_index, next_offset))
            result["next"] = _expand(token, **selection, after=cursor)
        return result

    records = []
    while not offset and index < len(rows):
        candidate = page([*records, rows[index]], index + 1)
        if len(encode(candidate)) > PAGE_BYTES:
            break
        records.append(rows[index])
        index += 1
    if records or index == len(rows):
        return page(records, index)

    # A single large record remains readable within the same transport limit.
    row = rows[index]
    data = encode(row["value"])
    require(offset < len(data), "invalid continuation position")
    chunk = data[offset:offset + PAGE_BYTES // 2]
    end = offset + len(chunk)
    fragment = dict(id=row["id"], group=row["group"], encoding="base64-json-utf8",
                    offset=offset, data=base64.b64encode(chunk).decode())
    return page([fragment], index + (end == len(data)), 0 if end == len(data) else end)


def recall(store, state, *, operation_version, continuation, group=None, record=None, after=None):
    """Continue one interpretation under the current authority and revision."""
    if operation_version != VERSION:
        return _reply("UNAVAILABLE", "unsupported continuation operation version")
    if not continuation or not _TOKEN.fullmatch(continuation):
        return _reply("UNAVAILABLE", "invalid continuation handle")
    try:
        saved = _read(store)
        if (saved["version"] != VERSION or not hmac.compare_digest(saved["token"], continuation)
                or saved["expires"] <= time.time()):
            return _reply("UNAVAILABLE", "continuation missing, expired or superseded")
        if saved["binding"] != _binding(store, state):
            return _reply("UNAVAILABLE", "continuation policy or task revision changed")
        require(not (group and record), "choose a group or a record")
        reply = _page(saved, continuation, group=group, record=record, after=after)
        if (_read(store)["token"] != saved["token"] or saved["expires"] <= time.time()
                or _binding(store, store.snapshot()) != saved["binding"]):
            return _reply("UNAVAILABLE", "continuation changed during delivery")
        return reply
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return _reply("UNAVAILABLE", "continuation unavailable in this project and session")
    except ValueError as error:
        return _reply("UNAVAILABLE", str(error))
