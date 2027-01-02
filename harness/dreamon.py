"""The command DreamOn: the improvement of four areas, each one off until the user turns it on.

The programs of kb/ and skills/verified-improvement/ do the work as child processes. This module holds the settings of the
areas, starts one iteration at a time and joins the replies. It starts no agent and sends no model request.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

from . import capture, incidents, operations, policy, workflow_usage
from .checks import check_warning
from .commands import AREAS
from .state import private, require, save

PACKAGE = Path(__file__).resolve().parents[1]
ENGINE, KNOWLEDGE, CLEANUP, STATISTICS, SHARE = (
    "kb/engine_loop.py", "kb/improve.py", "kb/loop_cleanup.py", "kb/loop_statistics.py", "skills/verified-improvement/share.py")
TARGETS = Path("tools/improvement-loop/targets.json")
RUN_CONFIG = Path("tools/improvement-loop/run-config.json")
SOURCE_LOOPS, PROJECT_LOOPS = Path("tmp/improvement-loop/loops"), Path("_local/improvement-loop")
LOCK, RUNNING = "dreamon.lock", "dreamon-run.json"
WAITING = "dreamon-waiting.lock"      # It names the DreamOn run that waits for the project lock, and this run holds its lock.
ISSUES, GROUPS = 500, 50
COMMAND = "eng_sk /eng_sk_dreamon area"
ENDED = {"fixed", "obsolete", "closed"}
# The arguments of share.py: the positions, the options, and the arguments that the user can leave out.
SHARE_ARGUMENTS = {
    "share_patch": (("package", "patch", "review", "text", "out"), (), ("accept", "project", "private_term")),
    "share_pr": (("out",), ("repository", "base", "head", "clone"), ("remote", "approve", "project", "private_term")),
}
SHARE_PATHS = {"package", "patch", "review", "text", "out", "clone", "project"}
SHARE_LISTS = {"accept", "private_term"}


def clock():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# The settings

def settings(state):
    """Return `on` and `auto` of each area. An absent key means off."""
    stored = state.get("dreamon")
    stored = stored if isinstance(stored, dict) else {}
    result = {}
    for area in AREAS:
        row = stored.get(area) if isinstance(stored.get(area), dict) else {}
        on = row.get("on") is True
        result[area] = dict(on=on, auto=on and row.get("auto") is True)
    return result


def automatic(state):
    return (state.get("dreamon_stages", {}).get("enabled") is True
            or any(row["on"] and row["auto"] for row in settings(state).values()))


def change(store, action, area):
    """Store one setting. `off` also ends the automatic mode, so a later `on` starts no program by itself."""
    if action == "auto_on":
        try:
            setting = incidents.settings(store, validate_destination=False)
        except (OSError, ValueError, TypeError):
            setting = dict(enabled=False, log=None)
        require(setting["enabled"] and setting["log"],
                "the automatic mode needs the event capture with a project log. eng_sk capture on creates both")
    with store.transaction() as state:
        rows = settings(state)
        require(action != "auto_on" or rows[area]["on"], f"the area {area} is off. {COMMAND} on {area} turns it on")
        if action in ("on", "off"):
            rows[area] = dict(on=action == "on", auto=action == "on" and rows[area]["auto"])
        else:
            rows[area]["auto"] = action == "auto_on"
        kept = {name: {key: True for key, value in row.items() if value} for name, row in rows.items() if row["on"]}
        if kept or "dreamon" in state:
            if "agent_assistance" in state.get("dreamon", {}):
                kept["agent_assistance"] = state["dreamon"]["agent_assistance"]
            state["dreamon"] = kept
    return dict(status="RECORDED", area=area, areas=rows)


# One run at a time

class RunStopped(ValueError):
    """The owner stopped a run before it acquired the project workspace."""


@contextmanager
def only_run(store, area, run=None):
    """Hold the lock of the project. Each child process holds it too, so it stays until the last program ends.

    `run` is the ID of a DreamOn run. This run waits for another DreamOn tool. It never waits for another DreamOn run.
    """
    private(store.base)
    fd = os.open(store.base / LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    place = None
    try:
        attempt = 0
        while True:                 # `status` holds the lock for a moment
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                attempt += 1
                if attempt >= 5:
                    if run and store.snapshot().get("dreamon_stops", {}).get(run):
                        raise RunStopped(f"the user stopped the DreamOn run {run} before its start")
                    found = running(store) or {}
                    require(not found.get("run"), f"the DreamOn run {found.get('run')} works in this project. "
                            "Type `/eng_sk_dreamon status` to read its progress or `/eng_sk_dreamon stop` to stop it")
                    if run:
                        place = place or _wait(store, run)
                        time.sleep(0.2)
                        continue
                    raise ValueError(f"an iteration of the area {found.get('area') or 'UNKNOWN'} runs in this project. Repeat the command "
                                     "after its end") from None
                time.sleep(0.05)
        if run and store.snapshot().get("dreamon_stops", {}).get(run):
            raise RunStopped(f"the user stopped the DreamOn run {run} before its start")
        record = store.base / RUNNING
        save(record, json.dumps(dict(area=area, start=clock(), **({"run": run} if run else {}))).encode())
        if place is not None:
            os.close(place)
            place = None
        try:
            yield fd
        finally:
            record.unlink(missing_ok=True)
    finally:
        os.close(fd)
        if place is not None:
            os.close(place)


def _wait(store, run):
    """Name the run that waits for the project lock. The system frees this lock when the run starts or stops."""
    fd = os.open(store.base / WAITING, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    for attempt in range(5):        # `waiting` holds the lock for a moment.
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(0.05)
    else:
        os.close(fd)
        raise ValueError(f"the DreamOn run {(waiting(store) or {}).get('run')} waits in this project for the end of another tool")
    os.ftruncate(fd, 0)
    os.pwrite(fd, json.dumps(dict(run=run, start=clock())).encode(), 0)
    return fd


def waiting(store):
    """Return the ID and the start of the DreamOn run that waits for the project lock, or None."""
    try:
        fd = os.open(store.base / WAITING, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        try:
            return json.loads(os.pread(fd, 4096, 0))
        except ValueError:
            return None             # The run writes its name now.
    finally:
        os.close(fd)


def running(store):
    """Return the area and the start of the present tool, or None. `run` names a DreamOn run. The system frees the lock
    of a stopped tool."""
    try:
        fd = os.open(store.base / LOCK, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        try:
            found = json.loads((store.base / RUNNING).read_bytes())
            return {key: found[key] for key in ("area", "start", "run") if key != "run" or key in found}
        except (OSError, ValueError, KeyError, TypeError):
            return dict(area=None, start=None)
    finally:
        os.close(fd)


# The programs

class Refused(Exception):
    """A program refused its work. The text is its complete reason."""


def program_words(store, name, *words):
    return [sys.executable, "-B", str(PACKAGE / name), "--root", str(store.project), *map(str, words)]


def shown_command(store, name, *words):
    return shlex.join(program_words(store, name, *words))


def reason_of(out, err):
    for text in (out, err):
        try:
            value = json.loads(text)
        except ValueError:
            continue
        if isinstance(value, dict) and (found := value.get("cause") or value.get("reason") or value.get("error")):
            return str(found)
    return err.strip() or out.strip() or "the program gave no reason"


def call(command, store, held=None, passed=(0,)):
    """Run one program and return its JSON reply. Another exit code gives Refused with the reason of the program."""
    done = subprocess.run(command, cwd=store.project, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                          pass_fds=() if held is None else (held,))
    if done.returncode not in passed:
        raise Refused(reason_of(done.stdout, done.stderr))
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise Refused(f"the program gave no JSON reply: {reason_of(done.stdout, done.stderr)}") from None


# The files of an area

def loop_folder(store, area):
    """The iterations of the source checkout stand in tmp/, and those of each other project in _local/."""
    return (SOURCE_LOOPS if (store.project / TARGETS).is_file() else PROJECT_LOOPS) / area


def log_folder(store):
    try:
        found = incidents.settings(store, validate_destination=False)["log"]
    except (OSError, ValueError, TypeError):
        found = None
    return found or store.project / capture.LOG


def relative(store, path):
    path = Path(path)
    return str(path.relative_to(store.project)) if path.is_relative_to(store.project) else str(path)


def read_lines(path):
    """The JSON objects of a file with one object in each line. An absent file holds none."""
    try:
        data = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = []
    for number, line in enumerate(data.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        require(isinstance(row, dict), f"{path.name}, line {number}, holds no JSON object")
        rows.append(row)
    return rows


def write_lines(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode())


def read_object(path):
    try:
        value = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValueError:
        value = None
    require(isinstance(value, dict), f"{path.name} holds no JSON object")
    return value


def last_iteration(folder):
    """Return the last line of iterations.jsonl. A folder of an earlier version has its iteration folders only."""
    lines = read_lines(folder / "iterations.jsonl")
    if lines:
        return lines[-1]
    numbers = [int(path.name[10:]) for path in folder.glob("iteration-*") if path.name[10:].isdecimal()]
    return dict(iteration=max(numbers), start=None, end=None) if numbers else None


def git(store, *words):
    try:
        return subprocess.run(["git", "-C", str(store.project), *words], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    except OSError as error:
        return subprocess.CompletedProcess(words, 127, "", f"Git is not available ({type(error).__name__})")


def is_repository(store):
    found = git(store, "rev-parse", "--show-toplevel")
    return found.returncode == 0 and Path(found.stdout.strip()).resolve() == store.project


# run

def run(store, area):
    state = store.snapshot()
    require(policy.resolve(store, state)["harness"], "harness off")
    require(settings(state)[area]["on"], f"the area {area} is off. {COMMAND} on {area} turns it on")
    with only_run(store, area) as held:
        reply = dict(status="BLOCKED", area=area, iteration=None, folder=str(loop_folder(store, area)), issues=[], total=0,
                     waiting_for=[], agents=None, next=[])
        try:
            return dict(reply, **RUNS[area](store, store.project / loop_folder(store, area), held))
        except Refused as error:
            return dict(reply, reason=str(error), next=[f"{COMMAND} run {area}"])


def project_targets(store, folder):
    """Write the targets of the area project one time: each tracked path at the top of the project. The user can edit the file."""
    path = folder / "targets.json"
    if path.is_file():
        return path
    if not is_repository(store):
        raise Refused("the area project needs a Git repository with its root at the project folder")
    if git(store, "check-ignore", "-q", "--", relative(store, folder)).returncode:
        raise Refused(f"Git does not ignore the folder {relative(store, folder)}. Add _local/ to .gitignore")
    names = sorted({name.split("/")[0] for name in git(store, "ls-files", "-z").stdout.split("\0") if name})
    if not names:
        raise Refused("Git tracks no file of this project, so the area project has no target")
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, (json.dumps(dict(engine=[dict(name="project", kind="files", paths=names)]), indent=2, ensure_ascii=False) + "\n").encode())
    return path


def journal_issue(row):
    return bool(row.get("journal_links") or re.fullmatch(r"journal-[0-9a-f]{64}", str(row.get("item"))))


def run_issues(area):
    def start(store, folder, held):
        if area == "engine":
            if not (store.project / TARGETS).is_file():
                raise Refused(f"this project holds no source of the engine: the file {TARGETS} is absent")
            targets = TARGETS
        else:
            targets = relative(store, project_targets(store, folder))
        out = relative(store, folder)
        before = last_iteration(folder)
        reply = call(program_words(store, ENGINE, "findings", "--out", out, "--area", area, "--log", relative(store, log_folder(store)),
                                   "--targets", targets, "--limit", ISSUES, "--if-needed"), store, held)
        after = last_iteration(folder)
        if not reply["total"] and (not after or after.get("end")):
            return dict(status="IDLE", iteration=None, issues=[], total=0, next=[],
                        without_target=reply["without_target_total"], damaged=reply["damaged"])
        steps = [shown_command(store, ENGINE, "end", "--out", out)]
        if reply["findings"]:
            steps = [shown_command(store, ENGINE, "brief", "--out", out, "--item", reply["findings"][0]["item"]),
                     shown_command(store, ENGINE, "propose", "--out", out, "--change", "CHANGE_FILE"),
                     shown_command(store, ENGINE, "apply", "--out", out, "--proposal", "PROPOSAL_FILE"), *steps]
        if any(journal_issue(row) for row in reply["findings"]):
            steps = ["/eng_sk_dreamon review " + area]
        result = dict(status="CONTINUED" if before and not before.get("end") else "STARTED", iteration=after["iteration"],
                      issues=reply["findings"], total=reply["total"], next=steps, without_target=reply["without_target_total"])
        if reply["total"] > len(reply["findings"]):
            result["more"] = shown_command(store, ENGINE, "findings", "--out", out, "--limit", "all")
        if reply["damaged"]:
            result["damaged"] = reply["damaged"]
        return result
    return start


def measure(name, value, unit, cases):
    return dict(name=name, moment="after", definition_version=1, value=value, unit=unit, cases=cases, conditions={}, better="lower",
                absent_cause=None)


def run_memory(store, folder, held):
    """One iteration of programs: collect, compact, read the proposals, write the report, set the end, clean up."""
    path = folder / "iterations.jsonl"
    try:
        lines = read_lines(path)
    except (OSError, ValueError) as error:
        raise Refused(f"the list of the iterations is not readable: {error}") from None
    if not lines or lines[-1].get("end"):
        commit = git(store, "rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.strip() or None
        lines.append(dict(iteration=lines[-1]["iteration"] + 1 if lines else 1, start=clock(), end=None, commit=commit))
        write_lines(path, lines)
    line, log, missing = lines[-1], log_folder(store), []
    collected = compaction = None
    if (log / "state.json").is_file():
        for name, step in (("collect", lambda: capture.collect(store)), ("compact", lambda: capture.logbook().compact(log))):
            try:
                done = step()
            except (OSError, ValueError, KeyError, TypeError) as error:
                missing.append(dict(source=name, reason=str(error) if isinstance(error, ValueError) else type(error).__name__))
                continue
            if name == "collect":
                collected = done["collected"]
            else:
                compaction = {key: done[key] for key in ("state", "read", "diagnostics", "pending", "coverage", "pointer")
                              if key in done}
                if done.get("diagnostics") or done.get("damaged"):
                    missing.append(dict(source="project log", diagnostics=done.get("diagnostics", []),
                                        damaged=done.get("damaged", [])))
    else:
        missing.append(dict(source="project log", reason="the project has no project log. eng_sk capture on creates it"))
    state = operations.readable_journal(store, store.snapshot())
    found = workflow_usage.proposals(store, state)
    coverage = workflow_usage.decision_coverage(store, state)
    rows = found["proposals"]
    records = sum(isinstance(job, dict) and operations.own_job(store, job) for job in state["jobs"].values())
    values = dict(repeated_causes=(sum(row["kind"] == "rule" for row in rows), "causes"),
                  proposals_without_answer=(sum(row["decided"] is None for row in rows), "proposals"))
    number, end = line["iteration"], clock()
    report = dict(identity=dict(area="memory", iteration=number, start=line["start"], end=end, commit=line["commit"]),
                  collected=collected, compaction=compaction, records=records, missing=missing, decision_coverage=coverage, **found,
                  statistics=dict(iteration=dict(area="memory", target=folder.name, number=number, commit=line["commit"], start=line["start"],
                                                 end=end),
                                  measure=[measure(name, value, unit, records) for name, (value, unit) in values.items()], issue=[], change=[]))
    place = folder / f"iteration-{number}"
    place.mkdir(parents=True, exist_ok=True)
    save(place / "report.json", (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode())
    text = [f"# Report of iteration {number} of the area memory", "", f"- Records: {records}", f"- Collected entries: {'UNKNOWN' if collected is None else collected}",
            *(f"- `{name}`: {value} {unit}" for name, (value, unit) in values.items()),
            *(f"- Missing: {row['source']}. {row['reason']}" for row in missing), "", "## Proposals", "",
            *([f"- `{row['id']}`, {row['kind']}, {row['count']} times: {row['text']}" for row in rows] or ["None."])]
    text += ["", "## Decision evidence", "",
             f"Stored results match {coverage['matching_job']} of {coverage['declared']} declared checks and targets.",
             f"The journal contains {len(coverage['reported'])} reports with duty fields and "
             f"{coverage['without_duties']} without them and {coverage['unreadable']} unreadable records or collections. "
             "This comparison cannot establish current engineering validity.",
             *(f"- Goal `{row['goal']}`, request `{row['request_id']}` — {row['status']}" for row in coverage["gaps"]),
             *(f"- `{work['task']}`, {row['field']} — {row['finding']}" for work in coverage["reported"] for row in work["checks"])]
    save(place / "report.md", ("\n".join(text) + "\n").encode())
    line["end"] = end
    write_lines(path, lines)
    out = relative(store, folder)
    if is_repository(store):
        words = ["run", "--out", out, *(["--log", relative(store, log)] if (log / "state.json").is_file() else [])]
        try:
            done = call(program_words(store, CLEANUP, *words), store, held, passed=(0, 1))
            cleanup = dict(status=done["status"], reason=done.get("reason") or done.get("cause"), removed=done.get("removed"), bytes=done.get("bytes"))
        except Refused as error:
            cleanup = dict(status="stopped", reason=str(error))
    else:
        cleanup = dict(status="not applicable", reason="the project folder is no root of a Git repository")
        try:        # the cleanup stores the statistics in each other project
            call(program_words(store, STATISTICS, "build", "--loops", relative(store, folder.parent)), store, held)
        except Refused as error:
            missing.append(dict(source="statistics", reason=str(error)))
    waiting = [row for row in rows if row["decided"] is None]
    return dict(status="DONE", iteration=number, issues=waiting[:ISSUES], total=len(waiting), missing=missing, cleanup=cleanup,
                report=relative(store, place / "report.md"), next=[f"{COMMAND} review"] if waiting else [])


def knowledge_inputs(store, folder):
    """Return the iteration file and the run configuration of the next or the unfinished iteration.

    The iteration keeps a copy of both files, so an edit of the user or a new version of the package ends no unfinished run.
    """
    state = read_object(folder / "state.json")
    unfinished = state is not None and not state.get("complete")
    number = 1 if state is None else state["first_iteration"] + (0 if unfinished else state["run_iterations"])
    copies = folder / "inputs" / str(number)
    names = ("iteration.json", "run-config.json")
    if unfinished and all((copies / name).is_file() for name in names):
        return [copies / name for name in names]
    given = folder / "iteration.json"
    if not given.is_file():
        try:
            found = [row["name"] for row in call(program_words(store, KNOWLEDGE, "targets"), store)["kbs"]]
            known = f"The knowledge bases of this project: {', '.join(found) or 'none'}."
        except Refused as error:
            known = f"The list of the knowledge bases is not readable: {error}."
        gaps = shlex.join([sys.executable, "-B", str(PACKAGE / "kb/gaps.py"), "--project", str(store.project)])
        raise Refused(f"the file {relative(store, given)} is absent. The user writes the input of an iteration there (kb/IMPROVEMENT-LOOP.md, "
                      f"section \"Iteration input\"). {known} This command shows their gaps: {gaps}")
    config = folder / "run-config.json"
    if not config.is_file():
        config = PACKAGE / RUN_CONFIG
    if unfinished:
        return [given, config]
    copies.mkdir(parents=True, exist_ok=True)
    for name, source in zip(names, (given, config)):
        save(copies / name, source.read_bytes())
    return [copies / name for name in names]


def run_knowledge(store, folder, held):
    try:
        iteration, config = knowledge_inputs(store, folder)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"the state of the loop is not readable: {error}") from None
    command = program_words(store, KNOWLEDGE, "--iteration", relative(store, iteration), "--run-config", relative(store, config),
                            "--out", relative(store, folder))
    lines = []
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errors:
        with subprocess.Popen(command, cwd=store.project, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, text=True,
                              errors="replace", pass_fds=(held,)) as process:
            for line in process.stdout:     # the operator reads the maximum agent count before the work
                lines.append(line)
                print(line, end="", file=sys.stderr, flush=True)
        errors.seek(0)
        reason = errors.read().strip()
    agents = next((int(found[1]) for line in lines if (found := re.match(r"maximum agent count: (\d+)", line))), None)
    if process.returncode not in (0, 3):
        raise Refused(reason or "".join(lines).strip() or f"kb/improve.py ended with the exit code {process.returncode}")
    state = read_object(folder / "state.json") or {}
    number = state.get("iteration")
    waiting = (state.get("stopped_at") or {}).get("waiting") or []
    rows = knowledge_issues(folder)
    result = dict(iteration=number, agents=agents, issues=rows[:ISSUES], total=len(rows))
    if process.returncode == 0:
        failed = [dict(step=row.get("step"), reason=row.get("reason")) for row in state.get("finished", [])
                  if row.get("iteration") == number and row.get("status") != "done"]
        return dict(result, status="DONE", report=relative(store, folder / f"iteration-{number}/report.md"), failed_steps=failed,
                    next=[f"{COMMAND} review"])
    if not waiting:
        return dict(result, status="BLOCKED", reason=reason, next=[f"{COMMAND} run knowledge"])
    return dict(result, status="WAITING_FOR_AGENTS", waiting_for=waiting, next=[f"{COMMAND} run knowledge"])


def knowledge_issues(folder):
    rows = [dict(check=row.get("check"), item=row.get("item"), state=row.get("log_state") or row.get("status"), occurrences=row.get("affected"),
                 targets=row.get("targets")) for row in read_lines(folder / "findings.jsonl") if row.get("status") not in ENDED]
    return sorted(rows, key=lambda row: -(row["occurrences"] or 0))


RUNS = dict(engine=run_issues("engine"), project=run_issues("project"), memory=run_memory, knowledge=run_knowledge)


# status

FAULTS = (OSError, ValueError, KeyError, TypeError, AttributeError, Refused)


def fault(error):
    return str(error) if isinstance(error, (ValueError, Refused)) and not isinstance(error, UnicodeError) else f"{type(error).__name__}: {error}"


def area_issues(store, area, folder, state):
    """Return the issues of an area that have no end, the highest count first, and the command that gives all of them."""
    if area == "memory":
        rows = [row for row in workflow_usage.proposals(store, state)["proposals"] if row["decided"] is None]
        return rows[:ISSUES], len(rows), "eng_sk workflow-usage"
    if last_iteration(folder) is None:
        return [], 0, None
    if area == "knowledge":
        rows = knowledge_issues(folder)
        return rows[:ISSUES], len(rows), f"the file {relative(store, folder / 'findings.jsonl')} holds each row"
    words = ("report", "--out", relative(store, folder), "--limit", "all")
    rows = [row for row in call(program_words(store, ENGINE, *words), store)["findings"] if row["state"] not in ENDED]
    rows.sort(key=lambda row: -(row["occurrences"] or 0))
    return rows[:ISSUES], len(rows), shown_command(store, ENGINE, *words)


def iteration_state(folder, active):
    line = last_iteration(folder)
    if line is None:
        return None
    if active:
        name = "running"
    elif ((read_object(folder / "state.json") or {}).get("stopped_at") or {}).get("waiting"):
        name = "waiting for agents"
    else:
        name = "ended" if line.get("end") else "unfinished"
    return dict(number=line["iteration"], start=line.get("start"), end=line.get("end"), state=name)


def last_changes(comparisons, folder):
    """Return the comparisons of the last iteration of a loop folder that the statistics hold, or None."""
    found = {}
    for row in comparisons:
        place, _, number = row["to"]["iteration"].rpartition("/iteration-")
        if place == folder and number.isdecimal():
            found.setdefault(int(number), []).append(row)
    return found[max(found)] if found else None


@contextmanager
def open_log(store):
    book, folder = capture.logbook(), log_folder(store)
    require((folder / "state.json").is_file(), "the project has no project log. eng_sk capture on creates it")
    with book.directory(folder) as fd:
        found = book.load(fd)
        found.inspect()
        yield book, found


def shown_group(row):
    return {key: row[key] for key in ("cause", "components", "count", "first", "last", "states", "returns", "refs")}


def log_command(store, *words):
    return shlex.join([sys.executable, "-B", str(capture.LOGBOOK), str(log_folder(store)), *words])


def status(store):
    """Read the settings, the iterations, the issues and the log. A source that is not readable stands in `missing`."""
    state = store.snapshot()
    active, missing, areas = running(store), [], {}

    def read(source, step, empty):
        try:
            return step()
        except FAULTS as error:
            missing.append(dict(source=source, reason=fault(error)))
            return empty

    folders = {area: store.project / loop_folder(store, area) for area in AREAS}
    comparisons = []
    if any(folder.is_dir() for folder in folders.values()):
        comparisons = read("statistics", lambda: call(program_words(store, STATISTICS, "show", "--limit", "all"), store)["comparisons"], [])
    for area, row in settings(state).items():
        folder = folders[area]
        rows, total, more = read(f"issues of the area {area}", lambda: area_issues(store, area, folder, state), ([], None, None))
        areas[area] = dict(row, iteration=read(f"iterations of the area {area}",
                                               lambda: iteration_state(folder, bool(active) and active["area"] == area), None),
                           issues=rows, issues_total=total, change=last_changes(comparisons, relative(store, folder)))
        if total and total > len(rows):
            areas[area]["next"] = more

    def read_log():
        with open_log(store) as (book, found):
            readers = found.readers()
            groups = book.groups_reply(found, None, 0, GROUPS)
        result = dict(path=relative(store, log_folder(store)), entries=readers["entries"],
                      readers={name: value["waiting"] for name, value in readers["readers"].items()},
                      issues=[shown_group(row) for row in groups["groups"]], issues_total=groups["total"])
        if groups["next"] is not None:
            result["next"] = log_command(store, "groups", "--limit", "all")
        if groups["damaged"]:
            missing.append(dict(source="project log", reason=f"{len(groups['damaged'])} compaction results are damaged", damaged=groups["damaged"]))
        return result

    log = read("project log", read_log, dict(path=relative(store, log_folder(store)), entries=None, readers={}, issues=[], issues_total=None))
    return dict(areas=areas, running=active, log=log, missing=missing)


def short_status(store):
    """The settings and the running area for the prompt hook. The terminal reads the logs and the reports."""
    return dict(areas=settings(store.snapshot()), running=running(store), terminal=f"{COMMAND} status")


# review, stats and share

def file_proposals(store, area, folder, missing):
    """Yield each proposal file of an area that no commit holds. `missing` gets each file that is not readable."""
    def key_of(row):
        return json.dumps([row.get("check"), row.get("item")], sort_keys=True)

    known = {key_of(row): row for row in read_lines(folder / "findings.jsonl")}
    paths = [path for path in folder.glob("iteration-*/proposals/P-*.json") if re.fullmatch(r"P-\d+", path.stem)]
    for path in sorted(paths, key=lambda path: [int(number) for number in re.findall(r"\d+", f"{path.parts[-3]} {path.stem}")]):
        name = relative(store, path)
        try:
            proposal = read_object(path) or {}
            applied = read_object(path.with_name(path.stem + ".apply.json")) or {}
        except FAULTS as error:
            missing.append(dict(source=name, reason=fault(error)))
            continue
        if applied.get("commit"):
            continue
        lines = [known[key_of(key)] for key in proposal.get("finding_keys") or [] if isinstance(key, dict) and key_of(key) in known]
        if any(line.get("commit") and line.get("proposal") == name for line in lines):
            continue
        keys = [key for key in proposal.get("finding_keys") or [] if isinstance(key, dict)]
        if journal_issue(proposal) or any(journal_issue(row) for row in lines + keys):
            command = "/eng_sk_dreamon review " + area
        elif area == "knowledge":
            command = shown_command(store, KNOWLEDGE, "apply", "--proposal", name, "--findings", relative(store, folder / "findings.jsonl"))
        else:
            command = shown_command(store, ENGINE, "apply", "--out", relative(store, folder), "--proposal", name)
        counts = [count for line in lines if (count := line.get("occurrences", line.get("affected"))) is not None]
        row = dict(area=area, id=f"{path.parts[-3]}/{path.stem}", text=proposal.get("reason"), evidence=proposal.get("evidence"),
                   test=proposal.get("tests") or None, expected_gain=proposal.get("expected_gain"), against=proposal.get("against"),
                   count=sum(counts) if counts else None, returns=sum(line.get("reopen_count") or 0 for line in lines) if lines else None,
                   tasks=[], cause=proposal.get("cause"), files=proposal.get("files"), blocks_apply=proposal.get("blocks_apply") or [], next=command)
        yield dict(row, missing=[key for key in ("text", "evidence", "test", "expected_gain", "against", "count") if row[key] in (None, [])])


def memory_proposals(store, state):
    for found in workflow_usage.proposals(store, state)["proposals"]:
        answer = json.dumps(dict(id=workflow_usage.ANSWER + found["id"], decisions=[dict(decision="DECISION", reason="REASON")]))
        row = dict(area="memory", id=found["id"], kind=found["kind"], text=found["text"], evidence=found["tasks"], test=None, expected_gain=None,
                   against=found["against"] or None, count=found["count"], tasks=found["tasks"], decided=found["decided"],
                   next=f"printf '%s' {shlex.quote(answer)} | eng_sk record")
        yield dict(row, missing=[key for key in ("test", "expected_gain", "against") if row[key] is None])


def review(store):
    """Return each proposal without a commit and the repeated causes of the log. The reply invents no gain and no counterargument."""
    state, rows, missing = store.snapshot(), [], []
    for area in AREAS:
        try:
            found = (memory_proposals(store, state) if area == "memory" else
                     file_proposals(store, area, store.project / loop_folder(store, area), missing))
            for row in found:
                rows.append(row)
        except FAULTS as error:
            missing.append(dict(source=f"proposals of the area {area}", reason=fault(error)))
    result = dict(proposals=rows, candidates=[], candidates_total=None, missing=missing)
    try:
        with open_log(store) as (book, found):
            groups = book.groups_reply(found, None, 0, None)
        candidates = [shown_group(row) for row in groups["groups"] if row["candidate"]]
        result.update(candidates=candidates[:GROUPS], candidates_total=len(candidates))
        if len(candidates) > GROUPS:
            result["next"] = log_command(store, "groups", "--limit", "all")
        if groups["damaged"]:
            missing.append(dict(source="project log", reason=f"{len(groups['damaged'])} compaction results are damaged", damaged=groups["damaged"]))
    except FAULTS as error:
        missing.append(dict(source="project log", reason=fault(error)))
    return result


def stats(store):
    try:
        values = call(program_words(store, STATISTICS, "show"), store)
    except Refused as error:
        return dict(status="BLOCKED", reason=str(error), next=[f"{COMMAND} run AREA"])
    if values["next"]:
        values["next"] = shown_command(store, STATISTICS, "show", "--limit", "all")
    try:
        return dict(values, status="DONE", page=call(program_words(store, STATISTICS, "page"), store)["page"])
    except Refused as error:
        return dict(values, status="DONE", page=None, page_reason=str(error))


def share(store, action, record=None):
    """Call share.py with the arguments of the record. The program does the privacy test and asks for the approval; nothing pushes."""
    positions, options, optional = SHARE_ARGUMENTS[action]
    required, words = [*positions, *options], action.replace("_", " ")
    if record is None:
        return dict(form=[*required, *optional], required=required, lists=sorted(SHARE_LISTS & set(optional)),
                    command=f"eng_sk control --record '/eng_sk_dreamon area {words}'")
    require(policy.resolve(store, store.snapshot())["harness"], "harness off")
    unknown, absent = sorted(set(record) - {*required, *optional}), [name for name in required if name not in record]
    # TODO: the code after this check must handle the missing value
    check_warning(not unknown, f"unknown fields: {', '.join(unknown)}")
    require(not absent, f"absent fields: {', '.join(absent)}")

    def values(name):
        given = record[name]
        rows = given if name in SHARE_LISTS else [given]
        require(isinstance(rows, list) and all(isinstance(value, str) and value and "\0" not in value for value in rows),
                f"the field {name} needs {'a list of texts' if name in SHARE_LISTS else 'a text'}")
        # An absolute path never starts like an option.
        return [str(store.project / Path(value).expanduser()) if name in SHARE_PATHS else value for value in rows]

    command = [sys.executable, "-B", str(PACKAGE / SHARE), action.removeprefix("share_")]
    for name in (*options, *optional):
        if name in record:
            command += [f"--{name.replace('_', '-')}={value}" for value in values(name)]
    command += [value for name in positions for value in values(name)]
    try:
        reply = call(command, store, passed=(0, 1))
    except Refused as error:
        return dict(status="BLOCKED", reason=str(error))
    state = reply.pop("state")
    return dict(reply, status="BLOCKED" if state == "REFUSED" else state)


def control(store, action, area=None, record=None):
    if action in ("on", "off", "auto_on", "auto_off"):
        return change(store, action, area)
    if action == "run":
        return run(store, area)
    if action in SHARE_ARGUMENTS:
        return share(store, action, record)
    return dict(status=status, review=review, stats=stats)[action](store)
