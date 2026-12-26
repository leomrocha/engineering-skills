"""Join owner-checked journal observations to narrowly scoped project-log findings."""

from collections import defaultdict
import json

from . import dreamon, dreamon_effect
from .state import digest, require, unique_object


def _confirmed(store, receipt, row):
    """Match an actual guarded replay, including the caller and the correction commit."""
    grant = receipt["grant"]
    result = receipt["result"]
    require(receipt["project"] == store.key and receipt["status"] == result["status"] == "applied"
            and grant["area"] == row["area"] and grant["item"] == row["item"]
            and grant["revision"] == row["revision"] and receipt["journal_links"] == row["journal_links"]
            and grant["head"] == receipt["head"] and receipt["scope"]["component"] == row["component"]
            and receipt["cause_key"] == row["cause_key"],
            "effect receipt differs from the original scoped finding")
    checks = grant["checks"]
    require(set(checks) == set(dreamon_effect.CHECKS) and len(set(checks.values())) == 4,
            "effect receipt lacks four independent checks")
    dreamon_effect._verify_checks(dict(replay=receipt["verification"],
                                       test_result=dict(isolation=receipt["isolation"])), checks)
    commit = result["commit"]
    require(isinstance(commit, str) and len(commit) in (40, 64)
            and all(c in "0123456789abcdef" for c in commit), "invalid correction commit")
    parent = dreamon.git(store, "rev-parse", "--verify", commit + "^")
    require(parent.returncode == 0 and parent.stdout.strip() == grant["head"],
            "correction commit differs from the checkpoint")
    return commit


def _target(root, component, targets, folders, engine, custody):
    path = custody.local_path(root, component)
    require(path.is_file() and str(path.relative_to(root)) == component
            and not any(c in component for c in ":*?[\\") and engine.improve.tracked(root, component),
            "observation needs a literal tracked component")
    matches = [(len((root / place).parts), entry["name"]) for entry in targets for place in entry["paths"]
               if path.is_relative_to(root / place)]
    best = max(matches, default=(None, None))
    require(matches and len({name for length, name in matches if length == best[0]}) == 1,
            "no unique component target")
    name = engine.component_target(component, targets, folders, root)
    require(name and name == best[1], "the component map excludes this file")
    return name


def project(store, area, parents, compact, errors):
    """Return file-shaped findings only after reconstructing the exact owned inputs.

    Keep raw evidence in private state. A findings file supplies neither journal
    ownership nor proof of a correction. Unresolved siblings retain their parent.
    """
    candidates = []
    for parent in parents:
        for obs in parent.get("observations", []):
            scope = obs["scope"]
            if obs.get("prior_remedy") or obs.get("scope_conflicts") or not obs["reported_cause"]:
                continue
            if all(scope.get(k) for k in ("component", "conditions", "revision", "requirement")):
                if parent.get("eligible") is not False:
                    candidates.append((obs, parent))
            else:
                obs["mapping_gap"] = "missing component, conditions, revision or requirement"
    if not candidates:
        return {}, set()
    engine, improve, custody = dreamon_effect._modules()
    root = store.project
    folder = custody.local_path(root, dreamon.loop_folder(store, area))
    target_path = custody.local_path(root, dreamon.TARGETS if area == "engine" else folder / "targets.json")
    if not target_path.is_file():
        for obs, _ in candidates:
            obs["mapping_gap"] = "no project component map"
        return {}, set()
    try:
        improve.out_dir(root, folder)
        targets = json.loads(target_path.read_bytes(), object_pairs_hook=unique_object)
        require(not engine.engine_errors(targets), "invalid project component map")
        if area == "engine":
            require(improve.tracked(root, dreamon.TARGETS) and not improve.dirty_error(root, [dreamon.TARGETS]),
                    "the component map needs a clean tracked revision")
        folders = improve.kb_folders(root)
        grouped = defaultdict(dict)
        for obs, parent in candidates:
            scope = obs["scope"]
            try:
                target = _target(root, scope["component"], targets["engine"], folders, engine, custody)
            except (OSError, ValueError) as error:
                obs["mapping_gap"] = str(error)
                continue
            obs["target"] = target
            invariant = {key: value for key, value in scope.items() if key != "revision"}
            cause = digest([store.key, store.actor, store.session, target, invariant, obs["statement"],
                            obs["reported_cause"], obs["code"]])
            grouped[cause, scope["revision"]].setdefault(obs["id"], (obs, parent))
        rows, history = {}, defaultdict(list)
        path = custody.local_path(root, folder / "findings.jsonl")
        closed = set()
        if path.exists():
            for old in improve.read_findings(path):
                if not old.get("journal_links") or old.get("status") != "closed":
                    continue
                try:
                    row = dict(old, area=area, revision=old["effect_revision"])
                    receipt = dreamon_effect._private_json(store.base / "dreamon-effects" /
                        (digest([area, row["item"], row["revision"]]) + ".json"))
                    commit = _confirmed(store, receipt, row)
                    require(commit == old["commit"], "commit differs from the effect receipt")
                    history[old["cause_key"]].append(dict(item=old["item"], commit=commit))
                    closed.update(link["id"] for link in receipt["journal_links"])
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    errors.append("unverified journal closure: " + str(exc))
        for (cause, revision), group in grouped.items():
            kept = [pair for key, pair in group.items() if key not in closed]
            if not kept:
                continue
            observations = [obs for obs, parent in kept]
            links = [dict(id=obs["id"], parent=parent["finding_revision"], event=obs["evidence"][1],
                          ref=obs["source"]["log_ref"], revision=obs["source"]["revision"],
                          index=obs["source"]["observation_index"]) for obs, parent in kept]
            # Repeated references and revisions of the same work do not add a witness.
            count = len({obs["source"]["record_id"] for obs in observations})
            item = "journal-" + digest([cause, revision, links])
            first = observations[0]
            line = dict(item=item, kb=None, check=improve.LOG_CHECK, status="not fixed", cause="builder",
                        cause_key=cause, input_revision=revision, component=first["scope"]["component"], targets=[first["target"]],
                        refs=list(dict.fromkeys(link["ref"] for link in links)), journal_links=links,
                        occurrences=count, minimum_occurrences=improve.MIN_OCCURRENCES, affected=count,
                        components=[first["scope"]["component"]],
                        reopened_by=None, reopen_count=len(history[cause]), prior_effects=history[cause])
            rows[item] = (line, observations)
        if rows and compact:
            engine.import_observations(root, folder, area, dreamon.log_folder(store), target_path,
                                       [line for line, _ in rows.values()])
        return rows, closed
    except (engine.Stopped, improve.Refusal) as exc:
        raise ValueError(str(exc)) from exc
