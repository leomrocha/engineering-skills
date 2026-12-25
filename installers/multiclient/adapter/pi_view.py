"""Show one stored session of the Pi host: the instructions, the calls, the results and the cost of each prompt.

    python installers/multiclient/adapter/pi_view.py SESSION_FILE [--with-text]

Run it in the project folder. The view reads the session file and the journal of the project. It starts no service, writes no
file and calls no model. The reply holds a digest and a length in place of each private text.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "kb")]

from harness import interface  # noqa: E402
from harness.state import Store, project_binding, require  # noqa: E402

OWN = "engineering-skills"
PRIVATE = ("prompt", "reason", "error")
COMMAND = "python installers/multiclient/adapter/pi_view.py SESSION_FILE --with-text"


def entries(path):
    """Return the header, the other entries and the numbers of the lines without a readable entry."""
    try:
        lines = path.read_bytes().split(b"\n")
    except OSError:
        raise ValueError("the session file is not readable") from None
    rows, damaged = [], []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            row = None
        rows.append(row) if type(row) is dict else damaged.append(number)
    header = rows[0] if rows else {}
    require(1 not in damaged and header.get("type") == "session" and type(header.get("id")) is str, "the file is no session file of Pi")
    return header, rows[1:], damaged


def table(value):
    return value if type(value) is dict else {}


def content(message):
    """Return the parts of a message. A text is one part."""
    value = message.get("content")
    return [dict(type="text", text=value)] if type(value) is str else [table(part) for part in value or ()] if type(value) is list else []


def plain(message):
    return "".join(part["text"] for part in content(message) if part.get("type") == "text" and type(part.get("text")) is str)


class View:
    def __init__(self, with_text):
        self.with_text, self.gaps = with_text, []
        self.runs, self.controls, self.calls, self.settled, self.own = [], [], {}, False, False
        self.purposes = {tool: interface.form(interface.find(name), "action_service").get("summary") or interface.find(name).get("summary")
                         for tool, name in interface.tools().items()}

    def private(self, text):
        """Return the digest and the length of a text, or nothing for an absent text."""
        if not text:
            return None
        row = dict(digest=hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(), characters=len(text))
        return dict(row, text=text) if self.with_text else row

    def start(self, prompt, queued):
        self.settled = False
        self.runs.append(dict(run=len(self.runs) + 1, queued=queued, completed=False, stop=None, error=None, prompt=prompt,
                              instructions=[], models=[], calls=[], engineering=[], cost=None, answers=[], requests=[], begun=False))
        return self.runs[-1]

    def current(self):
        """Return the run that the present rows belong to: the last one with a user message."""
        run = next((run for run in reversed(self.runs) if run["begun"]), None) or self.start(None, False)
        run["begun"] = True
        return run

    def instructions(self, data):
        return {key: data.get(key) for key in ("digest", "characters", "obligation_ids", "skill_references")}

    def note(self, data):
        """Read one entry of the extension."""
        self.own, event = True, data.get("event")
        if event == "queued":
            self.start({key: data.get(key) for key in ("digest", "characters")}, True)
        elif event == "control":
            self.controls.append({key: data.get(key) for key in ("digest", "characters")})
        elif event == "request":
            self.current()["requests"].append(tuple(data.get(key) for key in ("provider", "model", "endpoint")))
        elif event == "instructions":
            run = next((run for run in reversed(self.runs) if table(run["prompt"]).get("digest") == data.get("prompt")), None)
            (run or self.current())["instructions"].append(self.instructions(data))
        elif event == "session_settled":
            self.settled = True

    def user(self, message):
        """Join a user message to its queued prompt. A skill or a template of Pi changes the text of the prompt."""
        text = self.private(plain(message)) or dict(digest=hashlib.sha256(b"").hexdigest(), characters=0)
        waiting = [run for run in self.runs if run["queued"] and not run["begun"]]
        run = (next((run for run in waiting if run["prompt"]["digest"] == text["digest"]), None)
               or (waiting[-1] if waiting and waiting[-1] is self.runs[-1] else None) or self.start(None, True))
        run.update(prompt=text, begun=True)
        self.settled = False

    def answer(self, message):
        run = self.current()
        run["answers"].append(message)
        self.settled = False
        reason = self.private(plain(message))
        for part in content(message):
            if part.get("type") != "toolCall":
                continue
            ident = table(part.get("arguments")).get("request_id")
            call = dict(tool=part.get("name"), request_id=ident if type(ident) is str else None, purpose=self.purposes.get(part.get("name")),
                        reason=reason, result="interrupted", status=None)
            run["calls"].append(call)
            self.calls[part.get("id")] = call

    def result(self, message):
        call = self.calls.get(message.get("toolCallId"))
        if call is None:
            return
        details = table(message.get("details"))
        call["result"] = "refused" if message.get("isError") else "returned"
        if call["purpose"] is not None:
            call["status"] = details.get("status")
            call["request_id"] = call["request_id"] or details.get("request_id")
            if details.get("outcome") == "interrupted":
                call["result"] = "interrupted"

    def read(self, rows):
        for row in rows:
            kind, message = row.get("type"), table(row.get("message"))
            if kind == "custom" and row.get("customType") == OWN:
                self.note(table(row.get("data")))
            elif kind == "custom_message" and row.get("customType") == OWN:
                self.own, details = True, table(row.get("details"))
                if details.get("event", "instructions") == "instructions" and "digest" in details:
                    self.current()["instructions"].append(self.instructions(details))
            elif kind == "message" and message.get("role") in ("user", "assistant", "toolResult"):
                {"user": self.user, "assistant": self.answer, "toolResult": self.result}[message["role"]](message)

    def finish(self, run, engineering):
        """Turn the collected rows of one run into its reply."""
        answers, requests = run.pop("answers"), run.pop("requests")
        del run["begun"]
        if answers:
            run["stop"] = answers[-1].get("stopReason")
            run["completed"] = run["stop"] == "stop"
            run["error"] = self.private(answers[-1].get("errorMessage"))
        requests = requests or [(message.get("provider"), message.get("model"), None) for message in answers]
        run["models"] = [dict(provider=provider, model=model, endpoint=endpoint, requests=requests.count((provider, model, endpoint)))
                         for provider, model, endpoint in dict.fromkeys(requests)]
        idents = dict.fromkeys(call["request_id"] for call in run["calls"] if call["purpose"] is not None and call["request_id"])
        run["engineering"] = [engineering(ident) for ident in idents]
        run["cost"] = self.cost(run["run"], answers)

    def cost(self, number, answers):
        """Return the sums of the usage records. Pi writes zeros for an answer without a record of the provider."""
        used = [usage for message in answers if (usage := table(message.get("usage")))
                and any(usage.get(key) for key in ("input", "output", "cacheRead", "cacheWrite", "totalTokens"))]
        if len(used) < len(answers):
            self.gaps.append(f"run {number}: {len(answers) - len(used)} of {len(answers)} answers have no usage record, and the cost leaves them out")

        def total(values):
            values = [value for value in values if type(value) in (int, float)]
            return sum(values) if values else None

        return dict(**{name: total(usage.get(key) for usage in used) for name, key in (
            ("input", "input"), ("output", "output"), ("cache_read", "cacheRead"), ("cache_write", "cacheWrite"), ("total", "totalTokens"))},
            charge=total(table(usage.get("cost")).get("total") for usage in used)) if used else None


def journal(header):
    """Return a function that reads the present state of one request in the journal of the project."""
    store, problem = None, None
    try:
        store = Store()
        folder = Path(header["cwd"]).resolve()
        binding = project_binding(folder) if folder.is_dir() else None
        require((binding.parent.parent if binding else folder) == store.project,
                "the session belongs to another project folder. Run the view in the folder of the session")
    except KeyError:
        problem = "the session file names no project folder"
    except interface.REFUSALS as error:
        problem = interface.operations.safe_failure(error)["reason"]

    def state(ident):
        row = dict(request_id=ident, status="UNKNOWN", verified=False)
        if problem:
            return dict(row, reason=problem)
        try:
            value = interface.call(store, "status", dict(request_id=ident))
        except (*interface.REFUSALS, AttributeError) as error:
            return dict(row, reason=interface.operations.safe_failure(error)["reason"])
        return dict(row, status=value.get("status"), verified=value.get("status") == "VERIFIED" and not interface.failed("status", value))
    return state


def view(path, with_text=False):
    """Return the view of one session file."""
    header, rows, damaged = entries(Path(path))
    found = View(with_text)
    found.gaps += [f"line {number} holds no complete entry, and the view leaves it out" for number in damaged]
    found.read(rows)
    if not found.own:
        found.gaps.append("the session holds no entry of the extension, so the settled state, the instructions and the endpoints are unknown")
    engineering = journal(header)
    for run in found.runs:
        found.finish(run, engineering)
    result = dict(status="FOUND", host="pi", session=dict(id=header["id"], settled=found.settled if found.own else None), runs=found.runs,
                  controls=found.controls)
    return dict(result, withheld=dict(fields=[] if with_text else list(PRIVATE), command=COMMAND), gaps=found.gaps)


def command_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session_file")
    parser.add_argument("--with-text", action="store_true")
    return parser


def main():
    args = command_parser().parse_args()
    try:
        text = json.dumps(view(args.session_file, args.with_text), ensure_ascii=False)
        sys.stdout.reconfigure(errors="backslashreplace")
        print(text)
        return 0
    except (ValueError, OSError) as error:
        print(json.dumps(interface.operations.safe_failure(error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
