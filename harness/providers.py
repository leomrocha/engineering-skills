"""Deployment validation and explicit protocol adapters. No implicit authentication."""

import http.client
import os
import selectors
import ipaddress
import json
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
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
    "providers": ("protocol",),
    "services": ("provider", "location", "endpoint", "trust"),
    "models": ("service", "name", "revision", "billing", "qualification"),
}


def validate(state, group, record):
    require(
        not record.keys() - FIELDS[group] - {"id", "enabled"}, "unknown catalogue field"
    )
    for field in ("id", *REQUIRED[group]):
        text(record[field])
    if group == "providers":
        require(
            record["protocol"]
            in ("json-command", "codex", "json-http", "chat-completions"),
            "unsupported provider protocol",
        )
    elif group == "services":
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
        for key in ("tasks", "data_classes", "modalities"):
            require(
                type(record[key]) is list
                and record[key]
                and all(text(x) for x in record[key]),
                f"supply {key}",
            )
        for key in ("max_input_bytes", "max_output_tokens"):
            require(type(record[key]) is int and record[key] > 0, f"invalid {key}")
        for key in ("priority", "verified_cost", "max_charge"):
            if record.get(key) is not None:
                require(type(record[key]) is int and record[key] >= 0, f"invalid {key}")
        for other in state[group].values():
            require(
                other["id"] == record["id"]
                or any(other[k] != record[k] for k in ("service", "name", "revision")),
                "duplicate deployment",
            )


def catalogue(state, group, action, key, record=None):
    entries = state[group]
    if action == "add":
        if record is None:
            return dict(
                form=sorted(FIELDS[group] | {"id"}), required=["id", *REQUIRED[group]]
            )
        require("enabled" not in record, "registrations start disabled")
        validate(state, group, record)
        require(record["id"] not in entries, "existing registration")
        entries[record["id"]] = dict(record, enabled=False)
    if action in ("enable", "disable"):
        if key not in entries and group == "models":
            matches = [item["id"] for item in entries.values() if key == item["name"]]
            require(len(matches) == 1, "select an exact deployment ID")
            key = matches[0]
        if action == "enable":
            validate(state, group, entries[key])
        entries[key]["enabled"] = action == "enable"
    if action != "list":
        state["generation"] += 1
    return entries


def eligibility(state, policy, key, request=None):
    model = state["models"][key]
    service = state["services"][model["service"]]
    provider = state["providers"][service["provider"]]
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
    return dict(model=model, service=service, provider=provider, exclusions=reasons)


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
        return dict(
            actual_model=value.get("model"),
            provider_request_id=value.get("id"),
            result=value if structured else value["choices"][0]["message"]["content"],
            usage=value.get("usage"),
        )
    return value
