"""Revalidate a private DreamOn correction grant before using the existing apply paths."""
from argparse import Namespace
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import sys
from time import monotonic

from . import dreamon, policy
from .state import digest, encode, private, require, save, unique_object


AUTHORITY = "dreamon-authority.json"
AREAS = ("engine", "project", "knowledge")
CHECKS = ("failure", "unaffected", "counterexample", "caller")
KEYS = {
    "version", "area", "item", "revision", "head", "policy", "expires_at", "automatic",
    "proposal", "proposal_sha256", "patch_sha256", "checks",
}
HEX = re.compile(r"[a-f0-9]{64}")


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
    try:
        grant = _private_json(store.base / AUTHORITY)
    except FileNotFoundError:
        raise ValueError(f"{AUTHORITY} is absent") from None
    require(type(grant) is dict and grant.keys() == KEYS and type(grant["version"]) is int and grant["version"] == 1,
            "invalid DreamOn implementation grant")
    require(grant["area"] == area and grant["item"] == row.get("item") is not None
            and grant["revision"] == row.get("revision") is not None,
            "grant does not match the current area, finding item and revision")
    require(type(grant["automatic"]) is bool and (not automatic or grant["automatic"]),
            "grant does not authorize automatic implementation")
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


def _current_finding(store, area, row):
    from .dreamon_run import evidence

    current = evidence(store, [area], store.snapshot(), False, []).get((area, row.get("id")))
    require(current is not None and current["revision"] == row["revision"],
            "the finding revision differs from the current input")
    for key in ("journal_links", "item", "check", "kb", "component", "finding_revision", "input_revision", "scope",
                "cause_key", "transfer"):
        require(current.get(key) == row.get(key), "the finding identity differs from the current input")
    if "proposal" in row or any(key in current for key in ("journal_links", "investigation", "transfer", "follow_up")):
        from kb.dreamon_analysis import propose
        if "assistance" in row:
            from kb.dreamon_analysis import analyse
            from .dreamon_assistance import investigate

            reviewed = [investigate(store, analysed) for analysed in analyse([current])]
        else:
            reviewed = propose([current])
        proposal = reviewed[0]["proposal"] if reviewed else {}
        require(current.get("eligible") is not False and proposal.get("status") == "REVIEW"
                and proposal.get("action") == "REPAIR" and proposal.get("implementation_candidate") is True
                and proposal == row.get("proposal"),
                "correction requires the current scoped investigation and review")


def _check_roles(checks):
    # unittest can resolve both tests.test_module and test_module to the same source.
    require(isinstance(checks, dict) and checks.keys() == set(CHECKS)
            and all(isinstance(case, str) and re.fullmatch(
                r"(?:[\w-]+\.)*test_[\w-]+\.[A-Z]\w*\.test_\w+", case, re.ASCII)
                    for case in checks.values()), "grant requires four named unittest methods")
    names = set(checks.values())
    require(len(names) == len(CHECKS) and not any(
        prefix + case in names for case in names for prefix in ("tests.", "installers.multiclient.tests.")
    ), "grant requires distinct unittest methods for the four checks")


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
    require(isinstance(keys, list) and len(keys) == 1 and isinstance(keys[0], dict)
            and all(key in keys[0] and key in row and keys[0][key] == row[key] for key in ("item", "check", "kb")),
            "proposal finding key differs from the current finding")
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
    _check_roles(checks)
    require(isinstance(tests, list) and all(isinstance(test, str) for test in tests)
            and all(check in tests for check in checks.values()),
            "grant requires distinct failure, unaffected, counterexample and caller unittest methods in the proposal")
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
    require(replay.get("before", {}).get(checks["failure"]) == "failure",
            "the named failure test did not fail before the correction")
    require(all(replay.get("after", {}).get(case) == "passed" for case in checks.values()),
            "a required implementation test did not pass after the correction")
    require(all(replay.get("before", {}).get(checks[role]) == "passed" for role in ("unaffected", "counterexample")),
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


def _commit_matches(store, commit, checkpoint, patch, files, subject, improve):
    require(isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit),
            "effect receipt lacks a correction commit")
    parents = dreamon.git(store, "rev-list", "--parents", "-1", commit)
    require(parents.returncode == 0 and parents.stdout.split() == [commit, checkpoint]
            and dreamon.git(store, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0,
            "effect receipt commit differs from the checkpoint or current history")
    message = dreamon.git(store, "show", "-s", "--format=%s", commit)
    require(message.returncode == 0 and message.stdout.rstrip("\n") == subject
            and improve.commit_files(store.project, commit) == sorted(files),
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
        for args in (("read-tree", checkpoint), ("apply", "--cached", "--", str(patch)), ("write-tree",)):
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
    require(isinstance(grant, dict) and grant.keys() == KEYS
            and type(grant["version"]) is int and grant["version"] == 1
            and grant["head"] == receipt.get("head")
            and all(grant[key] == row[key] for key in ("area", "item", "revision")),
            "effect receipt differs from the original grant or finding")
    _check_roles(grant["checks"])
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
    require(subject in (current, improve.public_change_message(), legacy), "interrupted effect message was not issued")
    _commit_matches(store, commit, grant["head"], patch, files, subject, improve)
    return commit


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
              before_effect=None, recovery_check=None):
    """Apply one authorized proposal, or reconcile its earlier effect within the same receipt."""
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
            require(all(grant[key] == earlier["grant"][key] for key in KEYS - {"expires_at", "automatic", "policy"}),
                    "current grant changes the interrupted correction")
        _current_finding(store, area, row)
        baseline = _git_head(store)
        require(grant["head"] == baseline, "current Git HEAD differs from the grant")
        path, folder, proposal, patch, files = _proposal(store, area, row, grant, improve, custody)

        def verify_before_effect(proof):
            require(_grant(store, area, row, automatic) == grant, "implementation grant changed during verification")
            require(_git_head(store) == baseline, "Git HEAD changed during verification")
            _current_finding(store, area, row)
            _proposal(store, area, row, grant, improve, custody)
            _verify_checks(proof, grant["checks"])
            check_resources()
            if before_effect is not None:
                before_effect(grant)
            branch = dreamon.git(store, "symbolic-ref", "-q", "HEAD").stdout.strip()
            save(_receipt_path(store, area, row), encode(dict(status="applying", head=baseline, grant=grant,
                                          verification=proof["replay"], isolation=proof["test_result"]["isolation"],
                                          reservation=row.get("reservation"), runner=row.get("runner"),
                                          branch=branch, project=store.key,
                                          identity=_receipt_identity(row),
                                          journal_links=row.get("journal_links"), scope=row.get("scope"),
                                          finding_revision=row.get("finding_revision"), cause_key=row.get("cause_key"))))

        with improve.child_context(sandbox=True, trial_deadline=deadline):
            if area in ("engine", "project"):
                _, result = engine.command_apply(store.project, folder, Namespace(proposal=path),
                                                 before_effect=verify_before_effect)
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
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError) as error:
        result = dict(status="refused", commit=None, cause=str(error))
        if blocked_resource is not None:
            result["resource"] = blocked_resource
        return result
    except (engine.Stopped, improve.Refusal) as error:
        reason = "; ".join(error.messages) if isinstance(error, improve.Refusal) else str(error)
        return dict(status="refused", commit=None, cause=reason)
