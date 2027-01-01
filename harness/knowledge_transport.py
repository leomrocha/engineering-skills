"""One bounded local MCP reader and a permission-checked direct fallback."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import selectors
import subprocess
import time

from . import components, policy
from .state import binding_damage, digest

MAX_REQUEST = 128 * 1024
MAX_REPLY = 4 * 1024 * 1024
STOP_CHECK_SECONDS = 0.5
READS = frozenset({
    "list_kbs", "search_kbs", "get", "source", "fact_record", "passage_source",
    "statement_source", "media_record", "discovery_record", "private_record_exact",
    "meanings", "discover", "select", "evaluate", "find_rules", "consult_case",
    "answer_goal", "impact",
})


class TransportUnavailable(OSError):
    """The local service did not deliver this read."""


def permission(store):
    state = store.snapshot()
    current = policy.resolve(store, state)
    if not (current["harness"] and "local" in current["locations"]
            and components.effective(store, state, "skills", components.KNOWLEDGE_SEARCH)):
        raise ValueError("local knowledge access unavailable")
    restrictions = {key: value for key, value in current.items() if key not in {"generation", "revision"}}
    return digest([store.actor, store.key, store.session, restrictions])


class ProjectMCP:
    def __init__(self, process, deadline):
        self.process, self.deadline = process, deadline
        self.buffer = b""
        self.turn = 0

    def _ready(self, pipe, operation):
        with selectors.DefaultSelector() as selector:
            selector.register(pipe, operation)
            while (remaining := self.deadline() - time.monotonic()) > 0:
                if selector.select(min(remaining, STOP_CHECK_SECONDS)):    # A stop order moves the deadline.
                    return
            raise TransportUnavailable("local MCP time budget exhausted")

    def exchange(self, method, params=None, *, notification=False):
        self.turn += 1
        request = dict(jsonrpc="2.0", method=method)
        if params is not None:
            request["params"] = params
        if not notification:
            request["id"] = self.turn
        raw = json.dumps(request, ensure_ascii=False, allow_nan=False).encode() + b"\n"
        if len(raw) > MAX_REQUEST:
            raise ValueError("local MCP request exceeds the byte limit")
        while raw:
            self._ready(self.process.stdin, selectors.EVENT_WRITE)
            written = os.write(self.process.stdin.fileno(), raw[:4096])
            raw = raw[written:]
        if notification:
            return None
        while b"\n" not in self.buffer:
            self._ready(self.process.stdout, selectors.EVENT_READ)
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise TransportUnavailable("local MCP closed before its reply")
            self.buffer += chunk
            if len(self.buffer) > MAX_REPLY:
                raise TransportUnavailable("local MCP reply exceeds the byte limit")
        line, _, self.buffer = self.buffer.partition(b"\n")
        try:
            reply = json.loads(line)
            if reply.get("id") != self.turn or not isinstance(reply.get("result"), dict):
                raise ValueError()
        except (UnicodeError, ValueError, AttributeError) as error:
            raise TransportUnavailable("local MCP returned an invalid response") from error
        return reply["result"], len(line)

    def start(self):
        self.exchange("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                         clientInfo=dict(name="engineering-evidence")))
        self.exchange("notifications/initialized", notification=True)

    def call(self, operation, args):
        value, wire_bytes = self.exchange("tools/call", dict(name=operation, arguments=args))
        if value.get("isError"):
            data = value.get("structuredContent", {}).get("result", {})
            message = data.get("reason") or next((item["text"] for item in value.get("content", [])
                                                  if item.get("type") == "text"), "local MCP refused the read")
            if "unknown argument" in message and any(key in args for key in ("operation_version", "deterministic")):
                raise TransportUnavailable("installed local MCP lacks the requested read version")
            raise ValueError(message)
        structured = value.get("structuredContent", {})
        if "result" not in structured:
            raise TransportUnavailable("local MCP did not return a structured result")
        result = structured["result"]
        version = args.get("operation_version")
        if version and (not isinstance(result, dict) or result.get("operation_version") != version
                        or result.get("encoding") != "json"):
            raise TransportUnavailable("installed local MCP returned a different read version")
        texts = [item["text"] for item in value.get("content", ()) if item.get("type") == "text"]
        try:
            if not texts or json.loads(texts[0]) != result:
                raise ValueError()
        except (ValueError, KeyError, TypeError) as error:
            raise TransportUnavailable("local MCP result representations disagree") from error
        return result, wire_bytes


@contextmanager
def _open_project_mcp(store, remaining):
    """Open the verified project package service. The host bridge may use a different session."""
    binding = store.project / ".engineering-skills" / "binding.json"
    code = Path(__file__).resolve().parents[1]
    process = None
    opened = None
    reason = "project has no verified installed MCP binding"
    try:
        if damage := binding_damage(binding):
            reason = damage
        elif binding.is_file() and binding.resolve() == binding:
            if not components.effective(store, store.snapshot(), "mcp", components.KNOWLEDGE):
                reason = "project MCP disabled by current controls"
            elif remaining() > 0:
                from installers.native.launch import arguments
                from . import local_models

                raw_binding = binding.read_bytes()
                if local_models.settings()["classifier"]:
                    manifest = json.loads(raw_binding)
                    actual_pin = manifest.get("code_sha256", {}).get("kb/mcp_catalog.py")
                    expected_pin = digest((code / "kb/mcp_catalog.py").read_bytes())
                    if actual_pin != expected_pin:
                        raise TransportUnavailable("installed reader lacks a verified no-start classifier path")
                chosen = digest(raw_binding)
                extra = ["--session", store.session] if store.session else []
                command = arguments("mcp", extra, store.project, chosen)
                if Path(command[2]).parent != binding.parent or not code.is_dir():
                    raise ValueError("unauthorized project MCP binding")
                env = {key: value for key, value in os.environ.items()
                       if key not in {"ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"}}
                env["ENGINEERING_SKILLS_EVIDENCE_READ"] = "1"
                process = subprocess.Popen(command, cwd=store.project, env=env, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                service = ProjectMCP(process, lambda: time.monotonic() + remaining())
                service.start()
                opened = service.call
                reason = None
    except (OSError, ValueError, ImportError) as error:
        reason = "local MCP start unavailable"
        if isinstance(error, TransportUnavailable):
            reason = str(error)
    try:
        yield opened, reason
    finally:
        if process is not None:
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            if process.stdout:
                process.stdout.close()



_RUN_READER = ContextVar("dreamon_run_reader", default=None)


@contextmanager
def run_reader():
    """Keep one permitted project reader for one DreamOn execution."""
    state = {"context": None, "key": None, "remaining": None}
    token = _RUN_READER.set(state)
    try:
        yield
    finally:
        try:
            if state["context"] is not None:
                state["context"].__exit__(None, None, None)
        finally:
            _RUN_READER.reset(token)


@contextmanager
def project_mcp(store, remaining):
    state = _RUN_READER.get()
    if state is None:
        with _open_project_mcp(store, remaining) as opened:
            yield opened
        return
    binding = store.project / ".engineering-skills" / "binding.json"
    try:
        from . import local_models
        classifier = local_models.settings()["classifier"]
        code_pin = digest((Path(__file__).resolve().parents[1] / "kb/mcp_catalog.py").read_bytes()) if classifier else None
        key = (str(store.project), str(store.base), store.session, permission(store), classifier, code_pin,
               components.effective(store, store.snapshot(), "mcp", components.KNOWLEDGE),
               binding_damage(binding), digest(binding.read_bytes()))
    except (OSError, ValueError):
        key = None
    if key is None or key != state["key"]:
        if state["context"] is not None:
            state["context"].__exit__(None, None, None)
        state.update(context=None, key=None)
        if key is not None and key[-3] and not key[-2]:
            state["remaining"] = remaining
            context = _open_project_mcp(store, lambda: state["remaining"]())
            opened = context.__enter__()
            if opened[0] is not None:
                def call(operation, args):
                    try:
                        return opened[0](operation, args)
                    except OSError:
                        state.update(context=None, key=None)
                        context.__exit__(None, None, None)
                        raise
                state.update(context=context, key=key, opened=(call, opened[1]))
            else:
                context.__exit__(None, None, None)
                yield opened
                return
        else:
            with _open_project_mcp(store, remaining) as opened:
                yield opened
            return
    state["remaining"] = remaining
    yield state["opened"]

def source_revisions(value):
    rows = value.get("aliases", value.get("sources", [])) if isinstance(value, dict) else []
    return {row["kb"]: row["revision"] for row in rows
            if isinstance(row, dict) and row.get("kb") and row.get("revision")}


def narrowed(operation, args):
    if operation not in READS or not isinstance(args, dict):
        raise ValueError("operation is outside the scoped knowledge read contract")
    if operation == "search_kbs" and (args.get("access", "local") != "local"
                                     or args.get("public_query") or args.get("dbpedia_resource")):
        raise ValueError("scoped knowledge search requires local access")
    return args


def version_read(direct, operation, args):
    from kb import knowledge_contract

    given, versioned = knowledge_contract.start(operation, narrowed(operation, args))
    if knowledge_contract.vocabulary_request(operation, given, versioned) is not None:
        raise ValueError("bundled definitions must use the scoped vocabulary reader")
    return knowledge_contract.finish(operation, direct(operation, given), versioned)


class ScopedReader:
    def __init__(self, store, direct, primary=None, reason=None, *, exact_current=None):
        self.store, self.direct, self.primary = store, direct, primary
        self.policy_revision = permission(store)
        self.receipts, self.revisions, self.exact = [], {}, {}
        self.initial_reason, self.exact_current = reason, exact_current

    @property
    def backend(self):
        return "project-mcp" if self.primary is not None else "direct-local"

    def __call__(self, operation, args, *, backend=None):
        from kb.knowledge_contract import EXACT_RECORDS

        narrowed(operation, args)
        if permission(self.store) != self.policy_revision:
            raise ValueError("local knowledge access changed")
        pin = args.get("source_revision")
        key = digest([operation, args, self.policy_revision])
        can_reuse = operation in EXACT_RECORDS and isinstance(pin, str) and self.exact_current is not None
        started = time.monotonic()
        if can_reuse and key in self.exact and self.exact_current(args.get("kb"), pin):
            self.receipts.append(dict(operation=operation, backend="reused-exact", source_revision=pin, producer=key,
                                      source_read_calls=0, cache_reuses=1, authorized_supply=True, actual_consumer_use="UNKNOWN"))
            return self.exact[key]
        path, fallback, size = "project-mcp", self.initial_reason, None
        primary = self.primary if backend != "direct-local" else None
        if backend == "project-mcp" and primary is None:
            raise TransportUnavailable("continuation reader unavailable; restart the original query")
        attempted_primary = primary is not None
        try:
            if not attempted_primary:
                raise TransportUnavailable(fallback or "local MCP not reachable")
            result, size = primary(operation, args)
        except OSError as exc:
            fallback = str(exc)
            # A cursor remains with its original reader and query.
            if attempted_primary and any(args.get(name) for name in ("cursor", "snapshot", "offset", "after")):
                raise TransportUnavailable("continuation reader unavailable; restart the original query") from exc
            if permission(self.store) != self.policy_revision:
                raise ValueError("local knowledge access changed") from exc
            aliases = args.get("sources") or args.get("aliases") or ([args["kb"]] if "kb" in args else [])
            pinned = {alias: self.revisions[alias] for alias in aliases if alias in self.revisions}
            if attempted_primary and pinned:
                inventory = self.direct("list_kbs", dict(detail="references", aliases=list(pinned)))
                if any(source_revisions(inventory).get(alias) != revision for alias, revision in pinned.items()):
                    raise TransportUnavailable("fallback catalogue revision differs; preserve evidence and restart") from exc
            path = "direct-local"
            if attempted_primary:
                self.primary = None
                self.initial_reason = fallback
            result = version_read(self.direct, operation, args)
        if permission(self.store) != self.policy_revision:
            raise ValueError("local knowledge access changed during the read")
        if operation in {"list_kbs", "search_kbs"}:
            self.revisions.update(source_revisions(result))
        if can_reuse and isinstance(result, dict) and result.get("source_revision") == pin and result.get("record_sha256"):
            self.exact[key] = result
        receipt = dict(operation=operation, backend=path, elapsed_ms=round((time.monotonic() - started) * 1000, 3),
                       producer=key, source_read_calls=1, cache_reuses=0, authorized_supply=True, actual_consumer_use="UNKNOWN")
        if fallback:
            receipt.update(fallback=fallback, preserved_scope=self.policy_revision)
        if size is not None:
            receipt["wire_bytes"] = size
        if isinstance(result, dict):
            for name in ("page", "coverage", "outcome"):
                if name in result:
                    receipt[name] = result[name]
        self.receipts.append(receipt)
        return result
