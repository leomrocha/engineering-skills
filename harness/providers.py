"""Deployment validation and explicit protocol adapters. No implicit authentication."""

from contextlib import contextmanager
import http.client
import os
import selectors
import signal
import socket
import ipaddress
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit
from .checks import check_warning
from .state import digest, encode, require, text

FIELDS = {
    "providers": {"protocol"},
    "services": {
        "provider",
        "location",
        "endpoint",
        "forwarding",
        "credential_ref",
        "timeout",
        "executable_sha256",
        "trust",
        "available",
    },
    "models": {
        "service",
        "name",
        "revision",
        "tasks",
        "data_classes",
        "modalities",
        "max_input_bytes",
        "max_output_tokens",
        "priority",
        "billing",
        "verified_cost",
        "max_charge",
        "rate_version",
        "context_tokens",
        "hardware",
        "tools",
        "qualification",
    },
}
REQUIRED = {
    "providers": dict(protocol="text"),
    "services": dict(provider="text", location="text", endpoint="text", trust="text"),
    "models": dict(
        service="text",
        name="text",
        revision="text",
        billing="text",
        qualification="text",
        tasks="list of texts",
        data_classes="list of texts",
        modalities="list of texts",
        max_input_bytes="positive integer",
        max_output_tokens="positive integer",
    ),
}
CONDITIONAL = {
    "providers": {},
    "services": dict(
        executable_sha256="SHA-256 of the file, for a provider with the protocol json-command or codex",
        forwarding="false, for the location local",
    ),
    "models": {},
}
CREDENTIAL_NOTICE = (
    "credential_ref has no effect. The launcher reads no credentials. "
    "Service authentication needs an operator-supplied gateway."
)


def validate(state, group, record):
    require(
        not record.keys() - FIELDS[group] - {"id", "enabled"}, "unknown catalogue field"
    )
    types = dict(id="text", **REQUIRED[group])
    absent = [field for field in types if field not in record]
    if group == "services" and "executable_sha256" not in record:
        provider = state["providers"].get(record.get("provider"), {})
        if provider.get("protocol") in ("json-command", "codex"):
            absent.append("executable_sha256")
    require(not absent, "absent required fields: " + " and ".join(absent))
    for field, kind in types.items():
        value = record[field]
        if kind == "text":
            text(value, strict=True)
        elif kind == "positive integer":
            require(type(value) is int and value > 0, f"invalid {field}")
        else:
            require(type(value) is list and value and all(text(x, strict=True) for x in value), f"supply {field}")
    if group == "providers":
        require(
            record["protocol"]
            in ("json-command", "codex", "json-http", "chat-completions"),
            "unsupported provider protocol",
        )
    elif group == "services":
        require(record["provider"] in state["providers"], "unknown provider")
        protocol = state["providers"][record["provider"]]["protocol"]
        location = record["location"]
        require(
            location in ("host", "local", "lan", "external"), "unknown service location"
        )
        endpoint = record["endpoint"]
        require(
            type(record.get("timeout", 60)) is int and record.get("timeout", 60) > 0,
            "invalid timeout",
        )
        if protocol in ("json-command", "codex"):
            require(
                location == ("host" if protocol == "codex" else "local"),
                "wrong executable location",
            )
            path = Path(endpoint)
            require(
                path.is_absolute()
                and path.is_file()
                and digest(path.read_bytes()) == record["executable_sha256"],
                "executable digest mismatch",
            )
        else:
            uri = urlsplit(endpoint)
            require(
                uri.scheme in ("https", "http")
                and uri.hostname
                and uri.username is None
                and not uri.query
                and not uri.fragment
                and location != "host",
                "invalid service URL",
            )
            if location in ("local", "lan"):
                ip = ipaddress.ip_address(uri.hostname)
                require(
                    ip.is_loopback
                    if location == "local"
                    else ip.is_private and not ip.is_loopback,
                    "address outside service boundary",
                )
            require(
                location == "local" or uri.scheme == "https",
                "use HTTPS for non-local traffic",
            )
        require(
            location != "local" or record.get("forwarding") is False,
            "local service must attest that forwarding is off",
        )
    else:
        require(record["service"] in state["services"], "unknown service")
        for key in ("priority", "verified_cost", "max_charge"):
            if record.get(key) is not None:
                require(type(record[key]) is int and record[key] >= 0, f"invalid {key}")
        for other in state[group].values():
            # TODO: the code after this check must handle the missing value
            check_warning(
                other["id"] == record["id"]
                or any(other[k] != record[k] for k in ("service", "name", "revision")),
                "duplicate deployment",
            )


def dependents(state, group, key):
    """The IDs of the services of a provider, or of the models of a service."""
    child, field = {"providers": ("services", "provider"), "services": ("models", "service")}.get(group, (None, None))
    return [ident for ident, row in state[child].items() if row.get(field) == key] if child else []


def shown(entries):
    """The entries for a reply. A field without an effect gets a notice."""
    return {
        key: dict(row, notice=CREDENTIAL_NOTICE) if "credential_ref" in row else row
        for key, row in entries.items()
    }


def catalogue(state, group, action, key, record=None):
    entries = state[group]
    if action in ("add", "update") and record is None:
        return dict(
            form=sorted(FIELDS[group] - {"credential_ref"} | {"id"}),
            required=["id", *REQUIRED[group]],
            types=dict(id="text", **REQUIRED[group]),
            conditional=CONDITIONAL[group],
        )
    if action == "add":
        require("enabled" not in record, "registrations start disabled")
        validate(state, group, record)
        require(record["id"] not in entries, "existing registration")
        entries[record["id"]] = dict(record, enabled=False)
    if action in ("update", "remove"):
        require(key in entries, "unknown registration ID")
    if action == "update":
        require("enabled" not in record, "a changed registration starts disabled")
        require(record.get("id", key) == key, "the ID of a registration does not change")
        changed = {
            field: value for field, value in (entries[key] | record).items()
            if value is not None or field not in record
        }
        changed["enabled"] = False
        validate(state, group, changed)
        entries[key] = changed
    if action == "remove":
        del entries[key]
        state["generation"] += 1
        return dict(removed=key, dependents=dependents(state, group, key))
    if action in ("enable", "disable"):
        if key not in entries and group == "models":
            matches = [item["id"] for item in entries.values() if key == item["name"]]
            require(len(matches) == 1, "select an exact deployment ID")
            key = matches[0]
        require(key in entries, "unknown registration ID")
        if action == "enable":
            validate(state, group, entries[key])
        entries[key]["enabled"] = action == "enable"
    if action != "list":
        state["generation"] += 1
    return shown(entries)


def eligibility(state, policy, key, request=None):
    model = state["models"][key]
    service = state["services"].get(model["service"])
    provider = service and state["providers"].get(service["provider"])
    if not provider:
        return dict(model=model, service=service, provider=provider,
                    exclusions=["service missing" if service is None else "provider missing"])
    reasons = []
    for group, item in zip(
        ("providers", "services", "models"), (provider, service, model)
    ):
        if not item["enabled"]:
            reasons.append(group + " disabled")
        try:
            validate(state, group, item)
        except (ValueError, KeyError, OSError) as exc:
            reasons.append(str(exc))
    if not policy["llm"]:
        reasons.append("additional calls off")
    if service["location"] not in policy["locations"]:
        reasons.append("location restricted")
    if service.get("available") is not True:
        reasons.append("service unavailable")
    if request:
        if request.get("expected_endpoint", service["endpoint"]) != service["endpoint"]:
            reasons.append("endpoint mismatch")
        if request.get("expected_model", model["name"]) != model["name"]:
            reasons.append("model mismatch")
        if (
            request["task"] not in model["tasks"]
            or request["data_class"] not in model["data_classes"]
        ):
            reasons.append("task or data outside scope")
        if request.get("modality", "text") not in model["modalities"]:
            reasons.append("unsupported modality")
        if len(encode(request["input"])) > model["max_input_bytes"]:
            reasons.append("input too large")
    route = dict(model=model, service=service, provider=provider, exclusions=reasons)
    if "credential_ref" in service:
        route["notice"] = CREDENTIAL_NOTICE
    return route


def response_limit(payload):
    return (64 if payload.get("task") == "vision" else 8) * 1024 * 1024


def bounded_read(proc, limit, timeout, cancelled):
    deadline = time.monotonic() + timeout
    out = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while True:
            if time.monotonic() >= deadline or cancelled():
                raise TimeoutError("provider cancellation or timeout")
            if not selector.select(0.25):
                continue
            chunk = os.read(proc.stdout.fileno(), min(65536, limit + 1 - len(out)))
            if not chunk:
                break
            out.extend(chunk)
            require(len(out) <= limit, "response size limit exceeded")
    proc.wait(timeout=max(0, deadline - time.monotonic()))
    return out


@contextmanager
def watch_connection(conn, timeout, cancelled):
    """Open a connection, and end it at the deadline or at a stop order.

    The time limit of a socket covers one read. This deadline covers the connection, the header and the body.
    A cut body fails inside the block. An answer that arrived completely before the end stays usable."""
    deadline = time.monotonic() + timeout
    done, causes, opened = threading.Event(), [], []

    def check():
        if time.monotonic() >= deadline or cancelled():
            raise TimeoutError("provider cancellation or timeout")

    def watch():
        while not done.wait(0.25 if causes else min(0.25, max(0, deadline - time.monotonic()))):
            if not causes:
                try:
                    check()
                except Exception as exc:
                    causes.append(exc)
            current = opened[0] if opened else conn.sock
            if causes and current is not None:
                try:
                    socket.socket.shutdown(current, socket.SHUT_RDWR)
                except OSError:
                    pass

    check()
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        conn.connect()
        # The library drops its reference after the header of a reply that ends with the connection.
        opened.append(conn.sock)
        yield
    except Exception:
        if causes:
            raise causes[0] from None
        raise
    finally:
        done.set()
        watcher.join()


def end_group(proc):
    """End the process of a command and each child in its process group.

    The stop signal comes first: a shell that sees the end of its child can otherwise run its next line."""
    try:
        os.killpg(proc.pid, signal.SIGSTOP)
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass    # no process is left, or the group holds ended processes only


def command(route, payload, cancelled):
    service, model = route["service"], route["model"]
    codex = route["provider"]["protocol"] == "codex"
    args = [service["endpoint"]]
    if codex:
        args += [
            "exec",
            "--model",
            model["name"],
            "--json",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ephemeral",
            "-",
        ]
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryFile() as body:
        body.write(encode(payload["input"] if codex else payload))
        body.seek(0)
        with subprocess.Popen(
            args,
            cwd=work,
            stdin=body,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "HOME": work},
            start_new_session=True,
        ) as proc:
            try:
                out = bounded_read(
                    proc, response_limit(payload), service.get("timeout", 60), cancelled
                )
            except BaseException:
                if not codex:
                    end_group(proc)
                raise
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            require(proc.returncode == 0, "provider command failed")
    if not codex:
        return json.loads(out)
    result = {}
    for line in out.splitlines():
        event = json.loads(line)
        if event.get("type") == "turn.completed":
            result["usage"] = event.get("usage")
        if (
            event.get("type") == "item.completed"
            and event["item"]["type"] == "agent_message"
        ):
            result["result"] = event["item"]["text"]
        if event.get("model"):
            result["actual_model"] = event["model"]
    return result


def invoke(route, payload, cancelled):
    protocol = route["provider"]["protocol"]
    service = route["service"]
    if protocol in ("json-command", "codex"):
        return command(route, payload, cancelled)
    uri = urlsplit(service["endpoint"])
    cls = (
        http.client.HTTPSConnection
        if uri.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = cls(uri.hostname, uri.port, timeout=service.get("timeout", 60))
    body = payload
    structured = payload.get("task") in ("cad", "vision")
    if protocol == "chat-completions":
        if structured:
            # Preserve multimodal content and constrain all routing and token options.
            original = payload["input"]
            require(
                type(original) is dict
                and type(original.get("messages")) is list
                and original["messages"],
                "supply messages for this deployment",
            )
            require(
                original.get("model", payload["model"]) == payload["model"],
                "model mismatch",
            )
            body = {
                key: original[key]
                for key in ("messages", "temperature", "response_format")
                if key in original
            }
        else:
            body = dict(
                messages=[dict(role="user", content=encode(payload["input"]).decode())]
            )
        body.update(model=payload["model"], max_tokens=payload["max_output_tokens"])
    try:
        with watch_connection(conn, service.get("timeout", 60), cancelled):
            conn.request(
                "POST",
                uri.path or "/",
                encode(body),
                {
                    "Content-Type": "application/json",
                    "Idempotency-Key": payload["attempt_id"],
                },
            )
            response = conn.getresponse()
            require(response.status == 200, f"provider status {response.status}")
            limit = response_limit(payload)
            data = response.read(limit + 1)
            require(len(data) <= limit, "response size limit exceeded")
            value = json.loads(data)
    finally:
        conn.close()
    if protocol == "chat-completions":
        choices = value.get("choices")
        first = choices[0] if type(choices) is list and choices else {}
        return dict(
            finish_reason=first.get("finish_reason") if type(first) is dict else None,
            actual_model=value.get("model"),
            provider_request_id=value.get("id"),
            result=value if structured else value["choices"][0]["message"]["content"],
            usage=value.get("usage"),
        )
    return value
