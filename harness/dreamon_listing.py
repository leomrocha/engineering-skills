"""Read retained DreamOn identities and evidence without changing the catalogue."""
from collections import defaultdict
import json
import unicodedata

from .dreamon_identity import _members
from .dreamon_levels import finding_name
from .state import unique_object


def _body(raw):
    try:
        value = json.loads(raw, object_pairs_hook=unique_object)
        return value if isinstance(value, dict) else None
    except (TypeError, ValueError, RecursionError):
        return None


def _table(db, name):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def resolve(objects, selector, *, gaps=()):
    """Resolve one token against all objects, retaining all candidates and coverage gaps."""
    field, separator, value = selector.partition(":")
    if separator and field in ("name", "id", "hash"):
        fields, token = (field,), value
    else:
        fields, token = ("name", "id", "hash"), selector
    matches = []
    for row in objects:
        if any((field == "name" and isinstance(row.get("name"), str) and _normal(row["name"]) == _normal(token)
                or field == "id" and row.get("id") == token
                or field == "hash" and bool(token) and isinstance(row.get("object_hash"), str)
                and row["object_hash"].startswith(token)) for field in fields):
            matches.append(row)
    # A complete exact ID or full hash cannot collide with an unidentified catalogue row.
    exact = (len(matches) == 1 and len(fields) == 1 and
             (fields[0] == "id" and matches[0].get("id") == token or
              fields[0] == "hash" and matches[0].get("object_hash") == token))
    relevant = [gap for gap in gaps if any(field in gap.get("fields", ()) for field in fields)]
    outcome = "ambiguous" if len(matches) > 1 else "incomplete" if relevant and not exact else "matched" if matches else "not_found"
    return dict(selector=selector, outcome=outcome, candidates=matches, gaps=relevant if not exact else [])


def _applied_receipt(store, row, owners, *, saved=None):
    """Compare a private saved receipt with this finding and its saved run ownership."""
    from . import dreamon_effect as effect

    if store is None:
        return dict(status="unavailable", reason="project receipt reader unavailable")
    if saved is None:
        try:
            receipt = effect.read_receipt(store, row)
        except (OSError, ValueError, TypeError) as error:
            return dict(status="unavailable", reason=f"private effect receipt: {type(error).__name__}")
    else:
        receipt = saved
    try:
        grant = receipt["grant"]
        result = receipt["result"]
        if not (effect._grant_shape(grant) and receipt.get("status") == "applied" and
                isinstance(result, dict) and result.get("status") == "applied" and
                result.get("commit") and result.get("commit") == row["receipt"].get("commit") and
                receipt.get("project") == store.key and
                receipt.get("head") == grant.get("head") and
                all(grant.get(key) == row.get(key) for key in ("area", "item", "revision")) and
                receipt.get("identity") == effect._receipt_identity(row) and
                all(key in receipt and receipt[key] == row.get(key)
                    for key in ("scope", "journal_links", "finding_revision", "cause_key")) and
                (grant["version"] != 2 or grant.get("finding_id") == row.get("id") and
                 grant.get("runner") == receipt.get("runner")) and
                any(owner["runner"] == receipt.get("runner") and owner["revision"] == row.get("revision")
                    and owner["reservation"] == receipt.get("reservation") for owner in owners)):
            return dict(status="mismatch", reason="receipt, task, saved result or run ownership differs")
        effect._check_roles(grant["checks"], scoped=grant["version"] == 2)
        effect._verify_checks(dict(replay=receipt.get("verification"),
                                   test_result=dict(isolation=receipt.get("isolation"))), grant["checks"])
        return dict(status="matched", locator="dreamon-effects/" + effect._receipt_name(row["area"], row),
                    commit=result["commit"], checks=grant["checks"], verification=receipt["verification"])
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return dict(status="mismatch", reason=f"private effect receipt: {error}")


def snapshot(db, areas, *, store=None):
    """Project all stored work and existing group receipts from one SQLite snapshot."""
    db.execute("BEGIN")
    tables = {name: _table(db, name) for name in ("work", "damaged_work", "task_identities", "group_identities",
              "group_identity_evidence", "finding_groups", "run_work", "runs", "pass_findings")}
    gaps, tasks, groups = [], [], []
    areas = set(areas)
    current_checks = defaultdict(list)
    if store is not None:
        from . import reported_work

        try:
            for ident, entry in reported_work.entries(store.snapshot()).items():
                if not isinstance(entry, dict) or not reported_work.owned(store, entry):
                    continue
                try:
                    given = reported_work.present(reported_work.check_entry(entry))
                except (ValueError, TypeError, KeyError):
                    gaps.append(dict(source="reported_work:" + str(ident), fields=["current checks"],
                                     reason="unreadable reported record"))
                    continue
                if given.get("protocol") != "dreamon-current-checks-v1":
                    continue
                observations = given.get("observations")
                if not isinstance(observations, list):
                    continue
                for observation in observations:
                    if not isinstance(observation, dict) or observation.get("kind") != "dreamon_current_check":
                        continue
                    area, finding = observation.get("area"), observation.get("finding")
                    if not isinstance(area, str) or area not in areas or not isinstance(finding, str):
                        continue
                    current_checks[area, finding].append(dict(
                        source_record=ident, source_status="REPORTED", authority="NONE",
                        **{key: observation.get(key) for key in ("finding_revision", "test", "result", "source",
                            "checkout_revision", "observed_date", "scope", "detail")}))
        except (OSError, ValueError, TypeError, KeyError) as error:
            gaps.append(dict(source="reported_work", fields=["current checks"],
                             reason=f"current check records unavailable: {type(error).__name__}"))
    checkout = None
    if store is not None and any(check.get("checkout_revision") is not None
                                 for checks in current_checks.values() for check in checks):
        from . import dreamon

        try:
            head = dreamon.git(store, "rev-parse", "--verify", "HEAD")
            if head.returncode == 0:
                checkout = head.stdout.strip()
        except OSError:
            pass
    for name in ("work", "task_identities", "group_identities", "group_identity_evidence", "finding_groups",
                 "runs", "run_work", "pass_findings"):
        if not tables[name]:
            fields = ["proof"] if name in ("runs", "run_work", "pass_findings") else ["name", "id", "hash", "membership"]
            gaps.append(dict(source=name, fields=fields, reason="table absent"))
    identities = {}
    if tables["task_identities"]:
        identities = {(a, f): (n, h, name, rev) for n, a, f, h, name, rev in db.execute(
            "SELECT number,area,finding,object_hash,name,name_revision FROM task_identities") if a in areas}
    work = {}
    if tables["work"]:
        work = {(a, f): (rev, pos, raw) for a, f, rev, pos, raw in db.execute(
            "SELECT area,id,revision,position,body FROM work") if a in areas}
    damaged = defaultdict(list)
    if tables["damaged_work"]:
        for a, f, rev, digest in db.execute("SELECT area,id,revision,body_digest FROM damaged_work"):
            if a in areas:
                damaged[a, f].append(dict(revision=rev, body_digest=digest))
    attempts = defaultdict(list)
    runs = {}
    if tables["runs"]:
        for run_id, raw in db.execute("SELECT id,body FROM runs"):
            run = _body(raw)
            if run is None:
                gaps.append(dict(source=f"runs:{run_id}", fields=["proof"], reason="unreadable run receipt"))
            else:
                runs[run_id] = run
    ownership = defaultdict(list)
    if tables["run_work"]:
        for runner, area, finding, revision, active, reservation in db.execute(
                "SELECT runner,area,id,revision,active,reservation FROM run_work"):
            if area in areas:
                ownership[area, finding].append(dict(runner=runner, revision=revision, active=active,
                    reservation=reservation, receipt=runs.get(runner)))
    if tables["pass_findings"]:
        for batch, sequence, raw in db.execute("SELECT batch,sequence,body FROM pass_findings ORDER BY batch,sequence"):
            body = _body(raw)
            if body is None:
                gaps.append(dict(source=f"pass_findings:{batch}:{sequence}", fields=["proof"], reason="unreadable body"))
            elif body.get("area") in areas:
                attempts[body.get("area"), body.get("finding_id")].append(dict(body, batch=batch, sequence=sequence))
    for area, finding in sorted(set(work) | set(identities) | set(damaged)):
        revision, position, raw = work.get((area, finding), (None, None, None))
        body = _body(raw)
        identity = identities.get((area, finding))
        missing = []
        if not identity:
            missing += ["id", "hash"]
        if body is None:
            missing += ["body", "name", "state", "proof"]
        elif body.get("id") != finding or body.get("revision") != revision:
            missing += ["body identity", "name", "state", "proof"]
            body = None
        number, objhash, saved_name, name_revision = identity or (None, None, None, None)
        name = finding_name(body) if body else (saved_name if name_revision == revision and revision is not None else None)
        if not name and "name" not in missing:
            missing.append("name")
        history = attempts.get((area, finding), [])
        current_attempts = [x for x in history if x.get("revision") == revision]
        reported_effects, guarded_effects = [], []
        for owner in ownership.get((area, finding), []):
            run = owner.get("receipt")
            if not isinstance(run, dict) or (run.get("id"), run.get("area"), run.get("item"), run.get("revision")) != (
                    owner["runner"], area, finding, owner["revision"]):
                continue
            stages = run.get("stages")
            if not isinstance(stages, list):
                continue
            for stage in stages:
                if not isinstance(stage, dict) or stage.get("stage") != "implement":
                    continue
                records = stage.get("records")
                if not isinstance(records, list):
                    continue
                for record in records:
                    if not isinstance(record, dict) or (record.get("area"), record.get("id"), record.get("revision")) != (
                            area, finding, owner["revision"]):
                        continue
                    effect = record.get("receipt")
                    if isinstance(effect, dict) and effect.get("status") == "applied":
                        effect_result = effect.get("result") if isinstance(effect.get("result"), dict) else {}
                        reported_effects.append(dict(runner=owner["runner"], revision=owner["revision"],
                            stage_id=stage.get("id"), stage_status=stage.get("status"),
                            commit=effect.get("commit") or effect_result.get("commit"),
                            evidence="reported", locator="runs:" + owner["runner"]))
                        if "grant" in effect and "verification" in effect and "result" in effect:
                            guarded_effects.append((owner["runner"], effect))
        if body is not None and position not in (0, 1, 2, 3, 4, 5, 6):
            missing.append("position")
        state = "unknown" if body is None or position not in (0, 1, 2, 3, 4, 5, 6) else (
            "pending" if position < 4 else "duplicate" if position == 6 else "closed" if position == 4 else "documented")
        result, proof = "unknown", None
        if body:
            proposal = body.get("proposal") if isinstance(body.get("proposal"), dict) else {}
            if body.get("source_unavailable"):
                state = "unknown"
                missing.append("current source report")
            elif body.get("source_gone"):
                result, proof = "source_retirement", body["source_gone"]
            elif position == 6 and body.get("occurrence_of"):
                result, proof = "duplicate", dict(representative=body["occurrence_of"])
            elif isinstance(body.get("closure"), dict):
                proof = body["closure"]
                if (proof.get("test") and proof.get("before") in ("failure", "error") and
                        proof.get("after") == "passed" and (proof.get("commit") or proof.get("patch")) and
                        (proof.get("before") != "error" or proof.get("before_error"))):
                    result = "earlier_correction"
                else:
                    missing.append("earlier correction checks")
            elif proposal.get("disposition") == "verified_remedy":
                dispositions = body.get("observation_dispositions")
                proof = dict(observation_dispositions=dispositions, observation_gaps=body.get("observation_gaps"),
                    observation_review_gaps=body.get("observation_review_gaps"))
                if (isinstance(dispositions, list) and dispositions and
                    all(isinstance(d, dict) and d.get("disposition") == "VERIFIED_REMEDY" for d in dispositions)
                    and not body.get("observation_gaps") and not body.get("observation_review_gaps")
                    and not proposal.get("contradictions")):
                    result = "verified_remedy"
                else:
                    missing.append("observation coverage")
            elif proposal.get("disposition") == "justified_no_action":
                proof = proposal
                if body.get("valid_exception") is True and proposal.get("reasoning") and body.get("evidence"):
                    result = "justified_no_action"
                else:
                    missing.append("justified no action evidence")
            elif isinstance(body.get("receipt"), dict) and body["receipt"].get("status") == "applied":
                proof = _applied_receipt(store, body, ownership.get((area, finding), []))
                if proof.get("reason") == "private effect receipt: FileNotFoundError" and guarded_effects:
                    candidates = [(runner, _applied_receipt(store, body, ownership.get((area, finding), []), saved=effect))
                                  for runner, effect in guarded_effects]
                    if all(candidate["status"] == "matched" for _, candidate in candidates):
                        runner, proof = candidates[0]
                        proof["locator"] = "runs:" + runner
                    else:
                        proof = dict(status="mismatch", reason="saved guarded run evidence differs from the task or checks")
                if proof["status"] == "matched":
                    result = "applied_repair"
                else:
                    result = "receipt_unverified"
                    missing.append("matching private applied receipt")
            elif body.get("receipt"):
                result, proof = "refused_attempt", body["receipt"]
            elif any(x.get("outcome") == "correction_refused" for x in current_attempts):
                result = "refused_attempt"
        if position == 4 and result == "unknown":
            missing.append("closure proof")
        observed = [dict(check, revision_match=isinstance(revision, str) and bool(revision) and
                         check["finding_revision"] == revision,
                         checkout_match=(check["checkout_revision"] == checkout if checkout is not None and
                                         isinstance(check["checkout_revision"], str) else None))
                    for check in current_checks.get((area, finding), ())]
        outcomes = {check["result"] for check in observed if check["revision_match"] and
                    check["result"] in ("PASS", "FAIL")}
        applicability = ("reported_conflict" if outcomes == {"PASS", "FAIL"} else
                         "reported_pass" if outcomes == {"PASS"} else
                         "reported_fail" if outcomes == {"FAIL"} else "not_revalidated")
        task = dict(id=f"task_{number}" if number is not None else None, object_hash=objhash, name=name,
                    area=area, finding=finding, revision=revision, state=state, result=result, proof=proof,
                    proof_revision=revision if proof is not None and result != "receipt_unverified" else None,
                    proof_applicability=applicability, current_checks=observed, position=position, group_ids=[], missing=missing,
                    occurrence_of=body.get("occurrence_of") if body else None, reported_effects=reported_effects,
                    attempts=history, run_evidence=ownership.get((area, finding), []),
                    damaged=damaged.get((area, finding), []))
        tasks.append(task)
        if missing:
            gaps.append(dict(source=f"work:{area}:{finding}", fields=missing, reason="missing or unreadable task evidence"))
    by_key = {(x["area"], x["finding"]): x for x in tasks}
    group_evidence = {}
    if tables["group_identity_evidence"]:
        group_evidence = {(a, r, rev): (n, name, mrev) for a, r, rev, n, name, mrev in db.execute(
            "SELECT area,representative,revision,number,name,membership_revision FROM group_identity_evidence") if a in areas}
    receipts = {}
    if tables["finding_groups"]:
        receipts = {(a, r, rev): raw for a, r, rev, raw in db.execute(
            "SELECT area,representative,revision,body FROM finding_groups") if a in areas}
    identities_g = {}
    if tables["group_identities"]:
        identities_g = {(a, r, rev): (n, h, current) for n, a, h, r, rev, current in db.execute(
            "SELECT number,area,object_hash,representative,revision,current FROM group_identities") if a in areas}
    # Historical receipts belonging to an identity appear as its history, not as new groups.
    known_numbers = {value[0] for value in identities_g.values()}
    for key in sorted(set(identities_g) | {k for k in receipts if k not in group_evidence or
                                           group_evidence[k][0] not in known_numbers}):
        area, representative, revision = key
        number, objhash, current = identities_g.get(key, (None, None, None))
        evidence = group_evidence.get(key)
        body = _body(receipts.get(key))
        pins = _members(body or {}, representative)
        missing = []
        if number is None:
            missing += ["id", "hash"]
        if not evidence or evidence[0] != number or not evidence[2]:
            missing.append("membership metadata")
        if not pins:
            missing.append("membership")
        name = evidence[1] if evidence else None
        if not name:
            missing.append("name")
        members = []
        for finding, member_revision in pins:
            task = by_key.get((area, finding))
            members.append(dict(finding=finding, revision=member_revision, task_id=task["id"] if task else None,
                                current_revision=task["revision"] if task else None))
            if not task or task["revision"] != member_revision or "current source report" in task["missing"]:
                missing.append(f"member:{finding}@{member_revision}")
            if task and number is not None and current == 1:
                task["group_ids"].append(f"group_{number}")
        group = dict(id=f"group_{number}" if number is not None else None, object_hash=objhash, name=name,
                     area=area, representative=representative, revision=revision,
                     membership_revision=evidence[2] if evidence else None, current=current, members=members,
                     report_count=len(pins) if pins else None, repair_units=1 if pins else None,
                     progress=dict(pending=None, completed=None, justified_no_action=None,
                                   denominator=1 if pins else None), missing=missing)
        if pins and (representative_task := by_key.get((area, representative))):
            if representative_task["state"] == "pending":
                group["progress"].update(pending=1, completed=0, justified_no_action=0)
            elif (representative_task["state"] == "closed" and
                  representative_task["result"] in ("applied_repair", "earlier_correction", "verified_remedy", "justified_no_action")):
                no_action = representative_task["result"] == "justified_no_action"
                group["progress"].update(pending=0, completed=int(not no_action), justified_no_action=int(no_action))
                missing.append("current repair proof applicability")
            elif representative_task["state"] == "closed":
                missing.append("current repair proof applicability")
        groups.append(group)
        if missing:
            gaps.append(dict(source=f"finding_groups:{area}:{representative}:{revision}", fields=missing,
                             reason="missing or unreadable group evidence"))
    task_gaps = [gap for gap in gaps if gap["source"] in ("work", "task_identities") or
                 gap["source"].startswith("work:")]
    group_gaps = [gap for gap in gaps if gap["source"] in
                  ("group_identities", "group_identity_evidence", "finding_groups") or
                  gap["source"].startswith("finding_groups:")]
    return dict(tasks=tasks, groups=groups, gaps=gaps, task_gaps=task_gaps, group_gaps=group_gaps,
                catalogue="initialized" if all(tables[x] for x in ("task_identities", "group_identities", "group_identity_evidence")) else "missing_metadata")


def listing(db, areas, kind, selector=None, *, store=None):
    data = snapshot(db, areas, store=store)
    selected = None
    rows = data[kind]
    if selector is not None:
        selected = resolve(data["groups"], selector, gaps=data["group_gaps"])
        if selected["outcome"] == "matched":
            group = selected["candidates"][0]
            keys = {(group["area"], m["finding"]) for m in group["members"]}
            rows = [task for task in data["tasks"] if (task["area"], task["finding"]) in keys]
        else:
            rows = []
    return dict(status="PARTIAL" if data["gaps"] else "OK", catalogue=data["catalogue"],
                **{kind: rows}, selector=selected, missing=data["gaps"])
