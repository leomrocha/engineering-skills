"""Join owner-checked journal observations to narrowly scoped project-log findings."""

from collections import defaultdict
import json

from kb.dreamon_analysis import REMEDY_SCOPE

from . import dreamon, dreamon_effect
from .state import digest, require, unique_object


def _confirmed(store, receipt, row):
    """Apply the same commit, scope, patch and ancestry proof as effect recovery."""
    original = dict(row, id=digest([row.get("kb"), row.get("check"), row["item"]]),
                    reservation=receipt.get("reservation"), runner=receipt.get("runner"))
    require(row["scope"]["component"] == row["component"], "journal component differs from the effect")
    commit = dreamon_effect.validate_receipt(store, original, receipt)
    require(commit, "journal closure lacks a confirmed correction")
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


def project(store, area, parents, compact, errors, *, before_write=None):
    """Return file-shaped findings only after reconstructing the exact owned inputs.

    Keep raw evidence in private state. A findings file supplies neither journal
    ownership nor proof of a correction. Unresolved siblings retain their parent.
    """
    candidates = []
    scopes = {}
    for parent in parents:
        for obs in parent.get("observations", []):
            scope = obs["scope"]
            unknown = obs.get("unknown_scope_constraints", ())
            conflicts = obs.get("scope_conflicts", ())
            if "component" in unknown or any(item["field"] == "component" for item in conflicts):
                obs["mapping_gap"] = "component evidence is unresolved"
            elif not scope.get("component"):
                if not obs.get("prior_remedy") and obs["reported_cause"]:
                    obs["mapping_gap"] = "missing component"
            elif parent.get("eligible") is not False:
                candidates.append((obs, parent))
                if (not unknown and not conflicts and not obs.get("prior_remedy") and obs["reported_cause"]
                        and all(scope.get(field) for field in REMEDY_SCOPE)):
                    scopes[obs["id"]] = scope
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
            missing = [field for field in REMEDY_SCOPE if not scope.get(field)]
            if obs.get("scope_conflicts"):
                obs["mapping_gap"] = "observation scope evidence conflicts"
            elif obs.get("unknown_scope_constraints"):
                obs["mapping_gap"] = "observation scope contains unverified constraints"
            elif missing:
                obs["mapping_gap"] = "missing " + ", ".join(missing)
            if obs.get("mapping_gap") or obs.get("prior_remedy") or not obs["reported_cause"]:
                continue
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
                    applicable = [scopes[link["id"]] for link in old["journal_links"] if link["id"] in scopes]
                    scope = old.get("effect_scope", applicable[0] if applicable else None)
                    require(scope and all(value == scope for value in applicable), "original journal scope unavailable")
                    before = {key: value for key, value in old.items() if key not in (
                        "log_state", "commit", "effect_revision", "effect_scope", "tests", "proposal")}
                    before["status"] = "not fixed"
                    row = dict(old, area=area, revision=old["effect_revision"], scope=scope,
                               finding_revision=digest(before))
                    receipt = dreamon_effect.read_receipt(store, row)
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
                                       [line for line, _ in rows.values()], before_write=before_write)
        return rows, closed
    except (engine.Stopped, improve.Refusal) as exc:
        raise ValueError(str(exc)) from exc
