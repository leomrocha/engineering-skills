"""Revalidate a private DreamOn correction grant before using the existing apply paths."""
from argparse import Namespace
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import sys
from time import monotonic

from . import commit_service, dreamon, policy
from .state import digest, encode, private, require, save, unique_object


AUTHORITY = "dreamon-authority.json"
AREAS = ("engine", "project", "knowledge")
CHECKS = ("failure", "unaffected", "counterexample", "caller")
KEYS = {
    "version", "area", "item", "revision", "head", "policy", "expires_at", "automatic",
    "proposal", "proposal_sha256", "patch_sha256", "checks",
}
SCOPED_KEYS = KEYS - {"expires_at"} | {"runner", "finding_id", "files"}
PERMITTED_KEYS = SCOPED_KEYS | {"permission"}     # The ID of the DreamOn run whose start gave the permission.
HEX = re.compile(r"[a-f0-9]{64}")


class ComparisonPending(ValueError):
    """Keep the unresolved comparison dependency through an in-place rollback."""

    def __init__(self, dependency):
        super().__init__(dependency["consequence"])
        self.dependency = dependency


def _modules():
    # The existing apply programs share top-level imports when run as scripts.
    folder = str(Path(__file__).resolve().parents[1] / "kb")
    sys.path.insert(0, folder)
    try:
        import engine_loop
        import improve
        import loop_custody
    finally:
        sys.path.remove(folder)
    return engine_loop, improve, loop_custody


def _private_json(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and not info.st_mode & 0o077,
            f"{path.name} must be a direct owner-private regular file",
        )
        return json.load(stream, object_pairs_hook=unique_object)


def _held_lock(store, held):
    require(type(held) is int, "implementation requires the active DreamOn project lock")
    current = (store.base / dreamon.LOCK).lstat()
    known = os.fstat(held)
    require(stat.S_ISREG(current.st_mode) and (known.st_dev, known.st_ino) == (current.st_dev, current.st_ino),
            "implementation requires the active DreamOn project lock")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)


def policy_digest(store):
    """Fingerprint current rules and stage controls without volatile journal counters."""
    state = store.snapshot()
    resolved = policy.resolve(store, state)
    return digest(dict(
        settings={key: value for key, value in resolved.items() if key not in ("generation", "revision")},
        dreamon=state.get("dreamon_stages", {}),
        assistance=state.get("dreamon", {}).get("agent_assistance", {}),
    ))


def _grant(store, area, row, automatic):
    scoped_path = _scoped_authority(store, row.get("runner"))
    try:
        grant = _private_json(scoped_path)
    except FileNotFoundError:
        require(not row.get("scoped_effect"), "the scoped grant is absent or revoked")
        try:
            grant = _private_json(store.base / AUTHORITY)
        except FileNotFoundError:
            raise ValueError(f"{AUTHORITY} is absent") from None
    require(_grant_shape(grant), "invalid DreamOn implementation grant")
    if grant["version"] == 2:
        require(grant["runner"] == row.get("runner") and grant["finding_id"] == row.get("id"),
                "scoped grant belongs to another iteration or finding")
    require(grant["area"] == area and grant["item"] == row.get("item") is not None
            and grant["revision"] == row.get("revision") is not None,
            "grant does not match the current area, finding item and revision")
    require(type(grant["automatic"]) is bool and (not automatic or grant["automatic"]),
            "grant does not authorize automatic implementation")
    if grant["version"] == 1:
        require(isinstance(grant["expires_at"], str), "grant expiry needs an absolute UTC time")
        expiry = datetime.fromisoformat(grant["expires_at"])
        require(expiry.utcoffset() is not None and expiry.utcoffset().total_seconds() == 0,
                "grant expiry needs an absolute UTC time")
        require(expiry > datetime.now(timezone.utc), "DreamOn implementation grant expired")
    state = store.snapshot()
    resolved = policy.resolve(store, state)
    require(resolved["harness"] and "local" in resolved["locations"], "current policy denies local implementation")
    require(grant["policy"] == policy_digest(store), "current project policy differs from the grant")
    if automatic:
        from .dreamon_run import options

        require(options(state, area)["implement"], "current settings disable automatic implementation")
        require(state.get("dreamon_stages", {}).get("automatic_full") is True, "automatic full run disabled")
    return grant



def owner_grant(store, row):
    """True when the owner placed a grant for this revision of the finding. Its own proposal then goes first."""
    try:
        grant = _private_json(store.base / AUTHORITY)
    except (OSError, ValueError):
        return False
    return type(grant) is dict and all(grant.get(key) == row.get(key) for key in ("area", "item", "revision"))


def _scoped_authority(store, runner):
    if isinstance(runner, str) and re.fullmatch(r"[a-f0-9]{32}", runner):
        return store.base / "dreamon-grants" / (runner + ".json")
    return store.base / "dreamon-grants" / "absent"


def _grant_shape(grant):
    return (type(grant) is dict and type(grant.get("version")) is int
            and ((grant["version"] == 1 and grant.keys() == KEYS)
                 or (grant["version"] == 2 and grant.keys() in (SCOPED_KEYS, PERMITTED_KEYS))))


def _scoped_row(store, db, run):
    from . import dreamon_run

    require(run.get("receiver") == digest([store.key, store.actor, store.session])
            and run.get("reservation") is None and run.get("trigger") == "manual",
            "the proposal belongs to another manual receiver")
    row = dreamon_run.pinned_work(db, run, inactive=True)
    require(row["position"] == 3 and row["area"] in AREAS, "the finding has no supported correction position")
    return dict(row, runner=run["id"])


def _scoped_key(row):
    return dict(kb=row.get("kb"), check=row["check"], item=row["item"])


def prepare(store, iteration, patch_path, checks):
    """Save a reviewed patch candidate for the original manual finding. This grants no effect."""
    from . import dreamon_run
    _check_roles(checks, scoped=True)
    with dreamon.only_run(store, "project"), closing(dreamon_run.database(store, True)) as db:
        run = next(dreamon_run._runs(db, ident=iteration), None)
        require(run is not None, "unknown DreamOn iteration")
        return _prepare_locked(store, db, run, patch_path, checks)


def worker_draft(store, db, run, row):
    """Reuse the scoped writer for one current, executed and source-checked return."""
    from .dreamon_assistance import settings
    investigation = row.get("investigation") or {}
    for packet in reversed(run.get("continued_assignments", ())):
        ident = packet["assignment"]
        answer = investigation.get("advice", {}).get(ident, {})
        candidate = answer.get("correction")
        if not candidate or not answer.get("host_execution") or answer.get("delivery_receipt") != packet["receipt"]:
            continue
        if settings(store.snapshot(), row["area"])["propose"]["mode"] != "on":
            return None
        check = investigation.get("return_checks", {}).get(ident, {})
        require(check.get("result") == "PASS", "worker correction source unavailable")
        _, _, custody = _modules()
        patch = _worker_patch(store, custody, ident, candidate)
        return _prepare_locked(store, db, run, str(patch.relative_to(store.project)), candidate["checks"],
                               candidate=candidate, source=check["locator"]) | dict(
                                   assignment=ident, counterexample=answer["counterexample"])


def scope_error(store, files, text):
    """Return the reason that a patch lies outside the permission of a DreamOn run, or None."""
    if re.search(r"^(?:deleted file mode |\+\+\+ /dev/null)", text, re.MULTILINE):
        return "the permission of a run covers no deletion of a project file"
    for name in files:
        parts = Path(name).parts
        if any(part.startswith(".") for part in parts) or parts[-1] in ("AGENTS.md", "CLAUDE.md"):
            return f"the permission of a run covers no change of {name}"
        if len(parts) > 2 and parts[0] == "kb" and (store.project / "kb" / parts[1] / "kb.json").is_file():
            return f"{name} is knowledge base content, which waits for the owner's analysis"
    return None


def _assess_operation(row, operation, *, scoped, files=(), patch_sha256=None, patch_checks=None,
                      earlier_commit=None, earlier_base=None, defer=False):
    from kb.dreamon_analysis import operation_assessment

    assessment = operation_assessment(row, row.get("proposal") or {}, operation, scoped=scoped, files=files,
                                      patch_sha256=patch_sha256, patch_checks=patch_checks,
                                      earlier_commit=earlier_commit, earlier_base=earlier_base)
    blockers = [item for item in assessment["checks"] if item["result"] != "PASS"]
    if not (defer and len(blockers) == 1 and blockers[0]["result"] == "UNKNOWN"
            and blockers[0]["prerequisite"] == "first-cause effect comparison"):
        require(not blockers, ". ".join(item["consequence"] for item in blockers))
    return assessment


def permit_correction(store, db, run, row, permission, ident, answer, *, last=None):
    """Turn a returned patch into the exact grant that the start of this run permits. The replay stays the proof."""
    from .dreamon_assistance import reopen_return

    _, improve, custody = _modules()
    require(row["area"] in AREAS, "this area has no supported correction apply procedure")
    candidate = answer["correction"]
    check = reopen_return(store, answer, row=row)
    require(check["result"] == "PASS", "correction source: " + str(check.get("reason")))
    patch = _worker_patch(store, custody, ident, candidate)
    text = patch.read_text(encoding="utf-8")
    files = improve.parse_patch(text)["files"]
    require((reason := scope_error(store, files, text)) is None, reason)
    current = _current_finding(store, row["area"], row, scoped=True, last=last)
    draft = _prepare_locked(store, db, run, str(patch.relative_to(store.project)), candidate["checks"], candidate=candidate,
                            source=check["locator"], permitted=True, answer=answer, current=current)
    if draft["status"] == "DEFERRED":
        return dict(draft, assignment=ident, patch_sha256=candidate["patch_sha256"])
    grant = dict(_scoped_grant(store, row, run["id"], draft["proposal"]), permission=permission["run"])
    path = _scoped_authority(store, run["id"])
    private(path.parent)
    save(path, encode(grant))
    return dict(draft, assignment=ident, checks=grant["checks"], authority="the start of run " + permission["run"])


ABSENT_NAME = re.compile(r"(?:AttributeError|ImportError|ModuleNotFoundError|NameError|TypeError)\b")


def program_error(improve, text, tree, test):
    """Return the last line of the error of a test that can show a bug, or None. A name that is absent in the lines of the
    test shows no bug: the test can use a function that its commit adds. A denied access comes from the sandbox."""
    roots = tuple({f"{place}/" for place in (tree, Path(tree).resolve(), "/trial")})
    for kind, name, error, body in improve.test_errors(text):
        if kind != "ERROR" or not (name == test or name.startswith(test + ".") or test.endswith("." + name)):
            continue
        files = [file.removeprefix(root) for file in re.findall(r'(?m)^  File "([^"]+)"', body) for root in roots
                 if file.startswith(root) and "/site-packages/" not in file]
        works = any(not any(improve.covers(place, file) for place in improve.TEST_FOLDERS) for file in files)
        if not error.startswith("PermissionError") and (works or not ABSENT_NAME.match(error)):
            return error
    return None


RETRYABLE_PROOF = {"sandbox_unavailable", "proof_timeout", "test_outcome_unavailable"}


def _worker_patch(store, custody, ident, candidate):
    """Open the canonical patch or a patch inside this assignment's own folder."""
    relative = candidate.get("patch_path", f"tmp/{ident}.patch")
    require(isinstance(relative, str) and (relative == f"tmp/{ident}.patch" or (
        Path(relative).parent == Path("tmp") / ident and Path(relative).suffix == ".patch")),
        "the patch must stay at the assignment's approved location")
    patch = custody.local_path(store.project, relative)
    require(patch.is_file(), "the assignment patch is absent")
    require(digest(patch.read_bytes()) == candidate["patch_sha256"], "the assignment patch changed")
    return patch


def verify_earlier(store, row, ident, earlier):
    """Prove that a commit of the present history corrected a finding: its test fails on the commit before it and passes on
    Git HEAD, and the commit changes a file that the finding names. Return the proof, with a warning when the commit changes tests only.

    The first commit of a file or of a test can already hold the correction. A patch that puts the bug back then takes the
    place of the commit before the correction."""
    from .dreamon_assistance import refresh_cause_comparison
    from .dreamon_evidence import NAMED_FILE, local_search, record_text

    _, improve, custody = _modules()
    commit, test, back = earlier.get("commit"), earlier["test"], None
    head = _git_head(store)
    trial_key = digest([head, row.get("revision"), ident, earlier])
    try:
        custody.validate_test_id(store.project, test)
    except ValueError as error:
        raise improve.ProofFailure(str(error), "invalid_test", "test_locator") from error
    parent = None
    if commit is None:
        try:
            patch = _worker_patch(store, custody, ident, earlier)
        except ValueError as error:
            raise improve.ProofFailure(str(error), "invalid_patch", "patch_custody") from error
        back = patch.read_text(encoding="utf-8")
        files = improve.parse_patch(back)["files"]
        require(files and not (improve.path_errors(files) or custody.patch_file_errors(store.project, patch, files)),
                "the patch that puts the bug back names an unsupported destination")
        require(not any(improve.covers(place, name) for place in improve.TEST_FOLDERS for name in files),
                "the patch that puts the bug back changes a test")
    else:
        require(dreamon.git(store, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0,
                "the named commit does not belong to the present history")
        prior = dreamon.git(store, "rev-parse", "--verify", commit + "^")
        require(prior.returncode == 0, "the named commit has no commit before it")
        parent = prior.stdout.strip()
        files = improve.commit_files(store.project, commit)
    place_before = "with the patch that puts the bug back" if back else "on the commit before the correction"
    texts = [row.get(key) for key in ("component", "cause", "text")] + list(row.get("evidence") or ())
    # An earlier compaction result can hold a cut text. The log record holds the complete text.
    search = local_search(store)
    if own := search.own_refs(row):
        try:
            records = search.log().records
            texts += [record_text(records[ref]) for ref in own if ref in records]
        except (OSError, ValueError):
            pass        # Without a readable log, the finding itself names the files.
    named = {name for text in texts if isinstance(text, str) for name, _ in NAMED_FILE.findall(text)}
    require(named & set(files), f"the named {'patch' if back else 'commit'} changes no file that the finding names")
    # A test of a new file always fails before its commit, so this failure shows no bug.
    require(back or any(dreamon.git(store, "cat-file", "-e", f"{commit}^:{name}").returncode == 0 for name in named & set(files)),
            "the named commit adds the file of the finding, so no earlier commit holds the bug. A patch that puts the bug back can prove the test")
    criteria = dict(scoped=True, files=files, patch_sha256=earlier.get("patch_sha256"), patch_checks=dict(failure=test),
                    earlier_commit=commit, earlier_base=parent)

    def comparison_wait(outcomes):
        reviewed = refresh_cause_comparison(store, store.snapshot(), row)
        assessment = _assess_operation(reviewed, "verify_earlier", defer=True, **criteria)
        if assessment["result"] == "UNKNOWN":
            dependency = next(check for check in assessment["checks"] if check["result"] == "UNKNOWN")
            return dict(status="DEFERRED", dependency=dependency, authority="NONE",
                        **{name: earlier[name] for name in ("commit", "patch_sha256") if name in earlier},
                        **({"proof": dict(trial_key=trial_key, completed=outcomes)} if outcomes else {}))
        return None

    saved_proof = next((proof for state in ("comparison_wait", "proof_retry")
                        if (proof := (row.get(state) or {}).get("proof") or {}).get("trial_key") == trial_key), {})
    outcomes = dict(saved_proof.get("completed") or {})
    if waiting := comparison_wait(outcomes):
        return waiting

    trial_root = custody.local_path(store.project, "tmp")
    trial_root.mkdir(exist_ok=True)
    # The commit before the correction gets the test files of the correction. A commit of test files only corrected a test, so its
    # test runs there as it was.
    tests = [] if improve.tests_only(files) else [name for name in files if any(improve.covers(place, name) for place in improve.TEST_FOLDERS)]
    folder = Path(tempfile.mkdtemp(prefix="dreamon-earlier-", dir=trial_root))
    try:
        for name, revision in (("before", head if back else commit + "^"), ("after", head)):
            if name in outcomes:
                continue
            tree = folder / name / "tree"
            improve.copy_tracked(store.project, tree, revision)
            if back and name == "before":
                done = improve.git(tree, "apply", str(patch))
                require(done.returncode == 0, "the patch that puts the bug back does not apply to Git HEAD: " + done.stderr.strip())
            for path in tests if name == "before" else ():
                if dreamon.git(store, "cat-file", "-e", f"{commit}:{path}").returncode == 0:
                    done = improve.git(tree, "-C", str(store.project), "show", f"{commit}:{path}")
                    require(done.returncode == 0, f"the test file {path} of the commit is not readable")
                    (tree / path).parent.mkdir(parents=True, exist_ok=True)
                    (tree / path).write_text(done.stdout, encoding="utf-8")
            improve.leave_out_settings(tree)
            with improve.child_context(sandbox=True):
                result = improve.run_tests(tree, [test], folder / name / "tests.txt")
            if result.get("outcomes") is None:
                failure = improve.ProofFailure(str(result.get("reason")), result.get("failure_code",
                    "sandbox_unavailable" if result.get("sandbox_unavailable") else "test_outcome_unavailable"),
                    "sandbox_" + name, completed=outcomes)
                failure.details["trial_key"] = trial_key
                raise failure
            outcomes[name] = improve.named_outcome(result["outcomes"], test)
            if name == "before" and outcomes[name] == "error":
                error = program_error(improve, (folder / name / "tests.txt").read_text(encoding="utf-8"), tree, test)
                require(error, f"the test {test} stops {place_before}, because a name is absent in the test or the sandbox denies an access. This error shows no bug. Name a test that fails there with a wrong result")
                outcomes["before_error"] = error[:300]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if _git_head(store) != head:
        raise improve.ProofFailure("Git HEAD changed during earlier proof", "checkpoint_changed", "checkpoint",
                                   completed=outcomes)
    if outcomes["before"] not in ("failure", "error"):
        raise improve.ProofFailure(f"the test {test} does not fail {place_before} ({outcomes['before']})",
                                   "baseline_passed", "sandbox_before", completed=outcomes)
    if outcomes["after"] != "passed":
        raise improve.ProofFailure(f"the test {test} does not pass on the present commit ({outcomes['after']})",
                                   "correction_test_failed", "sandbox_after", completed=outcomes)
    if back:
        _worker_patch(store, custody, ident, earlier)
    if waiting := comparison_wait(outcomes):
        return waiting
    # A commit that only weakens the test gives the same two outcomes. The program can still hold the bug.
    warnings = [] if back or not improve.tests_only(files) else [
        dict(file=name, reason="the commit changes tests only, so it proves no change of a program") for name in files]
    return dict(**(dict(patch=back) if back else dict(commit=commit)), test=test, checked_head=head,
                **outcomes, **({"warnings": warnings} if warnings else {}))


def take_back_open(store, *, owns=None):
    """A process that ended during a trial left its patch in the files of the project. Take this patch back before the next work.
    Return None, or the files of these trials and, in `left`, the reason for each file that keeps a part of the patch."""
    records = [path for area in AREAS
               for path in sorted((store.project / dreamon.loop_folder(store, area)).glob("iteration-*/proposals/P-*.open"))]
    if not records:
        return None
    _, improve, _ = _modules()
    files, left, deferred = [], {}, {}
    for record in records:
        try:
            if owns is not None:
                loc = dreamon.relative(store, record)
                require(record.resolve() == record, "indirect trial record")
                require(stat.S_ISREG(record.lstat().st_mode), "trial record is not a regular file")
                trial = improve.read_json(record, "record of an open patch")
                named = trial.get("files")
                require(isinstance(named, list) and named and all(isinstance(name, str) and name
                        and not Path(name).is_absolute() and ".." not in Path(name).parts for name in named),
                        "trial file scope unavailable")
                proposal = record.with_suffix(".json")
                if proposal.resolve() != proposal or not owns(proposal, trial):
                    deferred[loc] = named
                    continue
            named, kept = improve.take_back_record(store.project, record)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, improve.Refusal) as error:
            named, kept = [], {dreamon.relative(store, record): f"unreadable record of an open patch: {error}"}
            if owns is not None:
                deferred[dreamon.relative(store, record)] = None
        files.extend(named)
        left.update(kept)
    return dict(files=files, left=left, **({"deferred": deferred} if deferred else {}))


def end_correction(store, run, ident, *, applied, files):
    """Withdraw the grant of a correction without a commit. `files` also deletes the temporary files of the correction.
    The proposal, its patch and the receipt stay as evidence."""
    _, _, custody = _modules()
    require(re.fullmatch(r"[a-f0-9]{64}", ident), "invalid assignment ID")
    path = _scoped_authority(store, run["id"])
    proposal = _private_json(path)["proposal"] if path.is_file() else None
    if not applied:
        path.unlink(missing_ok=True)
    names = [] if not files else [f"tmp/{ident}.patch", f"tmp/{ident}"]
    if proposal:
        names.append(str(Path(proposal).with_suffix(".scoped-trial")))
    for name in names:
        try:
            found = custody.local_path(store.project, name)
        except ValueError:
            continue        # A link leads out of the project. DreamOn deletes only its own files.
        if found.is_dir():
            shutil.rmtree(found)
        else:
            found.unlink(missing_ok=True)


def _same_files(store, checkpoint, head, files):
    """True when the later commits leave the files of a correction as they stood at its checkpoint."""
    return (dreamon.git(store, "merge-base", "--is-ancestor", checkpoint, head).returncode == 0
            and dreamon.git(store, "diff", "--quiet", checkpoint, head, "--", *files).returncode == 0)


def _prepare_locked(store, db, run, patch_path, checks, *, candidate=None, source=None, permitted=False, answer=None,
                    current=None):
    _, improve, custody = _modules()
    iteration = run["id"]
    row = _scoped_row(store, db, run)
    if not permitted:       # `implement` checks the finding of a permitted correction at once.
        _current_finding(store, row["area"], row, scoped=True)
    require(permitted or run["stop"] not in ("assistance_pending", "effect_ready", "interrupted", "user_stop"),
            "finish the authorized iteration or recover its effect first")
    fresh = store.snapshot()
    require(policy.resolve(store, fresh)["harness"] and "local" in policy.resolve(store, fresh)["locations"],
            "current policy denies local proposal preparation")
    patch = custody.local_path(store.project, patch_path)
    require(patch.is_file(), "scoped correction patch missing")
    raw = patch.read_bytes()
    if candidate:
        require(digest(raw) == candidate["patch_sha256"], "worker correction patch changed")
    text = raw.decode("utf-8")
    files = improve.parse_patch(text)["files"]
    require(files and not (improve.path_errors(files) or custody.patch_file_errors(store.project, patch, files)),
            "patch names an unsupported destination")
    if row.get("journal_links"):
        require(files == [row["component"]], "patch differs from the original journal component")
    dirty = improve.dirty_error(store.project, files)
    if dirty is not None:
        raise improve.ProofFailure(f"{commit_service.OPEN_CHANGE}: the correction needs clean affected files. {dirty}",
                                   "open_change", "affected_files")
    _verify_sources(store, improve, custody, files, checks)
    head = _git_head(store)
    if candidate:
        require(source in files and (head == candidate["checkpoint"] or permitted and _same_files(
            store, candidate["checkpoint"], head, files)), "worker correction scope or checkpoint differs")
    if permitted:
        from .dreamon_assistance import refresh_cause_comparison

        patch_sha256 = candidate["patch_sha256"]
        criteria = dict(scoped=True, files=files, patch_sha256=patch_sha256, patch_checks=checks)
        _assess_operation(current, "permit_correction", **criteria)
        reviewed = refresh_cause_comparison(store, fresh, row)
        assessment = _assess_operation(reviewed, "permit_correction", defer=True, **criteria)
        if assessment["result"] == "UNKNOWN":
            dependency = next(check for check in assessment["checks"] if check["result"] == "UNKNOWN")
            return dict(status="DEFERRED", dependency=dependency, authority="NONE")
    directory = custody.local_path(store.project, dreamon.loop_folder(store, row["area"]))
    try:
        directory = improve.out_dir(store.project, directory)
    except improve.Refusal as exc:
        raise ValueError(str(exc).replace(str(store.project) + "/", "")) from exc
    # Keep each reviewed draft under the existing proposal format without overwriting an earlier draft.
    folder = directory / "iteration-1" / "proposals"
    custody.local_path(store.project, folder)
    number = max((int(path.stem.removeprefix("P-")) for path in folder.glob("P-*.json")
                  if path.stem.removeprefix("P-").isdecimal()), default=0) + 1
    key = _scoped_key(row)
    reason = "Scoped DreamOn correction"
    change = dict(finding=[key], tests=list(checks.values()), reason=reason, evidence=row.get("evidence", []))
    path = improve.write_proposal(folder, number, 1, change, files, text, None, store.project, None, [key],
                                  dreamon_runner=run["id"], dreamon_checks=checks, checkpoint=head,
                                  journal_links=row.get("journal_links"),
                                  **(dict(dreamon_answer={key: answer[key] for key in ("counterexample", "text")}) if answer else {}))
    # The reusable proposal writer emits an absolute patch locator. Store the sibling name in new proposals.
    proposal = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    proposal["patch"] = path.with_suffix(".patch").name
    improve.write_json(path, proposal)
    return dict(status="DRAFT", iteration=iteration, proposal=str(path.relative_to(store.project)),
                files=files, authority="NONE")


def _scoped_grant(store, row, runner, proposal_path):
    """Describe one current patch with each digest that the apply path compares."""
    _, improve, custody = _modules()
    path = custody.local_path(store.project, proposal_path)
    proposal = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    head = _git_head(store)
    if proposal.get("checkpoint") != head:
        raise improve.ProofFailure("the proposal checkpoint is stale", "checkpoint_changed", "checkpoint")
    patch = custody.sibling_patch(store.project, path, proposal["patch"])
    files = improve.parse_patch(patch.read_text(encoding="utf-8"))["files"]
    grant = dict(version=2, area=row["area"], item=row["item"], revision=row["revision"], head=head,
                 policy=policy_digest(store), automatic=False, runner=runner, finding_id=row["id"],
                 files=files, proposal=str(path.relative_to(store.project)), proposal_sha256=digest(path.read_bytes()),
                 patch_sha256=digest(patch.read_bytes()), checks=proposal["dreamon_checks"])
    _proposal(store, row["area"], row, grant, improve, custody)
    return grant


def authorize(store, proposal_path, confirm):
    """Ask the trusted terminal owner to authorize exactly one current proposed patch."""
    from . import dreamon_run
    from .dreamon_assistance import refresh_cause_comparison
    _, _, custody = _modules()

    def preview(db):
        path = custody.local_path(store.project, proposal_path)
        proposal = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
        runner = proposal.get("dreamon_runner")
        run = next(dreamon_run._runs(db, ident=runner), None) if isinstance(runner, str) else None
        require(run is not None, "proposal has no current manual DreamOn iteration")
        row = _scoped_row(store, db, run)
        current = _current_finding(store, row["area"], row, scoped=True)
        grant = _scoped_grant(store, row, runner, proposal_path)
        criteria = dict(scoped=True, files=grant["files"], patch_sha256=grant["patch_sha256"], patch_checks=grant["checks"])
        _assess_operation(current, "authorize", **criteria)
        _assess_operation(refresh_cause_comparison(store, store.snapshot(), row), "authorize", **criteria)
        return grant, run

    with closing(dreamon_run.database(store, False)) as db:
        grant, _ = preview(db)
    grant_path = _scoped_authority(store, grant["runner"])
    require(grant_path.name != "absent", "invalid scoped grant runner")
    try:
        existing = _private_json(grant_path)
    except FileNotFoundError:
        existing = None
    original_grant = existing == grant
    if not original_grant:
        require(callable(confirm), "scoped grant requires the trusted owner confirmation")
        if not confirm(grant):
            return dict(status="CANCELLED")
    with dreamon.only_run(store, grant["area"]), closing(dreamon_run.database(store, True)) as db:
        current, run = preview(db)
        require(grant == current, "the reviewed proposal changed during confirmation")
        resolved = policy.resolve(store, store.snapshot())
        require(resolved["harness"] and "local" in resolved["locations"], "current policy denies local implementation")
        try:
            current_grant = _private_json(grant_path)
        except FileNotFoundError:
            current_grant = None
        require(current_grant == existing or current_grant == grant, "the current scoped grant changed during confirmation")
        if current_grant != grant:
            private(grant_path.parent)
            save(grant_path, encode(grant))
        if run["stop"] == "interrupted":
            return dict(status="RECORDED", iteration=grant["runner"], original_grant=original_grant,
                        resume_required=True)
        run.update(stop="effect_ready", scoped_effect=True)
        with db:
            db.execute("UPDATE run_work SET active=1 WHERE runner=?", (run["id"],))
            dreamon_run.checkpoint(db, run)
    return dict(status="RECORDED", iteration=grant["runner"], original_grant=original_grant)


def _current_finding(store, area, row, *, scoped=False, last=None):
    """Refuse a finding that differs from its present source. `last` is the last read of the run."""
    from .dreamon_run import present_finding

    current = present_finding(store, area, row.get("id"), last=last)
    if current is not None and row.get("same_bug"):
        current["same_bug"] = row["same_bug"]       # The queue adds these sources. The finding itself does not hold them.
    require(current is not None and current["revision"] == row["revision"],
            "the finding revision differs from the current input")
    for key in ("journal_links", "item", "check", "kb", "component", "finding_revision", "input_revision", "scope",
                "cause_key", "transfer"):
        require(current.get(key) == row.get(key), "the finding identity differs from the current input")
    if scoped:
        remedy = (current.get("investigation") or {}).get("remedy") or {}
        require(current.get("eligible") is not False and current.get("evidence")
                and current.get("transfer") is None and not current.get("valid_exception")
                and remedy.get("action", "REPAIR") == "REPAIR"
                and not (current.get("follow_up") or {}).get("reuse_invalidated"),
                "scoped proposal lacks a current eligible finding")
        return current
    if "proposal" in row or any(key in current for key in ("journal_links", "investigation", "transfer", "follow_up")):
        from kb.dreamon_analysis import propose
        if "assistance" in row:
            from kb.dreamon_analysis import analyse
            from .dreamon_assistance import investigate

            reviewed = [investigate(store, analysed) for analysed in analyse([current])]
        else:
            reviewed = propose([current])
        proposal = reviewed[0]["proposal"] if reviewed else {}
        saved = row.get("proposal") or {}
        comparable = {key: value for key, value in proposal.items()
                      if key not in ("draft", "assessment") or key in saved}
        if "draft" not in saved:
            comparable.pop("wake_on", None)
            saved = {key: value for key, value in saved.items() if key != "wake_on"}
        if "assessment" in comparable and "assessment" in saved:
            comparable = dict(comparable, assessment={key: value for key, value in comparable["assessment"].items()
                                                     if key != "previous"})
            saved = dict(saved, assessment={key: value for key, value in saved["assessment"].items()
                                            if key != "previous"})
        # Explicit dependency checks come from a JSON object. Its key order can change when DreamOn saves the finding.
        # Compare each complete check while keeping exact comparisons of the selected cause and the remaining proposal.
        if (reviewed and isinstance((reviewed[0].get("investigation") or {}).get("dependencies"), dict)
                and isinstance(comparable.get("cause_checks"), list) and isinstance(saved.get("cause_checks"), list)):
            comparable = dict(comparable, cause_checks=sorted(map(encode, comparable["cause_checks"])))
            saved = dict(saved, cause_checks=sorted(map(encode, saved["cause_checks"])))
        require(current.get("eligible") is not False and proposal.get("status") == "REVIEW"
                and proposal.get("action") == "REPAIR" and proposal.get("implementation_candidate") is True
                and comparable == saved,
                "correction requires the current scoped investigation and review")
    return current


def _check_roles(checks, *, scoped=False):
    # unittest can resolve both tests.test_module and test_module to the same source.
    require(isinstance(checks, dict) and ("failure" in checks and checks.keys() <= set(CHECKS)
            if scoped else checks.keys() == set(CHECKS))
            and all(isinstance(case, str) and re.fullmatch(
                r"(?:[\w-]+\.)*test_[\w-]+\.[A-Z]\w*\.test_\w+", case, re.ASCII)
                    for case in checks.values()), "invalid required unittest methods")
    names = set(checks.values())
    require(len(names) == len(checks) and not any(
        prefix + case in names for case in names for prefix in ("tests.", "installers.multiclient.tests.")
    ), "the check roles require distinct unittest methods")


def _verify_sources(store, improve, custody, files, checks):
    for role, name in checks.items():
        module = name.rsplit(".", 2)[0]
        sources = [base.joinpath(*module.split(".")).with_suffix(".py")
                   for base in custody.test_search_roots(store.project)]
        sources = [source for source in sources if source.is_file()]
        if role == "failure":
            patched = {str(base.joinpath(*module.split(".")).with_suffix(".py").relative_to(store.project))
                       for base in custody.test_search_roots(store.project)}.intersection(files)
            if len(patched) == 1:
                continue  # Replay runs the patch's test files against the unchanged component first.
        require(len(sources) == 1, f"protected {role} test needs one existing source")
        source = str(sources[0].relative_to(store.project))
        require(source not in files, f"proposal changes the protected {role} test source")
        dirty = improve.dirty_error(store.project, [source])
        if dirty is not None:
            raise improve.ProofFailure(f"{commit_service.OPEN_CHANGE}: {dirty}", "open_change", "test_locator")
        custody.validate_test_id(store.project, name)


def _proposal(store, area, row, grant, improve, custody, *, historical=False):
    value = grant["proposal"]
    require(isinstance(value, str) and not Path(value).is_absolute(), "grant needs a project-relative proposal path")
    path = custody.local_path(store.project, value)
    folder = custody.local_path(store.project, dreamon.loop_folder(store, area))
    require(
        re.fullmatch(r"P-[0-9]+\.json", path.name) and path.parent.name == "proposals"
        and re.fullmatch(r"iteration-[0-9]+", path.parent.parent.name) and path.parents[2] == folder,
        "proposal lies outside the area's iteration proposals",
    )
    improve.out_dir(store.project, folder)
    require(all(isinstance(grant[key], str) and HEX.fullmatch(grant[key])
                for key in ("proposal_sha256", "patch_sha256")), "invalid proposal or patch SHA-256")
    raw = path.read_bytes()
    require(digest(raw) == grant["proposal_sha256"], "proposal content differs from the grant")
    proposal = json.loads(raw, object_pairs_hook=unique_object)
    require(isinstance(proposal, dict) and set(improve.PROPOSAL_KEYS) <= proposal.keys(), "incomplete proposal")
    patch = custody.sibling_patch(store.project, path, proposal["patch"])
    patch_bytes = patch.read_bytes()
    require(digest(patch_bytes) == grant["patch_sha256"], "patch content differs from the grant")
    keys = proposal["finding_keys"]
    expected = _scoped_key(row) if grant["version"] == 2 and not row.get("journal_links") else row
    require(isinstance(keys, list) and len(keys) == 1 and isinstance(keys[0], dict)
            and all(key in keys[0] and key in expected and keys[0][key] == expected[key]
                    for key in ("item", "check", "kb")),
            "proposal finding key differs from the current finding")
    if grant["version"] == 1:
        require((keys[0].get("check") == improve.LOG_CHECK) == (area in ("engine", "project")),
                "proposal finding key does not use this area's apply procedure")
    # Keep scope evidence within the current project's normal area files.
    additional = proposal.get("findings_files") or []
    require(isinstance(additional, list) and all(
        isinstance(name, str) and custody.local_path(store.project, name) == folder / "findings.jsonl"
        for name in additional
    ), "proposal names additional findings files")
    files = improve.parse_patch(patch_bytes.decode())["files"]
    require(bool(files) and sorted(files) == sorted(proposal["files"]), "patch destinations differ from the proposal")
    errors = improve.path_errors(files) or custody.patch_file_errors(store.project, patch, files)
    require(not errors, "; ".join(errors))
    checks = grant["checks"]
    tests = proposal["tests"]
    scoped = grant["version"] == 2
    _check_roles(checks, scoped=scoped)
    require(isinstance(tests, list) and all(isinstance(test, str) for test in tests)
            and all(check in tests for check in checks.values()),
            "grant requires distinct failure, unaffected, counterexample and caller unittest methods in the proposal")
    if scoped:
        require(files == grant["files"] and proposal.get("dreamon_runner") == grant["runner"]
                and proposal.get("checkpoint") == grant["head"]
                and grant["finding_id"] == row.get("id"), "scoped grant differs from the proposal or finding")
        if row.get("journal_links"):
            require(proposal.get("journal_links") == row["journal_links"] and files == [row["component"]],
                    "proposal differs from the original observation scope")
        if not historical:
            _verify_sources(store, improve, custody, files, checks)
        return path, folder, proposal, patch, files
    if row.get("journal_links"):
        require(proposal.get("journal_links") == row["journal_links"] and files == [row["component"]],
                "proposal must address the exact journal observations and their single component")
        require(proposal.get("checkpoint") == grant["head"], "proposal verification needs the correction checkpoint")
        revision = row["input_revision"]
        require(isinstance(revision, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision)
                and dreamon.git(store, "merge-base", "--is-ancestor", revision, grant["head"]).returncode == 0
                and dreamon.git(store, "diff", "--quiet", revision, grant["head"], "--").returncode == 0,
                "the observation input revision differs from the correction checkpoint")
        _verify_checks(proposal, checks)
    roles = CHECKS if row.get("journal_links") else ("unaffected", "counterexample")
    for role in () if historical else roles:
        module = checks[role].rsplit(".", 2)[0]
        sources = [base.joinpath(*module.split(".")).with_suffix(".py")
                   for base in custody.test_search_roots(store.project)]
        sources = [source for source in sources if source.is_file()]
        require(len(sources) == 1, f"protected {role} test needs one existing source")
        source = str(sources[0].relative_to(store.project))
        require(source not in files and improve.dirty_error(store.project, [source]) is None,
                f"proposal changes the protected {role} test source")
        custody.validate_test_id(store.project, checks[role])
    return path, folder, proposal, patch, files


def _verify_checks(result, checks):
    replay = result.get("replay", {})
    require(isinstance(replay, dict) and isinstance(result.get("test_result"), dict)
            and all(isinstance(replay.get(step), dict) for step in ("before", "after")),
            "verification lacks before and after results or sandbox data")
    require(result.get("test_result", {}).get("isolation") in ("bwrap", "sandbox-exec"),
            "proposal verification must use the existing test sandbox")
    before = replay.get("before", {}).get(checks["failure"])
    # A test that stops with an error of the program shows the bug too. before_error holds this error.
    require(before == "failure" or before == "error" and replay.get("before_error"),
            f"the named failure test did not fail before the correction ({before})" + (
                ": it stopped, because a name is absent in the test or the sandbox denies an access" if before == "error" else ""))
    require(all(replay.get("after", {}).get(case) == "passed" for case in checks.values()),
            "a required implementation test did not pass after the correction")
    require(all(replay.get("before", {}).get(checks[role]) == "passed" for role in ("unaffected", "counterexample") if role in checks),
            "the protected tests did not pass before the correction")


def _git_head(store):
    require(dreamon.is_repository(store), "implementation requires the project Git root")
    head = dreamon.git(store, "rev-parse", "--verify", "HEAD")
    require(head.returncode == 0, "implementation requires a current Git HEAD")
    return head.stdout.strip()


def _receipt_name(area, row):
    return digest([area, row.get("item"), row.get("revision")]) + ".json"


def interrupted(store, row):
    """Probe only. An unreadable receipt also requires reconciliation before new work."""
    area = row.get("area")
    if area not in AREAS or row.get("item") is None or row.get("revision") is None:
        return False
    try:
        (store.base / "dreamon-effects" / _receipt_name(area, row)).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _receipt_path(store, area, row):
    return private(store.base / "dreamon-effects") / _receipt_name(area, row)


def _receipt_identity(row):
    return digest({key: row.get(key) for key in (
        "area", "id", "item", "revision", "check", "kb", "component", "input_revision", "transfer",
    )})


def read_receipt(store, row):
    return _private_json(store.base / "dreamon-effects" / _receipt_name(row["area"], row))


def correction_message(store, improve, files, proposal):
    """The commit message of a correction. The answer of the helper gives the wrong behavior and the change. An answer with a
    private text or with another defect of a commit message stays out. The last line names the tests that did not run."""
    plain, answer = improve.public_change_message(files=files) + "\n\n" + improve.DID_NOT_RUN, proposal.get("dreamon_answer")
    if not answer:
        return plain
    subject, _, body = plain.partition("\n\n")
    full = "\n\n".join((subject, answer["counterexample"].strip(), answer["text"].strip(), body))
    return full if commit_service.message_warnings(full, root=store.project) == commit_service.message_warnings(
        plain, root=store.project) else plain


def _commit_matches(store, commit, checkpoint, patch, files, subject, improve):
    require(isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit),
            "effect receipt lacks a correction commit")
    parents = dreamon.git(store, "rev-list", "--parents", "-1", commit)
    require(parents.returncode == 0 and parents.stdout.split() == [commit, checkpoint]
            and dreamon.git(store, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0,
            "effect receipt commit differs from the checkpoint or current history")
    message = dreamon.git(store, "show", "-s", "--format=%s", commit)
    ignored = improve.files_left_out(store.project, commit, files)
    require(message.returncode == 0 and message.stdout.rstrip("\n") == subject and ignored is not None,
            "correction commit differs from the expected files or subject")
    objects = dreamon.git(store, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    require(objects.returncode == 0, "Git object store unavailable")
    # Apply the patch to an independent index and object store. A failed
    # comparison must not add objects to the project repository.
    with tempfile.TemporaryDirectory() as folder:
        temporary = Path(folder)
        local_objects = temporary / "objects"
        local_objects.mkdir()
        env = dict(os.environ, GIT_INDEX_FILE=str(temporary / "index"), GIT_OBJECT_DIRECTORY=str(local_objects),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=objects.stdout.rstrip("\n"))
        for args in (("read-tree", checkpoint), ("apply", "--cached", "--", str(patch)),
                     *([("--literal-pathspecs", "reset", "-q", checkpoint, "--", *ignored)] if ignored else []), ("write-tree",)):
            proof = subprocess.run(["git", "-C", str(store.project), *args], env=env, capture_output=True, text=True)
            require(proof.returncode == 0, "correction patch does not apply to the expected checkpoint")
    expected = dreamon.git(store, "rev-parse", commit + "^{tree}")
    require(expected.returncode == 0 and proof.stdout.strip() == expected.stdout.strip(),
            "correction commit tree differs from the granted patch")


def validate_receipt(store, row, receipt):
    """Authenticate the earlier scope and proof before reporting an effect or retrying."""
    require(isinstance(receipt, dict) and receipt.get("status") in ("applying", "applied"),
            "invalid DreamOn effect receipt")
    grant = receipt.get("grant")
    require(_grant_shape(grant)
            and grant["head"] == receipt.get("head")
            and all(grant[key] == row[key] for key in ("area", "item", "revision")),
            "effect receipt differs from the original grant or finding")
    _check_roles(grant["checks"], scoped=grant["version"] == 2)
    if grant["version"] == 2:
        require(grant["runner"] == row.get("runner") and grant["finding_id"] == row.get("id"),
                "scoped receipt belongs to another iteration or finding")
    # The earliest clean retry marker carried no project or sandbox proof. It can
    # only restart verification from the unchanged checkpoint, never prove a commit.
    if (receipt.keys() == {"status", "head", "grant", "verification"}
            and receipt["status"] == "applying" and receipt["verification"] == {}
            and not row.get("reservation") and not row.get("journal_links")):
        require(_git_head(store) == receipt["head"], "legacy receipt cannot establish a commit")
        return
    require(receipt.get("reservation") == row.get("reservation"), "effect belongs to another reservation")
    require("runner" not in receipt or receipt["runner"] == row.get("runner"),
            "effect belongs to another invocation")
    require(receipt.get("project") == store.key
            and all(key in receipt and receipt[key] == row.get(key)
                    for key in ("scope", "journal_links", "finding_revision", "cause_key"))
            and ("identity" not in receipt or receipt["identity"] == _receipt_identity(row)),
            "effect receipt differs from the project or finding scope")
    _verify_checks(dict(replay=receipt.get("verification"),
                        test_result=dict(isolation=receipt.get("isolation"))), grant["checks"])
    if receipt["status"] == "applied":
        result = receipt.get("result")
        require(isinstance(result, dict) and result.get("status") == "applied",
                "effect receipt lacks a completed result")
        commit = result.get("commit")
    elif _git_head(store) == grant["head"]:
        return None
    else:
        if "branch" in receipt:
            branch = dreamon.git(store, "symbolic-ref", "-q", "HEAD").stdout.strip()
            require(branch == receipt["branch"], "interrupted effect belongs to another branch")
        history = dreamon.git(store, "rev-list", "--first-parent", grant["head"] + "..HEAD")
        require(history.returncode == 0 and history.stdout.split(), "interrupted effect history unavailable")
        commit = history.stdout.split()[-1]
    _, improve, custody = _modules()
    _, _, proposal, patch, files = _proposal(store, row["area"], row, grant, improve, custody, historical=True)
    subject = dreamon.git(store, "show", "-s", "--format=%s", commit).stdout.strip()
    legacy = improve.commit_message(proposal["iteration"], files, proposal["reason"], proposal.get("round"))
    current = improve.public_change_message(files=files).splitlines()[0]
    if "message" in receipt:
        full = dreamon.git(store, "show", "-s", "--format=%B", commit)
        require(isinstance(receipt["message"], str) and full.returncode == 0
                and commit_service.same_message(full.stdout.rstrip("\n"), receipt["message"]), "interrupted effect message was not issued")
    else:
        generated = improve.legacy_public_change_message(files=files).splitlines()[0]
        require(subject in (current, generated, improve.legacy_public_change_message(), legacy),
                "interrupted effect message was not issued")
    _commit_matches(store, commit, grant["head"], patch, files, subject, improve)
    return commit


def _end_without_effect(store, path):
    """End a correction that no commit has: a later run then repeats no refused patch. When a file still holds a part of the
    patch, the record beside the proposal names it (take_back_open). Return the reason when a commit of another agent moved Git HEAD, else None."""
    try:
        receipt = _private_json(path)
        message, checkpoint = receipt["message"], receipt["head"]
        history = dreamon.git(store, "log", "--format=%B%x00", checkpoint + "..HEAD")
        if (receipt["status"] != "applying" or receipt["grant"]["version"] != 2 or receipt["project"] != store.key or history.returncode
                or any(commit_service.same_message(text.strip("\n"), message) for text in history.stdout.split("\0"))):
            return None
        moved = _git_head(store) != checkpoint
        path.unlink()
    except (OSError, ValueError, TypeError, KeyError):
        return None         # The receipt cannot show the absence of an effect.
    return "Git HEAD changed after a correction that made no commit" if moved else None


def _close_observations(store, row, receipt, engine, improve, custody, check):
    """Retry only the missing closure record, never repeat an earlier Git effect."""
    if not receipt.get("journal_links"):
        return receipt["result"]
    commit = receipt["result"]["commit"]
    folder = custody.local_path(store.project, dreamon.loop_folder(store, row["area"]))
    path = custody.local_path(store.project, folder / "findings.jsonl")
    custody.local_path(store.project, folder / "engine.lock")
    custody.local_path(store.project, folder / "findings.jsonl.part")
    with engine.locked(folder):
        lines = improve.read_findings(path)
        matches = [line for line in lines if line.get("item") == row["item"]]
        require(len(matches) == 1, "journal closure lacks a unique finding")
        line = matches[0]
        if line.get("status") == "closed":
            require(line.get("commit") == commit and line.get("effect_revision") == row["revision"],
                    "conflicting journal closure")
        else:
            require(digest(line) == receipt["finding_revision"], "journal finding changed before closure")
            check()
            line.update(status="closed", log_state="fixed", commit=commit, effect_revision=row["revision"],
                        effect_scope=row["scope"], tests=list(receipt["grant"]["checks"].values()), proposal=receipt["grant"]["proposal"])
            improve.write_jsonl(path, lines)
    return receipt["result"]


def implement(store, row, held, *, automatic=False, resource_check=None, remaining_seconds=None,
              before_effect=None, recovery_check=None, last=None, trial_check=None):
    """Apply one authorized proposal, or reconcile its earlier effect within the same receipt. `last` is the last read of the
    findings of this run, so a second correction reads them again only after a change of their sources."""
    from .dreamon_assistance import refresh_cause_comparison
    from .dreamon_evidence import local_search

    started = monotonic()
    deadline = None
    blocked_resource = None

    def check_resources():
        nonlocal blocked_resource
        if deadline is not None and monotonic() >= deadline:
            blocked_resource = "seconds"
        elif resource_check is not None:
            blocked_resource = resource_check()
        require(blocked_resource != "user_stop", "DreamOn received a stop request before the Git effect")
        require(blocked_resource is None, f"DreamOn implementation exhausted its {blocked_resource} budget")

    def check_recovery():
        resolved = policy.resolve(store, store.snapshot())
        require(resolved["harness"] and "local" in resolved["locations"], "current policy denies local recovery")
        if automatic:
            from .dreamon_run import automatic_full, options

            state = store.snapshot()
            require(automatic_full(state) and options(state, area)["implement"],
                    "current settings disable automatic recovery")
        if recovery_check is not None:
            denial = recovery_check()
            require(denial is None, denial)

    engine, improve, custody = _modules()
    area = row.get("area")
    receipt_path = baseline = None
    try:
        require(area in AREAS, "this area has no supported correction apply procedure")
        require(row.get("item") is not None and row.get("revision") is not None,
                "implementation requires the finding item and revision")
        _held_lock(store, held)
        receipt_path = store.base / "dreamon-effects" / _receipt_name(area, row)
        require(remaining_seconds is None or (
            type(remaining_seconds) in (float, int) and math.isfinite(remaining_seconds)
        ), "remaining implementation seconds must be finite")
        if remaining_seconds is not None:
            deadline = started + remaining_seconds
        try:
            earlier = _private_json(receipt_path)
        except FileNotFoundError:
            earlier, commit = None, None
        else:
            commit = validate_receipt(store, row, earlier)
        if commit and earlier["status"] == "applied":
            check_recovery()
            return _close_observations(store, row, earlier, engine, improve, custody, check_recovery)
        if commit:
            recovered = dict(status="applied", commit=commit,
                             cause="recovered commit from the interrupted apply receipt", recovered=True)
            completed = dict(earlier, status="applied", result=recovered)
            check_recovery()
            save(receipt_path, encode(completed))
            return _close_observations(store, row, completed, engine, improve, custody, check_recovery)
        check_resources()
        grant = _grant(store, area, row, automatic)
        if earlier is not None:
            require(grant.keys() == earlier["grant"].keys() and all(
                    grant[key] == earlier["grant"][key] for key in grant.keys() - {"expires_at", "automatic", "policy"}),
                    "current grant changes the interrupted correction")
        scoped = grant["version"] == 2
        current = _current_finding(store, area, row, scoped=scoped, last=last)
        baseline = _git_head(store)
        if grant["head"] != baseline:
            raise improve.ProofFailure("current Git HEAD differs from the grant", "checkpoint_changed", "checkpoint")
        path, folder, proposal, patch, files = _proposal(store, area, row, grant, improve, custody)
        criteria = dict(scoped=scoped, files=files, patch_sha256=grant["patch_sha256"], patch_checks=grant["checks"])
        if trial_check is not None:
            trial_check(files)

        def assess_current(reopened):
            assessment = _assess_operation(reopened, "implement", defer=scoped and "permission" in grant and earlier is None,
                                           **criteria)
            if assessment["result"] == "UNKNOWN":
                raise ComparisonPending(next(check for check in assessment["checks"] if check["result"] == "UNKNOWN"))

        reviewed = refresh_cause_comparison(store, store.snapshot(), row)
        if scoped:
            _assess_operation(current, "implement", **criteria)
        assess_current(reviewed)
        comparison = reviewed["investigation"]["first_cause_comparison"]
        trial_sources = {name: local_search(store).text(name) for name in files} if scoped and comparison else None

        def verify_before_effect(proof):
            require(_grant(store, area, row, automatic) == grant, "implementation grant changed during verification")
            if _git_head(store) != baseline:
                raise improve.ProofFailure("Git HEAD changed during verification", "checkpoint_changed", "checkpoint")
            latest = _current_finding(store, area, row, scoped=scoped, last=last)
            if scoped:
                _assess_operation(latest, "implement", **criteria)
            _proposal(store, area, row, grant, improve, custody)
            _verify_checks(proof, grant["checks"])
            check_resources()
            reviewed = refresh_cause_comparison(store, store.snapshot(), row, trial_sources=trial_sources)
            assess_current(reviewed)
            require(reviewed["investigation"]["first_cause_comparison"] == comparison,
                    "the first-cause comparison changed during verification")
            check_resources()
            if before_effect is not None:
                before_effect(grant)
            branch = dreamon.git(store, "symbolic-ref", "-q", "HEAD").stdout.strip()
            save(_receipt_path(store, area, row), encode(dict(status="applying", head=baseline, grant=grant,
                                          verification=proof["replay"], isolation=proof["test_result"]["isolation"],
                                          reservation=row.get("reservation"), runner=row.get("runner"),
                                          branch=branch, project=store.key,
                                          message=correction_message(store, improve, files, proposal),
                                          identity=_receipt_identity(row),
                                          journal_links=row.get("journal_links"), scope=row.get("scope"),
                                          finding_revision=row.get("finding_revision"), cause_key=row.get("cause_key"))))

        with improve.child_context(sandbox=True, trial_deadline=deadline), commit_service.as_agent():
            if scoped:
                trial, warnings = path.with_suffix(".scoped-trial"), []

                def proved(proof):
                    verification = dict(replay={key: proof[key] for key in ("before", "after")},
                                        test_result=proof["test_result"])
                    failure = grant["checks"]["failure"]
                    if proof["before"].get(failure) == "error":
                        text = (trial / "before/tests.txt").read_text(encoding="utf-8")
                        if error := program_error(improve, text, store.project, failure):
                            verification["replay"]["before_error"] = error[:300]
                    verify_before_effect(verification)

                commit = improve.correct_in_place(store.project, patch, files, list(grant["checks"].values()), trial,
                                                  correction_message(store, improve, files, proposal),
                                                  before_effect=proved, warn=warnings.extend)
                result = dict(status="applied", commit=commit, **({"warnings": warnings} if warnings else {}))
            elif area in ("engine", "project"):
                _, result = engine.command_apply(store.project, folder, Namespace(proposal=path),
                                                 before_effect=verify_before_effect)
                # The reply of this command holds no warnings, for example about a file that stays out of the commit.
                stored = improve.stored_value(path.with_suffix(".apply.json")) or {}
                if result.get("status") == "applied" and stored.get("commit") == result["commit"] and stored.get("warnings"):
                    result["warnings"] = stored["warnings"]
            else:
                _, result = improve.apply_proposal(store.project, path, before_effect=verify_before_effect)
        if result.get("status") == "applied":
            applied = _private_json(receipt_path)
            require(applied["status"] == "applying", "the apply path returned no guarded effect")
            completed = dict(applied, status="applied", result=result, applied_at=datetime.now(timezone.utc).timestamp())
            validate_receipt(store, row, completed)
            check_recovery()
            save(receipt_path, encode(completed))
            return _close_observations(store, row, completed, engine, improve, custody, check_recovery)
        if result.get("status") == "refused" and deadline is not None and monotonic() >= deadline:
            blocked_resource = blocked_resource or "seconds"
        if blocked_resource is not None:
            result["resource"] = blocked_resource
        return result
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, engine.Stopped, improve.Refusal) as error:
        cause = "; ".join(error.messages) if isinstance(error, improve.Refusal) else str(error)
        proof = error.details if isinstance(error, improve.ProofFailure) else None
        if proof and proof["code"] == "rollback_incomplete":
            return dict(status="refused", commit=None, cause=cause, proof=proof)
        if blocked_resource is not None:
            return dict(status="refused", commit=None, cause=cause, resource=blocked_resource)
        if isinstance(error, ComparisonPending):
            try:
                no_effect = (not interrupted(store, row) and _git_head(store) == baseline
                             and _grant(store, area, row, automatic) == grant
                             and improve.dirty_error(store.project, files) is None)
            except (OSError, ValueError, TypeError, KeyError):
                no_effect = False
            if no_effect:
                return dict(status="refused", commit=None, cause=cause,
                            proof=dict(code="comparison_evidence_required", operation="first-cause effect comparison",
                                       dependency=error.dependency, patch_sha256=grant["patch_sha256"]))
        moved = receipt_path and _end_without_effect(store, receipt_path)
        if moved:
            proof = dict(code="checkpoint_changed", operation="checkpoint", completed={})
        elif baseline is not None and proof is None:
            try:
                current = _git_head(store)
            except (OSError, ValueError):
                current = baseline
            if current != baseline:
                proof = dict(code="checkpoint_changed", operation="checkpoint",
                             completed=dict(checkpoint=baseline, current=current))
        return dict(status="refused", commit=None, cause=moved or cause, **({"proof": proof} if proof else {}))
