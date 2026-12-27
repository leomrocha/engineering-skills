"""Owner-aware traversal over a selected inventory and roadmap pair."""

import json
import re

from . import project_graph as graph, project_inventory as inventory
from .state import digest, encode, require

_REF_FIELDS = {"project", "owner", "kind", "id", "revision", "digest"}
_SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")
_PLAN_LIMIT = 4 * 1024 * 1024


def _reference(project, owner, kind, ident, revision, sha256):
    return dict(project=project, owner=owner, kind=kind, id=ident, revision=str(revision), digest=sha256)


def _key(reference):
    return encode([reference[field] for field in ("owner", "kind", "id", "revision", "digest")]).decode()


def _from_key(project, key):
    return _reference(project, *json.loads(key))


def _journal_pins(store):
    state = store.snapshot()
    pins = {}
    goals = ((ident, row) for ident, revisions in state.get("goal_revisions", {}).items()
             for row in revisions.values())
    candidates = (
        ("goal", [*goals, *state.get("decision_goals", {}).items()]),
        ("decision", state.get("decision_events", {}).items()),
    )
    for kind, choices in candidates:
        for ident, row in choices:
            scoped = (row.get("actor") == store.actor and row.get("session") == store.session
                      and row.get("project", store.key if kind == "decision" else None) == store.key)
            revision = row.get("revision", row.get("sequence"))
            if scoped and revision is not None:
                ref = _reference(store.key, "journal", kind, ident, revision, digest(row))
                pins[_key(ref)] = dict(reference=ref, evidence_owner="journal", content="reference_only")
    return pins


class _Pair:
    def __init__(self, store, scope, inventory_db, roadmap_db, journal):
        self.store = store
        self.scope = scope
        self.inventory = inventory_db
        self.roadmap = roadmap_db
        self.journal = journal
        self._nodes = {}
        self._plans = {}
        for db in (inventory_db, roadmap_db):
            inventory._filter(db, scope)

    def resolve(self, key):
        if key not in self._nodes:
            self._nodes[key] = self._find(key)
        node = self._nodes[key]
        return inventory._row_preview(node, "record") if node else None

    def _find(self, key):
        reference = _from_key(self.store.key, key)
        owner, ident, revision = (reference[field] for field in ("owner", "id", "revision"))
        if owner == "inventory":
            rows = inventory._records(self.inventory, ident=ident, limit=1)
            node = json.loads(rows[0]["body"]) if rows else None
        elif owner == "roadmap":
            row = self.roadmap.execute("""SELECT * FROM roadmap_revisions
                                          WHERE id=? AND revision=? AND visible_path(source_path)""",
                                       (ident, revision)).fetchone()
            if row is None:
                return None
            node = dict(reference=_reference(self.store.key, owner, row["kind"], row["id"],
                                             row["revision"], row["digest"]),
                        title=row["label"], declaration=row["declaration"], state=row["state"],
                        location=dict(path=row["source_path"], start_line=row["start_line"],
                                      end_line=row["end_line"]),
                        source_sha256=row["source_digest"], verification="UNKNOWN",
                        expand=dict(tool="eng_sk_project_roadmap", arguments=dict(id=row["id"],
                                    revision=row["revision"], links=True, with_inventory=True)))
        else:
            node = self.journal.get(key)
        return node if node and node["reference"] == reference else None

    def _source_status(self, node):
        location = node["location"]
        path = location["path"]
        if path not in self._plans:
            try:
                raw = graph.source_bytes(self.store, self.scope, path, _PLAN_LIMIT)
            except (OSError, ValueError):
                raw = None
            self._plans[path] = digest(raw) if raw is not None else None
        sha256 = self._plans[path]
        return "CURRENT" if sha256 == node["source_sha256"] else "UNAVAILABLE" if sha256 is None else "STALE"

    def _relationship(self, row, current, direction, candidates):
        relation, owner, kind, ident, revision, sha256 = tuple(row)[2:8]
        if direction == "forward":
            source = current
            target_ref = _reference(self.store.key, owner, kind, ident, revision, sha256)
            target = self.resolve(_key(target_ref))
            next_key = _key(target_ref)
        else:
            source_ref = _reference(self.store.key, "roadmap", row["source_kind"], row["owner_id"],
                                    row["owner_revision"], row["source_pin"])
            source = self.resolve(_key(source_ref))
            target = current
            next_key = _key(source_ref)
        if not source or not target:
            # Missing and denied endpoints both withhold the link.
            return None
        source_status = self._source_status(source)
        if source_status != "CURRENT" and not candidates:
            return None
        location = source["location"]
        source_ref = source["reference"]
        target_ref = target["reference"]
        plan_sha = source["source_sha256"]
        plan_ref = _reference(self.store.key, "roadmap", "source_file",
                              digest([self.store.key, "roadmap-source", location["path"]]), plan_sha, plan_sha)
        evidence = dict(source=plan_ref, location=location,
                        basis="explicit_binding" if source_status == "CURRENT" else "inferred_resolution",
                        producer="roadmap-owner", producer_revision="1", visibility="project",
                        conditions=dict(source_status=source_status, role="owner_declaration"))
        body = dict(source=source_ref, target=target_ref, relation=relation, evidence=[evidence],
                    disposition="verified" if source_status == "CURRENT" else "candidate")
        edge_id = digest([source_ref, target_ref, relation])
        pin = digest(body)
        body["reference"] = _reference(self.store.key, "roadmap", "edge", edge_id, pin, pin)
        return body, next_key

    def _roadmap_neighbors(self, current, cursor, direction):
        ref = current["reference"]
        columns = """l.owner_id,l.owner_revision,l.relation,l.target_owner,l.target_kind,l.target_id,
                     l.target_revision,l.target_digest,r.kind AS source_kind,r.digest AS source_pin"""
        if direction == "forward":
            if ref["owner"] != "roadmap":
                return ()
            return self.roadmap.execute(f"""SELECT {columns} FROM roadmap_relationships l
                         JOIN roadmap_revisions r ON r.id=l.owner_id AND r.revision=l.owner_revision
                         WHERE l.owner_id=? AND l.owner_revision=?
                         AND (l.relation,l.target_owner,l.target_id,l.target_revision)>(?,?,?,?)
                         ORDER BY l.relation,l.target_owner,l.target_id,l.target_revision LIMIT 40""",
                                        (ref["id"], ref["revision"], *(cursor or ["", "", "", ""])))
        return self.roadmap.execute(f"""SELECT {columns} FROM roadmap_relationships l
                      JOIN roadmap_revisions r ON r.id=l.owner_id AND r.revision=l.owner_revision
                      WHERE l.target_owner=? AND l.target_kind=? AND l.target_id=?
                      AND l.target_revision=? AND l.target_digest=? AND visible_path(r.source_path)
                      AND (l.owner_id,l.owner_revision,l.relation)>(?,?,?)
                      ORDER BY l.owner_id,l.owner_revision,l.relation LIMIT 1""",
                                    (ref["owner"], ref["kind"], ref["id"], ref["revision"], ref["digest"],
                                     *(cursor or ["", 0, ""])))

    def neighbors(self, key, position, direction, candidates):
        current = self.resolve(key)
        if current is None:
            return None
        ref = current["reference"]
        phase, cursor = json.loads(position) if position else ("inventory", None)
        if ref["owner"] == "inventory" and phase == "inventory":
            row = inventory._neighbors(self.inventory, ref["id"], direction, cursor or "", candidate=candidates)
            if row:
                body = json.loads(row["body"])
                target = body["target" if direction == "forward" else "source"]
                return encode(["inventory", row["id"]]).decode(), body, _key(target) if target else None
        for row in self._roadmap_neighbors(current, cursor if phase == "roadmap" else None, direction):
            result = self._relationship(row, current, direction, candidates)
            if result or direction == "reverse":
                body, next_key = result if result else (None, None)
                fields = (("relation", "target_owner", "target_id", "target_revision") if direction == "forward"
                          else ("owner_id", "owner_revision", "relation"))
                cursor = [row[field] for field in fields]
                return encode(["roadmap", cursor]).decode(), body, next_key
        return None


def trace(store, *, root, direction="reverse", depth=4, limit=40, work=200,
          after=None, relations=(), candidates=False):
    """Trace verified typed links across the inventory, roadmap and session journal."""
    require(type(root) is dict and root.keys() == _REF_FIELDS and root["project"] == store.key
            and all(type(value) is str and _SAFE.fullmatch(value) for value in root.values())
            and root["owner"] in ("inventory", "roadmap", "journal")
            and graph.HEX.fullmatch(root["digest"]), "invalid paired graph reference")
    filters = inventory._trace_limits(direction, depth, limit, work, relations)
    scope, binding, declared = graph.owner_scope(store)
    manifest = graph.selection(store)
    members = graph.pair(store, manifest, declared)
    journal = _journal_pins(store)
    journal_revision = digest(journal)
    snapshot = digest([members, journal_revision])
    anchor = _key(root)
    query = ["paired-impact", anchor, direction, depth, filters, candidates]
    partial = (inventory._resume(store, after, binding, snapshot, query) if after
               else dict(queue=[[anchor, 0, ""]], visited=[anchor], spent=0))
    with graph.open_member(store, manifest, "inventory") as items, graph.open_member(store, manifest, "roadmap") as roadmap:
        paired = _Pair(store, scope, items, roadmap, journal)
        require(paired.resolve(anchor) is not None, "paired graph start reference unavailable")
        view, remaining = inventory._bounded_trace(
            partial, lambda key, cursor: paired.neighbors(key, cursor, direction, candidates),
            paired.resolve, filters=filters, depth=depth, limit=limit, work=work, candidates=candidates)
        view["coverage"]["roadmap_source_checks"] = len(paired._plans)
    require(graph.owner_scope(store)[1] == binding and digest(_journal_pins(store)) == journal_revision,
            "paired graph access or journal revision changed during delivery")
    reply = dict(view, status="FOUND", capability_id="project-graph-trace", operation_version="1",
                 encoding="json", snapshot=snapshot, selection_generation=manifest["generation"],
                 members={key: row["digest"] for key, row in members.items()}, direction=direction,
                 freshness="selected_pair_and_pinned_session_journal",
                 evidence_scope="exact typed roadmap relationships and inventory edges")
    if remaining:
        try:
            token = inventory._cursor(store, binding, snapshot, query, remaining)
        except (OSError, ValueError):
            reply.update(status="INCOMPLETE", limit_reason="cursor-unavailable")
        else:
            args = dict(root=root, direction=direction, depth=depth, limit=limit, work=work,
                        relations=filters, candidates=candidates, after=token)
            reply["next"] = dict(tool="eng_sk_project_graph_trace", arguments=args)
    return reply
