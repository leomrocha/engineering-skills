"""Pin one explicit DreamOn repair selection and compare it with current work."""
import json

from .dreamon_listing import resolve, snapshot
from .state import digest, require, unique_object


def owner(store):
    return digest([store.key, store.actor, store.session])


def key(row):
    return row["area"], row["finding"], row["revision"]


def _queue(db, areas):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='work'").fetchone():
        return {}
    return {(area, ident): (revision, position, representative, unavailable)
            for area, ident, revision, position, representative, unavailable
            in db.execute("""SELECT area,id,revision,position,
                              json_extract(body,'$.occurrence_of'),json_extract(body,'$.source_unavailable')
                              FROM work WHERE CASE WHEN json_valid(body) THEN
                              json_type(body)='object' AND json_extract(body,'$.id')=id
                              AND json_extract(body,'$.revision')=revision ELSE 0 END""") if area in areas}


def _representative(queue, area, finding):
    entry = queue.get((area, finding))
    return (entry[2] if entry and entry[1] == 6 else None) or finding


def start(store, db, areas, selectors, pass_id):
    """Use one catalogue read transaction and retain evidence for each requested token."""
    data = snapshot(db, areas, store=store)
    queue = _queue(db, areas)
    outcomes, members = [], {}
    for kind, token in selectors:
        resolved = resolve(data[kind + "s"], token, gaps=data[kind + "_gaps"])
        candidates = [{k: row[k] for k in ("id", "name", "object_hash", "area", "revision")} for row in resolved["candidates"]]
        outcome = dict(kind=kind, selector=token, outcome=resolved["outcome"], candidates=candidates, gaps=resolved["gaps"])
        outcomes.append(outcome)
        if resolved["outcome"] != "matched":
            continue
        selected, = resolved["candidates"]
        area = selected["area"]
        if kind == "group":
            outcome["group"] = dict(id=selected["id"], revision=selected["revision"],
                                    membership_revision=selected["membership_revision"],
                                    representative=selected["representative"], missing=selected["missing"])
            if selected["current"] != 1 or not selected["membership_revision"] or not selected["members"]:
                outcome["outcome"] = "historical" if selected["current"] == 0 else "incomplete"
                continue
            pins = selected["members"]
        else:
            pins = [dict(finding=selected["finding"], revision=selected["revision"])]
        for pin in pins:
            finding, revision = pin["finding"], pin["revision"]
            representative = _representative(queue, area, finding)
            if kind == "group" and representative != selected["representative"]:
                # The receipt retains a closed report as a member without a live occurrence link.
                if queue.get((area, finding), (None, None))[1] == 4:
                    representative = finding
                else:
                    representative = selected["representative"]
            target = queue.get((area, representative))
            rep_revision = target[0] if target else None
            if kind == "group" and representative != finding:
                rep_revision = next((p["revision"] for p in pins if p["finding"] == representative), None)
            members[area, finding, revision] = dict(area=area, finding=finding, revision=revision,
                representative=representative, representative_revision=rep_revision)
    return dict(version=1, origin=pass_id, owner=owner(store), project=store.key, areas=list(areas),
                selectors=outcomes, members=list(members.values()))


def resume(store, db, pass_id):
    """Read the owner's saved scope from its original pass, with no second resolution."""
    db.execute("BEGIN")
    require(db.execute("SELECT 1 FROM sqlite_master WHERE name='passes'").fetchone(), "selected pass unavailable")
    row = db.execute("SELECT body FROM passes WHERE id=?", (pass_id,)).fetchone()
    require(row is not None, "selected pass unavailable")
    saved = json.loads(row[0], object_pairs_hook=unique_object)
    scope = saved.get("exact_selection") if isinstance(saved, dict) else None
    require(isinstance(scope, dict) and scope.get("version") == 1 and isinstance(scope.get("origin"), str)
            and scope.get("project") == store.key
            and scope.get("owner") == owner(store) and saved.get("id") == pass_id and saved.get("action") == "run",
            "selected pass unavailable to this project and receiver")
    require(isinstance(scope.get("areas"), list) and scope["areas"]
            and isinstance(scope.get("members"), list) and isinstance(scope.get("selectors"), list)
            and all(isinstance(pin, dict) and pin.get("area") in scope["areas"]
                    and all(isinstance(pin.get(field), str) for field in ("finding", "representative"))
                    and all(field in pin and (pin[field] is None or isinstance(pin[field], str))
                            for field in ("revision", "representative_revision"))
                    for pin in scope["members"]), "invalid saved repair scope")
    return scope


def refresh(db, scope, sources=None):
    """Return exact runnable keys and each member's outcome without repinning a changed input."""
    queue = _queue(db, scope["areas"])
    scheduled, outcomes = set(), []
    for pin in scope["members"]:
        area, finding, revision = key(pin)
        representative, rep_revision = pin["representative"], pin["representative_revision"]
        own, target = queue.get((area, finding)), queue.get((area, representative))
        if not own or revision is None:
            reason = "unavailable"
        elif own[0] != revision:
            reason = "changed_revision"
        elif own[3]:
            reason = "missing_current_source"
        elif own[1] == 4:
            reason = "closed"
        elif own[1] == 5:
            reason = "documented"
        elif target and target[3]:
            reason = "missing_current_source"
        elif not target or target[0] != rep_revision or _representative(queue, area, finding) != representative:
            reason = "changed_representative"
        elif sources is not None and any(sources.get((area, ident), {}).get("revision") != expected
                                         for ident, expected in ((finding, revision), (representative, rep_revision))):
            reason = "missing_current_source"
        elif target[1] == 4:
            reason = "representative_closed"
        elif target[1] not in range(4):
            reason = "representative_unavailable"
        else:
            reason = "pending"
            scheduled.add((area, representative, rep_revision))
        outcomes.append(dict(pin, outcome=reason, current_revision=own[0] if own else None))
    return scheduled, outcomes


def closed_evidence(db, store, areas, outcomes):
    """Reuse the listing's checked closure evidence for selected, already closed revisions."""
    closed = {key(row) for row in outcomes if row["outcome"] == "closed"}
    if not closed:
        return {}
    return {key(task): dict(result=task["result"], proof=task["proof"], proof_revision=task["proof_revision"])
            for task in snapshot(db, areas, store=store)["tasks"] if key(task) in closed}


def partial(scope, outcomes):
    return (any(selector["outcome"] != "matched" for selector in scope["selectors"])
            or any(row["outcome"] not in ("pending", "closed", "documented") for row in outcomes))
