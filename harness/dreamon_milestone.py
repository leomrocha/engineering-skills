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

    def key(self, store):
        require(isinstance(self.sequence, str) and re.fullmatch(r"[A-Za-z0-9._-]+", self.sequence)
                and type(self.wave) is int and self.wave > 0 and type(self.resume) is bool
                and re.fullmatch(r"[0-9a-f]{40,64}", self.revision), "invalid milestone")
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


def advance(db, claim, **fields):
    guard(db, claim)
    claim.update(fields)
    db.execute("UPDATE milestones SET body=? WHERE id=?", (encode(claim), claim["id"]))


def interrupted_input(db, claim):
    saved = db.execute("SELECT body FROM runs WHERE id=?", (claim["runner"],)).fetchone()
    require(saved, "missing runner receipt")
    run = json.loads(saved[0])
    require(run.get("reservation") == claim["id"] and run["stop"] == "interrupted",
            "reconcile runner identity")
    work = db.execute("SELECT body,position FROM work WHERE area=? AND id=? AND revision=?",
                      (run["area"], run["item"], run["revision"])).fetchone()
    require(work, "reconcile interrupted work before resume")
    return dict(json.loads(work[0]), position=work[1])


def reconcile_revision(store, db, row, current):
    """Allow a changed HEAD only for the exact guarded effect under recovery."""
    from .dreamon_effect import _private_json, _receipt_path
    require(row["phase"] == "started" and row["runner"], "reconcile changed project revision before dispatch")
    work = interrupted_input(db, row)
    require(work["position"] in (3, 4), "revision changed before implementation")
    effect = _private_json(_receipt_path(store, work["area"], work))
    require(effect.get("reservation") == row["id"] and effect.get("project") == store.key
            and effect["head"] == row["revision"] and effect["status"] in ("applying", "applied")
            and dreamon.git(store, "rev-parse", "HEAD^").stdout.strip() == effect["head"],
            "unrelated effect after interruption")
    if effect["status"] == "applied":
        require(effect["result"]["commit"] == current, "different effect revision")


def claim_once(store, db, request, areas):
    key = request.key(store)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = read(db, key)
        if not row:
            require(not request.resume, "no reservation to resume")
            row = dict(id=key, project=store.key, sequence=request.sequence, wave=request.wave,
                       revision=request.revision, cursor=dict(db.execute("SELECT area,cursor FROM progress")),
                       action="run", areas=list(areas), trigger="manual", writer=None, generation=0,
                       phase="reserved", runner=None, checkpoint=None)
            db.execute("INSERT INTO milestones VALUES(?,?)", (key, encode(row)))
    require(row["revision"] == request.revision and row["areas"] == list(areas)
            and row["project"] == store.key and row["action"] == "run", "reservation mismatch")
    if row["phase"] in ("complete", "delivered"):
        return row
    if row["phase"] == "started":
        require(request.resume, "interrupted milestone requires explicit recovery")
    if row["phase"] in ("reserved", "started"):
        current = head(store)
        if current != request.revision:
            reconcile_revision(store, db, row, current)
    with db:
        db.execute("BEGIN IMMEDIATE")
        fields = dict(writer=uuid.uuid4().hex, generation=row["generation"]+1)
        if row["phase"] == "reserved":
            fields.update(phase="started", started=time.time())
        advance(db, row, **fields)
    return row


def outcome(store, db, claim, result):
    with db:
        effects = [record["receipt"] for run in result["iterations"] for stage in run["stages"]
                   if stage["stage"] == "implement" for record in stage["records"] if record.get("receipt")]
        current = head(store)
        if current != claim["revision"]:
            require(any(r.get("commit") == current and r.get("status") == "applied" for r in effects),
                    "reconcile unexpected revision change")
        advance(db, claim, phase="outcome", result=result, resulting_revision=current,
                checkpoint=claim["revision"] if any(r.get("status") == "applied" for r in effects) else None,
                finished=time.time())


def dispatch(store, db, request, areas, invoke, deliver):
    from .dreamon_run import history
    from kb.dreamon_report import render

    state = store.snapshot()
    require(policy.resolve(store, state)["harness"] and not any(r["on"] and r["auto"] for r in dreamon.settings(state).values())
            and state.get("dreamon_stages", {}).get("automatic_full") is False,
            "controlled rounds require an explicit prohibition of automatic full dispatch")
    claim = claim_once(store, db, request, areas)
    if claim["phase"] == "started":
        if claim["runner"]:
            run = db.execute("SELECT body FROM runs WHERE id=?", (claim["runner"],)).fetchone()
            require(run and json.loads(run[0]).get("reservation") == claim["id"],
                    "reconcile missing runner receipt")
        result = invoke(claim)
        if claim["phase"] == "started":
            outcome(store, db, claim, result)
    if claim["phase"] == "outcome":
        result = claim["result"]
        if claim["runner"]:
            runs = history(db)
            match = next(r for r in runs if r["id"] == claim["runner"])
            report = render(store.project, runs, persist=True)
            result["paths"] = report["paths"]
            result["report"] = (report if match is runs[-1] else render(store.project, [match]))["markdown"]
        else:
            result["report"] = render(store.project, [])["markdown"]
        if deliver:
            deliver(dict(result, reservation=claim["id"]))
        with db:
            advance(db, claim, phase="delivered", result=result)
    return claim


def complete(store, receipt, report, evidence):
    """The coordinator verifies and supplies the handoff files after delivery."""
    from .dreamon_run import database
    with dreamon.only_run(store, "project"), closing(database(store, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        guard(db, receipt)
        row = read(db, receipt["id"])
        require(row["phase"] == "delivered", "missing report delivery")
        for path in (report, evidence):
            require(path.resolve() == path and path.is_relative_to(store.project) and path.is_file()
                    and row["id"] in path.read_text(), "missing handoff evidence")
        require(json.loads(evidence.read_bytes()) == row, "different handoff receipt")
        advance(db, row, phase="complete", handoff=digest(report.read_bytes()),
                evidence=digest(evidence.read_bytes()), completed=time.time())
        return row
