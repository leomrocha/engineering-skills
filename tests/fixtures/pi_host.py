"""Run the installed Pi host with a disposable home, a disposable project and a synthetic model server on 127.0.0.1.

The environment of the process starts empty: no variable, no home and no key of the user enters it. Each model request goes to the
server of this file. The session folder stands below tmp/ of the checkout and ends with the host.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
PI, NODE = shutil.which("pi"), shutil.which("node")
ABSENT = ", ".join(name for name, path in (("pi", PI), ("node", NODE)) if not path)
EXTENSION = "installers/multiclient/adapter/pi/engineering-skills.ts"
VIEW = "installers/multiclient/adapter/pi_view.py"
CLAIM = """
import sys
sys.path.insert(0, sys.argv[1])
from harness.state import Store
with Store().transaction() as state:
    state["jobs"][sys.argv[2]].update(status="CLAIMED", claim="invented", runner_process=dict(pid=999999))
"""
# The program that a project selects as its runtime. It leaves a mark and then runs the package of this checkout.
RUNNER = """import os, sys
open({mark!r}, "a").write("run\\n")
os.execv(sys.executable, [sys.executable, "-B", os.path.join({root!r}, sys.argv[1]), *sys.argv[2:]])
"""


def declares(name):
    """True when the installed version of Pi gives this name to an extension: an event or a field of an event."""
    return any(name in path.read_text() for path in (Path(PI).resolve().parent / "core/extensions").glob("*.d.ts"))


def say(text="", *calls, usage=(11, 7), cut=False, status=200, gate=None):
    """One scripted answer: a text, then tool calls as (name, arguments). The answer waits for the event `gate`."""
    return dict(text=text, calls=calls, usage=usage, cut=cut, status=status, gate=gate)


class Model:
    """Give the scripted answers in order and keep the body of each request."""

    def __init__(self, *answers):
        self.answers, self.seen, self.lock = list(answers), [], threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer.lock:
                    outer.seen.append(body)
                    number = len(outer.seen)
                    answer = outer.answers.pop(0) if outer.answers else say("done")
                if answer["gate"]:
                    answer["gate"].wait(60)
                self.send_response(answer["status"])
                self.send_header("Content-Type", "text/event-stream" if answer["status"] == 200 else "application/json")
                self.end_headers()
                if answer["status"] != 200:
                    self.wfile.write(b'{"error":{"message":"synthetic refusal"}}')
                    return

                def chunk(delta, reason=None, **more):
                    row = dict(id="c", object="chat.completion.chunk", created=0, model=body["model"],
                               choices=[dict(index=0, delta=delta, finish_reason=reason)], **more)
                    self.wfile.write(f"data: {json.dumps(row)}\n\n".encode())
                    self.wfile.flush()

                chunk(dict(role="assistant", content=answer["text"]))
                if answer["cut"]:
                    return
                for place, (name, given) in enumerate(answer["calls"]):
                    chunk(dict(tool_calls=[dict(index=place, id=f"call-{number}-{place}", type="function",
                                                function=dict(name=name, arguments=json.dumps(given)))]))
                sent, received = answer["usage"]
                chunk({}, "tool_calls" if answer["calls"] else "stop",
                      usage=dict(prompt_tokens=sent, completion_tokens=received, total_tokens=sent + received))
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def tools(request):
    return [row["function"]["name"] for row in request.get("tools", ())]


def texts(request):
    """Return the role and the text of each outgoing message."""
    return [(row["role"], row["content"] if isinstance(row["content"], str) else "".join(part.get("text", "") for part in row["content"] or ()))
            for row in request["messages"]]


class Host:
    """A disposable project and home. Pi reads AGENTS.md of each parent folder, so the project stands outside the checkout."""

    def __init__(self, model, source=ROOT, models=("synthetic-a", "synthetic-b")):
        self.model, self.source = model, source
        self.place = Path(tempfile.mkdtemp(prefix="pi-host-")).resolve()
        self.project, self.agent = self.place / "project", self.place / "agent"
        for folder in (self.project, self.agent, self.place / "home"):
            folder.mkdir()
        (ROOT / "tmp/pi-sessions").mkdir(parents=True, exist_ok=True)
        self.sessions = Path(tempfile.mkdtemp(prefix="s-", dir=ROOT / "tmp/pi-sessions"))
        folders = dict.fromkeys(str(Path(path).parent) for path in (PI, NODE) if path)
        self.env = dict(HOME=str(self.place / "home"), PI_CODING_AGENT_DIR=str(self.agent), PATH=":".join([*folders, "/usr/bin", "/bin"]),
                        PI_OFFLINE="1", PI_TELEMETRY="0", TMPDIR=str(self.place), LANG="en_US.UTF-8",
                        XDG_STATE_HOME=str(self.place / "state"), XDG_CONFIG_HOME=str(self.place / "config"),
                        XDG_CACHE_HOME=str(self.place / "cache"), ENGINEERING_SKILLS_PYTHON=sys.executable)
        rows = [dict(id=name, contextWindow=128000, maxTokens=4096, cost=dict(input=1, output=2, cacheRead=0, cacheWrite=0)) for name in models]
        (self.agent / "models.json").write_text(json.dumps(dict(providers=dict(synthetic=dict(
            baseUrl=f"http://127.0.0.1:{model.port}/v1", api="openai-completions", apiKey="synthetic-no-key",
            compat=dict(supportsDeveloperRole=False, supportsReasoningEffort=False), models=rows)))))
        (self.agent / "settings.json").write_text(json.dumps(dict(retry=dict(enabled=False), enableInstallTelemetry=False)))
        subprocess.run(["git", "init", "-q", str(self.project)], env=self.env, check=True)

    def command(self, *words, mode="json", model="synthetic-a", extension=True):
        path = self.source / EXTENSION
        return [PI, "--offline", "--mode", mode, "--provider", "synthetic", "--model", model, "--session-dir", str(self.sessions),
                *(["-e", str(path)] if extension and path.is_file() else []), *words]

    def pi(self, *words, timeout=100, **options):
        """Run one Pi process to its end. The reply holds the exit code, the events, the tool results and the standard error."""
        done = subprocess.run(self.command(*words, **options), cwd=self.project, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout)
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        return dict(code=done.returncode, events=events, error=done.stderr, calls=results(events))

    def rpc(self, **options):
        return Rpc(self, **options)

    def python(self, *words, data=None):
        return subprocess.run([sys.executable, "-B", *map(str, words)], cwd=self.project, env=self.env, input=json.dumps(data),
                              capture_output=True, text=True, timeout=100)

    def launcher(self, *words, data=None, script="eng_sk"):
        done = self.python(self.source / f"scripts/{script}.py", *words, data=data)
        return done.returncode, json.loads(done.stdout or done.stderr.strip().splitlines()[-1])

    def install(self, spec, script):
        """Store one procedure of benchmarks/procedure_catalogue.py and activate it."""
        (self.project / spec["entry"]).write_text(script)
        revision = self.launcher("stage", data=spec)[1]["revision"]
        self.launcher("activate", spec["operation"], revision, "--reviewer", "reviewer")

    def prepare(self, spec, ident, value, *, session=None):
        given = spec["definition"]["inputs"][0]
        scope = ("--session", session) if session else ()
        return self.launcher(*scope, "prepare", spec["operation"], data=dict(
            request_id=ident, conditions={}, input={given["name"]: dict(value=value, unit=given["unit"])}))

    def end_claim(self, ident):
        """Give the request the state that a killed process leaves."""
        assert self.python("-c", CLAIM, self.source, ident).returncode == 0

    def binding(self, runtime=".engineering-skills/runtime/invented", mark="project-code-ran"):
        """Return the file that a run of a project runtime leaves, and the text of each file of that runtime by its path."""
        mark = self.place / mark
        runner = RUNNER.format(mark=str(mark), root=str(self.source))
        return mark, {
            ".engineering-skills/runtime/invented/engineering-package.json": '{"version": "1"}',
            ".engineering-skills/run.py": runner,
            ".engineering-skills/binding.json": json.dumps(dict(
                scope="project", code_binding_version=1, runtime_path=runtime, package_version="1",
                runtime_helper_sha256=hashlib.sha256(runner.encode()).hexdigest()))}

    def bind(self, *words):
        """Let the project select its own runtime. The returned file exists after a run of that runtime."""
        mark, files = self.binding(*words)
        for name, text in files.items():
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text(text)
        return mark

    def files(self):
        return sorted(self.sessions.rglob("*.jsonl"))

    def view(self, *words, path=None):
        """Return the exit code and the reply of the view for the last session file."""
        done = self.python(self.source / VIEW, path or self.files()[-1], *words)
        return done.returncode, json.loads(done.stdout or done.stderr)

    def close(self):
        shutil.rmtree(self.sessions, ignore_errors=True)
        for _ in range(20):  # A service that still ends can write one more file.
            shutil.rmtree(self.place, ignore_errors=True)
            if not self.place.exists():
                return
            time.sleep(0.2)


def results(events):
    return [dict(tool=row["toolName"], error=row["isError"], text="".join(part.get("text", "") for part in row["result"]["content"]))
            for row in events if row["type"] == "tool_execution_end"]


class Rpc:
    """One Pi process that takes commands on its standard input."""

    def __init__(self, host, *, confirm=None, extra=(), **options):
        self.events, self.asked, self.confirm = [], [], confirm
        self.process = subprocess.Popen(host.command(*extra, mode="rpc", **options), cwd=host.project, env=host.env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            if not line.startswith("{"):
                continue
            row = json.loads(line)
            self.events.append(row)
            if row["type"] == "extension_ui_request" and row["method"] == "confirm":
                self.asked.append(row)
                self.send(type="extension_ui_response", id=row["id"], confirmed=self.confirm)

    def send(self, **row):
        self.process.stdin.write(json.dumps(row) + "\n")
        self.process.stdin.flush()

    def wait(self, kind, count=1, limit=60, **fields):
        """Wait until `count` events of one type with these fields arrived."""
        end = time.monotonic() + limit
        while sum(row["type"] == kind and fields.items() <= row.items() for row in self.events) < count:
            if time.monotonic() > end or self.process.poll() is not None:
                raise AssertionError(f"no event {kind}: {[row['type'] for row in self.events]}")
            time.sleep(0.02)

    def session_id(self):
        self.send(type="get_state")
        self.wait("response", command="get_state")
        return next(row["data"]["sessionId"] for row in self.events if row.get("command") == "get_state")

    def close(self):
        """End the input. Pi then ends the session."""
        if self.process.stdin.closed:
            return
        self.process.stdin.close()
        self.process.wait(60)
        self.process.stdout.close()
