"""Bounded delivery of one pinned interpretation to local recall consumers."""

import base64
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import time

from . import components, decision_memory, policy
from .state import digest, encode, private, require, save

VERSION = "1"
TTL_SECONDS = 900
PAGE_BYTES = 16_384
_VOLATILE_ROOT = Path("/dev/shm")
_TOKEN = re.compile(r"[0-9a-f]{48}")
# Without a host envelope, only the addressable size of a Python sequence applies.
DEFAULT_HOOK_BYTES = sys.maxsize
DEFAULT_HOOK_REFERENCES = sys.maxsize
_HOOK = ContextVar("scoped_prompt_delivery", default=(True, DEFAULT_HOOK_BYTES, DEFAULT_HOOK_REFERENCES))
_UNNEGOTIATED = ContextVar("unnegotiated_prompt_delivery", default=False)
_PENDING = ContextVar("scoped_prompt_candidates", default=None)
_INITIAL_REFERENCES = ("goal_evidence", "skill_references", "recall", "goal_routes")


@dataclass
class _PendingContinuation:
    path: Path | None
    record: dict
    storage_fallback: Callable[[dict], dict] | None = None


@contextmanager
def prompt_delivery(*, live, capabilities=None, defer=False):
    """Use the native hook envelope when supplied. Prompt text grants no capability."""
    capabilities = capabilities if live and type(capabilities) is dict else {}

    def limit(name, fallback):
        value = capabilities.get(name)
        return value if type(value) is int and value > 0 else fallback

    token = _HOOK.set((live, limit("context_bytes", DEFAULT_HOOK_BYTES),
                       limit("references", DEFAULT_HOOK_REFERENCES)))
    unnegotiated = _UNNEGOTIATED.set(live and not any(type(capabilities.get(key)) is int
                                                   and capabilities[key] > 0 for key in ("context_bytes", "references")))
    pending = _PENDING.set({} if defer and live else None)
    try:
        yield
    finally:
        _PENDING.reset(pending)
        _UNNEGOTIATED.reset(unnegotiated)
        _HOOK.reset(token)


def _hold_key(store, request_id):
    return digest([store.actor, store.key, store.session, request_id])


def _record_effect_holds(store, record):
    """Persist only a gate for an exact currently owned prepared request."""
    effects = record["scope"]["effects"]
    if not effects:
        return True
    with store.transaction() as state:
        try:
            current = _binding(store, state, record["scope"], verify_sources=False) == record["binding"]
        except (OSError, ValueError):
            current = False
        existing = state.get("prompt_effect_holds", {})
        for ident, refused in effects.items():
            job = state["jobs"].get(ident)
            if not isinstance(job, dict) or job.get("project") != store.key or job.get("actor") != store.actor or job.get("session") != store.session:
                continue
            key = _hold_key(store, ident)
            if not current:
                if key not in existing:
                    state.setdefault("prompt_effect_holds", {})[key] = dict(
                        stale=True, request_digest=digest(job.get("request")))
                continue
            if refused or record["required_before_dependent_action"]:
                state.setdefault("prompt_effect_holds", {})[key] = dict(token=record["token"], refused=refused,
                    request_digest=digest(job.get("request")), expires=record["expires"])
            elif key in existing:
                del existing[key]
        return current


def _without_continuation(reply, *tokens):
    if not tokens:
        return reply

    def remove(value):
        if isinstance(value, dict):
            copied = {key: remove(item) for key, item in value.items()}
            expand = value.get("expand")
            if isinstance(expand, dict) and expand.get("arguments", {}).get("continuation") in tokens:
                copied.pop("expand", None)
                if copied.get("status") == "resolution_required":
                    copied["status"] = "unavailable"
                elif copied.get("status") == "available":
                    copied["status"] = "unavailable"
                elif "task_revision" in copied:
                    copied["continuation_status"] = "unavailable"
            if "digest" in copied and "owner_profile" in copied and "operation" in copied:
                copied["digest"] = digest({key: item for key, item in copied.items() if key != "digest"})
            return copied
        return [remove(item) for item in value] if isinstance(value, list) else value

    def rewrite(text, marker):
        start = text.find(marker) if marker else 0
        if start < 0:
            return text
        start += len(marker)
        try:
            value, end = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            return text
        return text[:start] + encode(remove(value)).decode() + text[start + end:]

    if "hookSpecificOutput" in reply:
        output = dict(reply["hookSpecificOutput"])
        text = output.get("additionalContext", "")
        for marker in ("Routing decision: ", "Earlier work: ", "Message access: "):
            if marker in text:
                text = rewrite(text, marker)
        if text != output.get("additionalContext", ""):
            output["additionalContext"] = text
            return dict(reply, hookSpecificOutput=output)
    if isinstance(reply.get("reason"), str):
        return dict(reply, reason=rewrite(reply["reason"], ""))
    return remove(reply)


def _remember_storage_fallback(token, projection, render_unavailable, size, budget):
    """Keep the renderer's context for the selected projection's storage failure."""
    pending = _PENDING.get()
    if pending is None or token not in pending:
        return
    context = copy_context()
    context.run(_PENDING.set, None)

    def fallback(reply):
        replacement = context.run(render_unavailable)
        if reply == projection:
            return replacement or reply
        before = projection.get("hookSpecificOutput", {}).get("additionalContext")
        after = replacement.get("hookSpecificOutput", {}).get("additionalContext")
        output = reply.get("hookSpecificOutput", {})
        text = output.get("additionalContext", "")
        if before and after is not None and before in text:
            recovered = dict(reply, hookSpecificOutput=dict(output, additionalContext=text.replace(before, after, 1)))
            if size(recovered) <= budget:
                return recovered
        return reply

    pending[token].storage_fallback = fallback


def publish_rendered(store, reply):
    """Install the returned continuation and keep its scoped gate recoverable."""
    pending = _PENDING.get()
    if not pending:
        return reply
    rendered = encode(reply)
    present = [token for token in pending if token.encode() in rendered]
    if present:
        selected = pending[present[-1]]
    else:
        # A reply without the handle can still need to hold a dependent effect.
        selected = next((candidate for candidate in reversed(pending.values())
                         if candidate.record["scope"]["effects"]), None)
        if selected is not None:
            _record_effect_holds(store, selected.record)
        return reply
    record = selected.record
    if not _record_effect_holds(store, record):
        return _without_continuation(reply, *present)
    if selected.path is None:
        return _without_continuation(reply, *present)
    try:
        save(selected.path, encode(record))
    except (OSError, ValueError):
        if selected.storage_fallback is not None:
            try:
                current = _binding(store, store.snapshot(), record["scope"]) == record["binding"]
            except (OSError, ValueError, KeyError, TypeError):
                current = False
            if current:
                reply = selected.storage_fallback(reply)
        return _without_continuation(reply, *present)
    return _without_continuation(reply, *present[:-1])


def live_prompt():
    return _HOOK.get()[0]


def hook_limits():
    return _HOOK.get()[1:]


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


def _binding(store, state, scope, *, verify_sources=True):
    effective = policy.resolve(store, state)
    require(effective["harness"] and "local" in effective["locations"], "continuation read unavailable under current policy")
    require(components.effective(store, state, "hook", components.HOOK), "prompt router is disabled")
    # The policy revision includes the global journal generation. Compare the effective decision instead.
    relevant = {key: value for key, value in effective.items() if key not in {"generation", "revision"}}
    return digest([store.actor, store.key, store.session, relevant,
                   decision_memory.continuation_revisions(store, state, scope, verify_sources=verify_sources)])


def invalidate(store):
    """Retire the previous interpretation when the next prompt arrives."""
    if not live_prompt():
        return
    try:
        path = _runtime(store)
        saved = _read(store)
        _read_receipt_path(path, saved["token"]).unlink(missing_ok=True)
        path.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError):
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


def _fits(payload, render_reply, size, budget, reference_limit):
    rows = sum(len(payload.get(name, ())) for name in _INITIAL_REFERENCES
               if isinstance(payload.get(name), (tuple, list)))
    try:
        return rows <= reference_limit and size(render_reply(dict(payload))) <= budget
    except (TypeError, ValueError, UnicodeError):
        return False


def retain(store, state, payload, scope, *, required, token=None):
    """Store the exact continuation in verified volatile storage."""
    token = token or secrets.token_hex(24)
    revision = digest(payload)
    interpretation = payload.get("message_interpretation", {})
    if interpretation.get("authority", {}).get("permission_classes", {}).get("storage") == "refused":
        return None, dict(continuation_status="refused", required_before_dependent_action=required,
                          operation_version=VERSION, task_revision=revision)
    path, saved = None, None
    if live_prompt():
        try:
            binding = _binding(store, state, scope, verify_sources=False)
            saved = dict(token=token, version=VERSION, binding=binding, scope=scope,
                         expires=int(time.time()) + TTL_SECONDS, revision=revision, groups=_records(payload),
                         cursor_key=secrets.token_hex(32), required_before_dependent_action=required)
            path = _runtime(store, create=True)
        except (OSError, ValueError):
            pass
        if saved is not None:
            if (pending := _PENDING.get()) is None:
                if not _record_effect_holds(store, saved):
                    path = None
                if path is not None:
                    try:
                        save(path, encode(saved))
                    except (OSError, ValueError):
                        path = None
            else:
                pending[token] = _PendingContinuation(path, saved)
    token = token if path is not None else None
    summary = dict(continuation_status="resolution_required" if token else "unavailable",
                   required_before_dependent_action=required, operation_version=VERSION, task_revision=revision)
    if token:
        summary["expand"] = _expand(token)
    return token, summary


def progressive(payload):
    """Select a brief first response by record shape when the host supplies no envelope."""
    goals = payload.get("goal_routes", ())
    return _UNNEGOTIATED.get() and (
        len(goals) > 1 or any(payload.get(name) for name in ("recall", "goal_evidence", "unrouted_goals"))
        or any(_title(row) == row["id"] for row in _records(payload).get("goals", ()))
    )


def _progressive_reply(store, state, payload, render_reply, scope):
    groups = _records(payload)
    revision = digest(payload)
    # Optional expansion must not become a prerequisite unless an effect depends on it.
    token, fields = retain(store, state, payload, scope, required=bool(scope["effects"]))
    optional = {"goal_routes", "recall", "goal_evidence", "unrouted_goals", "source_spans",
                "optional_evidence_order", "detail", "goal_route_guidance", "evidence"}
    summary = {name: value for name, value in payload.items() if name not in optional}
    if groups.get("recall"):
        from .operations import MANDATORY_KINDS

        required = [row["value"] for row in groups["recall"] if isinstance(row["value"], dict)
                    and isinstance(row["value"].get("reference"), dict)
                    and (token is None or row["value"]["reference"].get("kind") in (*MANDATORY_KINDS, "decision"))]
        summary.update(recall=required, more_references=len(required) < len(groups["recall"]))
    if token is None and "goal_evidence" in payload:
        summary["goal_evidence"] = payload["goal_evidence"]     # Without a token, no later call can give it.
    summary.update(fields)
    if scope["effects"]:
        summary["status"] = fields["continuation_status"]
    if token and not scope["effects"]:
        summary["continuation_status"] = "available"
    if groups.get("goals"):
        summary["goal_routes"] = []
        for row in groups["goals"]:
            goal = row["value"]
            if not isinstance(goal, dict):
                continue
            deferred = {"source_spans", "evidence_refs", "optional_viewpoints"}
            lead = {key: value for key, value in goal.items() if key not in deferred}
            lead["title"] = _title(row)
            if isinstance(lead.get("request"), str) and lead["title"] == row["id"]:
                lead.pop("request")
            if token:
                lead["expand"] = _expand(token, record=row["id"])
            summary["goal_routes"].append(lead)
    if groups.get("unrouted_goals"):
        summary["unrouted_goals"] = []
        for row in groups["unrouted_goals"]:
            value = row["value"]
            if isinstance(value, dict):
                lead = {key: value[key] for key in ("task_id", "goal_id", "id", "revision", "reason",
                                                   "status", "operation", "restrictions") if key in value}
                title = _title(row)
            else:
                lead = {"id": row["id"], "reason": "no applicable route"}
                title = value if isinstance(value, str) and len(value.encode("utf-8")) <= 160 else row["id"]
            lead["title"] = title
            if token:
                lead["expand"] = _expand(token, record=row["id"])
            summary["unrouted_goals"].append(lead)
    summary["inventory"] = {
        group: dict(total=len(rows), **({"expand": _expand(token, group=group)} if token else {}))
        for group, rows in groups.items() if group == "goals" or group in optional
    }
    summary["task_revision"] = revision
    return render_reply(summary)


def _render_public(store, payload, render_reply, budget, size, reference_limit, public, initial, fields):
    """Fit the public projection for the current private access result."""
    if initial is not None and "expand" in initial:
        initial = {key: value for key, value in initial.items() if key not in {
            "expand", "task_revision", "continuation_status", "required_before_dependent_action", "operation_version"}}
        initial.update(fields)
    access = dict(status="available" if "expand" in fields else
                  "refused" if fields.get("continuation_status") == "refused" else "unavailable")
    # A first response can defer optional history only when its exact continuation is available.
    visible = dict(public)
    if initial is not None and progressive(payload) and "expand" in fields:
        visible = dict(initial)
        if public.get("recall"):
            from .operations import MANDATORY_KINDS

            required = [row for row in public["recall"]
                        if row.get("reference", {}).get("kind") in (*MANDATORY_KINDS, "decision")]
            visible.update(recall=required, more_references=len(required) < len(public["recall"]))
            for key in ("exclusions", "recall_exclusions_omitted"):
                if key in public:
                    visible[key] = public[key]
    if fields.get("required_before_dependent_action"):
        access["required_before_dependent_action"] = True
    if "expand" in fields:
        expansion = dict(fields["expand"])
        if store.session is not None:
            expansion.update(project=str(store.project), session=store.session,
                instruction=("Use matching project and session. Otherwise run eng_sk --session SESSION recall "
                             "--operation-version 1 --continuation HANDLE in expand.project. Use expand.session and "
                             "expand.arguments.continuation. Keep scope and copy next.arguments.after."))
        access["expand"] = expansion
    source = payload.get("message_interpretation", {}).get("message", {})
    if source:
        access["text_characters"] = len(source.get("text", ""))
        access["source_spans"] = source.get("spans", [])
    compact_access = {key: access[key] for key in ("status", "expand", "required_before_dependent_action") if key in access}
    reduced = {key: value for key, value in public.items() if key not in {
        "detail", "package_version", "skill_references", "activity", "next_action", "reason",
        "subject", "digest"}}
    reduced_initial = {key: value for key, value in (initial or {}).items() if key not in {
        "detail", "package_version", "skill_references", "activity", "next_action", "reason",
        "subject", "digest"}}
    reference_initial = {key: value for key, value in (initial or {}).items() if key not in {
        "activity", "subject"}}
    compact_work_initial = dict(reference_initial)
    if isinstance(reference_initial.get("work"), dict):
        work = dict(reference_initial["work"], obligations=[row for row in reference_initial["work"].get("obligations", ())
                                                          if row.get("applies") != "route"])
        work.setdefault("more", "eng_sk recall -")
        if work["more"] == "eng_sk recall -":
            work.setdefault("input", "supply the complete text of the request on standard input")
        compact_work_initial["work"] = work
    if "skill_references" in public:
        reduced["skill_references_omitted"] = len(public["skill_references"])
    summary_candidates = []
    summary = public.get("summary")
    if isinstance(summary, str) and "Earlier work: " in summary:
        lead, raw = summary.split("Earlier work: ", 1)
        try:
            reading, end = json.JSONDecoder().raw_decode(raw)
        except ValueError:
            pass
        else:
            if isinstance(reading, dict):
                reading = dict(reading)
                for name in ("recall", "exclusions"):
                    while reading.get(name):
                        removed = reading[name][-1]
                        reading[name] = reading[name][:-1]
                        if name == "recall":
                            reading["more_references"] = True
                            kind = removed.get("reference", {}).get("kind")
                            if kind == "decision-rule":
                                reading["recall_rules_omitted"] = reading.get("recall_rules_omitted", 0) + 1
                            elif kind == "conflict":
                                reading["recall_conflicts_omitted"] = reading.get("recall_conflicts_omitted", 0) + 1
                            if "runs" in removed:
                                reading["recall_causes_omitted"] = reading.get("recall_causes_omitted", 0) + 1
                        else:
                            reading["recall_exclusions_omitted"] = reading.get("recall_exclusions_omitted", 0) + 1
                        if "recall_next" not in reading and "recall_next" in public:
                            reading["recall_next"] = public["recall_next"]
                            if "recall_input" in public:
                                reading["recall_input"] = public["recall_input"]
                        candidate = dict(summary=lead + "Earlier work: " + encode(reading).decode() + raw[end:],
                                         message_access=access)
                        if "writer_instructions" in public:
                            candidate["writer_instructions"] = public["writer_instructions"]
                        summary_candidates.append(candidate)
                        if _fits(candidate, render_reply, size, budget, reference_limit):
                            break
                    if summary_candidates and _fits(summary_candidates[-1], render_reply, size, budget, reference_limit):
                        break
    writer = public.get("writer_instructions")
    for candidate in (dict(visible, message_access=access),
                      dict(public, message_access=access),
                      dict(initial or {}, message_access=access),
                      dict(public, message_access=compact_access),
                      dict(initial or {}, message_access=compact_access),
                      *summary_candidates,
                      dict(reference_initial, message_access=access),
                      dict(reference_initial, message_access=compact_access),
                      dict(compact_work_initial, message_access=access),
                      dict(compact_work_initial, message_access=compact_access),
                      dict(reduced_initial, message_access=access),
                      dict(reduced, message_access=access)):
        if (not writer or candidate.get("writer_instructions")) and _fits(
                candidate, render_reply, size, budget, reference_limit):
            return render_reply(candidate)
    if writer:
        from .instructions import limited_forms

        no_handle = {key: value for key, value in compact_access.items() if key != "expand"}
        if access["status"] == "available":
            no_handle["status"] = "unavailable"
        destinations = (compact_access, no_handle, {})
        cause = {"refused": "The request refuses storage.", "unavailable": "The hook could not provide private access.",
                 "available": "The host limit omits some guidance."}[access["status"]]
        forms = (writer, *limited_forms(writer, cause))
        for base in (reference_initial, compact_work_initial, visible, public):
            if not base:
                continue
            for form in forms[1:-1]:
                for destination in destinations[:-1]:
                    candidate = dict(base, writer_instructions=form, message_access=destination)
                    if _fits(candidate, render_reply, size, budget, reference_limit):
                        return render_reply(candidate)
        pairs = [(form, destination) for destination in destinations for form in forms[:-1]]
        pairs.extend((forms[-1], destination) for destination in destinations)
        for form, destination in pairs:
            candidate = dict(writer_instructions=form)
            if destination:
                candidate["message_access"] = destination
            elif access["status"] == "available":
                candidate["writer_instructions"] = dict(form, continuation="Use the original request.")
            if _fits(candidate, render_reply, size, budget, reference_limit):
                return render_reply(candidate)
    candidate = dict(message_access=compact_access)
    return render_reply(candidate) if _fits(candidate, render_reply, size, budget, reference_limit) else {}


def render(store, state, payload, render_reply, *, budget, size, initial=None, scope=None, private_groups=()):
    """Deliver a complete interpretation or a pinned, bounded continuation."""
    allowed_bytes, reference_limit = hook_limits()
    budget = min(budget, allowed_bytes)
    if private_groups:
        scope = decision_memory.continuation_scope(payload) if scope is None else scope
        public = {key: value for key, value in payload.items() if key not in private_groups}
        if initial is not None:
            initial = {key: value for key, value in initial.items() if key not in private_groups}
        token, fields = retain(store, state, payload, scope, required=bool(
            scope["effects"] or isinstance(initial, dict) and initial.get("required_before_dependent_action")))
        reply = _render_public(store, payload, render_reply, budget, size, reference_limit, public, initial, fields)
        matches = payload.get("message_interpretation", {}).get("classification", {}).get("word_discipline_matches")
        if token is not None and (public.get("recall") or matches):
            def recover():
                unavailable = dict(fields, continuation_status="unavailable")
                unavailable.pop("expand", None)
                return _render_public(store, payload, render_reply, budget, size, reference_limit,
                                      public, initial, unavailable)

            _remember_storage_fallback(token, reply, recover, size, budget)
        return reply
    fits_full = _fits(payload, render_reply, size, budget, reference_limit)
    scope = decision_memory.continuation_scope(payload) if scope is None else scope
    if progressive(payload) and allowed_bytes == budget:
        return _progressive_reply(store, state, payload, render_reply, scope)
    if fits_full and not scope["effects"]:
        return render_reply(dict(payload))
    groups = _records(payload)
    token = secrets.token_hex(24)
    revision = digest(payload)
    fitting_initial = initial is not None and _fits(
        dict(initial, operation_version=VERSION, task_revision=revision, expand=_expand(token)),
        render_reply, size, budget, reference_limit)
    requires_resolution = not (fits_full or fitting_initial)
    token, fields = retain(store, state, payload, scope, required=requires_resolution, token=token)
    if fits_full:
        return render_reply(dict(payload))
    fields["status"] = fields.pop("continuation_status")
    if fitting_initial:
        projection = dict(initial, operation_version=VERSION, task_revision=revision)
        if token:
            projection["expand"] = fields["expand"]
        else:
            projection["continuation_status"] = "unavailable"
        if _fits(projection, render_reply, size, budget, reference_limit):
            return render_reply(projection)
    core = dict(fields)
    restrictions = dict(constraints=payload["constraints"]) if "constraints" in payload else {}
    if size(render_reply({**core, **restrictions})) <= budget:
        core.update(restrictions)
    for name in ("obligation_ids", "owner_profile", "mode", "operation", "recall_total"):
        if name in payload and size(render_reply({**core, name: payload[name]})) <= budget:
            core[name] = payload[name]
    if "recall_next" in payload:
        recall_command = {key: payload[key] for key in ("recall_next", "recall_input") if key in payload}
        if size(render_reply({**core, **recall_command})) <= budget:
            core.update(recall_command)
    for name in ("goals", "unrouted_goals", "constraints", *groups):
        if not groups.get(name):
            continue
        inventory = core.get("inventory", {})
        if name in inventory:
            continue
        rows = groups[name]
        if name == "goals":
            visible = []
            for row in rows[:reference_limit]:
                goal = row["value"]
                if type(goal) is not dict:
                    continue
                summary = dict(id=goal.get("goal_id", goal.get("id", row["id"])), title=_title(row))
                if token:
                    summary["expand"] = _expand(token, record=row["id"])
                summary.update({key: goal[key] for key in ("task_id", "goal_id", "revision", "owner_profile", "activity", "mode") if key in goal})
                candidate = dict(core, goal_routes=[*visible, summary])
                if size(render_reply(candidate)) > budget:
                    continue
                visible.append(summary)
            if visible:
                core["goal_routes"] = visible
        if not token:
            continue
        entry = dict(total=len(rows), expand=_expand(token, group=name))
        if size(render_reply(dict(core, inventory={**inventory, name: entry}))) <= budget:
            core["inventory"] = {**inventory, name: entry}
    reply = render_reply(core)
    if size(reply) <= budget:
        return reply
    return render_reply(fields) if size(render_reply(fields)) <= budget else {}


def _read_receipt_path(path, token):
    require(isinstance(token, str) and _TOKEN.fullmatch(token), "invalid continuation handle")
    return path.with_name(path.stem + "-" + token + ".read.json")


def effect_gap(store, state, request_id):
    """Hold only a request named by the current interpretation's trusted task receipt."""
    hold = state.get("prompt_effect_holds", {}).get(_hold_key(store, request_id))
    if hold is None:
        return None
    request = state["jobs"].get(request_id, {}).get("request")
    if digest(request) != hold["request_digest"]:
        return "the dependent task input changed; reopen the exact current scope"
    if hold.get("stale"):
        return "the dependent interpretation is stale; reopen the exact current scope"
    if hold["refused"]:
        return "the current interpretation refuses this dependent effect"
    if hold["expires"] <= time.time():
        return "the dependent interpretation expired; reopen the exact current scope"
    try:
        saved = _read(store)
        if saved["token"] == hold["token"]:
            scope = saved["scope"]
            binding = _binding(store, state, scope)
            if binding != saved["binding"]:
                return "the dependent interpretation is stale; reopen the exact current scope"
            receipt = _read_private(_read_receipt_path(_runtime(store), saved["token"]))
            if receipt == {"revision": saved["revision"], "binding": binding}:
                return None
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return "resolve the scoped continuation before this dependent effect"


def _read(store):
    return _read_private(_runtime(store))


def _read_private(path):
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


def _page(saved, token, *, group, record, records, detail, after):
    groups = saved["groups"]
    if group:
        require(group in groups, "continuation group unavailable")
        rows = groups[group]
    else:
        rows = [row for group_rows in groups.values() for row in group_rows]
    if record:
        rows = [row for row in rows if row["id"] == record]
        require(bool(rows), "continuation record unavailable")
    if records:
        require(type(records) is list and bool(records) and all(isinstance(ident, str) for ident in records),
                "invalid continuation record selection")
        indexed = {row["id"]: row for row in rows}
        require(len(records) == len(set(records)) and all(key in indexed for key in records), "continuation record unavailable")
        rows = [indexed[key] for key in records]
    if detail == "titles":
        rows = [dict(id=row["id"], group=row["group"], title=_title(row)) for row in rows]
    selection = {key: value for key, value in (("group", group), ("record", record), ("records", records), ("detail", detail)) if value}
    index, offset = _position(saved["cursor_key"], selection, after)
    require(index < len(rows) or index == offset == len(rows) == 0, "invalid continuation position")

    def page(records, next_index, next_offset=0):
        more = next_index < len(rows)
        result = dict(_reply("FOUND"), task_revision=saved["revision"], encoding="json",
                      records=records, total=len(rows), has_more=more, selection=selection,
                      delivered_ids=[row["id"] for row in records])
        if detail == "titles":
            result["omitted_excerpts"] = len(records)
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


def recall(store, state, *, operation_version, continuation, group=None, record=None, records=None, detail=None, after=None):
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
        scope = saved["scope"]
        if saved["binding"] != _binding(store, state, scope):
            return _reply("UNAVAILABLE", "continuation policy or task revision changed")
        require(sum(value is not None for value in (group, record, records)) <= 1,
                "choose one continuation group, record or batch")
        require(detail in (None, "titles", "full"), "unsupported continuation detail")
        require(records is None or bool(records), "empty continuation record selection")
        reply = _page(saved, continuation, group=group, record=record, records=records, detail=detail, after=after)
        if (_read(store)["token"] != saved["token"] or saved["expires"] <= time.time()
                or _binding(store, store.snapshot(), scope) != saved["binding"]):
            return _reply("UNAVAILABLE", "continuation changed during delivery")
        complete = not (group or record or records or detail == "titles" or reply["has_more"])
        if complete and scope["effects"] and saved["required_before_dependent_action"]:
            save(_read_receipt_path(_runtime(store), continuation), encode(dict(revision=saved["revision"], binding=saved["binding"])))
        return reply
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return _reply("UNAVAILABLE", "continuation unavailable in this project and session")
    except ValueError as error:
        return _reply("UNAVAILABLE", str(error))
