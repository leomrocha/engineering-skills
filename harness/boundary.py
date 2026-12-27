"""Observe transport work without retaining request or reply text."""
from contextvars import ContextVar
from datetime import datetime, timezone
import secrets
import sys
import time

_active = ContextVar("transport_request", default=None)


def read_input(stream):
    text = stream.read()
    span = _active.get()
    if span is not None:
        span.received(text)
    return text


def _bytes(text):
    return len(text if isinstance(text, bytes) else text.encode("utf-8", "surrogatepass"))


class Boundary:
    def __init__(self, store, channel, operation=None, incoming=None):
        self.store, self.channel, self.operation = store, channel, operation
        self.started = datetime.now(timezone.utc).isoformat()
        self.clock = time.monotonic_ns()
        self.cpu = time.thread_time_ns()
        self.identifier = secrets.token_hex(16)
        self.metrics = {}
        self.producer = operation or channel
        self.scope = dict(measurement="transport", channel=channel, operation=operation)
        try:
            from . import incidents
            if incidents.enabled(store):
                self.record("STARTED")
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
            outcome = "FAILED" if failed else "RETURNED"
            if failed and not observed and self.operation != "capture":
                try:
                    from .failure_observation import observe
                    observe(self.store, self.channel, outcome, source_event_id=self.identifier,
                            operation=self.operation, host_session=self.store.session)
                except Exception as error:
                    print("failure observation gap:", type(error).__name__, file=sys.stderr)
            self.record(outcome, request_id)
        except Exception as error:
            print("boundary capture gap:", type(error).__name__, file=sys.stderr)

    def record(self, outcome, request_id=None):
        from .wave_events import capture
        start = outcome == "STARTED"
        receipt = capture(
            self.store.project, self.channel, event_id=self.identifier + ("-start" if start else ""),
            attempt_id=self.identifier, producer=self.producer, caller=self.operation,
            request_id=request_id, thread=self.store.session, started_at=self.started,
            ended_at=None if start else datetime.now(timezone.utc).isoformat(), outcome=outcome,
            scope=self.scope, metrics=self.metrics)
        if receipt.get("status") != "RECORDED" or receipt.get("capture_errors"):
            print("boundary capture gap:", self.channel, file=sys.stderr)
