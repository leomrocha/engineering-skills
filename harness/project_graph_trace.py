"""Owner-aware traversal over a selected inventory and roadmap pair."""

import json
import re

from . import project_graph as graph, project_inventory as inventory, project_roadmap as roadmap
from .state import digest, encode, require

_REF_FIELDS = {"project", "owner", "kind", "id", "revision", "digest"}
_SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")


def _reference(project, owner, kind, ident, revision, sha256):
    return dict(project=project, owner=owner, kind=kind, id=ident, revision=str(revision), digest=sha256)


def _key(reference):
    return encode([reference[field] for field in ("owner", "kind", "id", "revision", "digest")]).decode()


def _from_key(project, key):
    return _reference(project, *json.loads(key))


def _journal_pins(store, scope):
    return {_key(item["reference"]): item for item in roadmap.journal_references(store, scope, store.snapshot())}


class _Pair:
    def __init__(self, store, scope, inventory_db, roadmap_db, journal):
        self.store = store
        self.scope = scope
        self.inventory = inventory_db
        self.roadmap = roadmap_db
        self.journal = journal
        self.inventory_proof = inventory.reference_reader(inventory_db, store, scope)
        self._nodes = {}
        self._plans = {}
        for db in (inventory_db, roadmap_db):
            inventory._filter(db, scope)
        roadmap_db.create_function("visible_inventory_endpoint", 1, self._visible_inventory)
        roadmap_db.create_function("visible_journal_endpoint", 4, self._visible_journal)

    def _visible_inventory(self, ident):
        path = self.inventory.execute("SELECT path FROM graph_records WHERE id=?", (ident,)).fetchone()
        return path is not None and graph.visible(self.scope, path[0])

    def _visible_journal(self, kind, ident, revision, pin):
        return _key(_reference(self.store.key, "journal", kind, ident, revision, pin)) in self.journal

    def resolve(self, key):
        node = self._nodes.get(key)
        if node is None:
            node = self._find(key)
            if node is None:
                return None
            self._nodes[key] = node
        return inventory._row_preview(node, "record")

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
                        source_sha256=row["source_digest"], source_revision=row["source_commit"], verification="UNKNOWN",
                        open_source=dict(tool="eng_sk_project_roadmap", arguments=dict(id=row["id"],
                                         revision=row["revision"], source=True)),
                        expand=dict(tool="eng_sk_project_roadmap", arguments=dict(id=row["id"],
                                    revision=row["revision"], links=True, with_inventory=True)))
        else:
            node = self.journal.get(key)
        return node if node and node["reference"] == reference else None

    def _source_status(self, node):
        location = node["location"]
        source = dict(source_path=location["path"], source_commit=node["source_revision"],
                      source_digest=node["source_sha256"], end_line=location["end_line"])
        return roadmap.source_status(self.store, self.scope, source, self._plans, exact=True)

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
        location = source["location"]
        source_ref = source["reference"]
        target_ref = target["reference"]
        target_status = "PASS"
        if owner == "inventory":
            target_status = roadmap.inventory_reference(self.inventory_proof, target_ref)
        elif owner == "roadmap" and self._source_status(target) not in {"CURRENT", "ARCHIVED"}:
            target_status = "UNKNOWN"
        elif owner == "journal" and kind == "runtime-result":
            target_status = roadmap.runtime_result(self.store, self.scope, self.store.snapshot(), target_ref)
            target = dict(target, runtime_result=target_status)
        if target_status == "HIDDEN" or source_status == "HIDDEN":
            return None
        exact = source_status in {"CURRENT", "ARCHIVED"} and target_status == "PASS"
        if not exact and not candidates:
            return None
        role, verification = roadmap.relationship_evidence(relation, target)
        plan_sha = source["source_sha256"]
        plan_ref = _reference(self.store.key, "roadmap", "source_file",
                              digest([self.store.key, "roadmap-source", location["path"]]), plan_sha, plan_sha)
        evidence = dict(source=plan_ref, location=location,
                        basis="explicit_binding" if exact else "inferred_resolution",
                        producer="roadmap-owner", producer_revision="1", visibility="project",
                        conditions=dict(source_status=source_status, role=role, target_status=target_status,
                                        verification=verification if exact else "UNKNOWN",
                                        target_verification=verification if target_status == "PASS" else "UNKNOWN"))
        if source["source_revision"] is not None:
            evidence["conditions"]["source_git_revision"] = source["source_revision"]
        body = dict(source=source_ref, target=target_ref, relation=relation, evidence=[evidence],
                    disposition="verified" if exact else "candidate")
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
                         AND (l.relation,l.target_owner,l.target_kind,l.target_id,l.target_revision)>(?,?,?,?,?)
                         AND CASE l.target_owner
                             WHEN 'journal' THEN visible_journal_endpoint(
                                 l.target_kind,l.target_id,l.target_revision,l.target_digest)
                             WHEN 'inventory' THEN visible_inventory_endpoint(l.target_id)
                             WHEN 'roadmap' THEN EXISTS (
                                 SELECT 1 FROM roadmap_revisions t
                                 WHERE t.id=l.target_id AND t.revision=l.target_revision
                                 AND visible_path(t.source_path))
                             ELSE 0 END
                         ORDER BY l.relation,l.target_owner,l.target_kind,l.target_id,l.target_revision LIMIT 1""",
                                        (ref["id"], ref["revision"], *(cursor or ["", "", "", "", ""])))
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
                body, visible = inventory._qualified_edge(self.inventory_proof, json.loads(row["body"]), candidates)
                target = body["target" if direction == "forward" else "source"] if (
                    body and body["disposition"] == "verified") else None
                return encode(["inventory", row["id"]]).decode(), body, _key(target) if target else None, visible
        for row in self._roadmap_neighbors(current, cursor if phase == "roadmap" else None, direction):
            result = self._relationship(row, current, direction, candidates)
            body, next_key = result if result else (None, None)
            fields = (("relation", "target_owner", "target_kind", "target_id", "target_revision") if direction == "forward"
                      else ("owner_id", "owner_revision", "relation"))
            cursor = [row[field] for field in fields]
            verified = body is not None and body["disposition"] == "verified"
            return encode(["roadmap", cursor]).decode(), body, next_key if verified else None, body is not None
        return None


def trace(store, *, root, direction="reverse", depth=4, limit=40, work=200,
          after=None, relations=(), candidates=False, nodes=None, examined=None, reply_bytes=inventory.REPLY_BYTES,
          milliseconds=2_000, path_targets=(), path_work=200, database_work=None):
    """Trace verified typed links across the inventory, roadmap and session journal."""
    require(type(root) is dict and root.keys() == _REF_FIELDS and root["project"] == store.key
            and all(type(value) is str and _SAFE.fullmatch(value) for value in root.values())
            and root["owner"] in ("inventory", "roadmap", "journal")
            and graph.HEX.fullmatch(root["digest"]), "invalid paired graph reference")
    filters = inventory._trace_limits(direction, depth, limit, work, relations)
    options = inventory._traversal_options(nodes, examined, reply_bytes, milliseconds, path_targets, path_work, database_work)
    scope, binding, declared = graph.owner_scope(store)
    manifest = graph.compatible_pair(store, graph.selection(store), declared)
    members = manifest["members"]
    journal = _journal_pins(store, scope)
    journal_revision = digest(journal)
    snapshot = digest([members, journal_revision])
    anchor = _key(root)
    query = ["paired-impact", anchor, direction, depth, filters, candidates, options["path_targets"]]
    partial = (inventory._resume(store, after, binding, snapshot, query) if after
               else dict(queue=[[anchor, 0, ""]], visited=[anchor], spent=0, anchor=anchor))
    with graph.open_member(store, manifest, "inventory") as items, graph.open_member(store, manifest, "roadmap") as roadmap:
        paired = _Pair(store, scope, items, roadmap, journal)
        inventory._check_source_pins(paired.inventory_proof, partial.get("source_pins", {}))
        for key in partial.get("roadmap_pins", ()):
            row = paired.resolve(key)
            require(row is not None and paired._source_status(paired._nodes[key]) in {"CURRENT", "ARCHIVED"},
                    "paired graph continuation source changed; restart this read")

        def resolve(key):
            row = paired.resolve(key)
            if row:
                ref = row["reference"]
                if ref["owner"] == "inventory" and paired.inventory_proof.reference(ref) != "PASS":
                    return None
                if ref["owner"] == "roadmap" and paired._source_status(paired._nodes[key]) not in {"CURRENT", "ARCHIVED"}:
                    return None
            return row

        require(paired.resolve(anchor) is not None, "paired graph start reference unavailable")
        with inventory.TraversalWork(database_work, milliseconds, measure_physical=False).observe(items, roadmap) as monitor:
            view, remaining = inventory._bounded_trace(
                partial, lambda key, cursor: paired.neighbors(key, cursor, direction, candidates),
                resolve, filters=filters, depth=depth, limit=limit, work=work, candidates=candidates,
                monitor=monitor, **options)
        view["coverage"]["roadmap_source_checks"] = len(paired._plans)
        if remaining:
            remaining["source_pins"] = paired.inventory_proof.current
            remaining["roadmap_pins"] = sorted(key for key, row in paired._nodes.items() if row is not None
                and row["reference"]["owner"] == "roadmap" and paired._source_status(row) in {"CURRENT", "ARCHIVED"})
    require(graph.owner_scope(store)[1] == binding and digest(_journal_pins(store, scope)) == journal_revision,
            "paired graph access or journal revision changed during delivery")
    reply = dict(view, status="FOUND", capability_id="project-graph-trace", operation_version="1",
                 encoding="json", snapshot=snapshot, selection_generation=manifest["generation"],
                 members={key: row["digest"] for key, row in members.items()}, direction=direction,
                 freshness="selected_pair_and_pinned_session_journal",
                 evidence_scope="exact typed roadmap relationships and inventory edges")
    if remaining:
        try:
            token = inventory._cursor(store, binding, snapshot, query, remaining)
            reply["coverage"]["cursor"] = inventory._cursor_details(store, token)
        except (OSError, ValueError):
            reply.update(status="INCOMPLETE", limit_reason="cursor-storage",
                         recovery="Restart the same scoped read when storage is available.")
        else:
            args = dict(root=root, direction=direction, depth=depth, limit=limit, work=work,
                        relations=filters, candidates=candidates, after=token,
                        **{key: value for key, value in options.items() if value is not None})
            reply["next"] = dict(tool="eng_sk_project_graph_trace", arguments=args)
    return reply
