"""One explicitly authorized project round per development milestone."""
from contextlib import closing
from dataclasses import dataclass
import json
import re
import time
import uuid

from . import dreamon, policy
from .state import digest, encode, require


@dataclass(frozen=True)
class Milestone:
    sequence: str
    wave: int
    revision: str
    resume: bool = False
    reserve_only: bool = False
    correction_checkpoint: str | None = None
    closure: dict | None = None

    def key(self, store):
        require(isinstance(self.sequence, str) and re.fullmatch(r"[A-Za-z0-9._-]+", self.sequence)
                and type(self.wave) is int and self.wave > 0 and type(self.resume) is bool
                and type(self.reserve_only) is bool and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", self.revision)
                and (self.correction_checkpoint is None or re.fullmatch(
                    r"[0-9a-f]{40}|[0-9a-f]{64}", self.correction_checkpoint)), "invalid milestone")
        return digest([store.key, self.sequence, self.wave])


def head(store):
    result = dreamon.git(store, "rev-parse", "--verify", "HEAD")
    require(result.returncode == 0 and dreamon.is_repository(store), "project revision unavailable")
    return result.stdout.strip()


def read(db, key):
    row = db.execute("SELECT body FROM milestones WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def guard(db, claim):
    current = read(db, claim["id"])
    require(current and current["writer"] == claim["writer"]
            and current["generation"] == claim["generation"] and current["phase"] == claim["phase"],
            "stale milestone writer")
    if current.get("closure"):
        from .wave_closure import check

        require(current["closure"] == claim.get("closure"), "milestone authorization differs")
        check(current["closure"])


def advance(db, claim, **fields):
    guard(db, claim)
    claim.update(fields)
    db.execute("UPDATE milestones SET body=? WHERE id=?", (encode(claim), claim["id"]))


def interrupted_input(db, claim, *, outcome=False):
    saved = db.execute("SELECT body FROM runs WHERE id=?", (claim["runner"],)).fetchone()
    require(saved, "missing runner receipt")
    run = json.loads(saved[0])
    require(run.get("reservation") == claim["id"] and (outcome or run["stop"] in ("interrupted", "assistance_pending")),
            "reconcile runner identity")
    from .dreamon_run import pinned_work

    return pinned_work(db, run, claim)


def reconcile_revision(store, db, row, current):
    """Match the reserved effect to the exact Git history before taking over."""
    from .dreamon_effect import read_receipt, validate_receipt

    require(row["phase"] == "started" and row["runner"], "reconcile changed project revision before dispatch")
    work = interrupted_input(db, row)
    require(work["position"] in (3, 4), "revision changed before implementation")
    work.update(reservation=row["id"], runner=row["runner"])
    try:
        effect = read_receipt(store, work)
    except FileNotFoundError:
        raise ValueError("revision changed and no matching effect receipt exists") from None
    require(effect["head"] == (row["checkpoint"] or row["revision"]),
            "effect checkpoint differs from the reserved correction checkpoint")
    commit = validate_receipt(store, work, effect)
    require(commit and head(store) == current, "unrelated effect after interruption")


def claim_once(store, db, request, areas):
    key = request.key(store)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = read(db, key)
        if request.closure is not None:
            from .wave_closure import SEQUENCE, WAVE, check

            require((request.sequence, request.wave) == (SEQUENCE, WAVE) and request.revision == request.closure["revision"]
                    and request.correction_checkpoint is None, "invalid canonical closure identity")
            check(request.closure)
            other = db.execute("SELECT id FROM milestones WHERE json_extract(body,'$.project')=? "
                               "AND json_extract(body,'$.wave')=? AND id<>?",
                               (store.key, WAVE, key)).fetchone()
            require(other is None, "a different reservation already owns this project wave")
            require(row is not None or request.reserve_only, "reserve the canonical closure before dispatch")
        else:
            from .wave_closure import WAVE

            require(request.wave != WAVE, "Wave 11 requires the canonical authorized closure")
        if not row:
            require(not request.resume, "no reservation to resume")
            row = dict(id=key, project=store.key, sequence=request.sequence, wave=request.wave,
                       revision=request.revision, cursor=dict(db.execute("SELECT area,cursor FROM progress")),
                       action="run", areas=list(areas), trigger="manual", writer=None, generation=0,
                       phase="reserved", runner=None, checkpoint=None)
            if request.closure:
                row["closure"] = request.closure
            db.execute("INSERT INTO milestones VALUES(?,?)", (key, encode(row)))
    require(row["revision"] == request.revision and row["areas"] == list(areas)
            and row["project"] == store.key and row["action"] == "run"
            and row.get("closure") == request.closure, "reservation mismatch")
    if row["phase"] in ("complete", "delivered", "outcome", "saved", "dispatched", "acknowledged") and not request.reserve_only:
        require(request.correction_checkpoint in (None, row["checkpoint"]), "correction checkpoint mismatch")
        return row
    if request.correction_checkpoint is not None:
        require(row["phase"] == "reserved" and request.reserve_only and request.resume,
                "pin the correction checkpoint in the existing reservation before dispatch")
        checkpoint = request.correction_checkpoint
        require(head(store) == checkpoint and dreamon.git(
            store, "merge-base", "--is-ancestor", row["revision"], checkpoint).returncode == 0,
            "correction checkpoint must be the current descendant of the wave input")
        require(row["checkpoint"] in (None, checkpoint), "correction checkpoint mismatch")
        with db:
            advance(db, row, checkpoint=checkpoint)
    if request.reserve_only:
        require(row["phase"] == "reserved", "reservation already started")
        require(head(store) == (row["checkpoint"] or request.revision), "reservation revision changed")
        return row
    if row["phase"] == "started":
        require(request.resume, "interrupted milestone requires explicit recovery")
    if row["phase"] in ("reserved", "started"):
        current = head(store)
        if current != (row["checkpoint"] or request.revision):
            reconcile_revision(store, db, row, current)
    with db:
        db.execute("BEGIN IMMEDIATE")
        fields = dict(writer=uuid.uuid4().hex, generation=row["generation"]+1)
        if row["phase"] == "reserved":
            fields.update(phase="started", started=time.time())
        advance(db, row, **fields)
        if row["runner"]:
            db.execute("UPDATE run_work SET generation=? WHERE runner=? AND reservation=? AND active=1",
                       (row["generation"], row["runner"], row["id"]))
    return row


def outcome(store, db, claim, result):
    from .dreamon_effect import read_receipt, validate_receipt

    with db:
        effects = [record["receipt"] for run in result["iterations"] for stage in run["stages"]
                   if stage["stage"] == "implement" for record in stage["records"]
                   if record.get("receipt", {}).get("status") == "applied"]
        current = head(store)
        if effects:
            work = interrupted_input(db, claim, outcome=True)
            work.update(reservation=claim["id"], runner=claim["runner"])
            proved = validate_receipt(store, work, read_receipt(store, work))
            require(proved and all(effect["commit"] == proved for effect in effects),
                    "reconcile unexpected correction commit")
        elif current != (claim["checkpoint"] or claim["revision"]):
            raise ValueError("reconcile unexpected revision change")
        if claim["runner"]:
            db.execute("UPDATE run_work SET active=0 WHERE runner=?", (claim["runner"],))
        advance(db, claim, phase="outcome", result=result, resulting_revision=current, finished=time.time())


def deliver_outcome(store, db, claim, deliver):
    from .dreamon_run import _runs
    from kb.dreamon_report import render

    result = dict(claim["result"])
    recipient = getattr(deliver, "recipient_id", None)
    if not isinstance(recipient, str) or not recipient:
        recipient = None
    delivery = dict(claim.get("delivery") or {}, id=digest([store.key, claim["id"], claim["runner"]]))
    if delivery.get("state") in ("dispatching", "unknown"):
        acknowledgement = getattr(type(deliver), "acknowledged", None)
        received = (acknowledgement(deliver, delivery["id"])
                    if recipient and recipient == delivery.get("recipient") and callable(acknowledgement) else None)
        require(received is None or type(received) is bool, "invalid delivery acknowledgement")
        if received is not False:
            delivery["state"] = "acknowledged" if received else "unknown"
            with db:
                advance(db, claim, phase="delivered" if received else "outcome", delivery=delivery, result=result)
            return
        require(deliver is not None, "missing original delivery receiver")
    if claim["runner"]:
        match = next(_runs(db, ident=claim["runner"]), None)
        require(match and match["id"] == claim["runner"] and match.get("reservation") == claim["id"],
                "reconcile selected runner receipt")
        report = render(store.project, [match], persist=True, selected=True)
        result["paths"] = report["paths"]
    else:
        report = render(store.project, [])
    result["report"] = report["markdown"]
    if deliver:
        require(policy.resolve(store, store.snapshot())["harness"], "harness off before report delivery")
        delivery.update(state="dispatching", recipient=recipient)
        with db:
            advance(db, claim, delivery=delivery, result=result)
        public = {field: result[field] for field in ("status", "stop", "remaining", "paths", "report")
                  if field in result}
        public["iterations"] = report["stats"]["iterations"]
        public["missing_count"] = len(result.get("missing", ()))
        deliver(dict(public, delivery_id=delivery["id"], reservation=claim["id"]))
        delivery["state"] = "acknowledged"
    else:
        delivery["state"] = "saved"
    with db:
        advance(db, claim, phase="delivered", delivery=delivery, result=result)


def closure_payload(result, delivery, reservation):
    public = {field: result[field] for field in ("status", "stop", "remaining", "paths", "report") if field in result}
    if delivery.get("pending_assignments"):
        public["pending_assignments"] = delivery["pending_assignments"]
    return dict(public, status=result.get("status", "UNKNOWN"), iterations=delivery["iterations"],
                missing_count=len(result.get("missing", ())), delivery_id=delivery["id"], reservation=reservation)


def deliver_closure(store, db, claim, receiver):
    """Save the result, dispatch its exact bytes once and wait for a separate receipt."""
    from .dreamon_run import _runs, pending
    from .dreamon_assistance import pending_deliveries
    from kb.dreamon_report import render

    guard(db, claim)
    if claim["phase"] == "outcome":
        result = dict(claim["result"])
        if claim["runner"]:
            match = next(_runs(db, ident=claim["runner"]), None)
            require(match and match["id"] == claim["runner"] and match.get("reservation") == claim["id"],
                    "reconcile selected closure runner")
            report = render(store.project, [match], persist=True, selected=True)
            result["paths"] = report["paths"]
        else:
            report = render(store.project, [])
        result["report"] = report["markdown"]
        ident = digest([store.key, claim["id"], claim["runner"]])
        delivery = dict(id=ident, state="saved", recipient=claim["closure"]["receiver"],
                        iterations=report["stats"]["iterations"])
        if match := claim.get("runner"):
            run = next(_runs(db, ident=match), None)
            if run is not None:
                rows = [row for row in pending(db, (run["area"],))
                        if row["id"] == run.get("item") and row["revision"] == run.get("revision")]
                if assignments := pending_deliveries(store, rows):
                    delivery["pending_assignments"] = assignments
        delivery["sha256"] = digest(encode(closure_payload(result, delivery, claim["id"])))
        with db:
            advance(db, claim, phase="saved", delivery=delivery, result=result)
    if receiver is None:
        return
    delivery = dict(claim["delivery"])
    require(getattr(receiver, "recipient_id", None) == delivery["recipient"],
            "closure receiver differs from the authorization")
    guard(db, claim)
    landed = receiver(closure_payload(claim["result"], delivery, claim["id"]))
    require(landed == delivery["sha256"], "closure receiver bytes differ")
    delivery["state"] = "dispatched"
    with db:
        advance(db, claim, phase="dispatched", delivery=delivery)


def dispatch(store, db, request, areas, invoke, deliver):
    state = store.snapshot()
    require(policy.resolve(store, state)["harness"], "harness off")
    previous = read(db, request.key(store))
    if not previous or previous["phase"] in ("reserved", "started"):
        require(not any(r["on"] and r["auto"] for r in dreamon.settings(state).values())
                and state.get("dreamon_stages", {}).get("automatic_full") is False,
                "controlled rounds require an explicit prohibition of automatic full dispatch")
    claim = claim_once(store, db, request, areas)
    if claim["phase"] == "started":
        if claim["runner"]:
            interrupted_input(db, claim)
        result = invoke(claim)
        if result.get("stop") == "assistance_pending":
            return dict(claim, pending_assignments=result["pending_assignments"], stop=result["stop"])
        if result.get("resume_required"):
            return dict(claim, recovery=result)
        if claim["phase"] == "started":
            outcome(store, db, claim, result)
    if request.closure is not None and claim["phase"] in ("outcome", "saved"):
        deliver_closure(store, db, claim, deliver)
    elif claim["phase"] == "outcome":
        deliver_outcome(store, db, claim, deliver)
    return claim


def complete(store, receipt, report, evidence):
    """The coordinator verifies and supplies the handoff files after delivery."""
    from .dreamon_run import database
    with dreamon.only_run(store, "project"), closing(database(store, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        guard(db, receipt)
        row = read(db, receipt["id"])
        required = "acknowledged" if row.get("closure") else "delivered"
        if row["phase"] == "complete" and row.get("closure"):
            require(all(path.resolve() == path and path.is_relative_to(store.project) and path.is_file()
                        for path in (report, evidence))
                    and row["handoff"] == digest(report.read_bytes()) and row["evidence"] == digest(evidence.read_bytes()),
                    "completion evidence differs")
            return row
        require(row["phase"] == required, "missing report delivery acknowledgment")
        for path in (report, evidence):
            require(path.resolve() == path and path.is_relative_to(store.project) and path.is_file()
                    and row["id"] in path.read_text(), "missing handoff evidence")
        require(json.loads(evidence.read_bytes()) == row, "different handoff receipt")
        if row.get("closure"):
            from .wave_closure import _file, inbox

            delivery = row["delivery"]
            require(row["result"]["report"] in report.read_text() and
                    digest(_file(inbox(store, delivery["id"]), 8 * 1024 * 1024)) == delivery["sha256"],
                    "closure handoff differs from the acknowledged report")
        advance(db, row, phase="complete", handoff=digest(report.read_bytes()),
                evidence=digest(evidence.read_bytes()), completed=time.time())
        return row
