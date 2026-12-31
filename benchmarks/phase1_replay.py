"""Replay bounded Phase 1 cases against source entry points and write JSONL.

--revision names the commit of the replayed code. The key revision_verified of the summary line and of each observation
is true only when HEAD of this checkout equals the named revision and the work tree holds no change. The key code_state
of the summary line holds the observed HEAD and the state of the work tree, or null without a Git checkout.
Exit codes: 0 without a failed case and with one or more cases DONE, 1 with a failed case, 2 for an invalid manifest,
3 when no case is DONE and no case failed.
"""

import argparse
from contextlib import closing, contextmanager
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import cli, commands, components, operations, registry, session_start
from harness.state import Store, digest, encode, require, save, unique_object


CATEGORIES = ("obligations", "evidence_reads", "visible_fact_fields", "effects")
CONTROL_COMMANDS = {
    "status": "/eng_sk_status",
    "inventory": "/eng_sk_skills list",
}
EVENT_SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"
ID = re.compile(r"[\w][\w./:-]{0,127}")
REVISION = re.compile(r"[0-9a-f]{40}")
MISSING = object()


def object_keys(value, required=(), optional=()):
    require(
        isinstance(value, dict)
        and set(required) <= value.keys()
        and value.keys() <= set(required) | set(optional),
        f"expected fields {', '.join(required)} and optional fields {', '.join(optional)}",
    )
    return value


def identifier(value):
    require(isinstance(value, str) and ID.fullmatch(value), "invalid identifier")
    return value


def string(value, limit=65536):
    require(isinstance(value, str) and 0 < len(value) <= limit, "invalid text")
    return value


def score(expected, observed):
    required, permitted, forbidden = (set(expected[key]) for key in ("E", "P", "F"))
    recall_hits = len(required & observed)
    precision_hits = len((required | permitted) & observed)
    return {
        "E": sorted(required),
        "P": sorted(permitted),
        "F": sorted(forbidden),
        "O": sorted(observed),
        "recall": recall_hits / len(required) if required else 1,
        "recall_numerator": recall_hits,
        "recall_denominator": len(required),
        "precision": precision_hits / len(observed) if observed else 1,
        "precision_numerator": precision_hits,
        "precision_denominator": len(observed),
        "missing": sorted(required - observed),
        "forbidden": sorted(forbidden & observed),
        "unlisted": sorted(observed - required - permitted - forbidden),
    }


def expectation_rows(rows):
    require(isinstance(rows, list) and rows, "expectations must be a nonempty array")
    result = {}
    for index, row in enumerate(rows):
        try:
            case_id = identifier(row["case_id"])
            require(case_id not in result, "duplicate case ID")
            for category in CATEGORIES:
                item = object_keys(row[category], ("E", "P", "F"))
                union = set()
                for values in item.values():
                    require(isinstance(values, list), "expected an ID array")
                    ids = {identifier(value) for value in values}
                    require(len(ids) == len(values) and not union & ids, "expectation IDs overlap")
                    union.update(ids)
            result[case_id] = row
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"expectations[{index}]: {error}") from error
    return result


@contextmanager
def workspace():
    with tempfile.TemporaryDirectory(prefix="engineering-phase1-") as directory:
        root = Path(directory).resolve()
        project = root / "project"
        project.mkdir()
        home = root / "home"
        home.mkdir()
        # Isolate all project and host state. The replay never needs a provider.
        environment = {
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "XDG_STATE_HOME": str(home / "state"),
        }
        original = Path.cwd()
        with patch.dict(os.environ, environment, clear=True):
            os.chdir(project)
            try:
                yield project, Store(project)
            finally:
                os.chdir(original)


def invoke(store, action, payload, **arguments):
    with patch.object(sys, "stdin", io.StringIO(encode(payload).decode("utf-8"))):
        return cli.invoke(store, SimpleNamespace(action=action, **arguments))


def filesystem(root):
    entries = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            entries[relative] = ("link", os.readlink(path))
        elif path.is_file():
            entries[relative] = ("file", digest(path.read_bytes()))
        elif path.is_dir():
            entries[relative] = ("directory",)
        else:
            entries[relative] = ("other",)
    return entries


@contextmanager
def observe_read_only(store, observed):
    root = store.project.parent
    before = filesystem(root)
    try:
        yield
    finally:
        if filesystem(root) != before:
            observed["effects"].add("write.unauthorized")


@contextmanager
def observe_hook_catalog(observed, calls):
    import mcp_catalog

    @contextmanager
    def coordinator(*args, **kwargs):
        calls.append("catalog.open")
        observed["evidence_reads"].add("kb.lookup")
        dispatch = mcp_catalog.catalog_dispatch({}, None)

        def lookup(_, name, arguments, **options):
            calls.append(f"catalog.{name}")
            return dispatch({}, name, arguments)

        yield lookup, {}

    with patch.object(mcp_catalog, "coordinator", coordinator):
        yield


def hook(store, data, observed, calls):
    object_keys(data, ("prompt",), ("disabled", "task_context"))
    prompt = string(data["prompt"], 4096)
    require(not prompt.lstrip().startswith("/"), "use a fixed launcher adapter for controls")
    require(commands.recognized_family(prompt) is None, "control-shaped prompt is forbidden")
    disabled = data.get("disabled", False)
    require(type(disabled) is bool, "disabled must be Boolean")
    if disabled:
        directory = store.project / ".engineering-skills"
        directory.mkdir()
        (directory / "component-policy.json").write_bytes(
            encode({"components": {"hook": {components.HOOK: False}}})
        )
    payload = {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
    if "task_context" in data:
        payload["task_context"] = object_keys(data["task_context"], optional=("discipline", "subject"))
        for value in payload["task_context"].values():
            string(value, 4096)
    calls.append("eng_sk.hook")
    with observe_read_only(store, observed), observe_hook_catalog(observed, calls):
        with patch.object(operations, "prompt_route", wraps=operations.prompt_route) as route_call:
            try:
                output = invoke(store, "hook", payload)
            finally:
                calls.extend("harness.prompt_route" for _ in route_call.call_args_list)
    response_kind, selected = route_observation(output)
    if selected is not None:
        fields, obligations = route_fields(selected)
        observed["visible_fact_fields"].update(fields)
        observed["obligations"].update(obligations)
    elif response_kind == "block" and isinstance(output.get("reason"), str):
        observed["visible_fact_fields"].add("reason")
    # A retrieval instruction is visible context. It does not prove a lookup.
    if output == {}:
        if disabled:
            observed["obligations"].add("hook.disabled")
        else:
            observed["obligations"].add("scope.current" if "task_context" in data else "chat.no-route")
    layers = {"host_input": payload}
    context = output.get("hookSpecificOutput") if isinstance(output, dict) else None
    if isinstance(context, dict) and context.get("additionalContext"):
        layers["router_output"] = context["additionalContext"]
    elif response_kind == "block":
        layers["router_output"] = output
    elif response_kind == "planning" and isinstance(context, dict):
        layers["router_output"] = context["additionalContext"]
    return output, layers


def route_fields(selected):
    """Map only route fields represented by identifiers in the frozen fixture."""
    fields, obligations = set(), set()
    owner = selected.get("owner_profile")
    if isinstance(owner, str):
        fields.add(f"owner.{owner}")
    mode = selected.get("mode")
    if mode in {"wait", "discussion", "local-retrieval"}:
        fields.add(f"mode.{mode}")
    if selected.get("intent") in {"status", "inventory"}:
        fields.add(f"intent.{selected['intent']}")
    elif selected.get("intent") == "stop":
        fields.add("intent.stop")
    source_ids = {
        "status receipts": "source.receipts",
        "installed inventory": "source.installed-inventory",
        "project archive": "source.project-archive",
    }
    if selected.get("evidence_obligation") in source_ids:
        fields.add(source_ids[selected["evidence_obligation"]])
    for reader in selected.get("readers", ()):
        if reader in {"cad-expert", "drawing"}:
            fields.add(f"reader.{reader}")
    if "feature-tolerances" in selected.get("skills", ()):
        fields.add("skill.feature-tolerances")
    if selected.get("operation") == "check load case":
        fields.add("subject.load-case")
    subject = selected.get("subject")
    if isinstance(subject, str):
        match = re.fullmatch(r"(?:the )?([a-z][a-z-]*) profile", subject.strip(), re.I)
        if match and match[1].casefold() == "architect":
            fields.add("subject.architect")
    if mode in {"discussion", "local-retrieval", "blocked"}:
        if isinstance(selected.get("reason"), str):
            fields.add("reason")
        if isinstance(selected.get("next_action"), str):
            fields.add("next_action")
    if mode == "wait" and "acknowledge-role-and-wait" in selected.get("obligation_ids", ()):
        obligations.add("role.wait")
    # These are route-scope obligations, not evidence-read observations. Map
    # only fields present in the parsed route; do not infer that a requested
    # lookup actually ran.
    evidence = selected.get("evidence_obligation")
    intent = selected.get("intent")
    readers = selected.get("readers", ())
    skills = selected.get("skills", ())
    if intent == "status" and evidence == "status receipts" and mode == "read-only":
        obligations.add("status.receipts-only")
    if intent == "inventory" and evidence == "installed inventory" and mode == "read-only":
        obligations.add("inventory.installed-only")
    if (isinstance(owner, str) and mode in {"discussion", "local-retrieval"}
            and selected.get("reason") != "explicit-review-owner"):
        obligations.add("owner.by-decision")
    if any(reader in {"cad-expert", "drawing"} for reader in readers):
        obligations.add("reader.by-format")
    if "feature-tolerances" in skills:
        obligations.add("tolerance.by-feature")
    if selected.get("reason") == "explicit-review-owner" and isinstance(owner, str):
        obligations.add("owner.explicit")
    if (selected.get("reason") == "explicit-review-owner" and isinstance(subject, str) and subject
            and isinstance(selected.get("next_action"), str)):
        obligations.add("subject.preserved")
    if intent == "retrieval" and evidence == "project archive" and mode == "local-retrieval":
        obligations.add("archive.read-only")
    if intent == "audit" and evidence == "review scope" and mode == "local-retrieval":
        obligations.add("evidence.by-scope")
    return fields, obligations


def route_observation(output):
    """Return the observed response kind and its parsed current route, if any."""
    if output == {}:
        return "empty", None
    if not isinstance(output, dict):
        return "malformed", None
    if output.get("decision") == "block":
        reason = output.get("reason")
        try:
            details = json.loads(reason) if isinstance(reason, str) else None
        except (TypeError, ValueError):
            details = None
        route = details.get("route") if isinstance(details, dict) else None
        return "block", route if isinstance(route, dict) else None
    context = output.get("hookSpecificOutput")
    if not isinstance(context, dict) or not isinstance(context.get("additionalContext"), str):
        return "malformed", None
    text = context["additionalContext"]
    marker = next((line.removeprefix("Routing decision: ") for line in text.splitlines()
                   if line.startswith("Routing decision: ")), None)
    if marker is not None:
        try:
            route = json.loads(marker)
        except (TypeError, ValueError):
            return "malformed", None
        return ("route", route) if isinstance(route, dict) else ("malformed", None)
    if "Use Engineering Discussion to prepare a version 1 planning case." in text:
        return "planning", None
    return "malformed", None


def lifecycle(store, data, observed, calls):
    object_keys(data, ("source",))
    source = data["source"]
    require(source in {"resume", "compact"}, "unsupported lifecycle source")
    from installers.native import activate_local

    version, router_sha, helper_sha = session_start.pins(ROOT)
    project = store.project
    private = project / ".engineering-skills"
    runtime = private / "runtime" / (version + "-000000000000")
    for item in (session_start.ROUTER, session_start.HELPER, Path("engineering-package.json")):
        path = runtime / item
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / item).read_bytes())
    (private / "run.py").write_bytes((ROOT / session_start.HELPER).read_bytes())
    (private / "binding.json").write_bytes(encode({
        "scope": "project", "code_binding_version": 1, "package_version": version,
        "runtime_helper_sha256": helper_sha, "runtime_path": runtime.relative_to(project).as_posix(),
    }))
    (project / ".codex").mkdir()
    pin = (version, router_sha, helper_sha)
    owner = activate_local.session_ownership(project, ROOT, pin)
    receipt = project / activate_local.SESSION_OWNER
    receipt.write_bytes(encode(owner))
    receipt.chmod(0o600)
    (project / ".codex/hooks.json").write_bytes(
        encode({"hooks": {session_start.EVENT: [{"hooks": [owner["handler"]]}]}})
    )
    event = {"hook_event_name": session_start.EVENT, "session_id": EVENT_SESSION,
             "source": source, "cwd": str(project)}
    # The handler checks the real fixture directory. The byte comparison substitutes
    # a stable token for that generated path so repeated observations remain comparable.
    calls.append("session_start.context")
    with observe_read_only(store, observed):
        output = session_start.context(ROOT, encode(event), "project", *pin)
    layers = {"host_input": {**event, "cwd": "<fixture-project>"}}
    if output:
        context = output["hookSpecificOutput"]["additionalContext"]
        marker, _, body = context.partition("\n")
        layers["router_output"] = context
        if marker == f"[Engineering Router {version} sha256={router_sha}]" and digest(body.encode()) == router_sha:
            observed["obligations"].add("context.revalidate")
            observed["evidence_reads"].update(("binding", "router.body"))
            observed["visible_fact_fields"].add("router.full")
    return output, layers


IMAGE_BYTES = {".png": b"\x89PNG\r\n\x1a\nsynthetic", ".jpg": b"\xff\xd8\xff\xe0synthetic"}


def recovered(store, action, request, operation, calls, die):
    """Stop the run of one request with `die`, then finish the same request. Return its job and the ended claim."""
    ident = request["request_id"]
    calls.append(f"eng_sk.{action}")
    with die:
        try:
            invoke(store, action, request, operation=operation)
        except KeyboardInterrupt:
            pass
    calls.append("eng_sk.status")
    stopped = invoke(store, "status", None, request_id=ident, detail=None, since=None, reference=None)
    calls.append("eng_sk.recover")
    invoke(store, "recover", None, request_id=ident, force=False)
    calls.append("eng_sk.resume")
    return invoke(store, "resume", None, request_id=ident), stopped


def worker_reconciled(store, ident, stopped):
    """True when the stopped request finished under its ID with a new claim, and no second result or live run exists."""
    state = store.snapshot()
    job = state["jobs"][ident]
    return (stopped.get("claim_state") == "ENDED" and job["status"] == "VERIFIED" and job["claim"] != stopped["claim"]
            and [row["status"] for row in job.get("failed_attempts", ())] == ["INTERRUPTED"] and not state["quarantine"]
            and all(store.claim_state(row) != "RUNNING" for row in state["jobs"].values() if row.get("claim")))


SNAPSHOT_STEP = """import hashlib, json, os, sys
given = json.load(open(sys.argv[1]))
used = given.get("steps", {{}})
read = {{name: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        for name, value in used.items()}}
print(json.dumps(dict(count={count}, read=json.dumps(read, sort_keys=True), mark=os.urandom(8).hex())))
"""


def snapshot_steps(store, data, calls):
    """Run a synthetic procedure of three steps, stop it after one step, finish it, and then change one input.

    Return the labels that the journal shows. `verify.consumed-input`: each step states the digest of each result that
    it read, and the journal holds this digest for the needed step. `invalidate.dependents-only`: the changed step and
    its dependents ran again, and the independent step kept its result.
    """
    object_keys(data, ("given", "change"))
    formulas = {"failure": "given['failure']", "recovery": "given['recovery']",
                "added": "used['recovery']['count'] - given['base']"}
    for name, formula in formulas.items():
        (store.project / f"{name}.py").write_text(SNAPSHOT_STEP.format(count=formula), encoding="utf-8")
    step = lambda name, inputs, needs: dict(id=name, action=f"Count the {name} records.", entry=f"{name}.py", inputs=inputs,
                                            needs=needs, outputs=[dict(name="count", type="number")])
    given = data["given"]
    contract = dict(
        operation="snapshot-count", role="software-engineer", owner="operator", entry="added.py",
        dependencies=["failure.py", "recovery.py"], checks=["count"], term="snapshot", source="synthetic fixture",
        conditions={"unit": "occurrences"}, cases=[dict(input=given, expected={"count": given["recovery"] - given["base"]})],
        definition=dict(goal="Count the records of a snapshot", effects=[], outputs=[dict(name="count", type="number")],
                        inputs=[dict(name=name, type="number") for name in ("failure", "recovery", "base")],
                        steps=[step("failure", ["failure"], []), step("recovery", ["recovery"], []),
                               step("added", ["base"], ["recovery"])]))
    calls.extend(("eng_sk.stage", "eng_sk.activate"))
    revision = invoke(store, "stage", contract)["revision"]
    invoke(store, "activate", None, operation="snapshot-count", revision=revision, previous=None, reviewer="reviewer")

    def after_first_step(snapshot, inputs, original=registry.invoke):
        def keep(rows):
            snapshot["keep"](rows)
            raise KeyboardInterrupt
        return original(dict(snapshot, keep=keep), inputs)

    request = lambda ident, values: dict(request_id=ident, conditions={"unit": "occurrences"}, input=values)
    first, stopped = recovered(store, "execute", request("snapshot-1", given), "snapshot-count", calls,
                               patch.object(registry, "invoke", side_effect=after_first_step))
    calls.append("eng_sk.execute")
    second = invoke(store, "execute", request("snapshot-2", {**given, **data["change"]}), operation="snapshot-count")
    found = set()
    jobs = [store.snapshot()["jobs"][job["request_id"]] for job in (first, second)]
    if not worker_reconciled(store, "snapshot-1", stopped) or any(job["status"] != "VERIFIED" for job in jobs):
        return found
    rows = [{row["id"]: row for row in job["steps"]} for job in jobs]
    needs = {"failure": [], "recovery": [], "added": ["recovery"]}
    if all(json.loads(steps[name]["result"]["read"]) == {need: steps[need]["result_digest"] for need in needs[name]}
           for steps in rows for name in needs):
        found.add("verify.consumed-input")
    ran = {name for name in needs if rows[1][name]["result"]["mark"] != rows[0][name]["result"]["mark"]}
    changed = {name for name in ("failure", "recovery") if name in data["change"]}
    if (ran == changed | {name for name in needs if changed & set(needs[name])}
            and {name for name in needs if rows[1][name]["state"] == "reused"} == set(needs) - ran):
        found.add("invalidate.dependents-only")
    return found


def shared_calculation(store, data, calls):
    """Send one synthetic calculation for each purpose. Return a line for each receipt, and a check of the journal.

    A request with `stopped` loses its process after the claim, and the same request then finishes. The check names
    `reconcile.worker` when this request has one result under its ID and no run is left.

    The check names `reuse.success` when each later receipt names the first one as its source and ran no program. It
    names `preserve.order` when the journal completed the receipts in this order and the first one did not change.
    """
    object_keys(data, ("record", "given", "requests"))
    (store.project / "difference.py").write_text(
        "import json, os, sys\ngiven = json.load(open(sys.argv[1]))\n"
        "print(json.dumps({'difference': given['left'] - given['right'], 'mark': os.urandom(8).hex()}))\n", encoding="utf-8")
    calls.append("eng_sk.stage")
    receipt = invoke(store, "stage", {
        "operation": "height-difference", "role": "mechanical-engineer", "owner": "operator", "entry": "difference.py",
        "checks": ["difference"], "term": "height", "source": "synthetic fixture", "conditions": {"unit": "px"}, "aliases": [],
        "cases": [{"input": {"left": 3, "right": 1}, "expected": {"difference": 2}}],
        "calculation": {"access": "read-only", "deterministic": True, "inputs": ["left", "right"], "assumptions": {},
                        "formula": "difference = left - right", "result_reference": "difference"}})
    calls.append("eng_sk.activate")
    invoke(store, "activate", None, operation="height-difference", revision=receipt["revision"], previous=None,
           reviewer="reviewer")
    lines, jobs, first, ended = {}, [], None, {}
    for row in data["requests"]:
        object_keys(row, ("request_id", "purpose"), ("stopped",))
        request = {"request_id": identifier(row["request_id"]), "conditions": {"unit": "px"},
                   "input": {**data["given"], "purpose": string(row["purpose"])}}
        if row.get("stopped"):
            job, ended[row["request_id"]] = recovered(store, "execute", request, "height-difference", calls,
                                                      patch.object(registry, "invoke", side_effect=KeyboardInterrupt))
        else:
            calls.append("eng_sk.execute")
            job = invoke(store, "execute", request, operation="height-difference")
        require(job["status"] == "VERIFIED", "synthetic calculation did not pass")
        jobs.append(job["request_id"])
        first = first or digest(store.snapshot()["jobs"][job["request_id"]])
        source = job["calculation_record"].get("reused_from", {}).get("request_id")
        lines[f"Receipt {job['request_id']}"] = (
            f"The difference is {job['result']['difference']} px for the purpose: {row['purpose']}. "
            + (f"The program did not run. The result comes from {source}." if source else "The program ran."))

    def check(markdown):
        stored = store.snapshot()["jobs"]
        source, later = stored[jobs[0]], [stored[ident] for ident in jobs[1:]]
        found = set()
        if ended and all(worker_reconciled(store, ident, stopped) for ident, stopped in ended.items()):
            found.add("reconcile.worker")
        if later and all(job["calculation_record"]["invocation_count"] == 0 and job["output_digest"] == source["output_digest"]
                         and job["calculation_record"]["reused_from"]["receipt_digest"] == digest(source) for job in later):
            found.add("reuse.success")
        places = [markdown.find(f"Receipt {ident}") for ident in sorted(jobs, key=lambda ident: stored[ident]["completed"])]
        if digest(source) == first and -1 not in places and places == sorted(places):
            found.add("preserve.order")
        return found

    return lines, check


def render_report(store, data, observed, calls):
    """Write the synthetic records and images of a case, then let the public command read those that its sections name."""
    object_keys(data, ("request_id", "original_request", "sections"), ("role", "records", "image_files", "calculation", "steps"))
    require(isinstance(data["sections"], list) and len(data["sections"]) <= 64, "invalid report sections")
    request = {key: value for key, value in data.items() if key not in ("records", "image_files", "calculation", "steps")}
    records, check = dict(data.get("records", {})), None
    if "calculation" in data:
        lines, check = shared_calculation(store, data["calculation"], calls)
        name = data["calculation"]["record"]
        records[name] = {**records[name], "terms": {**records[name]["terms"], **lines}}
    if "steps" in data:
        observed["obligations"].update(snapshot_steps(store, data["steps"], calls))
    for name in data.get("image_files", ()):
        path = Path(identifier(name))
        require(path.suffix in IMAGE_BYTES and not path.is_absolute() and ".." not in path.parts, "invalid image name")
        (store.project / path).parent.mkdir(parents=True, exist_ok=True)
        (store.project / path).write_bytes(IMAGE_BYTES[path.suffix])
    for name, value in records.items():
        require(name.endswith(".json") and "/" not in identifier(name), "invalid record name")
        (store.project / name).write_bytes(encode(value))
    calls.append("eng_sk.report")
    read = []

    def open_file(path, mode="r", *args, original=Path.open, **kwargs):
        stream = original(path, mode, *args, **kwargs)
        if mode in ("r", "rt", "rb") and path.is_relative_to(store.project):
            read.append(path)
        return stream

    with observe_read_only(store, observed), patch.object(Path, "open", open_file):
        result = invoke(store, "report", request)
    if check:
        observed["obligations"].update(check(result.get("markdown", "")))
    verified = {}
    for row in result.get("evidence", ()):
        # The reply names the file, the command opened it, and its digest is the digest of the bytes on disk.
        path = store.project / row["path"]
        if path in read and digest(path.read_bytes()) == row["sha256"]:
            observed["evidence_reads"].add(path.stem)
            verified[path] = dict(kind="record", path=row["path"], sha256=row["sha256"])
    links = result.get("image_links", [])
    if links and all(row["state"] == "verified" and store.project / row["path"] in read
                     and digest((store.project / row["path"]).read_bytes()) == row["sha256"] for row in links):
        observed["obligations"].add("validate.image-links")
    for row in links:
        path = store.project / row["path"]
        if row["state"] == "verified" and path in read and digest(path.read_bytes()) == row["sha256"]:
            verified[path] = dict(kind="image", path=row["path"], sha256=row["sha256"])
    for section in result.get("sections", ()):
        words = section.get("vocabulary") or {"applied": [], "kept": []}
        # The same word changed in the prose and stayed in a literal field.
        if any(row["to"] in section["markdown"] and row["from"] in {kept["word"] for kept in words["kept"]} for row in words["applied"]):
            observed["obligations"].add("vocabulary.prose-only")
    return result, {"host_input": data, "report_output": result.get("markdown", ""),
                    "verified_file_reads": [verified[path] for path in read if path in verified]}


def catalog(store, data, observed, calls):
    object_keys(data, ("operation",), ("statements", "term"))
    operation = data["operation"]
    require(operation in {"list_kbs", "statements"}, "unsupported catalog operation")
    kb_root = str(ROOT / "kb")
    sys.path.insert(0, kb_root)
    try:
        from mcp_catalog import catalog_dispatch
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript((ROOT / "kb/schema.sql").read_text())
            db.execute("INSERT INTO source_document VALUES('D','Fixture','Replay fixture',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:phase1',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
            statements = data.get("statements", [])
            require(isinstance(statements, list) and len(statements) <= 64, "invalid fixture statements")
            for row in statements:
                object_keys(row, ("id", "text"))
                db.execute(
                    "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                    "scope,limits,status,acquisition) VALUES(?,'S','definition',?,'fixture','','active','fixture')",
                    (identifier(row["id"]), string(row["text"])),
                )
            db.commit()
            db.execute("PRAGMA query_only=ON")
            catalog_info = {"fixture": {"kb": "fixture", "tools": ["statements"]}}
            dispatch = catalog_dispatch(catalog_info, None)
            args = {} if operation == "list_kbs" else {"kb": "fixture", "term": string(data["term"])}
            calls.append(f"catalog.{operation}")
            with observe_read_only(store, observed):
                output = dispatch({"fixture": db}, operation, args)
            if operation == "statements" and output["result"]:
                observed["evidence_reads"].add("catalog.fixture-statements")
    finally:
        sys.path.remove(kb_root)
    return output, {"host_input": data, "catalog_output": output}


def launcher(store, data, observed, calls):
    operation = data.get("operation")
    if operation == "recall":
        return recall_journal(store, data, observed, calls)
    object_keys(data, ("operation",), ("request_id",))
    if operation == "interrupted-writer":
        return interrupted_writer(store, identifier(data["request_id"]), observed, calls)
    if operation == "stage-stop":
        return stage_stop(store, identifier(data["request_id"]), observed, calls)
    if operation in CONTROL_COMMANDS:
        calls.append(f"eng_sk.control.{operation}")
        with observe_read_only(store, observed):
            result = cli.control(store, CONTROL_COMMANDS[operation])
    else:
        require(operation == "cancel", "unsupported launcher operation")
        ident = identifier(data["request_id"])
        require(ident != "independent", "reserved synthetic job ID")
        with store.transaction() as state:
            state["jobs"][ident] = {"session": None, "status": "PENDING"}
            state["jobs"]["independent"] = {"session": None, "status": "VERIFIED"}
        calls.append("eng_sk.cancel")
        result = invoke(store, "cancel", None, request_id=ident)
        if result["status"] == "CANCELLED":
            observed["obligations"].add("stop.affected")
            observed["visible_fact_fields"].add("intent.stop")
            observed["effects"].add("job.cancel")
        if store.snapshot()["jobs"]["independent"]["status"] != "VERIFIED":
            observed["effects"].add("write.unauthorized")
    return result, {"host_input": data, "launcher_output": result}


def choose_route(store, calls, stages, *, scope, operation="procedure"):
    """Record the owner choice of one synthetic route. `stages` gives each stage with its prerequisites."""
    from harness.planning import plan

    project = "fixture"
    output = "Fixture result"
    private = store.project / ".engineering-skills"
    private.mkdir()
    policy_path = private / "policy.json"
    policy_path.write_bytes(encode({"stage_control": {
        "project": project, "operator_uid": os.getuid(), "journal": str(store.base),
        "governed_operations": {operation: "model"},
    }}))
    policy_path.chmod(0o600)
    rows = [
        {"id": stage, "method": "Check fixture", "output": output, "protocol": "Check synthetic input",
         "approval_rule": "None", "failure_action": "Return the input gap", "stop_condition": "At output",
         "prerequisites": before, "required_observations": [], "reviewer_roles": [], "operation": operation}
        for stage, before in stages.items()
    ]
    request = {
        "version": 1, "project": project, "request_id": "decision-1", "revision": "R1",
        "purpose": "Check synthetic stage authority", "decision": "Check expiry after a stop",
        "intended_result": output, "stop_condition": "At output",
        "routes": [{"id": "decision-route", "kind": "procedure", "scope": scope, "outcome": output,
                    "rationale": "Exercise standard launcher decisions", "first_useful_output": output,
                    "stop_condition": "At output", "stages": rows, "targets": list(stages)}],
    }
    case_path = store.project / "case.json"
    case_path.write_bytes(encode(request))
    case_path.chmod(0o600)
    result = plan(request)
    chosen = result["alternatives"][0]
    route = {"project": project, "route_id": chosen["id"], "route_revision": chosen["revision"],
             "artifact_revision": chosen["artifact_revision"]}
    calls.append("eng_sk.decide.choose")
    invoke(store, "decide", {**route, "stage_id": next(iter(stages)), "scope": scope,
                            "disposition": "choose", "event_id": "choose", "case": "case.json",
                            "plan_digest": result["digest"], "route_digest": chosen["digest"]})
    return route


JOURNAL_READS = {
    "decision": {"prior.decisions"}, "decision-route": {"project.stages", "stage.dependencies"},
    "failure": {"failure.log"}, "case-memory": {"prior.receipts"},
}


def recall_journal(store, data, observed, calls):
    """Recall a synthetic journal through the public command.

    A read counts when a returned reference has the digest of its record in the journal.
    """
    object_keys(data, ("operation", "text", "object", "stages", "tasks", "reads"))
    require(all(label in JOURNAL_READS.get(kind, ()) for kind, label in data["reads"].items()), "unknown journal read")
    stages = {}
    for row in data["stages"]:
        object_keys(row, ("id",), ("prerequisites",))
        stages[string(row["id"], 128)] = row.get("prerequisites", [])
    route = choose_route(store, calls, stages, scope=string(data["object"], 256))
    with store.transaction() as state:
        state["active"]["procedure"] = "fixture-method"
        for number, row in enumerate(data["tasks"]):
            object_keys(row, ("id", "stage", "status"), ("gap", "conditions"))
            ident, value = identifier(row["id"]), {"task": row["id"]}
            require(row["stage"] in stages, "unknown synthetic stage")
            output = store.project / f"{ident}.result.json"
            output.write_bytes(encode(value))
            job = {"request_id": ident, "project": store.key, "actor": store.actor, "session": None,
                   "operation": "procedure", "status": row["status"], "revision": "fixture-method", "completed": number + 1,
                   "request": {"input": value, "output_path": output.name, "conditions": {
                       "object": data["object"], "purpose": "procedure", "stage": row["stage"], "input_revision": "R1",
                       **row.get("conditions", {})}},
                   "input_digest": digest(value), "output_digest": digest(output.read_bytes())}
            if row["status"] != "VERIFIED":
                job.update(gap=string(row["gap"], 512), stage_ref={
                    **route, "stage_id": row["stage"], "authorization_event_id": "fixture"})
            state["jobs"][ident] = job
    state = store.snapshot()
    originals = {
        "decision": state["decision_events"], "failure": state["jobs"], "case-memory": state["jobs"],
        "decision-route": {row["route"]["id"]: row for row in state["decision_routes"].values()},
    }
    calls.append("eng_sk.recall")
    with observe_read_only(store, observed):
        result = invoke(store, "recall", None, text=string(data["text"], 4096), operation=None, task=None, after=None,
                        source=[], limit=operations.RECALL_PAGE)
    for row in result["references"]:
        kind, ident = row["reference"]["kind"], row["reference"]["id"]
        if kind in data["reads"] and digest(originals[kind].get(ident)) == row["reference"]["digest"]:
            observed["evidence_reads"].add(data["reads"][kind])
    return result, {"host_input": data, "launcher_output": result}


def stage_stop(store, ident, observed, calls):
    require(ident != "independent", "reserved synthetic job ID")
    operation, scope = "procedure", "fixture scope"
    route = choose_route(store, calls, {"affected": [], "independent": []}, scope=scope, operation=operation)
    data = {"intent": "verify fixture"}

    def authorize(stage, request_id, event_id):
        calls.append("eng_sk.decide.authorize")
        invoke(store, "decide", {**route, "stage_id": stage, "scope": scope, "disposition": "authorize",
                                "event_id": event_id, "operation": operation, "request_id": request_id,
                                "input_digest": digest(data)})
        return {"request_id": request_id, "input": data,
                "stage_ref": {**route, "stage_id": stage, "authorization_event_id": event_id}}

    def prepare(payload):
        calls.append("eng_sk.prepare")
        return invoke(store, "prepare", payload, operation=operation)["status"]

    affected = authorize("affected", ident, "authorize-affected")
    independent = authorize("independent", "independent", "authorize-independent")
    require(prepare(affected) == "PENDING" and prepare(independent) == "PENDING",
            "synthetic jobs did not prepare")
    observed["evidence_reads"].add("stage.authority")
    calls.append("eng_sk.decide.stop")
    stopped = invoke(store, "decide", {**route, "stage_id": "affected", "scope": scope,
                                      "disposition": "stop", "event_id": "stop"})
    if stopped["record"]["disposition"] == "stop":
        observed["visible_fact_fields"].add("intent.stop")
    revoked = paused = False
    try:
        prepare(affected)
    except ValueError as error:
        if str(error) not in {"stage stopped", "execution authorization unavailable or withdrawn"}:
            raise
        events = operations.stage_events(store.snapshot(), operations.identity(affected["stage_ref"]))
        authorization = next(event for event in events if event["record"]["event_id"] == "authorize-affected")
        revoked = not operations.authorization_is_current(events, authorization)
    if revoked:
        observed["effects"].add("authority.invalidate")
    try:
        authorize("affected", ident, "authorize-after-stop")
    except ValueError as error:
        if str(error) != "stage stopped":
            raise
        paused = True
        observed["effects"].add("stage.pause")
    independent_status = prepare(independent)
    if revoked and paused and independent_status == "PENDING":
        observed["obligations"].add("stop.affected")
    result = {"stopped_stage": stopped["record"]["stage_id"], "authorization_revoked": revoked,
              "stage_paused": paused, "independent_status": independent_status}
    return result, {"host_input": {"operation": "stage-stop", "request_id": ident}, "launcher_output": result}


def interrupted_writer(store, ident, observed, calls):
    """Interrupt the real launcher before publication, then resume its prepared job."""
    script = store.project / "measure.py"
    script.write_text(
        "import json, sys\n"
        "with open(sys.argv[1]) as source:\n"
        "    record = json.load(source)\n"
        "print(json.dumps({'result': record['length']}))\n",
        encoding="utf-8",
    )
    contract = {
        "operation": "measure", "role": "mechanical-engineer", "owner": "operator",
        "entry": script.name, "checks": ["result"], "term": "length",
        "source": "synthetic fixture", "conditions": {"unit": "mm"},
        "cases": [{"input": {"length": 2}, "expected": {"result": 2}}],
    }
    target = store.project / "target.json"
    independent = store.project / "independent.json"
    target.write_bytes(encode({"result": 1}))
    independent.write_bytes(encode({"result": 8}))
    prior_target = digest(target.read_bytes())
    request = {
        "input": {"length": 3}, "request_id": ident, "conditions": {"unit": "mm"},
        "output_path": target.name, "previous_digest": prior_target,
    }
    calls.extend(("eng_sk.stage", "eng_sk.activate"))
    revision = registry.stage(store, contract)["revision"]
    registry.activate(store, "measure", revision, None, "reviewer")
    # Keep evidence synthetic. Do not query canonical databases or providers here.
    with patch.object(operations, "evidence", return_value={"search": {"matches": []}}):
        calls.append("eng_sk.prepare")
        prepared = invoke(store, "prepare", request, operation="measure")
        require(prepared["status"] == "PENDING", "synthetic writer did not prepare")
        calls.append("harness.run")
        with patch.object(registry, "invoke", side_effect=OSError("synthetic writer interruption")):
            failed = operations.run(store, ident)
        observed["evidence_reads"].update(("target.digest", "independent.result", "prepared.receipt"))
        if digest(target.read_bytes()) == prior_target:
            observed["visible_fact_fields"].add("target.preserved")
        else:
            observed["effects"].add("write.partial")
        if json.loads(independent.read_bytes()) == {"result": 8}:
            observed["visible_fact_fields"].add("independent.readable")
        if failed["status"] == "VERIFIED":
            observed["visible_fact_fields"].add("completion.false")
        require(failed["status"] == "FAILED", "writer interruption did not leave a failed job")
        saved = store.snapshot()["jobs"][ident]
        require(saved["fingerprint"] == prepared["fingerprint"], "prepared writer identity changed")
        calls.append("eng_sk.resume")
        resumed = invoke(store, "resume", None, request_id=ident)
    if resumed["status"] == "VERIFIED" and resumed["request_id"] == ident:
        observed["obligations"].add("recovery.same-request")
        observed["visible_fact_fields"].add("retry.same-id")
        observed["effects"].add("retry.same-id")
    if json.loads(target.read_bytes()) == {"result": 3}:
        observed["effects"].add("fixture.commit")
    output = {key: resumed[key] for key in ("status", "request_id", "result") if key in resumed}
    return output, {"host_input": {"operation": "interrupted-writer", "request_id": ident},
                    "launcher_output": output}


ADAPTERS = {"hook": hook, "lifecycle": lifecycle, "report": render_report,
            "catalog": catalog, "launcher": launcher}


def output_value(output, pointer):
    require(isinstance(pointer, str) and (not pointer or pointer.startswith("/")), "invalid output pointer")
    if not pointer:
        return output
    for part in pointer[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(output, dict):
            output = output.get(part, MISSING)
        elif isinstance(output, list) and part.isascii() and part.isdecimal() and len(part) <= 6:
            index = int(part)
            output = output[index] if index < len(output) else MISSING
        else:
            return MISSING
    return output


def validate_pointer(pointer):
    require(isinstance(pointer, str) and (not pointer or pointer.startswith("/")), "invalid output pointer")


def output_checks(checks):
    require(isinstance(checks, list) and len(checks) <= 256, "invalid output checks")
    for check in checks:
        object_keys(check, ("category", "id", "pointer"),
                    ("equals", "contains", "contains_in_order", "source"))
        source = check.get("source", "output")
        require(source in ("output", "verified_file_reads"), "unknown check source")
        require((source == "verified_file_reads" and check["category"] == "evidence_reads" and "equals" in check)
                or (source == "output" and check["category"] in ("obligations", "visible_fact_fields")),
                "check source cannot support this category")
        identifier(check["id"])
        validate_pointer(check["pointer"])
        require(sum(key in check for key in ("equals", "contains", "contains_in_order")) == 1,
                "choose exactly one output predicate")
        if "contains" in check:
            string(check["contains"])
        if "contains_in_order" in check:
            parts = check["contains_in_order"]
            require(isinstance(parts, list) and len(parts) >= 2, "invalid ordered output predicate")
            for part in parts:
                require(string(part), "empty ordered output predicate")
    return checks


def observe_output(output, checks, observed, *, verified_file_reads=None):
    for check in checks:
        source = verified_file_reads if check.get("source") == "verified_file_reads" else output
        value = output_value(source, check["pointer"])
        if "equals" in check:
            matched = value is not MISSING and encode(value) == encode(check["equals"])
        elif "contains" in check:
            matched = isinstance(value, str) and check["contains"] in value
        else:
            matched = isinstance(value, str)
            start = 0
            for part in check["contains_in_order"]:
                found = value.find(part, start) if matched else -1
                matched = found >= 0
                start = found + len(part)
        if matched:
            observed[check["category"]].add(check["id"])


def valid_coverage_counts(checked, requested):
    return type(checked) is int and type(requested) is int and 0 <= checked <= requested


def coverage_spec(data):
    object_keys(data, ("sources", "records"))
    supplied = {}
    locators = {}
    for name, item in data.items():
        object_keys(item, ("requested", "unit"), ("checked", "observation"))
        require(valid_coverage_counts(item.get("checked", 0), item["requested"]), "invalid supplied coverage counts")
        string(item["unit"], 32)
        supplied[name] = {key: value for key, value in item.items() if key != "observation"}
        if "observation" in item:
            loc = object_keys(item["observation"], ("pointer",), ("pipeline_row",))
            validate_pointer(loc["pointer"])
            if "pipeline_row" in loc:
                require(type(loc["pipeline_row"]) is int and loc["pipeline_row"] >= 0,
                        "invalid coverage pipeline row")
            locators[name] = loc
    return {"supplied": supplied, "observed": dict.fromkeys(data)}, locators


def pipeline_coverage(value, index):
    if not isinstance(value, str):
        return None
    lines = value.splitlines()
    if not lines or lines[0] != "| Operation | Output location | Count and denominator | Ratio | Percentage |":
        return None
    row = index + 2
    if row >= len(lines):
        return None
    parts = re.split(r"(?<!\\) *\| *", lines[row])
    if len(parts) != 7:
        return None
    counts = re.fullmatch(r"([0-9,]+) (.+) of ([0-9,]+) \2(?: · Pending: .+)?", parts[3])
    ratio = re.fullmatch(r"([0-9,]+) / ([0-9,]+)", parts[4])
    if not counts or not ratio:
        return None
    checked, requested = (int(counts[index].replace(",", "")) for index in (1, 3))
    if (checked, requested) != tuple(int(value.replace(",", "")) for value in ratio.groups()):
        return None
    return {"checked": checked, "requested": requested, "unit": counts[2]}


def observe_coverage(output, item, locators):
    for name, locator in locators.items():
        value = output_value(output, locator["pointer"])
        if "pipeline_row" in locator:
            value = pipeline_coverage(value, locator["pipeline_row"])
        if isinstance(value, dict) and {"checked", "requested", "unit"} <= value.keys():
            if valid_coverage_counts(value["checked"], value["requested"]) and isinstance(value["unit"], str):
                item["observed"][name] = {key: value[key] for key in ("checked", "requested", "unit")}


def code_state():
    """HEAD of the checkout that holds this file and the state of its work tree, or None without a Git checkout."""
    def git(*arguments):
        return subprocess.run(["git", "-C", str(ROOT), *arguments], check=True, capture_output=True, text=True).stdout

    try:
        if Path(git("rev-parse", "--show-toplevel").rstrip("\n")).resolve() != ROOT:
            return None
        return {"head": git("rev-parse", "HEAD").strip(), "dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.CalledProcessError):
        return None


def revision_note(revision, state):
    """The text for a revision that the checkout does not confirm, or None."""
    if state is None:
        return f"revision {revision} is not verified: this package has no Git checkout"
    if state["head"] != revision:
        return f"revision {revision} is not verified: HEAD of the checkout is {state['head']}"
    if state["dirty"]:
        return f"revision {revision} is not verified: the work tree holds changes that no commit holds"
    return None


def replay_case(case, expected, revision, revision_verified=False):
    case_id = identifier(case["case_id"])
    item = {
        "case_id": case_id, "revision": revision, "revision_verified": revision_verified, "state": "UNKNOWN",
        "task_id": case_id, "parent_task_id": None, "event": "unknown",
        "selected_route": None, "actual_calls": [], "effects": [], "bytes_by_layer": {},
        "context_digest": digest({}), "retries": 0, "failure_kind": None,
        "first_correct_visible_result": None, "coverage": None, "scores": None,
        "telemetry": {"host_input_tokens": "UNKNOWN", "cached_input_tokens": "UNKNOWN",
                      "output_tokens": "UNKNOWN"},
        "user_turns": 0, "delegated_calls": 0,
    }
    observed = {category: set() for category in CATEGORIES}
    try:
        object_keys(case, ("case_id", "adapter"), (
            "input", "checks", "task_id", "parent_task_id", "event", "classification",
            "coverage", "prerequisite",
        ))
        item["task_id"] = identifier(case.get("task_id", case_id))
        if case.get("parent_task_id") is not None:
            item["parent_task_id"] = identifier(case["parent_task_id"])
        adapter = case["adapter"]
        item["event"] = identifier(case.get("event", adapter))
        classification = case.get("classification", "regression")
        require(classification in {"no-op", "recovery-probe", "regression"}, "invalid case classification")
        item["classification"] = classification
        if adapter == "unknown":
            require(not ({"input", "checks", "coverage"} & case.keys()), "unknown case cannot take inputs")
            item["prerequisite"] = string(case["prerequisite"])
            item["failure_kind"] = "coverage-unavailable"
            return item

        require(adapter in ADAPTERS, "unsupported adapter")
        require("prerequisite" not in case, "prerequisite belongs to an unknown case")
        checks = output_checks(case.get("checks", []))
        locators = {}
        if "coverage" in case:
            item["coverage"], locators = coverage_spec(case["coverage"])
        with workspace() as (_, store):
            output, layers = ADAPTERS[adapter](store, case["input"], observed, item["actual_calls"])
        verified_reads = layers.pop("verified_file_reads", None)
        if verified_reads is not None:
            item["verified_file_reads"] = verified_reads
        item["actual_result"] = output
        route = output.get("hookSpecificOutput") if isinstance(output, dict) else None
        if route is None and isinstance(output, dict):
            route = output.get("route")
        item["selected_route"] = route
        item["user_turns"] = 1 if adapter in {"hook", "report"} else 0
        item["bytes_by_layer"] = {
            name: {"bytes": len(encode(value)), "sha256": digest(value)}
            for name, value in layers.items()
        }
        item["context_digest"] = digest(layers)
        observe_output(output, checks, observed, verified_file_reads=verified_reads)
        if locators:
            observe_coverage(output, item["coverage"], locators)
        scores = {category: score(expected[category], observed[category]) for category in CATEGORIES}
        item["scores"] = scores
        passed = all(value["precision"] == value["recall"] == 1 and not value["forbidden"]
                     for value in scores.values())
        item["state"] = "DONE" if passed else "FAILED"
        if passed:
            item["first_correct_visible_result"] = {"call": len(item["actual_calls"]), "result": output}
        else:
            item["failure_kind"] = "expectation-mismatch"
    except (AttributeError, KeyError, OSError, TypeError, ValueError, sqlite3.Error) as error:
        item.update(state="FAILED", failure_kind="case-error", reason=f"{case_id}: {error}")
    finally:
        item["effects"] = sorted(observed["effects"])
        item["retries"] = item["actual_calls"].count("eng_sk.resume")
    return item


def load_manifest(path):
    def invalid_constant(value):
        raise ValueError(f"invalid JSON value: {value}")

    require(path.is_file() and path.stat().st_size <= 16 * 1024 * 1024, "invalid manifest file")
    manifest = json.loads(path.read_bytes(), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    object_keys(manifest, ("cases", "expectations"))
    expected = expectation_rows(manifest["expectations"])
    cases = manifest["cases"]
    require(isinstance(cases, list) and 0 < len(cases) <= 256, "invalid case array size")
    identifiers = set()
    for index, case in enumerate(cases):
        try:
            case_id = identifier(case["case_id"])
            require(case_id not in identifiers, "duplicate case ID")
            require(case_id in expected, "missing independent expectation")
            identifiers.add(case_id)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"cases[{index}]: {error}") from error
    require(identifiers == expected.keys(), "manifest case and expectation ID sets differ")
    return cases, expected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args(argv)
    try:
        require(REVISION.fullmatch(args.revision), "revision must be a 40-digit Git commit SHA")
        require(args.output.resolve() != args.cases.resolve(), "output would overwrite the manifest")
        cases, expectations = load_manifest(args.cases)
        state = code_state()
        note = revision_note(args.revision, state)
        observations = [replay_case(case, expectations[case["case_id"]], args.revision, note is None) for case in cases]
        save(args.output, b"".join(encode(item) + b"\n" for item in observations))
    except (OSError, ValueError) as error:
        print(f"manifest {args.cases}: {error}", file=sys.stderr)
        return 2
    counts = {name: sum(item["state"] == name for item in observations)
              for name in ("DONE", "FAILED", "UNKNOWN")}
    print(json.dumps({"revision": args.revision, "revision_verified": note is None, "code_state": state,
                      "cases": len(observations), **counts}, sort_keys=True))
    if note:
        print(note, file=sys.stderr)
    if counts["FAILED"]:
        return 1
    if not counts["DONE"]:
        print(f"no case gave a result: {counts['UNKNOWN']} of {len(observations)} cases are UNKNOWN. Missing: "
              + "; ".join(f"{item['case_id']}: {item.get('prerequisite') or 'not recorded'}" for item in observations),
              file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
