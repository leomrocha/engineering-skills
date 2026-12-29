"""Show one stored session of the Pi host: the instructions, the calls, the results and the cost of each prompt.

    python installers/multiclient/adapter/pi_view.py SESSION_FILE [--with-text]

Run it in the project folder. The view reads the session file and the journal of the project. It starts no service, writes no
file and calls no model. The reply holds a digest and a length in place of each private text.
"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "kb")]

from harness.checks import record_stop  # noqa: E402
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
        self.with_text, self.gaps, self.withheld = with_text, [], [] if with_text else list(PRIVATE)
        self.runs, self.controls, self.calls, self.settled, self.own = [], [], {}, False, False
        self.seen_receipts = {}
        self.journal_scope = None
        self.scoped_host, self.conflicting_scope = False, False
        self.summaries = dict(compaction=0, branch_summary=0)
        self.compactions, self.foreign = 0, 0  # Started compactions, and those with a summary of another extension.
        self.purposes = {tool: interface.form(interface.find(name), "action_service").get("summary") or interface.find(name).get("summary")
                         for tool, name in interface.tools().items()}
        self.offered = set(self.purposes)  # The names that the project or the host offered to the model.

    def private(self, text):
        """Return the digest and the length of a text, or nothing for an absent text."""
        if not text:
            return None
        row = dict(digest=hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(), characters=len(text))
        return dict(row, text=text) if self.with_text else row

    def stated(self, field, text, known):
        """Return a name that the model wrote, or its digest when no record of the host or the journal holds it."""
        if known or text is None:
            return text
        if not self.with_text and field not in self.withheld:
            self.withheld.append(field)
        return self.private(text)

    def start(self, prompt, queued):
        self.settled = False
        self.runs.append(dict(run=len(self.runs) + 1, queued=queued, completed=False, settled=None, settled_aborted=None,
                              stop=None, error=None, prompt=prompt, instructions=[], models=[], calls=[], engineering=[],
                              cost=None, answers=[], requests=[], usage=[], begun=False, journal_scope=self.journal_scope))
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
        receipt = data.get("receipt")
        if isinstance(receipt, str) and receipt:
            if receipt in self.seen_receipts:
                if self.seen_receipts[receipt] != data:
                    self.gaps.append("two different host entries claim the same receipt")
                    if "session_started" in (event, self.seen_receipts[receipt].get("event")):
                        self.conflicting_scope = True
                return
            self.seen_receipts[receipt] = data
        if event == "session_started" and "journal_scope" in data:
            self.scoped_host = True
            scope, session = data["journal_scope"], data.get("journal_session")
            self.journal_scope = (scope, session) if scope in ("session", "project") else ("unknown", None)
        elif event == "queued":
            self.start({key: data.get(key) for key in ("digest", "characters")}, True)
        elif event == "control":
            self.controls.append({key: data.get(key) for key in ("digest", "characters")})
        elif event == "request":
            self.current()["requests"].append(tuple(data.get(key) for key in ("provider", "model", "endpoint")))
            self.offered.update(name for name in data.get("tools") or () if type(name) is str)
        elif event == "context_unavailable":
            self.gaps.append("the host could not deliver project context for a prompt")
        elif event == "compaction":
            self.compactions += 1
        elif event == "instructions":
            # Equal prompts can wait together. The context belongs to one that runs and has none yet.
            same = [run for run in reversed(self.runs) if table(run["prompt"]).get("digest") == data.get("prompt")]
            run = next((run for run in same if run["begun"] and not run["instructions"]), None) or next(iter(same), None)
            (run or self.current())["instructions"].append(self.instructions(data))
        elif event == "agent_settled":
            run = self.current()
            run["settled"] = True
            run["settled_aborted"] = data.get("aborted") is True
        elif event == "session_settled":
            self.settled = True

    def usage(self, row):
        usage = table(row.get("usage"))
        if usage and isinstance(row.get("provider"), str) and isinstance(row.get("model"), str):
            self.current()["usage"].append(row)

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
            name = part.get("name") if type(part.get("name")) is str else None
            ident = table(part.get("arguments")).get("request_id") if name in self.purposes else None
            call = dict(tool=name, request_id=ident if type(ident) is str else None, purpose=self.purposes.get(name),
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
            elif kind in self.summaries:
                self.summaries[kind] += not row.get("fromHook")
                self.foreign += kind == "compaction" and bool(row.get("fromHook"))
            elif kind == "usage":
                self.usage(row)
            elif kind == "message" and message.get("role") in ("user", "assistant", "toolResult"):
                {"user": self.user, "assistant": self.answer, "toolResult": self.result}[message["role"]](message)

    def finish(self, run, engineering):
        """Turn the collected rows of one run into its reply."""
        answers, requests, usage = run.pop("answers"), run.pop("requests"), run.pop("usage")
        del run["begun"]
        if answers:
            run["stop"] = answers[-1].get("stopReason")
            run["completed"] = run["stop"] == "stop"
            run["error"] = self.private(answers[-1].get("errorMessage"))
        requests = requests or [(message.get("provider"), message.get("model"), None) for message in answers]
        requests.extend((row["provider"], row["model"], None) for row in usage)
        run["models"] = [dict(provider=provider, model=model, endpoint=endpoint, requests=requests.count((provider, model, endpoint)))
                         for provider, model, endpoint in dict.fromkeys(requests)]
        idents = dict.fromkeys(call["request_id"] for call in run["calls"] if call["purpose"] is not None and call["request_id"])
        states = {ident: engineering(ident) for ident in idents}
        shown = {ident: self.stated("request_id", ident, row["status"] != "UNKNOWN") for ident, row in states.items()}
        run["engineering"] = [dict(row, request_id=shown[ident]) for ident, row in states.items()]
        for call in run["calls"]:
            call["request_id"] = shown.get(call["request_id"], call["request_id"])
            call["tool"] = self.stated("tool", call["tool"], call["tool"] in self.offered)
        run["cost"] = self.cost(run["run"], answers, usage)

    def summary_gaps(self):
        """Name the summaries of Pi. Their model requests leave no record of a model, a count or a usage."""
        counts = dict(self.summaries, compaction=max(self.summaries["compaction"], self.compactions - self.foreign))
        for kind, name in (("compaction", "compaction"), ("branch_summary", "branch summary")):
            if counts[kind]:
                self.gaps.append(f"Pi started a {name} {counts[kind]} time{'s' * (counts[kind] > 1)}. The session holds no count and no usage "
                                 "of the model requests for it, and models and cost leave them out")

    def cost(self, number, answers, extra=()):
        """Return the sums of Pi response and external usage records."""
        used = [usage for message in answers if (usage := table(message.get("usage")))
                and any(usage.get(key) for key in ("input", "output", "cacheRead", "cacheWrite", "totalTokens"))]
        used.extend(table(row.get("usage")) for row in extra)
        if len(used) < len(answers):
            self.gaps.append(f"run {number}: {len(answers) - len(used)} of {len(answers)} answers have no usage record, and the cost leaves them out")

        def total(values):
            values = [value for value in values if type(value) in (int, float)]
            return sum(values) if values else None

        return dict(**{name: total(usage.get(key) for usage in used) for name, key in (
            ("input", "input"), ("output", "output"), ("cache_read", "cacheRead"), ("cache_write", "cacheWrite"), ("total", "totalTokens"))},
            charge=total(table(usage.get("cost")).get("total") for usage in used)) if used else None


def journal(header, scope):
    """Return a function that reads the present state of one request in the journal of the project."""
    store, problem = None, None
    try:
        kind, session = scope
        require((kind in ("legacy", "project") and session is None)
                or (kind == "session" and session == header["id"]),
                "the run does not have the current host journal scope")
        require(session is None or re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", session), "invalid host session identity")
        store = Store(session=session)
        # Each request of the view reads the same revision of the journal, and one time only.
        store.read_state = lru_cache(maxsize=None)(store.read_state)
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
    found.summary_gaps()
    default = ("unknown" if found.scoped_host else "legacy", None)
    readers = {}
    for run in found.runs:
        scope = run.pop("journal_scope") or default
        if found.conflicting_scope or not isinstance(scope[1], (str, type(None))):
            scope = ("unknown", None)
        if scope not in readers:
            readers[scope] = journal(header, scope)
        found.finish(run, readers[scope])
    result = dict(status="FOUND", host="pi", session=dict(id=header["id"], settled=found.settled if found.own else None), runs=found.runs,
                  controls=found.controls)
    return dict(result, withheld=dict(fields=found.withheld, command=COMMAND), gaps=found.gaps)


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
        record_stop(error)
        print(json.dumps(interface.operations.safe_failure(error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
