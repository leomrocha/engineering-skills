"""Scoped source reconciliation and inventory graph reads."""

import ast
import base64
import fcntl
from collections import Counter, deque
from contextlib import closing, contextmanager
import json
from importlib.util import resolve_name
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import time

from kb import project_extract

from . import components, project_graph as graph, software_inventory as software
from .state import digest, encode, private, project_binding, require, save

SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "project-inventory.sql"
NATIVE_VERSION = "1"
SOURCE_MAX = 1_048_576
PAGE_MAX = 200
REPLY_BYTES = 65_536
INLINE_BYTES = 12_288
CURSOR_TTL = 900
CURSOR_BYTES = 2_097_152
CURSOR_TOTAL_BYTES = 33_554_432
_AUTO_TICKET = "ENGINEERING_SKILLS_INVENTORY_REFRESH"
_WORKER = "harness/project_inventory_worker.py"
_HANDLE = re.compile(r"[0-9a-f]{48}")
_REVISION = re.compile(r"[0-9a-f]{40}")


def _time_left(until):
    if until is None:
        return 15
    remaining = until - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("automatic graph refresh deadline elapsed")
    return remaining


def _budgeted(items, until):
    for item in items:
        if until is not None:
            _time_left(until)
        yield item


def _paths(store, scope, until=None):
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "ls-files", "-z", "--cached"],
                            cwd=store.project, check=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=min(15, _time_left(until)))
    return sorted({name for name in os.fsdecode(result.stdout).split("\0") if graph.visible(scope, name)})


def _sources(store, scope, *, names=None, until=None):
    files, bodies = {}, {}
    paths = _paths(store, scope, until) if names is None else names
    for name in _budgeted(paths, until):
        try:
            raw = graph.source_bytes(store, scope, name, SOURCE_MAX)
        except (OSError, ValueError):
            files[name] = dict(status="unreadable", digest=None)
            continue
        if raw is None:
            files[name] = dict(status="oversized", digest=None)
            continue
        files[name] = dict(status="metadata_only", digest=digest(raw))
        if Path(name).suffix.lower() in project_extract.FAMILY:
            bodies[name] = raw
    return files, bodies


def _reference(store, kind, ident, revision, sha256):
    return dict(project=store.key, owner="inventory", kind=kind, id=ident, revision=revision, digest=sha256)


class _Inventory:
    def __init__(self, store, scope, files):
        self.store = store
        self.scope = scope
        self.files = files
        self.records = {}
        self.edges = {}
        self.sources = {}

    def record(self, name, kind, key, body):
        ident = (self.scope.get("identities", {}).get(name)
                 if kind == "source_file" else None) or digest([self.store.key, kind, key])
        source_hash = self.files[name]["digest"]
        sha = source_hash if kind == "source_file" else None
        if kind != "source_file":
            body = dict(body, source_sha256=source_hash)
        revision = digest(body)
        ref = _reference(self.store, kind, ident, revision, sha or revision)
        previous = self.records.get(ident)
        require(previous is None or previous[0] == name, "owner-issued project identity is ambiguous")
        self.records[ident] = (name, ref, body)
        return ref

    def edge(self, name, source, target, relation, basis, producer, rev, line, *,
             detail=None, disposition=None, location=None):
        target_id = target["id"] if target else None
        identity = digest([source["id"], target_id, relation, producer, line, detail])
        if location is None:
            location = dict(path=name)
            if isinstance(line, int) and line > 0:
                location.update(start_line=line, end_line=line)
        evidence = dict(source=self.sources[name], basis=basis, producer=producer,
                        producer_revision=rev, location=location, visibility="project")
        view = dict(source=source, target=target, relation=relation, evidence=[evidence],
                    disposition=disposition or ("candidate" if target else "unresolved"))
        if detail is not None:
            # Heuristic labels and scores remain separate from evidence.
            evidence["conditions"] = {"producer_metadata": detail}
        revision = digest(view)
        view["reference"] = _reference(self.store, "edge", identity, revision, revision)
        self.edges[identity] = (name, source["id"], target_id, relation, view["disposition"], view)

    def seed(self):
        for name, row in self.files.items():
            ref = self.record(name, "source_file", name,
                              dict(path=name, status=row["status"], source_sha256=row["digest"],
                                   title=name, extractor=row.get("extractor"), gap=row.get("gap"),
                                   parser_revision=row.get("parser_revision")))
            self.sources[name] = ref


def _trees(files, bodies, until=None):
    trees = {}
    for name, raw in _budgeted(bodies.items(), until):
        if not name.endswith(".py"):
            continue
        try:
            trees[name] = ast.parse(raw)
        except (SyntaxError, ValueError, UnicodeError):
            files[name].update(status="partial", extractor="native-python", gap="Python source could not be parsed")
        else:
            files[name].update(status="parsed", extractor="native-python")
    for name, row in files.items():
        if row["status"] == "metadata_only":
            row["gap"] = "no content extractor in this inventory version"
    return trees


def _alias_calls(name, tree, modules):
    """Recognize unshadowed, unconditional module import bindings."""
    imports = {}
    package = software._module(name)
    if not name.endswith("/__init__.py"):
        package = package.rpartition(".")[0]
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            try:
                parent = resolve_name("." * node.level + (node.module or ""), package) if node.level else node.module
            except (ValueError, ImportError):
                continue
            for alias in node.names:
                target = f"{parent}.{alias.name}"
                if target in modules:
                    imports[alias.asname or alias.name] = (target, alias)
    shadowed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            shadowed.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            shadowed.add(node.id)
        elif (isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del))
              and isinstance(node.value, ast.Name)):
            shadowed.add(node.value.id)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            shadowed.update(node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            shadowed.add(node.name)
        elif isinstance(node, ast.alias):
            key = node.asname or node.name.partition(".")[0]
            if key in imports and imports[key][1] is not node:
                shadowed.add(key)
    found = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)):
            continue
        key = node.func.value.id
        if key in imports:
            module = imports[key][0]
            found[(node.lineno, f"{module}.{node.func.attr}")] = key not in shadowed
    return found


def _parsed(files, bodies, measurements, previous, until=None):
    reused = 0
    for name, raw in _budgeted(bodies.items(), until):
        row = files[name]
        try:
            pin, cached = previous.get(name, (None, None))
            if pin == row["digest"]:
                result = json.loads(cached)
                reused += 1
            else:
                result = project_extract.extract(name, raw)
        except (RecursionError, RuntimeError, OverflowError):
            files[name].update(status="partial", gap="structured extraction failed within this source")
            continue
        measurements[name] = result
        if not name.endswith(".py") or row["status"] == "metadata_only":
            row.update(status={"complete": "parsed"}.get(result["status"], result["status"]),
                       extractor=result["parser"], gap=result["gaps"][0]["reason"] if result["gaps"] else None)
        row["parser_revision"] = result["parser_version"]
    return reused


def _structured(inventory, parsed, until=None):
    for name, extraction in _budgeted(parsed.items(), until):
        source = inventory.sources[name]
        parser = extraction["parser"]
        version = str(extraction["parser_version"])
        for row in extraction["records"]:
            location = row["location"]
            ref = inventory.record(name, "parsed_declaration", [source["id"], parser, row["key"], location.get("start_byte")],
                                   dict(path=name, title=row["key"], declaration=row,
                                        producer=parser, producer_revision=version))
            inventory.edge(name, source, ref, "declares", "parsed_structure",
                           "structured-extraction", version, location.get("start_line"),
                           location=location, disposition="verified")
        for number, row in enumerate(extraction["gaps"]):
            location = row["location"]
            inventory.record(name, "extraction_gap", [source["id"], parser, number],
                             dict(path=name, title=row["reason"], gap=row, producer=parser, producer_revision=version))
        for row in extraction["links"]:
            if not graph.visible(inventory.scope, row["target"]):
                continue
            target = inventory.sources.get(row["target"])
            location = row["location"]
            inventory.edge(name, source, target, row["relation"],
                           "parsed_structure" if target else "unresolved", "structured-extraction",
                           version, location.get("start_line"), location=location,
                           detail={key: row.get(key) for key in ("role", "fragment", "target")},
                           disposition="verified" if target else "unresolved")

def _native(inventory, trees, until=None):
    by_module = {software._module(name): name for name in trees}
    symbols, refs = {}, {}
    for name, tree in _budgeted(trees.items(), until):
        local = software._symbols(software._module(name), tree, name)
        symbols.update(local)
        for key, row in local.items():
            # The source record identity survives an owner-confirmed rename.
            source_id = inventory.sources[name]["id"]
            leaf = key.removeprefix(software._module(name) + ".")
            refs[key] = inventory.record(name, "code_symbol", [source_id, leaf, "native-python"],
                                         dict(title=key, path=name, line=row["line"], producer="native-python"))
            inventory.edge(name, inventory.sources[name], refs[key], "defines", "parsed_structure",
                           "native-python", NATIVE_VERSION, row["line"], disposition="verified")
    for name, tree in _budgeted(trees.items(), until):
        reader = software._Reader(name, set(by_module), symbols)
        reader.visit(tree)
        selected_calls = _alias_calls(name, tree, by_module)
        for row in reader.edges:
            kind = row["relation"]
            owner = refs.get(row["source"], inventory.sources[name])
            module_name = by_module.get(row["target"])
            target = refs.get(row["target"]) or inventory.sources.get(module_name)
            if target:
                static_import = kind == "import"
                grounded = selected_calls.get((row["line"], row["target"]))
                if not static_import and grounded is False:
                    inventory.edge(name, owner, None, "reference", "unresolved", "native-python",
                                   NATIVE_VERSION, row["line"], detail=dict(reason="module alias may be shadowed"))
                    continue
                checked = static_import or grounded is True
                inventory.edge(name, owner, target, "imports" if static_import else "calls",
                               "explicit_binding" if checked else "inferred_resolution",
                               "native-python", NATIVE_VERSION, row["line"],
                               disposition="verified" if checked else "candidate")
        for row in reader.unknown:
            inventory.edge(name, refs.get(row["source"], inventory.sources[name]), None, "reference",
                           "unresolved", "native-python", NATIVE_VERSION, row["line"],
                           detail=dict(reason=row["relation"]))


def _check_bootstrap(config, store):
    fields = {"path", "digest", "source_revision", "producer_revision", "schema_version",
              "build_version", "extraction_version", "excluded_prefixes"}
    require(type(config) is dict and config.keys() == fields, "invalid SpannerCG build binding")
    path = Path(config["path"])
    require(path.is_absolute() and graph.HEX.fullmatch(config["digest"])
            and _REVISION.fullmatch(config["source_revision"]) and _REVISION.fullmatch(config["producer_revision"])
            and type(config["schema_version"]) is int and type(config["excluded_prefixes"]) is list,
            "invalid SpannerCG build binding")
    for prefix in config["excluded_prefixes"]:
        graph.relative(prefix)
    require(subprocess.run(["git", "cat-file", "-e", config["source_revision"] + "^{commit}"],
                           cwd=store.project, check=False, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15).returncode == 0, "SpannerCG source revision unavailable")
    return path


@contextmanager
def _bootstrap(store, scope):
    config = scope.get("bootstrap")
    if config is None:
        yield None, {"status": "unavailable", "reason": "no approved SpannerCG binding"}
        return
    try:
        path = _check_bootstrap(config, store)
        graph._direct_directory(path.parent)
        with graph.file(path) as stream:
            observed = os.fstat(stream.fileno())
            require(not any(path.with_name(path.name + side).exists() for side in ("-wal", "-journal")),
                    "SpannerCG snapshot has mutable sidecars")
            require(graph._file_digest(path) == config["digest"], "SpannerCG snapshot digest mismatch")
            db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
            try:
                current = path.stat()
                require((observed.st_dev, observed.st_ino, observed.st_size, observed.st_mtime_ns)
                        == (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns),
                        "SpannerCG snapshot changed during admission")
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema = OFF")
                pins = dict(db.execute("SELECT key,value FROM project_metadata"))
                require(db.execute("PRAGMA user_version").fetchone()[0] == config["schema_version"]
                        and pins.get("index_state") == "complete"
                        and pins.get("indexed_with_version") == config["build_version"]
                        and pins.get("indexed_with_extraction_version") == config["extraction_version"],
                        "SpannerCG snapshot schema or producer binding mismatch")
                for table, columns in (
                    ("files", "path,content_hash,language,size,errors"),
                    ("nodes", "id,kind,name,qualified_name,file_path,start_line,end_line"),
                    ("edges", "id,source,target,kind,metadata,line"),
                    ("unresolved_refs", "id,from_node_id,reference_name,reference_kind,line,status,file_path"),
                ):
                    db.execute(f"SELECT {columns} FROM {table} LIMIT 0")
            except BaseException:
                db.close()
                raise
    except (OSError, ValueError, sqlite3.Error, TypeError):
        yield None, {"status": "unavailable", "reason": "SpannerCG binding or snapshot checks failed"}
        return
    with closing(db):
        yield db, dict(status="admitted", source_revision=config["source_revision"],
                       producer_revision=config["producer_revision"], snapshot_digest=config["digest"],
                       size_limit=SOURCE_MAX)


def _import_spanner(inventory, db, info, until=None):
    selected = set()
    states = Counter()
    excluded = inventory.scope["bootstrap"]["excluded_prefixes"]
    for row in _budgeted(db.execute("SELECT path,content_hash,language,size,errors FROM files ORDER BY path"), until):
        name = row["path"]
        if name not in inventory.files or any(graph._contains(prefix, name) for prefix in excluded):
            continue
        if inventory.files[name]["digest"] != row["content_hash"]:
            states["changed_or_unreadable"] += 1
        elif row["errors"] not in (None, "[]"):
            states["producer_error"] += 1
        else:
            selected.add(name)
            states["matched"] += 1
    db.create_function("selected_path", 1, selected.__contains__, deterministic=True)
    symbols = {}
    for row in _budgeted(db.execute("""SELECT id,kind,name,qualified_name,file_path,start_line,end_line FROM nodes
                             WHERE selected_path(file_path) ORDER BY id"""), until):
        name = row["file_path"]
        if row["kind"] == "file":
            symbols[row["id"]] = (name, inventory.sources[name])
            continue
        fields = dict(path=name, title=row["qualified_name"], symbol_kind=row["kind"],
                      line=row["start_line"], end_line=row["end_line"], producer="spannercg")
        ref = inventory.record(name, "code_symbol",
                               [inventory.sources[name]["id"], row["id"], "spannercg"], fields)
        symbols[row["id"]] = (name, ref)
        inventory.edge(name, inventory.sources[name], ref, "defines", "parsed_structure", "spannercg",
                       info["producer_revision"], row["start_line"], disposition="verified")
    rev = info["producer_revision"]
    for row in _budgeted(db.execute("""SELECT e.id,e.source,e.target,e.kind,e.metadata,e.line
                             FROM edges e JOIN nodes s ON s.id=e.source JOIN nodes t ON t.id=e.target
                             WHERE selected_path(s.file_path) AND selected_path(t.file_path) ORDER BY e.id"""), until):
        name, source = symbols[row["source"]]
        _, target = symbols[row["target"]]
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        detail = {key: meta[key] for key in ("resolvedBy", "confidence", "refName") if key in meta}
        detail.update(external_edge_id=row["id"], source_revision=info["source_revision"])
        relation = row["kind"] if re.fullmatch(r"[a-z][a-z0-9_-]*", row["kind"]) else "external_reference"
        inventory.edge(name, source, target, relation, "inferred_resolution", "spannercg",
                       rev, row["line"], detail=detail)
    for row in _budgeted(db.execute("""SELECT id,from_node_id,reference_name,reference_kind,line,status,file_path FROM unresolved_refs
                             WHERE selected_path(file_path) ORDER BY id"""), until):
        if row["from_node_id"] not in symbols:
            continue
        name, source = symbols[row["from_node_id"]]
        inventory.edge(name, source, None, "reference", "unresolved", "spannercg", rev, row["line"],
                       detail=dict(reference_name=row["reference_name"], reference_kind=row["reference_kind"],
                                   attempt=row["status"], external_reference_id=row["id"]))
    return dict(states)


def _read_previous(path, destination):
    if path:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as previous:
            previous.backup(destination)
        destination.execute("DROP TABLE graph_snapshot")
    else:
        destination.executescript(SCHEMA.read_text())


def _sync(db, records, edges, scope, until=None):
    old_records = {ident: (path, revision) for ident, path, revision in
                   db.execute("SELECT id,path,revision FROM graph_records")}
    old_edges = {ident: (name, source, target, body) for ident, name, source, target, body in
                 db.execute("SELECT id,path,source,target,body FROM graph_edges")}
    writes = 0
    before_edges = old_edges.keys() - edges.keys()
    db.executemany("DELETE FROM graph_edges WHERE id=?", ((key,) for key in sorted(before_edges)))
    for ident, (name, ref, body) in _budgeted(records.items(), until):
        if old_records.get(ident) == (name, ref["revision"]):
            continue
        db.execute("""INSERT INTO graph_records VALUES (?, ?, ?, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET path=excluded.path,kind=excluded.kind,
                      revision=excluded.revision,digest=excluded.digest,body=excluded.body""",
                   (ident, name, ref["kind"], ref["revision"], ref["digest"], encode(dict(reference=ref, **body))))
        writes += 1
    for ident, (name, source, target, relation, disposition, view) in _budgeted(edges.items(), until):
        raw = encode(view)
        if old_edges.get(ident) == (name, source, target, raw):
            continue
        db.execute("""INSERT INTO graph_edges VALUES (?, ?, ?, ?, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET source=excluded.source,target=excluded.target,
                      relation=excluded.relation,disposition=excluded.disposition,path=excluded.path,body=excluded.body""",
                   (ident, source, target, relation, disposition, name, raw))
        writes += 1
    before_records = old_records.keys() - records.keys()
    db.executemany("DELETE FROM graph_records WHERE id=?", ((key,) for key in sorted(before_records)))
    removed = sum(graph.visible(scope, old_records[key][0]) for key in before_records)
    for key in before_edges:
        name, source, target, _ = old_edges[key]
        if all(graph.visible(scope, path) for path in
               (name, old_records[source][0], *([old_records[target][0]] if target else []))):
            removed += 1
    return writes + removed


def refresh(store, update_id, *, until=None, names=None, admit=None):
    """Reconcile the authorized tracked-source inventory and publish atomically."""
    scope, binding, _ = graph.owner_scope(store)
    before = graph.selection(store)
    started = time.monotonic()

    def prepare(path, previous):
        require(graph.owner_scope(store)[1] == binding, "inventory scope changed before refresh")
        files, bodies = _sources(store, scope, names=names, until=until)
        with _bootstrap(store, scope) as (external, bootstrap):
            _time_left(until)
            parser_pin = digest([digest(Path(project_extract.__file__).read_bytes()), project_extract.PRODUCER_VERSION])
            cached = {}
            input_pin = [scope, graph._publication_policy(store, scope), NATIVE_VERSION,
                         parser_pin, digest(SCHEMA.read_bytes())]
            identity = digest([files, bootstrap, input_pin])
            if previous:
                with closing(sqlite3.connect(previous.as_uri() + "?mode=ro&immutable=1", uri=True)) as prior:
                    earlier = prior.execute("SELECT value FROM inventory_metadata WHERE key='input'").fetchone()
                    if earlier == (identity,):
                        return None
                    cached = {name: (source_hash, body) for name, source_hash, body in prior.execute(
                        "SELECT path,digest,body FROM inventory_extractions WHERE producer_pin=?", (parser_pin,))
                              if name in bodies and files[name]["digest"] == source_hash}
            trees = _trees(files, bodies, until)
            parsed = {}
            reused = _parsed(files, bodies, parsed, cached, until)
            inventory = _Inventory(store, scope, files)
            inventory.seed()
            _native(inventory, trees, until)
            _structured(inventory, parsed, until)
            if external:
                indexed = _Inventory(store, scope, files)
                indexed.sources.update(inventory.sources)
                try:
                    bootstrap["coverage"] = _import_spanner(indexed, external, bootstrap, until)
                except (sqlite3.Error, ValueError, TypeError, KeyError):
                    bootstrap = {"status": "unavailable", "reason": "SpannerCG records incompatible with inventory"}
                    identity = digest([files, bootstrap, input_pin])
                else:
                    inventory.records.update(indexed.records)
                    inventory.edges.update(indexed.edges)
        details = dict(source_count=len(files), source_reads=sum(row["digest"] is not None for row in files.values()),
                       records=len(inventory.records), edges=len(inventory.edges),
                       reused_structured_extractions=reused,
                       bootstrap=bootstrap, refresh_ms=int((time.monotonic() - started) * 1000))
        with closing(sqlite3.connect(path)) as db:
            _read_previous(previous, db)
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                details["record_and_edge_changes"] = _sync(db, inventory.records, inventory.edges, scope, until)
                updates = [(name, files[name]["digest"], parser_pin, encode(body))
                           for name, body in parsed.items() if name not in cached]
                obsolete = [(name,) for name, in db.execute("SELECT path FROM inventory_extractions")
                            if name not in parsed]
                db.executemany("DELETE FROM inventory_extractions WHERE path=?", obsolete)
                db.executemany("INSERT OR REPLACE INTO inventory_extractions VALUES (?, ?, ?, ?)", updates)
                db.executemany("INSERT OR REPLACE INTO inventory_metadata VALUES (?,?)",
                               [("input", identity), ("producer", encode(bootstrap))])
        require(graph.owner_scope(store)[1] == binding, "inventory scope changed during refresh")
        return details

    return graph.publish(store, member="inventory", expected=before, update_id=update_id,
                         prepare=prepare, admit=admit, nonblocking=until is not None)


def _automatic_policy(store):
    scope, binding, declared = graph.owner_scope(store)
    rules = scope.get("auto_refresh")
    if rules is None:
        return None
    require(type(rules) is dict and rules.keys() == {"reconcile_seconds", "budget_seconds"}
            and type(rules["reconcile_seconds"]) is int and rules["reconcile_seconds"] > 0
            and type(rules["budget_seconds"]) is int and 1 <= rules["budget_seconds"] <= 30,
            "invalid automatic inventory refresh policy")
    require(components.effective(store, store.snapshot(), "hook", components.HOOK),
            "automatic inventory refresh requires the current prompt hook")
    return scope, rules, binding, declared


def _source_probe(store, scope, until):
    paths = _paths(store, scope, until)
    stamps = [(name, graph.source_stamp(store, scope, name)) for name in _budgeted(paths, until)]
    return paths, digest(stamps)


def _automatic_attempt(store, admission, path, *, until=None):
    scope, rules, binding, declared = admission
    until = until if until is not None else time.monotonic() + rules["budget_seconds"]
    policy_pin = graph._publication_policy(store, scope)
    def admit():
        _time_left(until)
        current = _automatic_policy(store)
        require(current is not None and current[2] == binding, "automatic inventory permission changed")

    names, signal = _source_probe(store, scope, until)
    try:
        state = graph._json(path)
        require(state.get("version") == 1, "unsupported automatic inventory receipt")
    except FileNotFoundError:
        state = {"version": 1}
    selected = graph.selection(store)
    selected_inventory = selected["members"].get("inventory", {})
    attempt = state.get("pending")
    staged = selected["updates"].get(attempt["id"]) if attempt else None
    if (attempt and staged and staged["member"] == "inventory"
            and staged["scope"] == declared and staged["policy_revision"] == policy_pin):
        admit()
        state = dict(version=1, fingerprint=attempt["signal"], checked_at=attempt["started_at"],
                     scope=declared, policy=policy_pin, receipt=staged["digest"], status="RECOVERED",
                     trigger=attempt["trigger"])
        save(path, encode(state))
        attempt = None
    if (attempt is None and state.get("scope") == declared and state.get("policy") == policy_pin
            and state.get("fingerprint") == signal and selected_inventory.get("digest") == state.get("receipt")
            and state.get("checked_at", 0) <= time.time() < state.get("checked_at", 0) + rules["reconcile_seconds"]):
        return "RECOVERED" if staged else "NO_EVENT"

    if (not attempt or attempt["signal"] != signal or attempt["scope"] != declared
            or attempt["policy"] != policy_pin or staged is not None):
        cause = "source-stamp-change" if state.get("fingerprint") not in (None, signal) else "scheduled-reconciliation"
        started = time.time()
        update_id = digest(["automatic-inventory", store.key, declared, policy_pin,
                            selected_inventory.get("digest"), signal, time.time_ns()])
        attempt = dict(id=update_id, signal=signal, scope=declared, policy=policy_pin,
                       started_at=started, trigger=cause)
        state["pending"] = attempt

    admit()
    save(path, encode(state))

    def publish_admission():
        admit()
        require(_source_probe(store, scope, until)[1] == attempt["signal"],
                "source change interrupted automatic inventory refresh")

    receipt = refresh(store, attempt["id"], until=until, names=names, admit=publish_admission)
    admit()
    completed = dict(version=1, fingerprint=signal, checked_at=attempt["started_at"], scope=declared,
                     policy=policy_pin, receipt=receipt["digest"], status=receipt["status"],
                     trigger=attempt["trigger"])
    save(path, encode(completed))
    return completed["status"]


def _automatic_worker(store):
    package = Path(__file__).resolve().parents[1]
    worker = package / _WORKER
    require(worker.is_file() and worker.resolve() == worker, "inventory worker unavailable")
    binding = project_binding(store.project)
    if binding is None:
        return worker, {}
    document = json.loads(binding.read_bytes())
    relative = Path(document["runtime_path"])
    require(not relative.is_absolute() and ".." not in relative.parts, "invalid inventory worker runtime path")
    runtime = (binding.parent.parent / relative).resolve(strict=True)
    require(package == runtime and binding.parent.parent == store.project and runtime.is_relative_to(store.project)
            and document["code_binding_version"] == 1 and document["scope"] == "project",
            "hook and inventory worker require the same bound project runtime")
    pins = document["code_sha256"]
    for name in (_WORKER, "harness/project_inventory.py", "harness/project_graph.py"):
        path = runtime / name
        require(path.resolve() == path and digest(path.read_bytes()) == pins.get(name),
                "inventory worker differs from the verified project runtime")
    return worker, {"ENGINEERING_SKILLS_BINDING": str(binding), "ENGINEERING_SKILLS_RUNTIME": str(runtime)}


@contextmanager
def _automatic_lease(store):
    directory = graph.root(store, create=True)
    fd = os.open(directory / "automatic-refresh.lock",
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as stream:
        graph._owned(os.fstat(stream.fileno()))
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory, stream.fileno()


def _run_automatic_refresh(store, *, ticket=None, fd=None):
    """Run one owner-authorized check while holding the automatic refresh lease."""
    try:
        admission = _automatic_policy(store)
        if admission is None:
            return "DISABLED"
        if ticket is None:
            with _automatic_lease(store) as (directory, _):
                return _automatic_attempt(store, admission, directory / "automatic-refresh.json")
        directory = graph.root(store)
        require(ticket["actor"] == store.actor and ticket["project"] == store.key
                and ticket["session"] == store.session and ticket["permission"] == admission[2],
                "inventory worker context changed")
        lease = os.fstat(fd)
        current = (directory / "automatic-refresh.lock").lstat()
        graph._owned(lease)
        require((lease.st_dev, lease.st_ino) == (current.st_dev, current.st_ino), "invalid inventory worker lease")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _automatic_attempt(store, admission, directory / "automatic-refresh.json", until=ticket["deadline"])
    except BlockingIOError:
        return "BUSY"
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
        return "DEFERRED"


def refresh_from_prompt_hook(store):
    """Launch a bounded local owner-authorized check and return without waiting."""
    try:
        admission = _automatic_policy(store)
        if admission is None:
            return "DISABLED"
        worker, runtime = _automatic_worker(store)
        with _automatic_lease(store) as (_, fd):
            ticket = dict(actor=store.actor, project=store.key, session=store.session, permission=admission[2],
                          deadline=time.monotonic() + admission[1]["budget_seconds"])
            environment = dict(runtime, XDG_STATE_HOME=str(store.base.parent.parent),
                               PATH=os.environ.get("PATH", os.defpath), **{_AUTO_TICKET: encode(ticket).decode()})
            subprocess.Popen([sys.executable, "-I", "-B", str(worker), str(fd)], cwd=store.project,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True, pass_fds=(fd,), env=environment)
        return "QUEUED"
    except BlockingIOError:
        return "BUSY"
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
        return "DEFERRED"


def _cursor(store, binding, snapshot, query, payload):
    token = secrets.token_hex(24)
    row = encode(dict(binding=binding, snapshot=snapshot, query=query,
                      expires=int(time.time()) + CURSOR_TTL, payload=payload))
    require(len(row) <= CURSOR_BYTES, "project graph continuation exceeds storage budget")
    with graph._locked(store):
        directory = private(graph.root(store) / "cursors")
        used = 0
        cutoff = time.time() - CURSOR_TTL
        for path in directory.iterdir():
            if path.suffix != ".json" or not _HANDLE.fullmatch(path.stem):
                continue
            info = path.lstat()
            if not (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and info.st_nlink == 1 and not info.st_mode & 0o077):
                continue
            if info.st_mtime <= cutoff:
                path.unlink()
            else:
                used += info.st_size
        require(used + len(row) <= CURSOR_TOTAL_BYTES, "project graph continuation store is full")
        save(directory / (token + ".json"), row)
    return token


def _resume(store, token, binding, snapshot, query):
    require(type(token) is str and _HANDLE.fullmatch(token), "invalid project graph continuation")
    row = graph._json(graph.root(store) / "cursors" / (token + ".json"))
    require(row["expires"] > time.time() and row["binding"] == binding
            and row["snapshot"] == snapshot and row["query"] == query,
            "project graph continuation expired or scope changed; restart this read")
    return row["payload"]


def _filter(db, scope):
    db.create_function("visible_path", 1, lambda path: graph.visible(scope, path), deterministic=True)


def _records(db, *, kind=None, path=None, ident=None, after="", limit=PAGE_MAX + 1):
    return db.execute("""SELECT id,path,body FROM graph_records WHERE visible_path(path)
                         AND id > ? AND (? IS NULL OR kind=?) AND (? IS NULL OR path=?)
                         AND (? IS NULL OR id=?) ORDER BY id LIMIT ?""",
                      (after, kind, kind, path, path, ident, ident, limit)).fetchall()


def _open_response(view):
    return dict(tool="eng_sk_project_inventory", arguments=view)


def _row_preview(view, mode):
    if len(encode(view)) <= INLINE_BYTES:
        return view
    key = view["reference"]["id"]
    return dict(reference=view["reference"], abbreviated=True,
                expand=_open_response(dict(mode=mode, id=key)))


def _edge_record(db, key):
    return db.execute("""SELECT e.id,e.path,e.body FROM graph_edges e
                         JOIN graph_records s ON s.id=e.source
                         LEFT JOIN graph_records t ON t.id=e.target
                         WHERE e.id=? AND visible_path(e.path) AND visible_path(s.path)
                         AND (t.id IS NULL OR visible_path(t.path))""", (key,)).fetchall()


def read(store, *, mode="coverage", ident=None, path=None, kind=None, limit=40, after=None):
    """Read one inventory snapshot without requiring a roadmap or external graph."""
    scope, binding, declared = graph.owner_scope(store)
    require(type(limit) is int and 1 <= limit <= PAGE_MAX, "inventory page size outside supported range")
    if path:
        require(graph.visible(scope, path), "project inventory record unavailable")
    manifest = graph.selection(store)
    artifact = manifest["members"].get("inventory", {})
    snapshot = artifact.get("digest")
    query = ["inventory", mode, ident, path, kind, limit]
    position = _resume(store, after, binding, snapshot, query) if after else None
    with graph.open_member(store, manifest, "inventory") as db:
        _filter(db, scope)
        reply = dict(status="FOUND", operation_version="1", capability_id="project-inventory",
                     encoding="json", snapshot=snapshot, freshness="snapshot_only",
                     scope_current=artifact["scope"] == declared,
                     policy_current=artifact["policy_revision"] == graph._publication_policy(store, scope))
        if mode == "coverage":
            statuses = Counter()
            for row in db.execute("""SELECT body FROM graph_records WHERE kind='source_file' AND visible_path(path)
                                     AND (? IS NULL OR path=?)""", (path, path)):
                statuses[json.loads(row[0])["status"]] += 1
            reply["coverage"] = dict(statuses)
            producer = db.execute("SELECT value FROM inventory_metadata WHERE key='producer'").fetchone()
            if producer and path is None and reply["scope_current"] and reply["policy_current"]:
                reply["bootstrap"] = json.loads(producer[0])
            reply["execution"] = "no runtime execution evidence"
            kind = "source_file"
        if mode == "coherence":
            from kb.project_coherence import inventory_navigation

            require(ident is None and kind is None, "coherence accepts a source path or the visible inventory")

            def source_digest(source):
                raw = graph.source_bytes(store, scope, source, SOURCE_MAX)
                return digest(raw) if raw is not None else None

            projection, remaining = inventory_navigation(
                db, source_digest, path=path, after=position or "", limit=min(limit, 16))
            reply.update(projection, freshness="source_digest_checked_for_visible_links")
        elif mode == "source":
            require(path or ident, "supply a source path or ID")
            rows = _records(db, kind="source_file", path=path, ident=ident, limit=2)
            require(len(rows) == 1, "project source unavailable")
            row = json.loads(rows[0]["body"])
            data = graph.source_bytes(store, scope, rows[0]["path"], SOURCE_MAX)
            require(data is not None and digest(data) == row["source_sha256"], "exact source revision unavailable")
            offset = position or 0
            raw = data[offset:offset + 8_192]
            reply.update(record=row, data=base64.b64encode(raw).decode(), content_encoding="base64",
                         freshness="source_digest_checked", offset=offset, total_bytes=len(data))
            remaining = offset + len(raw) if offset + len(raw) < len(data) else None
        elif mode in ("record", "edge"):
            require(bool(ident), "supply a record ID")
            rows = (_edge_record(db, ident) if mode == "edge"
                    else _records(db, kind=kind, path=path, ident=ident, limit=1))
            require(bool(rows), "project inventory record unavailable")
            row = json.loads(rows[0]["body"])
            data = encode(row)
            remaining = None
            if len(data) <= INLINE_BYTES:
                reply["records"] = [row]
            else:
                offset = position or 0
                raw = data[offset:offset + 8_192]
                reply.update(records=[], data=base64.b64encode(raw).decode(), content_encoding="base64-json",
                             offset=offset, total_bytes=len(data))
                remaining = offset + len(raw) if offset + len(raw) < len(data) else None
        else:
            require(mode in ("coverage", "records"), "unknown inventory mode")
            rows = _records(db, kind=kind, path=path, ident=ident, after=position or "", limit=limit + 1)
            shown, used = [], 0
            remaining = None
            for index, row in enumerate(rows):
                view = json.loads(row["body"])
                preview = _row_preview(view, "record")
                preview["source_lookup"] = _open_response(dict(mode="source", path=row["path"]))
                size = len(encode(preview))
                if index >= limit or used + size > REPLY_BYTES - 2_048:
                    remaining = rows[index - 1]["id"]
                    break
                shown.append(preview)
                used += size
            reply["records"] = shown
        reply["has_more"] = remaining is not None
        if remaining is not None:
            try:
                token = _cursor(store, binding, snapshot, query, remaining)
            except (OSError, ValueError):
                reply.update(status="INCOMPLETE", limit_reason="cursor-unavailable")
            else:
                fields = dict(mode=mode, id=ident, path=path, kind=query[4], limit=limit, after=token)
                reply["next"] = _open_response({key: value for key, value in fields.items() if value is not None})
    require(graph.owner_scope(store)[1] == binding, "inventory access changed during delivery")
    return reply


def _neighbors(db, ident, direction, key, *, candidate):
    column, other = ("source", "target") if direction == "forward" else ("target", "source")
    return db.execute(f"""SELECT e.id,e.body,e.{other} AS other FROM graph_edges e
                          JOIN graph_records s ON s.id=e.source
                          LEFT JOIN graph_records t ON t.id=e.target
                          WHERE e.{column}=? AND e.id>? AND visible_path(e.path)
                          AND visible_path(s.path) AND (t.id IS NULL OR visible_path(t.path))
                          AND (e.disposition='verified' OR ?)
                          ORDER BY e.id LIMIT 1""", (ident, key, candidate)).fetchone()


def _trace_limits(direction, depth, limit, work, relations):
    require(direction in ("forward", "reverse") and type(depth) is int and 1 <= depth <= 50
            and type(limit) is int and 1 <= limit <= PAGE_MAX
            and type(work) is int and 1 <= work <= 5_000,
            "project graph traversal limits unavailable")
    require(type(relations) in (tuple, list) and all(type(value) is str for value in relations),
            "invalid graph relation filter")
    return sorted(set(relations))


def _bounded_trace(partial, neighbors, resolve, *, filters, depth, limit, work, candidates):
    """Traverse producer-supplied scoped neighbors without repeating a node expansion."""
    queue = deque(partial["queue"])
    visited = set(partial["visited"])
    edges, nodes, used = [], [], 0
    used_bytes = 0
    limited_bytes = False
    started = time.monotonic()
    while queue and used < work and len(edges) < limit and time.monotonic() - started < 2:
        current, level, key = queue[0]
        row = neighbors(current, key)
        used += 1
        if row is None:
            queue.popleft()
            continue
        position, body, target = row
        if body is None or filters and body["relation"] not in filters:
            queue[0][2] = position
            continue
        view = _row_preview(body, "edge")
        target_view = resolve(target) if target and target not in visited else None
        addition = len(encode(view)) + (len(encode(target_view)) if target_view else 0)
        if used_bytes + addition > REPLY_BYTES - 2_048:
            limited_bytes = True
            break
        used_bytes += addition
        queue[0][2] = position
        edges.append(view)
        if target_view:
            visited.add(target)
            nodes.append(target_view)
            if level + 1 < depth:
                queue.append([target, level + 1, ""])
    spent = partial["spent"] + used
    coverage = dict(visited=len(visited), graph_depth=depth, edge_queries=used,
                    accumulated_edge_queries=spent, classification="candidate" if candidates else "verified")
    limit_reason = ("reply-bytes" if limited_bytes else "page" if len(edges) == limit
                    else "work" if used >= work else "time") if queue else None
    continuation = dict(queue=list(queue), visited=sorted(visited), spent=spent) if queue else None
    return dict(nodes=nodes, edges=edges, coverage=coverage, limit_reason=limit_reason,
                has_more=bool(queue)), continuation


def impact(store, *, ident, direction="reverse", depth=4, limit=40, work=200,
           after=None, relations=(), candidates=False):
    """Traverse indexed edges. Resume within a node and retain alternate supports."""
    scope, binding, declared = graph.owner_scope(store)
    filters = _trace_limits(direction, depth, limit, work, relations)
    manifest = graph.selection(store)
    artifact = manifest["members"].get("inventory", {})
    snapshot = artifact.get("digest")
    query = ["impact", ident, direction, depth, filters, candidates]
    partial = (_resume(store, after, binding, snapshot, query) if after
               else dict(queue=[[ident, 0, ""]], visited=[ident], spent=0))
    with graph.open_member(store, manifest, "inventory") as db:
        _filter(db, scope)
        require(bool(_records(db, ident=ident, limit=1)), "project graph start record unavailable")

        def neighbors(current, position):
            row = _neighbors(db, current, direction, position, candidate=candidates)
            return (row["id"], json.loads(row["body"]), row["other"]) if row else None

        def resolve(target):
            rows = _records(db, ident=target, limit=1)
            return _row_preview(json.loads(rows[0]["body"]), "record") if rows else None

        traced, remaining = _bounded_trace(partial, neighbors, resolve, filters=filters,
                                           depth=depth, limit=limit, work=work, candidates=candidates)
    reply = dict(status="FOUND", operation_version="1", capability_id="project-impact",
                 encoding="json", snapshot=snapshot, scope_current=artifact["scope"] == declared,
                 freshness="snapshot_only",
                 policy_current=artifact["policy_revision"] == graph._publication_policy(store, scope),
                 direction=direction, **traced)
    if remaining:
        try:
            token = _cursor(store, binding, snapshot, query, remaining)
        except (OSError, ValueError):
            reply.update(status="INCOMPLETE", limit_reason="cursor-unavailable")
        else:
            fields = dict(id=ident, direction=direction, depth=depth, limit=limit, work=work,
                          relations=filters, candidates=candidates, after=token)
            reply["next"] = dict(tool="eng_sk_project_impact", arguments=fields)
    require(graph.owner_scope(store)[1] == binding, "inventory access changed during delivery")
    return reply
