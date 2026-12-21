"""Probe hook discovery and synthetic model requests inside a loopback-only namespace."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
from pathlib import Path
import shlex
import subprocess
from threading import Thread

MARKER = "engineering-session-start-synthetic-marker"


def probe(root, codex, marketplace=None, production_root=None):
    if any(name != "lo" for _, name in socket.if_nameindex()):
        raise RuntimeError("run the probe inside a network namespace with only loopback")
    captured = []
    router = ((production_root / "skills/engineering-router/SKILL.md").read_text()
              if production_root is not None else None)

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            entries = data.get("input", [])
            captured.append(dict(items=[(row.get("type"), row.get("role")) for row in entries],
                                 marker_count=sum(json.dumps(row).count(MARKER) for row in entries
                                                  if row.get("role") == "developer"),
                                 router_copies=(sum(part.get("text", "").count(router) for row in entries
                                                    if row.get("role") == "developer"
                                                    for part in row.get("content", [])) if router else 0),
                                 developer_sha256=[hashlib.sha256(json.dumps(row).encode()).hexdigest()
                                                   for row in entries if row.get("role") == "developer"]))
            response = {"id": "resp_synthetic", "object": "response", "model": "synthetic",
                        "status": "completed", "output": [],
                        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(("event: response.completed\ndata: " + json.dumps(
                {"type": "response.completed", "response": response}) + "\n\n").encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    project = root / "synthetic project"
    project.mkdir()
    home = root / "home"
    profile = home / ".codex"
    profile.mkdir(parents=True)
    env = {"HOME": str(home), "CODEX_HOME": str(profile), "PATH": os.defpath,
           "XDG_STATE_HOME": str(home / "state"), "NO_PROXY": "*"}
    config = profile / "config.toml"
    config.write_text(f"""
model = "synthetic"
model_provider = "isolated"
check_for_update_on_startup = false
[model_providers.isolated]
name = "Synthetic endpoint"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
[projects.{json.dumps(str(project))}]
trust_level = "trusted"
""")

    def command(*args, **kwargs):
        return subprocess.run([codex, *args], cwd=project, env=env, text=True,
                              capture_output=True, timeout=30, **kwargs)

    def hooks():
        messages = [{"id": 0, "method": "initialize",
                     "params": {"clientInfo": {"name": "engineering-fixture", "version": "1"},
                                "capabilities": {"experimentalApi": True}}},
                    {"method": "initialized"},
                    {"id": 1, "method": "hooks/list", "params": {"cwds": [str(project)]}}]
        p = subprocess.Popen([codex, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, cwd=project, env=env, text=True)
        try:
            for msg in messages:
                p.stdin.write(json.dumps(msg) + "\n")
                p.stdin.flush()
                if "id" not in msg:
                    continue
                while True:
                    line = p.stdout.readline()
                    if not line:
                        raise RuntimeError("app server exited before replying")
                    reply = json.loads(line)
                    if reply.get("id") == msg["id"]:
                        break
            return reply
        finally:
            p.kill()
            p.wait()

    def turn():
        captured.clear()
        result = command("exec", "--ephemeral", "--skip-git-repo-check", "--json", "Synthetic probe.")
        return dict(exit=result.returncode, outgoing=list(captured), events=[
            json.loads(line).get("type")
            for line in result.stdout.splitlines() if line.startswith("{")], errors=result.stderr.splitlines()[-4:])

    try:
        version = command("--version").stdout.strip()
        baseline = {"hooks": hooks(), **turn()}
        if marketplace:
            registered = command("plugin", "marketplace", "add", str(marketplace))
            installed = command("plugin", "add", "engineering-skills@engineering-local")
            layout = "plugin"
            setup = [registered.returncode, installed.returncode]
        else:
            (project / ".codex").mkdir()
            script = project / ".codex" / "marker.py"
            script.write_text(
                "import json,sys\n"
                "json.load(sys.stdin)\n"
                "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', "
                f"'additionalContext': {MARKER!r}}}}}))\n"
            )
            command_text = shlex.join(["/usr/bin/python3", "-I", "-B", str(script)])
            handler = {"type": "command", "command": command_text}
            if production_root is not None:
                import sys

                sys.path.insert(0, str(production_root))
                from harness.session_start import HELPER, ROUTER, pins
                from installers.native.activate_local import SESSION_OWNER, session_ownership

                identity = pins(production_root)
                private = project / ".engineering-skills"
                runtime = private / "runtime" / (identity[0] + "-000000000000")
                for path in (ROUTER, HELPER, Path("engineering-package.json")):
                    target = runtime / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes((production_root / path).read_bytes())
                (private / "run.py").write_bytes((production_root / HELPER).read_bytes())
                (private / "binding.json").write_text(json.dumps({
                    "scope": "project", "code_binding_version": 1, "package_version": identity[0],
                    "runtime_helper_sha256": identity[2], "runtime_path": runtime.relative_to(project).as_posix(),
                }))
                owner = session_ownership(project, production_root, identity)
                receipt = project / SESSION_OWNER
                receipt.write_text(json.dumps(owner))
                receipt.chmod(0o600)
                handler = owner["handler"]
            (project / ".codex/hooks.json").write_text(json.dumps({"hooks": {"SessionStart": [
                {"hooks": [handler]}]}}))
            layout, setup = "project", []
        return dict(version=version, baseline=baseline, layout=layout, setup=setup,
                    registration=hooks(), lifecycle=turn())
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("codex", type=Path)
    parser.add_argument("--marketplace", type=Path)
    parser.add_argument("--production-root", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe(args.root, args.codex, args.marketplace, args.production_root), indent=2))
