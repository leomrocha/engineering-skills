"""Owner-authorized roadmap assertions and the independently readable projection."""

import base64
from contextlib import closing, nullcontext
import json
from pathlib import Path
import re
import subprocess

from kb import project_coherence

from . import project_graph as graph, project_inventory as inventory, software_inventory
from .checks import check_warning
from .state import digest, encode, require
from kb.database import open_database

SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "project-roadmap.sql"
SOURCE_LIMIT = 4 * 1024 * 1024
PAGE_BYTES = 6 * 1024
IDENT = re.compile(r"[a-zA-Z0-9._:-]{1,128}")
COMMIT = re.compile(r"[0-9a-f]{40}")
KINDS = {"objective", "feature", "milestone", "blocker", "priority", "change", "progress"}
CLASSES = {"structured", "current_claim", "proposal", "criterion"}
STATES = {"proposed", "planned", "blocked", "reported", "active", "withdrawn", "superseded"}
RELATIONS = {
    "dependency": {"roadmap"}, "supersedes": {"roadmap"}, "acceptance_criterion": {"roadmap"},
    "comparison": {"roadmap"},
    "implementation": {"inventory"},
    "verification": {"inventory", "journal"}, "observed_use": {"inventory", "journal"},
    "decision": {"journal"}, "rationale": {"journal"}, "runtime_result": {"journal"},
    "progress": {"roadmap", "journal"},
}
RECORD_FIELDS = {"id", "revision", "kind", "declaration", "label", "state", "source", "links"}
CLAIM_FIELDS = {"subject", "predicate", "scope", "version", "conditions", "value", "unit", "cardinality",
                "valid_from", "valid_until"}


def _reference(value):
    return (type(value) is str and IDENT.fullmatch(value) is not None)


def _original(store, scope, path, commit):
    if commit is None:
        return graph.source_bytes(store, scope, path, SOURCE_LIMIT)
    require(graph.visible(scope, path) and type(commit) is str and COMMIT.fullmatch(commit),
            "roadmap Git source unavailable")

    def git(*args):
        return subprocess.run(["git", *args], cwd=store.project, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=3).stdout

    try:
        require(git("rev-parse", "--show-toplevel").decode().strip() == str(store.project),
                "roadmap Git owner unavailable")
        require(git("cat-file", "-t", commit) == b"commit\n", "roadmap Git revision requires a commit")
        entry = git("--literal-pathspecs", "ls-tree", "-z", commit, "--", path)
        require(entry.count(b"\x00") == 1 and entry.startswith((b"100644 blob ", b"100755 blob ")),
                "roadmap Git source must be a regular file")
        blob = entry.partition(b"\t")[0].split()[2].decode("ascii")
        require(int(git("cat-file", "-s", blob)) <= SOURCE_LIMIT, "roadmap Git source exceeds byte limit")
        return git("cat-file", "blob", blob)
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        return None


def _coherence_fields(store, row, version):
    if "coherence" not in row:
        return
    data = row["coherence"]
    require(version == 2 and type(data) is dict and data and data.keys() <= {"claim", "presence"},
            "typed roadmap coherence requires assertion schema version 2")
    if "claim" in data:
        claim = data["claim"]
        require(type(claim) is dict and claim.keys() <= CLAIM_FIELDS
                and all(claim.get(key) is None or isinstance(claim[key], str) for key in CLAIM_FIELDS - {"conditions", "value"})
                and (claim.get("conditions") is None or type(claim["conditions"]) is dict)
                and (claim.get("value") is None or type(claim["value"]) in (int, float)),
                "invalid typed roadmap quantity claim")
    if "presence" in data:
        check = data["presence"]
        require(type(check) is dict and check.keys() == {"kind", "symbol", "source"}
                and check["kind"] == "native_python_symbol" and isinstance(check["symbol"], str)
                and all(name.isidentifier() for name in check["symbol"].split(".")),
                "invalid typed static symbol check")
        ref = check["source"]
        require(type(ref) is dict and ref.keys() == set(project_coherence.IDENTITY)
                and (ref["project"], ref["owner"], ref["kind"]) == (store.key, "inventory", "source_file")
                and all(type(ref[key]) is str and graph.HEX.fullmatch(ref[key]) for key in ("id", "revision", "digest")),
                "static symbol check requires an exact project inventory source reference")


def _records(store, scope, rows, prior, version):
    require(type(rows) is list, "invalid roadmap assertions")
    records, sources = {}, {}
    for row in rows:
        require(type(row) is dict and RECORD_FIELDS <= row.keys() <= RECORD_FIELDS | {"coherence"}
                and _reference(row["id"]) and type(row["revision"]) is int and row["revision"] > 0
                and row["revision"] <= 2**31 - 1 and row["kind"] in KINDS and row["declaration"] in CLASSES
                and row["state"] in STATES and type(row["label"]) is str and 0 < len(row["label"]) <= 160
                and all(c.isprintable() for c in row["label"]), "invalid typed roadmap assertion")
        _coherence_fields(store, row, version)
        source = row["source"]
        require(type(source) is dict and {"path", "digest", "start_line", "end_line"} <= source.keys()
                and source.keys() <= {"path", "digest", "start_line", "end_line", "git_revision"}
                and ("git_revision" not in source or type(source["git_revision"]) is str
                     and COMMIT.fullmatch(source["git_revision"]))
                and type(source["path"]) is str and len(source["path"]) <= 512
                and graph.visible(scope, source["path"]) and type(source["digest"]) is str
                and graph.HEX.fullmatch(source["digest"]) and type(source["start_line"]) is int
                and type(source["end_line"]) is int and 1 <= source["start_line"] <= source["end_line"],
                "invalid or unavailable roadmap source")
        key = (row["id"], row["revision"])
        pin = digest(row)
        require(key not in records, "duplicate roadmap assertion")
        if key in prior:
            require(pin == prior[key], "roadmap assertion revision changed")
        else:
            identity = (source["path"], source.get("git_revision"))
            if identity not in sources:
                raw = _original(store, scope, *identity)
                require(raw is not None, "roadmap source unavailable")
                sources[identity] = (digest(raw), len(raw.splitlines()))
            actual, lines = sources[identity]
            require(actual == source["digest"] and source["end_line"] <= lines,
                    "roadmap assertion requires exact current source locator and digest")
        require(type(row["links"]) is list, "invalid roadmap relationships")
        for link in row["links"]:
            require(type(link) is dict and link.keys() == {"relation", "owner", "kind", "id", "revision", "digest"}
                    and link["relation"] in RELATIONS and link["owner"] in RELATIONS[link["relation"]]
                    and _reference(link["id"]) and _reference(link["kind"]) and _reference(link["revision"])
                    and type(link["digest"]) is str and graph.HEX.fullmatch(link["digest"])
                    and _matching_kind(link["relation"], link["owner"], link["kind"])
                    and (version == 2 or link["relation"] != "comparison"),
                    "invalid typed roadmap relationship")
        records[key] = (row, pin)
    require(prior.keys() <= records.keys(), "roadmap publication would erase earlier assertions")
    for row, _ in records.values():
        for link in row["links"]:
            if link["owner"] != "roadmap":
                continue
            require(link["revision"].isdigit(), "roadmap link requires an exact numeric revision")
            target, pin = records.get((link["id"], int(link["revision"])), ({}, None))
            require(pin == link["digest"] and target.get("kind") == link["kind"], "unbound roadmap relationship")
            if link["relation"] == "acceptance_criterion":
                # TODO: the code after this check must handle the missing value
                check_warning(target["declaration"] == "criterion", "acceptance link requires a declared criterion")
            if link["relation"] == "supersedes" and link["id"] == row["id"]:
                require(int(link["revision"]) < row["revision"], "supersession must reference an earlier revision")
    return records


def refresh(store, assertion_digest):
    """Project exact owner-private assertions through the shared publication transaction."""
    require(type(assertion_digest) is str and graph.HEX.fullmatch(assertion_digest), "invalid roadmap assertion digest")
    scope, binding, declared = graph.owner_scope(store)
    policy_revision = graph._publication_policy(store, scope)
    with graph.file(store.base / "project-roadmap-assertions.json") as stream:
        raw = stream.read(SOURCE_LIMIT + 1)
    require(len(raw) <= SOURCE_LIMIT and digest(raw) == assertion_digest, "roadmap assertion input changed")
    payload = json.loads(raw, object_pairs_hook=graph.unique_object)
    require(type(payload) is dict and payload.keys() == {"version", "records"} and type(payload["version"]) is int and payload["version"] in {1, 2},
            "unsupported roadmap assertion schema")
    before = graph.selection(store)
    update_id = digest(["roadmap", store.key, declared, policy_revision, assertion_digest])
    proposed = []

    def prepare(path, previous):
        prior = {}
        if previous is not None:
            with graph.open_member(store, before, "roadmap") as db:
                prior = {(row["id"], row["revision"]): row["digest"] for row in
                         db.execute("SELECT id,revision,digest FROM roadmap_revisions")}
        records = _records(store, scope, payload["records"], prior, payload["version"])
        proposed.extend(row["source"] for key, (row, _) in records.items() if key not in prior)
        previous_member = before["members"].get("roadmap", {})
        if (previous is not None and previous_member.get("scope") == declared
                and previous_member.get("policy_revision") == policy_revision
                and prior == {key: pin for key, (_, pin) in records.items()}):
            return None
        with closing(open_database(path)) as db:
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            with db:
                for row, pin in records.values():
                    source = row["source"]
                    db.execute("INSERT OR IGNORE INTO roadmap_sources VALUES (?,?)", (source["path"], source["digest"]))
                    db.execute("INSERT INTO roadmap_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                        row["id"], row["revision"], row["kind"], row["declaration"], row["label"], row["state"],
                        source["path"], source["digest"], source.get("git_revision"), source["start_line"],
                        source["end_line"], pin))
                    if "coherence" in row:
                        db.execute("INSERT INTO roadmap_coherence VALUES (?,?,?)",
                                   (row["id"], row["revision"], encode(row["coherence"]).decode()))
                    db.executemany("INSERT INTO roadmap_relationships VALUES (?,?,?,?,?,?,?,?)", (
                        (row["id"], row["revision"], link["relation"], link["owner"], link["kind"],
                         link["id"], link["revision"], link["digest"]) for link in row["links"]))
        require(graph.owner_scope(store)[1] == binding, "roadmap scope changed during publication")
        return {"assertion_digest": assertion_digest, "records": len(records), "new_revisions": len(records) - len(prior)}

    def recheck_inputs():
        with graph.file(store.base / "project-roadmap-assertions.json") as stream:
            require(digest(stream.read(SOURCE_LIMIT + 1)) == assertion_digest, "roadmap assertion input changed")
        seen = {}
        for source in proposed:
            current, lines = _source_pin(store, scope, source["path"], source.get("git_revision"), seen)
            require(current == source["digest"] and lines >= source["end_line"],
                    "roadmap source changed before publication")

    return graph.publish(store, member="roadmap", expected=before, update_id=update_id,
                         prepare=prepare, admit=recheck_inputs)


def _matching_kind(relation, owner, kind):
    if relation in {"decision", "rationale"}:
        return kind == "decision"
    if relation == "runtime_result":
        return kind == "runtime-result"
    if owner == "journal":
        choices = {"goal", "decision", "runtime-result"}
        return kind in (choices | {"reported-work"} if relation == "progress" else choices)
    return kind != "extraction_gap" if owner == "inventory" else True


def _source_pin(store, scope, path, commit, cache):
    key = path, commit
    if key not in cache:
        try:
            raw = _original(store, scope, path, commit)
        except (OSError, ValueError):
            raw = None
        cache[key] = (digest(raw), len(raw.splitlines())) if raw is not None else (None, 0)
    return cache[key]


def source_status(store, scope, row, cache, *, exact=False):
    path, commit = row["source_path"], row["source_commit"] if exact else None
    if not graph.visible(scope, path):
        return "HIDDEN"
    actual, line_count = _source_pin(store, scope, path, commit, cache)
    if actual is None:
        return "UNAVAILABLE"
    if actual != row["source_digest"] or row["end_line"] > line_count:
        return "STALE"
    return "ARCHIVED" if commit else "CURRENT"


def inventory_reference(reader, reference):
    status = reader.reference(reference)
    if status != "PASS" or reference["kind"] != "parsed_declaration":
        return status
    path, record = reader._record(reference["id"])
    declaration = record.get("declaration", {})
    if declaration.get("kind") == "document-section" and reader.fragment(path, declaration.get("anchor"), reference) is None:
        return "UNKNOWN"
    return "PASS"


def qualify_pair(store, scope, inventory_db, roadmap_db):
    """Check all currently applicable project-wide cross-store references before selection."""
    reader = inventory.reference_reader(inventory_db, store, scope)
    sources, valid = {}, True
    links = roadmap_db.execute("""SELECT r.source_path,r.source_commit,r.source_digest,r.end_line,
                                    l.relation,l.target_owner,l.target_kind,l.target_id,l.target_revision,l.target_digest
                                 FROM roadmap_relationships l JOIN roadmap_revisions r
                                 ON r.id=l.owner_id AND r.revision=l.owner_revision
                                 WHERE l.target_owner='inventory' AND r.state NOT IN ('withdrawn','superseded')
                                 AND NOT EXISTS (SELECT 1 FROM roadmap_revisions n WHERE n.id=r.id AND n.revision>r.revision)
                                 ORDER BY r.id,r.revision,l.relation,l.target_id""")
    for row in links:
        source = source_status(store, scope, row, sources, exact=True)
        if source == "HIDDEN":
            continue
        relation, owner, kind, ident, revision, pin = tuple(row)[4:]
        ref = dict(project=store.key, owner=owner, kind=kind, id=ident, revision=revision, digest=pin)
        target = inventory_reference(reader, ref)
        if source not in {"CURRENT", "ARCHIVED"} or target != "PASS" or not _matching_kind(relation, owner, kind):
            valid = False
    return valid


def _runtime_pin(store, scope, ident, job):
    output, request = job.get("output_digest"), job.get("request", {})
    if (job.get("status") != "VERIFIED" or job.get("request_id") != ident
            or not job.get("claim") or not job.get("started") or not job.get("completed")
            or job.get("reuse") or (job.get("calculation_record") or {}).get("reused_from")
            or type(output) is not str or not graph.HEX.fullmatch(output)):
        return None
    if "output_path" in request and not graph.visible(scope, request["output_path"]):
        return None
    from .operations import check_identity

    try:
        check_identity(store, job)
    except (KeyError, OSError, TypeError, ValueError):
        return None
    fields = ("actor", "project", "session", "request_id", "operation", "revision", "claim", "input_digest",
              "output_digest", "started", "completed")
    return str(job["claim"]), digest({name: job.get(name) for name in fields})


def runtime_result(store, scope, state, reference):
    ident = reference["id"]
    job = state.get("jobs", {}).get(ident)
    if (job is None or (job.get("actor"), job.get("project"), job.get("session")) != (store.actor, store.key, store.session)
            or _runtime_pin(store, scope, ident, job) != (reference["revision"], reference["digest"])):
        return "UNKNOWN"
    request = job["request"]
    try:
        if "output_path" in request:
            actual = graph.source_page(store, scope, request["output_path"], maximum=0)["digest"]
        else:
            actual = digest(job["result"])
    except (KeyError, OSError, TypeError, ValueError):
        return "UNKNOWN"
    return "PASS" if actual == job["output_digest"] else "UNKNOWN"


def journal_references(store, scope, state):
    goals = ((ident, row) for ident, revisions in state.get("goal_revisions", {}).items()
             for row in revisions.values())
    collections = (("goal", [*goals, *state.get("decision_goals", {}).items()]),
                   ("decision", state.get("decision_events", {}).items()),
                   ("runtime-result", state.get("jobs", {}).items()))
    for kind, choices in collections:
        for ident, row in choices:
            if (row.get("actor") != store.actor or row.get("session") != store.session
                    or row.get("project", store.key if kind == "decision" else None) != store.key):
                continue
            if kind == "runtime-result":
                pin = _runtime_pin(store, scope, ident, row)
                if pin is None:
                    continue
                version, hash_value = pin
                evidence = dict(operation=row["operation"], output_digest=row["output_digest"],
                                expand=dict(tool="eng_sk_status", arguments=dict(request_id=ident)))
            else:
                version = row.get("revision", row.get("sequence"))
                if version is None:
                    continue
                hash_value = digest(row)
                evidence = {}
                if kind == "decision":
                    body = row.get("record", {})
                    reason = body.get("reason")
                    reasons = body.get("reasons")
                    if isinstance(reason, str) and reason.strip():
                        evidence["rationale_locator"] = "record.reason"
                    elif isinstance(reasons, list) and any(isinstance(v, str) and v.strip() for v in reasons):
                        evidence["rationale_locator"] = "record.reasons"
            yield dict(reference=dict(project=store.key, owner="journal", kind=kind, id=ident,
                                      revision=str(version), digest=hash_value),
                       evidence_owner="journal", content="reference_only", **evidence)
    for ident, entry in state.get("reported_work", {}).items():
        if (entry.get("actor"), entry.get("project"), entry.get("session")) != (store.actor, store.key, store.session):
            continue
        for row in entry.get("revisions", ()):
            yield dict(reference=dict(project=store.key, owner="journal", kind="reported-work", id=ident,
                                      revision=str(row["revision"]), digest=digest(row)),
                       evidence_owner="journal", content="reference_only", reported_status="REPORTED",
                       expand=dict(tool="eng_sk_status", arguments=dict(request_id=ident, detail="record")))


def relationship_evidence(relation, target):
    if relation == "decision":
        return "original_decision", "PASS"
    if relation == "rationale":
        return "recorded_rationale", "PASS" if target.get("rationale_locator") else "UNKNOWN"
    if relation == "runtime_result":
        return relation, target.get("runtime_result", "UNKNOWN")
    if relation in {"observed_use", "verification"}:
        return relation, "UNKNOWN"
    if relation == "progress" and target.get("reported_status") == "REPORTED":
        return "reported_progress", "UNKNOWN"
    return "owner_declaration", "UNKNOWN"


def _coherence_data(db, row):
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='roadmap_coherence' AND type='table'").fetchone():
        stored = db.execute("SELECT evidence FROM roadmap_coherence WHERE id=? AND revision=?",
                            (row["id"], row["revision"])).fetchone()
        if stored:
            return json.loads(stored[0])
    return {}


def _plan_ref(store, row):
    return dict(project=store.key, owner="roadmap", kind=row["kind"], id=row["id"],
                revision=str(row["revision"]), digest=row["digest"])


def _symbol_presence(store, scope, db, inventory_db, row):
    check = _coherence_data(db, row).get("presence")
    if check is None:
        return None
    if inventory_db is None or source_status(store, scope, row, {}, exact=True) not in {"CURRENT", "ARCHIVED"}:
        return project_coherence.finding("observed-presence", "UNKNOWN",
                                         missing=["exact roadmap source and compatible inventory"])
    reader = inventory.reference_reader(inventory_db, store, scope)
    ref = check["source"]
    if reader.reference(ref) != "PASS":
        return project_coherence.finding("observed-presence", "UNKNOWN",
                                         missing=["current exact authorized inventory source"])
    path, source = reader._record(ref["id"])
    field = dict(path=path, symbol=check["symbol"], declarations="direct module and class-body Python declarations")
    window = dict(first_revision=ref["revision"], last_revision=ref["revision"])
    if not path.endswith(".py") or source.get("native_status") != "parsed":
        return project_coherence.finding("observed-presence", "UNKNOWN", evidence=[ref],
                                         missing=["complete native Python syntax extraction"], scope=field, window=window)
    title = f"{software_inventory._module(path)}.{check['symbol']}"
    found = inventory_db.execute("""SELECT body FROM graph_records WHERE path=? AND kind='code_symbol'
                                    AND json_extract(body, '$.producer')='native-python'
                                    AND json_extract(body, '$.title')=?""", (path, title)).fetchone()
    observations = []
    if found:
        symbol = json.loads(found[0])["reference"]
        if reader.reference(symbol) != "PASS":
            return project_coherence.finding("observed-presence", "UNKNOWN", evidence=[ref],
                                             missing=["current exact symbol evidence"], scope=field, window=window)
        observations.append(dict(scope=field, kind=check["kind"], window=window, reference=symbol))
    coverage = dict(scope=field, kind=check["kind"], window=window, reference=ref,
                    coverage="complete", detects=True, capture=True)
    finding = project_coherence.absent(observations, [coverage], field, check["kind"], window)
    return dict(finding, scope=field, window=window, basis="native Python source extraction")


def _links(store, scope, roadmap, inventory_db, row, state):
    cache = {}
    reader = inventory.reference_reader(inventory_db, store, scope) if inventory_db is not None else None
    source = source_status(store, scope, row, cache, exact=True)
    journal = None
    for value in roadmap.execute("""SELECT relation,target_owner,target_kind,target_id,target_revision,target_digest
                                   FROM roadmap_relationships WHERE owner_id=? AND owner_revision=?
                                   ORDER BY relation,target_owner,target_kind,target_id,target_revision""", (row["id"], row["revision"])):
        relation, owner, kind, ident, revision, pin = value
        ref = dict(project=store.key, owner=owner, kind=kind, id=ident, revision=revision, digest=pin)
        check, target = "UNKNOWN", {}
        if owner == "roadmap":
            planned = roadmap.execute("SELECT * FROM roadmap_revisions WHERE id=? AND revision=?",
                                      (ident, int(revision))).fetchone()
            if planned and graph.visible(scope, planned["source_path"]):
                check = "PASS" if (planned["kind"], planned["digest"]) == (kind, pin) else "FAIL"
                if source_status(store, scope, planned, cache, exact=True) not in {"CURRENT", "ARCHIVED"}:
                    check = "UNKNOWN"
            else:
                continue
        elif owner == "inventory" and reader is not None:
            check = inventory_reference(reader, ref)
            if check == "HIDDEN" or reader._record(ident) is None:
                continue
        elif owner == "journal":
            if journal is None:
                journal = {tuple(item["reference"][part] for part in ("kind", "id", "revision", "digest")): item
                           for item in journal_references(store, scope, state)}
            target = journal.get((kind, ident, revision, pin))
            if target is None:
                continue
            check = "PASS"
            if kind == "runtime-result":
                check = runtime_result(store, scope, state, ref)
                target = dict(target, runtime_result=check)
        else:
            continue
        role, proof = relationship_evidence(relation, target)
        valid = source in {"CURRENT", "ARCHIVED"} and check == "PASS"
        status = "PIN_MATCH" if valid else "PIN_STALE" if source == "STALE" or check == "FAIL" else "UNKNOWN"
        extra = {key: target[key] for key in ("rationale_locator", "operation", "output_digest", "expand", "reported_status")
                 if key in target and valid}
        if relation == "comparison":
            pair = (_plan_ref(store, row), ref)
            if valid:
                left = dict(_coherence_data(roadmap, row).get("claim", {}), reference=pair[0])
                right = dict(_coherence_data(roadmap, planned).get("claim", {}), reference=pair[1])
                extra["comparison"] = project_coherence.compare_claims(left, right)
            else:
                extra["comparison"] = project_coherence.finding("claim-comparison", "UNKNOWN", evidence=pair,
                                                                missing=["exact comparable roadmap source revisions"])
        yield dict(relation=relation, **{key: ref[key] for key in ref if key != "project"},
                   status=status, evidence_role=role, verification=proof if valid else "UNKNOWN",
                   target_verification=proof if check == "PASS" else "UNKNOWN",
                   source_status=source, **extra)


def read(store, *, ident=None, revision=None, kind=None, limit=20, after=None, with_inventory=False, links=False, source=False):
    """Read typed claims and checked reference pins without copying plan prose."""
    # TODO: the code after this check must handle the missing value
    check_warning(ident is None or _reference(ident), "invalid roadmap identity")
    require(kind is None or kind in KINDS, "unknown roadmap record kind")
    require(type(limit) is int and limit > 0 and
            (revision is None or ident and type(revision) is int and revision > 0), "invalid roadmap page")
    require(not (links and source) and
            (not (links or source) or ident is not None and revision is not None),
            "roadmap source or links require a single exact revision")
    scope, binding, scope_digest = graph.owner_scope(store)
    manifest = graph.selection(store)
    if with_inventory:
        manifest = graph.compatible_pair(store, manifest, scope_digest)
    member = manifest["members"].get("roadmap")
    require(member is not None, "roadmap snapshot unavailable")
    state = store.snapshot() if links else None
    query = ["roadmap", ident, revision, kind, limit, with_inventory, links, source]
    snapshot = member["digest"] if not with_inventory else digest(manifest["members"])
    key = inventory._resume(store, after, binding, snapshot, query) if after else (0 if links or source else ["", 0])
    joined = graph.open_member(store, manifest, "inventory") if with_inventory else nullcontext()
    with graph.open_member(store, manifest, "roadmap") as roadmap, joined as inventory_db:
        roadmap.create_function("visible_path", 1, lambda path: graph.visible(scope, path), deterministic=True)
        rows = roadmap.execute("""SELECT * FROM roadmap_revisions AS r
                                 WHERE visible_path(source_path) AND (id,revision) > (?,?)
                                 AND (? IS NULL OR id=?) AND (? IS NULL OR revision=?)
                                 AND (? IS NULL OR kind=?)
                                 AND (? IS NOT NULL OR revision=(SELECT MAX(x.revision) FROM roadmap_revisions AS x
                                       WHERE x.id=r.id AND visible_path(x.source_path)))
                                 ORDER BY id,revision""",
                               (*(["", 0] if links or source else key), ident, ident, revision, revision, kind, kind, ident))
        output, used, presence = [], 0, None
        if source:
            output, has_more, next_key = _source_page(store, scope, rows.fetchone(), key)
        elif links:
            has_more, next_key = False, None
            if (row := rows.fetchone()) is not None:
                if key == 0:
                    presence = _symbol_presence(store, scope, roadmap, inventory_db, row)
                for index, item in enumerate(_links(store, scope, roadmap, inventory_db, row, state)):
                    if index < key:
                        continue
                    size = len(encode(item))
                    if len(output) >= limit or output and used + size > PAGE_BYTES:
                        has_more, next_key = True, index
                        break
                    output.append(item)
                    used += size
        else:
            has_more, next_key = _page_records(
                store, scope, roadmap, rows, limit, with_inventory, output)
    require(graph.owner_scope(store)[1] == binding, "roadmap access changed during the read")
    cursor, gap = None, {}
    if has_more:
        try:
            cursor = inventory._cursor(store, binding, snapshot, query, next_key)
        except (OSError, ValueError):
            gap = dict(limit_reason="cursor-unavailable",
                       recovery="Restore access to the project cursor store and restart the same scoped read.")
    require(graph.owner_scope(store)[1] == binding, "roadmap access changed during delivery")
    next_call = None
    if cursor:
        parameters = dict(id=ident, revision=revision, kind=kind, limit=limit, after=cursor,
                          with_inventory=with_inventory, links=links, source=source)
        next_call = dict(tool="eng_sk_project_roadmap",
                         arguments={name: value for name, value in parameters.items() if value is not None})
    return dict(status="INCOMPLETE" if gap else "FOUND", operation_version="1", capability_id="project-roadmap", encoding="json",
                snapshot=snapshot, has_more=has_more, after=cursor, next=next_call, **gap,
                selection_generation=manifest["generation"], scope_current=member["scope"] == scope_digest,
                policy_current=member["policy_revision"] == graph._publication_policy(store, scope),
                **{"source" if source else "links" if links else "records": output},
                **({"presence": presence} if presence is not None else {}),
                evidence_scope="roadmap and permitted pins" if with_inventory else "roadmap and permitted journal pins")


def _source_page(store, scope, row, offset):
    if row is None:
        return {"status": "UNAVAILABLE"}, False, None
    name, commit = row["source_path"], row["source_commit"]
    try:
        raw = _original(store, scope, name, commit)
    except (OSError, ValueError):
        raw = None
    if raw is None or digest(raw) != row["source_digest"]:
        return {"status": "UNAVAILABLE", "path": name, "digest": row["source_digest"]}, False, None
    excerpt = b"".join(raw.splitlines(keepends=True)[row["start_line"] - 1:row["end_line"]])
    stop = min(offset + PAGE_BYTES * 3 // 4 - 300, len(excerpt))
    return dict(status="EXACT", path=name, digest=row["source_digest"], git_revision=commit,
                start_line=row["start_line"], end_line=row["end_line"], offset=offset,
                total_bytes=len(excerpt), encoding="base64",
                data=base64.b64encode(excerpt[offset:stop]).decode("ascii")), stop < len(excerpt), stop


def _page_records(store, scope, roadmap, rows, limit, with_inventory, output):
    used, sources = 0, {}
    has_more = False
    for row in rows:
        if len(output) >= limit:
            has_more = True
            break
        item = dict(row)
        item["source"] = dict(path=item.pop("source_path"), digest=item.pop("source_digest"),
                              git_revision=item.pop("source_commit"), start_line=item.pop("start_line"),
                              end_line=item.pop("end_line"), status=source_status(store, scope, row, sources),
                              exact_status=source_status(store, scope, row, sources, exact=True))
        item["expand"] = {"tool": "eng_sk_project_roadmap", "arguments": {
            "id": item["id"], "revision": item["revision"], "links": True, "with_inventory": with_inventory}}
        item["open_source"] = {"tool": "eng_sk_project_roadmap", "arguments": {
            "id": item["id"], "revision": item["revision"], "source": True}}
        item["reference"] = dict(project=store.key, owner="roadmap", kind=item["kind"], id=item["id"],
                                 revision=str(item["revision"]), digest=item["digest"])
        item["verification"] = "UNKNOWN"
        latest = roadmap.execute("""SELECT revision,state FROM roadmap_revisions
                                  WHERE id=? AND visible_path(source_path) ORDER BY revision DESC LIMIT 1""",
                                 (item["id"],)).fetchone()
        item["direction"] = dict(current_revision=latest["revision"], current_state=latest["state"],
                                 status="CURRENT" if item["revision"] == latest["revision"] else "SUPERSEDED")
        used += len(encode(item))
        if output and used > PAGE_BYTES:
            has_more = True
            break
        output.append(item)
    next_key = [output[-1]["id"], output[-1]["revision"]] if has_more else None
    return has_more, next_key
