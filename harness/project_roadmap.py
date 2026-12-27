"""Owner-authorized roadmap assertions and the independently readable projection."""

import base64
from contextlib import closing, nullcontext
import json
from pathlib import Path
import re
import sqlite3
import subprocess

from . import project_graph as graph, project_inventory as inventory
from .state import digest, encode, require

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
    "implementation": {"inventory"},
    "verification": {"inventory", "journal"}, "observed_use": {"inventory", "journal"},
    "decision": {"journal"}, "progress": {"roadmap", "journal"},
}
RECORD_FIELDS = {"id", "revision", "kind", "declaration", "label", "state", "source", "links"}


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


def _records(store, scope, rows, prior):
    require(type(rows) is list and len(rows) <= 3000, "invalid roadmap assertions")
    records, sources = {}, {}
    for row in rows:
        require(type(row) is dict and row.keys() == RECORD_FIELDS
                and _reference(row["id"]) and type(row["revision"]) is int and row["revision"] > 0
                and row["revision"] <= 2**31 - 1 and row["kind"] in KINDS and row["declaration"] in CLASSES
                and row["state"] in STATES and type(row["label"]) is str and 0 < len(row["label"]) <= 160
                and all(c.isprintable() for c in row["label"]), "invalid typed roadmap assertion")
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
        require(type(row["links"]) is list and len(row["links"]) <= 40, "invalid roadmap relationships")
        for link in row["links"]:
            require(type(link) is dict and link.keys() == {"relation", "owner", "kind", "id", "revision", "digest"}
                    and link["relation"] in RELATIONS and link["owner"] in RELATIONS[link["relation"]]
                    and _reference(link["id"]) and _reference(link["kind"]) and _reference(link["revision"])
                    and type(link["digest"]) is str and graph.HEX.fullmatch(link["digest"]),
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
                require(target["declaration"] == "criterion", "acceptance link requires a declared criterion")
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
    require(type(payload) is dict and payload.keys() == {"version", "records"} and payload["version"] == 1,
            "unsupported roadmap assertion schema")
    before = graph.selection(store)
    update_id = digest(["roadmap", store.key, declared, policy_revision, assertion_digest])

    def prepare(path, previous):
        prior = {}
        if previous is not None:
            with graph.open_member(store, before, "roadmap") as db:
                prior = {(row["id"], row["revision"]): row["digest"] for row in
                         db.execute("SELECT id,revision,digest FROM roadmap_revisions")}
        records = _records(store, scope, payload["records"], prior)
        previous_member = before["members"].get("roadmap", {})
        if (previous is not None and previous_member.get("scope") == declared
                and previous_member.get("policy_revision") == policy_revision
                and prior == {key: pin for key, (_, pin) in records.items()}):
            return None
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            with db:
                for row, pin in records.values():
                    source = row["source"]
                    db.execute("INSERT OR IGNORE INTO roadmap_sources VALUES (?,?)", (source["path"], source["digest"]))
                    db.execute("INSERT INTO roadmap_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                        row["id"], row["revision"], row["kind"], row["declaration"], row["label"], row["state"],
                        source["path"], source["digest"], source.get("git_revision"), source["start_line"],
                        source["end_line"], pin))
                    db.executemany("INSERT INTO roadmap_relationships VALUES (?,?,?,?,?,?,?,?)", (
                        (row["id"], row["revision"], link["relation"], link["owner"], link["kind"],
                         link["id"], link["revision"], link["digest"]) for link in row["links"]))
        require(graph.owner_scope(store)[1] == binding, "roadmap scope changed during publication")
        return {"assertion_digest": assertion_digest, "records": len(records), "new_revisions": len(records) - len(prior)}

    return graph.publish(store, member="roadmap", expected=before, update_id=update_id, prepare=prepare)


def _links(store, scope, roadmap, inventory_db, row):
    output = []
    for value in roadmap.execute("""SELECT relation,target_owner,target_kind,target_id,target_revision,target_digest
                                   FROM roadmap_relationships WHERE owner_id=? AND owner_revision=?
                                   ORDER BY relation,target_owner,target_id,target_revision""", (row["id"], row["revision"])):
        relation, owner, kind, ident, revision, pin = value
        exact = None
        if owner == "roadmap":
            target = roadmap.execute("SELECT source_path,digest FROM roadmap_revisions WHERE id=? AND revision=?",
                                     (ident, int(revision))).fetchone()
            if target and graph.visible(scope, target["source_path"]):
                exact = target["digest"] == pin
        elif owner == "inventory" and inventory_db is not None:
            target = inventory_db.execute("SELECT path,kind,revision,digest FROM graph_records WHERE id=?",
                                          (ident,)).fetchone()
            if target and graph.visible(scope, target["path"]):
                exact = tuple(target)[1:] == (kind, revision, pin)
        elif owner == "journal" and kind in {"goal", "decision"}:
            state = store.snapshot()
            if kind == "decision":
                target = state.get("decision_events", {}).get(ident)
            else:
                target = state.get("decision_goals", {}).get(ident)
                if target is None or str(target.get("revision")) != revision:
                    target = state.get("goal_revisions", {}).get(ident, {}).get(revision)
            if (target is not None and target.get("actor") == store.actor
                    and target.get("session") == store.session
                    and target.get("project", store.key if kind == "decision" else None) == store.key):
                exact = str(target.get("revision", target.get("sequence"))) == revision and digest(target) == pin
        if exact is None:
            continue
        output.append(dict(relation=relation, owner=owner, kind=kind, id=ident, revision=revision, digest=pin,
                           status="PIN_MATCH" if exact else "PIN_STALE"))
    return output


def read(store, *, ident=None, revision=None, kind=None, limit=20, after=None, with_inventory=False, links=False, source=False):
    """Read typed claims and checked reference pins without copying plan prose."""
    require(ident is None or _reference(ident), "invalid roadmap identity")
    require(kind is None or kind in KINDS, "unknown roadmap record kind")
    require(type(limit) is int and 1 <= limit <= 40 and
            (revision is None or ident and type(revision) is int and revision > 0), "invalid roadmap page")
    require(not (links and source) and
            (not (links or source) or ident is not None and revision is not None),
            "roadmap source or links require a single exact revision")
    scope, binding, scope_digest = graph.owner_scope(store)
    manifest = graph.selection(store)
    member = manifest["members"].get("roadmap")
    require(member is not None and member["scope"] == scope_digest
            and member["policy_revision"] == graph._publication_policy(store, scope), "roadmap snapshot unavailable")
    if with_inventory:
        graph.pair(store, manifest, scope_digest)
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
                                 ORDER BY id,revision LIMIT ?""",
                               (*(["", 0] if links or source else key), ident, ident, revision, revision, kind, kind, ident, limit + 1)).fetchall()
        output, used = [], 0
        if source:
            output, has_more, next_key = _source_page(store, scope, rows, key)
        elif links and rows:
            values = _links(store, scope, roadmap, inventory_db, rows[0])
            for item in values[key:key + limit]:
                used += len(encode(item))
                if used > PAGE_BYTES:
                    break
                output.append(item)
            has_more = key + len(output) < len(values)
            next_key = key + len(output)
        elif links:
            has_more, next_key = False, None
        else:
            has_more, next_key = _page_records(
                store, scope, rows, limit, with_inventory, output)
    require(graph.owner_scope(store)[1] == binding, "roadmap access changed during the read")
    cursor = inventory._cursor(store, binding, snapshot, query, next_key) if has_more else None
    next_call = None
    if cursor:
        parameters = dict(id=ident, revision=revision, kind=kind, limit=limit, after=cursor,
                          with_inventory=with_inventory, links=links, source=source)
        next_call = dict(tool="eng_sk_project_roadmap",
                         arguments={name: value for name, value in parameters.items() if value is not None})
    return dict(status="FOUND", operation_version="1", capability_id="project-roadmap", encoding="json",
                snapshot=snapshot, has_more=has_more, after=cursor, next=next_call,
                **{"source" if source else "links" if links else "records": output},
                evidence_scope="roadmap and permitted pins" if with_inventory else "roadmap and permitted journal pins")


def _source_page(store, scope, rows, offset):
    if not rows:
        return {"status": "UNAVAILABLE"}, False, None
    row = rows[0]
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


def _page_records(store, scope, rows, limit, with_inventory, output):
    used, sources = 0, {}
    for row in rows[:limit]:
        item = dict(row)
        path = item.pop("source_path")
        expected = item.pop("source_digest")
        commit = item.pop("source_commit")
        if path not in sources:
            try:
                raw = graph.source_bytes(store, scope, path, SOURCE_LIMIT)
                sources[path] = digest(raw) if raw is not None else None
            except (OSError, ValueError):
                sources[path] = None
        actual = sources[path]
        item["source"] = dict(path=path, digest=expected, git_revision=commit, start_line=item.pop("start_line"),
                              end_line=item.pop("end_line"), status=(
                                  "UNAVAILABLE" if actual is None else "CURRENT" if actual == expected else "STALE"))
        item["expand"] = {"tool": "eng_sk_project_roadmap", "arguments": {
            "id": item["id"], "revision": item["revision"], "links": True, "with_inventory": with_inventory}}
        item["open_source"] = {"tool": "eng_sk_project_roadmap", "arguments": {
            "id": item["id"], "revision": item["revision"], "source": True}}
        item["reference"] = dict(project=store.key, owner="roadmap", kind=item["kind"], id=item["id"],
                                 revision=str(item["revision"]), digest=item["digest"])
        item["verification"] = "UNKNOWN"
        used += len(encode(item))
        if used > PAGE_BYTES:
            break
        output.append(item)
    has_more = len(rows) > len(output)
    next_key = [output[-1]["id"], output[-1]["revision"]] if has_more else None
    return has_more, next_key
