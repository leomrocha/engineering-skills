"""Observe transport work without retaining request or reply text."""
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
import sys
import time

_active = ContextVar("transport_request", default=None)


def command_invocation(store, operation):
    """Only the outer CLI operation can claim its host invocation."""
    span = _active.get()
    if span and span.store is store and span.channel == "cli" and span.operation == operation:
        return span.tool_use_id
    return None


def read_input(stream):
    text = stream.read()
    span = _active.get()
    if span is not None:
        span.received(text)
    return text


def _bytes(text):
    return len(text if isinstance(text, bytes) else text.encode("utf-8", "surrogatepass"))



def link_hook_submission(store, submission):
    """Attach the durable incident identity to the current CLI boundary."""
    span = _active.get()
    if (span is not None and span.store is store and span.channel == "hook"
            and isinstance(submission, str) and re.fullmatch(r"[a-f0-9]{32}", submission)):
        span.source = {**(span.source or {}), "submission_event_id": submission}
        return span.identifier
    return None


def process_disk_counters():
    """Return Linux current-process storage counters when the kernel exposes both."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        lines = Path("/proc/self/io").read_text(encoding="ascii").splitlines()
        counters = dict(line.split(":", 1) for line in lines if ":" in line)
        values = tuple(int(counters[key]) for key in ("read_bytes", "write_bytes"))
        return values if all(value >= 0 for value in values) else None
    except (OSError, KeyError, ValueError):
        return None


def process_peak_memory():
    """Return the process-lifetime resident-memory high-water mark in bytes."""
    if not (sys.platform.startswith("linux") or sys.platform == "darwin"):
        return None
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value * (1 if sys.platform == "darwin" else 1024) if type(value) is int and value >= 0 else None
    except (ImportError, OSError, AttributeError, ValueError):
        return None

class Boundary:
    @classmethod
    def mcp_connection(cls, store, service):
        """Share one opaque identity across the messages of a single stdio service."""
        connection = secrets.token_hex(16)
        return lambda line: cls(store, "mcp", service, line, connection=connection)

    def __init__(self, store, channel, operation=None, incoming=None, *, single_process=False, connection=None):
        self.connection = connection
        self.tool_use_id = None
        self.store, self.channel, self.operation = store, channel, operation
        self.started = datetime.now(timezone.utc).isoformat()
        self.clock = time.monotonic_ns()
        self.cpu = time.thread_time_ns()
        self.identifier = secrets.token_hex(16)
        self.metrics = {}
        self.source = None
        self.contract = None
        self.goals = None
        self.single_process = single_process and channel in {"cli", "hook"}
        self.disk_start = None
        self.producer = operation or channel
        self.scope = dict(measurement="transport", channel=channel, operation=operation)
        if self.single_process:
            self.scope.update(memory_scope="process_lifetime_high_water", disk_scope="current_process_boundary_delta")
        try:
            from . import incidents
            if incidents.enabled(store):
                self.record("STARTED")
                if self.single_process:
                    self.disk_start = process_disk_counters()
        except Exception as error:
            print("boundary start gap:", type(error).__name__, file=sys.stderr)
        if incoming is not None:
            self.received(incoming)

    def received(self, text):
        self.metric("request_wire_bytes", _bytes(text), "bytes")

    def metric(self, key, value, unit):
        self.metrics[key] = dict(value=value, unit=unit, source=self.channel)

    def bind(self):
        return _active.set(self)

    def pin_request(self, request_id=None, *, contract=None, binding_state=None):
        """Read the scoped owned request before dispatch. Eligibility supplies no use claim."""
        try:
            from . import incidents
            try:
                setting = incidents.settings(self.store, validate_destination=False)
            except FileNotFoundError:
                if self.store.project.is_dir():
                    return  # Capture is optional on an unconfigured project.
                raise
            if not setting["enabled"]:
                return
            if contract is None:
                from . import interface
                contract = interface.runtime_contract(self.store, binding_state=binding_state)
            self.contract = contract
            if isinstance(request_id, str) and request_id:
                from . import operations
                state = self.store.snapshot()
                job = state.get("jobs", {}).get(request_id)
                goals = operations.eligible_receipt_goals(self.store, state, job)
                self.goals = {goal["goal_id"]: str(goal["revision"]) for goal in goals} or None
                if self.goals:
                    self.source = {**(self.source or {}), "goal_link": "eligible_at_dispatch"}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            print("boundary attribution unavailable:", type(error).__name__, file=sys.stderr)

    def record_protocol(self, method, response_expected, tool=None):
        """Keep only fixed methods and tool names resolved by the service registry."""
        known = ("initialize", "notifications/initialized", "ping", "tools/list", "tools/call")
        self.source = {**(self.source or {}), "method": method if method in known else "unknown",
                       "response_expected": response_expected}
        if isinstance(tool, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+", tool):
            self.source["tool"] = tool

    def record_mcp_failure(self, tool, error, code):
        """Keep fixed error metadata and the registered tool without request or exception text."""
        error_names = {
            "ValueError", "TypeError", "KeyError", "LookupError", "JSONDecodeError",
            "UnicodeDecodeError", "RecursionError", "OverflowError", "FileNotFoundError",
            "PermissionError", "TimeoutError", "OSError", "OperationalError",
            "IntegrityError", "DatabaseError", "CancelledError", "RuntimeError",
        }
        name = type(error).__name__
        metadata = {"error_class": name if name in error_names else "Exception", "error_code": code}
        if isinstance(tool, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+", tool):
            metadata["tool"] = tool
        self.source = {**(self.source or {}), **metadata}

    def finish(self, reply, failed=False, *, token=None, observed=False, request_id=None):
        if token is not None:
            _active.reset(token)
        try:
            from . import incidents
            if not incidents.enabled(self.store):
                return
            if reply is not None:
                self.metric("response_wire_bytes", _bytes(reply), "bytes")
            self.metric("elapsed_seconds", (time.monotonic_ns() - self.clock) / 1e9, "s")
            if self.channel != "mcp":
                self.metric("cpu_seconds", (time.thread_time_ns() - self.cpu) / 1e9, "s")
            if self.single_process:
                memory = process_peak_memory()
                if memory is not None:
                    self.metric("peak_memory_bytes", memory, "bytes")
                disk_end = process_disk_counters() if self.disk_start is not None else None
                if disk_end is not None:
                    for key, start, end in zip(("disk_read_bytes", "disk_write_bytes"), self.disk_start, disk_end):
                        if end >= start:
                            self.metric(key, end - start, "bytes")
            outcome = "FAILED" if failed else "RETURNED"
            if failed and not observed and self.operation != "capture":
                try:
                    from .failure_observation import observe
                    observe(self.store, self.channel, outcome, source_event_id=self.identifier,
                            operation=self.operation, code=(self.source or {}).get("error_class"),
                            host_session=self.store.session, tool_use_id=self.tool_use_id)
                except Exception as error:
                    print("failure observation gap:", type(error).__name__, file=sys.stderr)
            self.record(outcome, request_id)
        except Exception as error:
            print("boundary capture gap:", type(error).__name__, file=sys.stderr)

    def record(self, outcome, request_id=None):
        from .wave_events import capture
        start = outcome == "STARTED"
        source = None if start else self.source
        if self.connection:
            source = dict(source or {}, connection_id=self.connection)
        receipt = capture(
            self.store.project, self.channel, event_id=self.identifier + ("-start" if start else ""),
            attempt_id=self.identifier, producer=self.producer, caller=self.operation,
            request_id=request_id, thread=self.store.session, started_at=self.started,
            ended_at=None if start else datetime.now(timezone.utc).isoformat(), outcome=outcome,
            scope=self.scope, metrics=self.metrics, source=source,
            goals=None if start else self.goals, contract=None if start else self.contract)
        if receipt.get("status") != "RECORDED" or receipt.get("capture_errors"):
            status = "FALLBACK" if receipt.get("status") == "RECORDED" else "UNAVAILABLE"
            errors = [item.get("error_class", "unknown") + ("/" + item["code"] if item.get("code") else "")
                      for item in receipt.get("capture_errors", [])]
            print("boundary capture gap:", self.channel, receipt.get("event_id"), status,
                  ",".join(errors) or "invalid_record", file=sys.stderr)
