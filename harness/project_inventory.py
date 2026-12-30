"""Scoped source reconciliation and inventory graph reads."""

import ast
import base64
import fcntl
from collections import Counter, deque
from contextlib import closing, contextmanager
import json
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import time

from kb import project_coherence, project_extract

from . import components, project_graph as graph, software_inventory as software
from .checks import check_warning
from .state import digest, encode, private, project_binding, require, save
from kb.database import open_database

SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "project-inventory.sql"
NATIVE_VERSION = "5"
PRODUCER_DISTRIBUTIONS = ("markdown-it-py", "PyYAML", "tree-sitter", "tree-sitter-javascript",
                          "tree-sitter-typescript", "tree-sitter-bash", "tree-sitter-sql")
SOURCE_BLOCK_BYTES = 1_048_576
BINARY_SOURCE_SUFFIXES = frozenset({".bin", ".db", ".sqlite", ".sqlite3", ".pdf", ".png", ".jpeg", ".jpg",
                                    ".webp", ".ico", ".zip", ".gz", ".whl", ".tar", ".so"})
REPLY_BYTES = 65_536
INLINE_BYTES = 12_288
CURSOR_TTL = 900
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


def _tracked_sources(store, until):
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "ls-files", "-z", "--stage"],
                            cwd=store.project, check=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=min(15, _time_left(until)))
    tracked = {}
    for entry in _budgeted(filter(None, result.stdout.split(b"\0")), until):
        metadata, raw_path = entry.split(b"\t", 1)
        mode, identity, stage = metadata.decode("ascii").split()
        tracked.setdefault(os.fsdecode(raw_path), []).append(dict(mode=mode, revision=identity, stage=int(stage)))
    return tracked


def _git_head(store, until):
    result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=store.project,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=min(15, _time_left(until)))
    return result.stdout.decode("ascii").strip() if result.returncode == 0 else None


def _git_tree(store, revision, until):
    if revision is None:
        return {}
    result = subprocess.run(["git", "ls-tree", "-r", "-z", "-l", revision], cwd=store.project, check=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=min(15, _time_left(until)))
    tree = {}
    for entry in _budgeted(filter(None, result.stdout.split(b"\0")), until):
        metadata, raw_path = entry.split(b"\t", 1)
        mode, kind, identity, size = metadata.decode("ascii").split()
        tree[os.fsdecode(raw_path)] = dict(mode=mode, kind=kind, revision=identity,
                                           bytes=None if size == "-" else int(size))
    return tree


def _admitted_paths(tracked, scope):
    paths = tracked.keys() | set(scope.get("private_sources", ()))
    return sorted(name for name in paths if graph.visible(scope, name)
                  and all(entry["stage"] == 0 for entry in tracked.get(name, ())))


def _paths(store, scope, until=None):
    return _admitted_paths(_tracked_sources(store, until), scope)


def _source_census(revision, tree, tracked, scope, files):
    rows = []
    for name in sorted(tree.keys() | tracked.keys() | set(scope.get("private_sources", ()))):
        try:
            path = graph.relative(name)
        except ValueError:
            masked = True
        else:
            masked = graph._protected(path.parts)
        if masked:
            rows.append(dict(id=digest(os.fsencode(name)), disposition="protected"))
            continue
        in_private_root = path.parts[0] in graph.PRIVATE_SOURCE_ROOTS
        named_private = name in scope.get("private_sources", ())
        origin = "git-index" if name in tracked else "explicit-private" if named_private else "git-tree"
        source_tree = tree.get(name)
        suffix = path.suffix.lower()
        family = project_extract.source_family(name)
        row = dict(path=name, origin=origin, tree=source_tree, index=tracked.get(name, []), owner="project",
                   privacy="named-private-source" if in_private_root else "tracked-project-source",
                   parser_family=family, source_role=project_extract.role_of(name),
                   possible_binary_format=suffix in BINARY_SOURCE_SUFFIXES,
                   reader="owner-private-census", expected_operation="metadata-review")
        if not graph.visible(scope, name):
            if any(graph._contains(prefix, name) for prefix in scope["exclude"]):
                reason = "explicit-owner-exclusion"
            elif in_private_root and not named_private:
                reason = "requires-exact-private-grant"
            else:
                reason = "no-owner-include"
            row.update(disposition="outside-owner-scope", authorization=reason, reason=reason,
                       responsible_owner="project-data-owner", retry="current owner admits this exact evidence scope")
        elif any(entry["stage"] != 0 for entry in row["index"]):
            row.update(disposition="conflicted-index", authorization="owner-scope-allows",
                       reason="unmerged-index-entries", responsible_owner="project-source-owner",
                       retry="owner reconciles the index to one stage-zero entry")
        elif origin == "git-tree":
            row.update(disposition="removed-from-index", authorization="owner-scope-allows",
                       reason="selected Git tree entry has no current index entry", responsible_owner="project-source-owner",
                       retry="owner restores index inclusion or records deliberate removal")
        else:
            source = files[name]
            status = source["status"]
            reason = source.get("gap")
            retry = "source, parser or owner scope changes"
            responsible = "project-inventory-owner"
            if status == "unreadable":
                retry = "source becomes a readable direct file under the same owner scope"
            elif status in {"partial", "metadata_only"}:
                responsible = "project-extraction-owner"
                retry = "qualified extraction covers the missing format or content"
            row.update(disposition="admitted", authorization="exact-private-grant" if in_private_root else "owner-scope-allows",
                       reader="project-inventory", expected_operation="source-coverage-and-records" if family else "exact-source-and-metadata",
                       digest=source["digest"], status=status, reason=reason, responsible_owner=responsible, retry=retry,
                       parser=source.get("extractor"), parser_revision=source.get("parser_revision"))
        rows.append(row)
    return dict(version=1, tree_revision=revision,
                population="Pinned Git tree, Git index and owner-named private sources", records=rows)


def _parser_input(stream, until):
    body = BytesIO()
    for block in _budgeted(iter(lambda: stream.read(SOURCE_BLOCK_BYTES), b""), until):
        body.write(block)
    return body.getvalue()


def _sources(store, scope, *, names=None, until=None, collect_bodies=True):
    files, bodies = {}, {}
    paths = _paths(store, scope, until) if names is None else names
    for name in _budgeted(paths, until):
        family = project_extract.source_family(name)
        try:
            if not collect_bodies or family is None or family in project_extract.STREAM_FAMILIES:
                value = graph.source_page(store, scope, name, maximum=0, until=until)
                sha, size = value["digest"], value["size"]
                if collect_bodies and family in project_extract.STREAM_FAMILIES:
                    bodies[name] = None
            else:
                def parse_input(stream, size):
                    try:
                        raw = _parser_input(stream, until)
                    except MemoryError:
                        return None
                    return digest(raw), size, raw

                observed = graph.inspect_source(store, scope, name, parse_input)
                if observed is None:
                    value = graph.source_page(store, scope, name, maximum=0, until=until)
                    sha, size = value["digest"], value["size"]
                    reason = "available memory could not hold the syntax parser input; exact bytes remain available by page"
                    bodies[name] = dict(parser="none", parser_version=project_extract.PRODUCER_VERSION,
                                        status="partial", records=[], links=[], gaps=[dict(reason=reason)])
                else:
                    sha, size, bodies[name] = observed
        except (graph.SourceChanged, TimeoutError):
            raise
        except (OSError, ValueError):
            bodies.pop(name, None)
            files[name] = dict(status="unreadable", digest=None, gap="source unavailable or not a direct regular file")
            continue
        files[name] = dict(status="metadata_only", digest=sha, source_bytes=size)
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
        self.omissions = []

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
        position = (location.get("start_byte"), location.get("end_byte")) if location else None
        identity = digest([source["id"], target_id, relation, producer, line, detail, position])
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
                                   source_bytes=row.get("source_bytes"),
                                   parser_revision=row.get("parser_revision"),
                                   native_status=row.get("native_status"),
                                   structured_status=row.get("structured_status")))
            self.sources[name] = ref


def _trees(files, bodies, until=None, *, cached=None):
    cached = cached or {}
    trees = {}
    for name, raw in _budgeted(bodies.items(), until):
        if not name.endswith(".py") or not isinstance(raw, bytes):
            continue
        try:
            trees[name] = None if name in cached else ast.parse(raw)
        except (SyntaxError, ValueError, UnicodeError, MemoryError):
            files[name].update(status="partial", extractor="native-python", gap="Python source could not be parsed")
        else:
            files[name].update(status="parsed", extractor="native-python")
    for name, row in files.items():
        if row["status"] == "metadata_only":
            row["gap"] = "no content extractor in this inventory version"
    return trees


def _parsed(store, scope, files, bodies, measurements, previous, until=None):
    reused = 0
    for name, raw in _budgeted(bodies.items(), until):
        row = files[name]
        if name.endswith(".py"):
            row["native_status"] = row["status"]
        try:
            pin, cached = previous.get(name, (None, None))
            if pin == row["digest"]:
                result = json.loads(cached)
                reused += 1
            elif raw is None:
                def inspect(stream, size):
                    return project_extract.extract_stream(name, stream, size=size,
                                                          check=lambda: _time_left(until) if until is not None else None)

                source_digest, result = graph.inspect_source(store, scope, name, inspect)
                require(source_digest == row["digest"], "source changed during streaming extraction")
            else:
                result = raw if isinstance(raw, dict) else project_extract.extract(name, raw)
        except (RecursionError, RuntimeError, OverflowError, MemoryError):
            files[name].update(status="partial", structured_status="failed",
                               gap="structured extraction failed within this source")
            continue
        measurements[name] = result
        row["structured_status"] = result["status"]
        first_gap = result["gaps"][0]["reason"] if result["gaps"] else None
        if not name.endswith(".py") or row["status"] == "metadata_only":
            row.update(status={"complete": "parsed"}.get(result["status"], result["status"]),
                       extractor=result["parser"], gap=first_gap)
        elif result["status"] != "complete":
            row.update(status="partial", gap=row.get("gap") or first_gap)
        row["parser_revision"] = result["parser_version"]
    return reused


def _structured(inventory, parsed, until=None):
    anchors, declarations = {}, {}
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
            if row["kind"] == "document-section":
                anchors.setdefault((name, row["anchor"]), []).append(ref)
            if row["kind"] == "command-effect":
                declarations[name, row["key"]] = ref
        for number, row in enumerate(extraction["gaps"]):
            inventory.record(name, "extraction_gap", [source["id"], parser, number],
                             dict(path=name, title=row["reason"], gap=row, producer=parser, producer_revision=version))

    for name, extraction in _budgeted(parsed.items(), until):
        for row in extraction["links"]:
            path, fragment, location = row["target"], row.get("fragment"), row["location"]
            if not graph.visible(inventory.scope, path):
                inventory.omissions.append(dict(source=inventory.sources[name], location=location,
                                                target_identity=digest([inventory.store.key, path]), reason="outside owner scope"))
                continue
            source = declarations.get((name, row.get("declaration")), inventory.sources[name])
            target = inventory.sources.get(path)
            file_bound = target is not None and inventory.files[path]["digest"] is not None
            matches = anchors.get((path, fragment), []) if fragment else []
            fragment_bound = not fragment or len(matches) == 1
            detail = {key: row.get(key) for key in ("role", "fragment", "target")}
            detail.update(file_binding="bound" if file_bound else "unavailable",
                          fragment_binding=("bound" if fragment_bound else "ambiguous" if matches else "unavailable")
                          if fragment else "not_requested")
            if file_bound:
                detail["file_reference"] = target
            if len(matches) == 1:
                detail["fragment_reference"] = matches[0]
            if "command" in row:
                detail["command"] = row["command"]
            checked = file_bound and fragment_bound
            inventory.edge(name, source, target if checked else None, row["relation"],
                           "parsed_structure" if checked else "unresolved", "structured-extraction",
                           str(extraction["parser_version"]), location.get("start_line"), location=location,
                           detail=detail, disposition="verified" if checked else "unresolved")


class _ResolutionInputs:
    def __init__(self, available):
        self.available = available
        self.examined = {}

    def __contains__(self, name):
        found = name in self.available
        if isinstance(name, str):
            self.examined[name] = found
        return found


def _native(inventory, trees, until=None, *, cached=None, bodies=None):
    cached = cached or {}
    module_names = [(software._module(name), name) for name in trees]
    module_counts = Counter(module for module, _ in module_names)
    by_module = {module: name for module, name in module_names if module_counts[module] == 1}
    symbols, refs = {}, {}
    native = {}
    reused = 0
    for name, tree in _budgeted(trees.items(), until):
        local = cached[name]["symbols"] if name in cached else software._symbols(software._module(name), tree, name)
        native[name] = dict(symbols=local)
        single_module = software._module(name) in by_module
        if single_module:
            symbols.update(local)
        for key, row in local.items():
            # The source record identity survives an owner-confirmed rename.
            source_id = inventory.sources[name]["id"]
            leaf = key.removeprefix(software._module(name) + ".")
            ref = inventory.record(name, "code_symbol", [source_id, leaf, "native-python"],
                                   dict(title=key, path=name, line=row["line"], producer="native-python"))
            if single_module:
                refs[key] = ref
            inventory.edge(name, inventory.sources[name], ref, "defines", "parsed_structure",
                           "native-python", NATIVE_VERSION, row["line"], disposition="verified")
    for name, tree in _budgeted(trees.items(), until):
        earlier = cached.get(name)
        if earlier is not None and all(
                (key in available) == existed
                for field, available in (("modules", by_module), ("names", symbols))
                for key, existed in earlier[field].items()):
            current = earlier
            reused += 1
        else:
            if tree is None:
                tree = ast.parse(bodies[name])
            modules = _ResolutionInputs(by_module)
            names = _ResolutionInputs(symbols)
            reader = software._Reader(name, modules, names)
            reader.visit(tree)
            resolved = software._module_calls(name, tree, modules)
            span = project_extract.python_locations(project_extract.Source(name, bodies[name], "python"))
            for row in (*reader.edges, *reader.unknown, *resolved):
                try:
                    row["location"] = span(*row["position"])
                except (UnicodeError, ValueError, IndexError, TypeError):
                    row["location"] = None
            current = dict(native[name], edges=reader.edges, unknown=reader.unknown, resolved=resolved,
                           modules=modules.examined, names=names.examined)
        native[name] = current
        checked_calls = {tuple(row["position"]): row for row in current["resolved"]}
        for row in current["edges"]:
            kind = row["relation"]
            position = tuple(row["position"])
            if kind != "import" and position in checked_calls:
                continue
            owner = refs.get(row["source"], inventory.sources[name])
            module_name = by_module.get(row["target"])
            target = refs.get(row["target"]) or inventory.sources.get(module_name)
            location = row["location"]
            if target:
                checked = kind == "import" and location is not None
                inventory.edge(name, owner, target, "imports" if kind == "import" else "calls",
                               "explicit_binding" if checked else "inferred_resolution",
                               "native-python", NATIVE_VERSION, row["line"], location=location,
                               disposition="verified" if checked else "candidate")
        for position, row in checked_calls.items():
            location = row["location"]
            owner = refs.get(row["source"], inventory.sources[name])
            target = refs.get(row.get("target"))
            if target and location:
                inventory.edge(name, owner, target, "calls", "explicit_binding", "native-python", NATIVE_VERSION,
                               position[0], location=location, disposition="verified")
            else:
                reason = row.get("reason") or ("receiver member is unavailable in the selected source scope" if not target
                                                else "call site has no exact encoded byte span")
                inventory.edge(name, owner, None, "reference", "unresolved", "native-python", NATIVE_VERSION,
                               position[0], location=location, detail=dict(reason=reason))
        for row in current["unknown"]:
            if tuple(row["position"]) in checked_calls:
                continue
            inventory.edge(name, refs.get(row["source"], inventory.sources[name]), None, "reference",
                           "unresolved", "native-python", NATIVE_VERSION, row["line"], location=row["location"],
                           detail=dict(reason=row["relation"]))
    return native, reused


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
    known = check_warning(subprocess.run(["git", "cat-file", "-e", config["source_revision"] + "^{commit}"],
                                         cwd=store.project, check=False, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, timeout=15).returncode == 0, "SpannerCG source revision unavailable")
    return path, {} if known else {"gap": "Git does not know the source revision"}


def _file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _bootstrap_stamp(path):
    sidecars = (path.with_name(path.name + suffix) for suffix in ("-wal", "-journal"))
    require(not any(sidecar.exists() or sidecar.is_symlink() for sidecar in sidecars),
            "SpannerCG snapshot has mutable sidecars")
    with graph.file(path) as stream:
        return _file_identity(os.fstat(stream.fileno()))


@contextmanager
def _bootstrap(store, scope):
    config = scope.get("bootstrap")
    if config is None:
        yield None, {"status": "unavailable", "reason": "no approved SpannerCG binding"}
        return
    try:
        path, gap = _check_bootstrap(config, store)
        graph._direct_directory(path.parent)
        with graph.file(path) as stream:
            observed = _file_identity(os.fstat(stream.fileno()))
            require(graph._file_digest(path) == config["digest"], "SpannerCG snapshot digest mismatch")
            db = open_database(path, 'ro', flags='&immutable=1')
            try:
                require(observed == _bootstrap_stamp(path), "SpannerCG snapshot changed during admission")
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
                       producer_revision=config["producer_revision"], snapshot_digest=config["digest"], **gap)
        require(observed == _bootstrap_stamp(path), "SpannerCG snapshot changed during extraction")


def _import_spanner(inventory, db, info, until=None):
    selected = set()
    states = Counter()
    excluded = inventory.scope["bootstrap"]["excluded_prefixes"]
    for row in _budgeted(db.execute("SELECT path,content_hash,language,size,errors FROM files ORDER BY path"), until):
        name = row["path"]
        if name not in inventory.files or any(graph._contains(prefix, name) for prefix in excluded):
            continue
        observed = inventory.files[name]["digest"]
        if observed != row["content_hash"] or observed is None:
            states["changed_or_unreadable"] += 1
            states["unreadable" if observed is None else "changed"] += 1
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
        with closing(open_database(path, 'ro', flags='&immutable=1')) as previous:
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


def _cached_native(db, files, pin):
    cached = {}
    for key, value in db.execute("SELECT key,value FROM inventory_metadata WHERE key GLOB 'native:*'"):
        name = key.removeprefix("native:")
        if name not in files:
            continue
        row = json.loads(value)
        if row["pin"] == pin and row["digest"] == files[name]["digest"]:
            cached[name] = row["body"]
    return cached


def _save_native(db, files, native, cached, pin):
    old_names = (key.removeprefix("native:") for key, in db.execute(
        "SELECT key FROM inventory_metadata WHERE key GLOB 'native:*'"))
    obsolete = [(f"native:{name}",) for name in old_names if name not in native]
    db.executemany("DELETE FROM inventory_metadata WHERE key=?", obsolete)
    db.executemany("INSERT OR REPLACE INTO inventory_metadata VALUES (?,?)",
                   ((f"native:{name}", encode(dict(pin=pin, digest=files[name]["digest"], body=result)))
                    for name, result in native.items() if result is not cached.get(name)))


def _observed_inputs(revision, tracked, files, producer):
    # Git can store filenames that the project reader cannot decode or display.
    index = {os.fsencode(name).hex(): records for name, records in tracked.items()}
    return digest([revision, index, files, producer])


def _producer_identity():
    versions = {}
    for distribution in PRODUCER_DISTRIBUTIONS:
        try:
            versions[distribution] = version(distribution)
        except PackageNotFoundError:
            versions[distribution] = None
    lock = SCHEMA.parent.parent / "uv.lock"
    return dict(runtime=dict(implementation=sys.implementation.name, version=sys.version),
                distributions=versions, lock=digest(lock.read_bytes()) if lock.is_file() else None,
                extraction=dict(version=project_extract.PRODUCER_VERSION,
                                digest=digest(Path(project_extract.__file__).read_bytes())),
                resolver=dict(version=NATIVE_VERSION, inventory=digest(Path(__file__).read_bytes()),
                              software=digest(Path(software.__file__).read_bytes())),
                schema=digest(SCHEMA.read_bytes()))


def refresh(store, update_id, *, until=None, names=None, admit=None):
    """Reconcile the authorized tracked-source inventory and publish atomically."""
    scope, binding, _ = graph.owner_scope(store)
    before = graph.selection(store)
    started = time.monotonic()
    expected = None
    bootstrap_pin = None

    def prepare(path, previous):
        nonlocal expected, bootstrap_pin
        require(graph.owner_scope(store)[1] == binding, "inventory scope changed before refresh")
        revision = _git_head(store, until)
        tree = _git_tree(store, revision, until)
        tracked = _tracked_sources(store, until)
        selected = _admitted_paths(tracked, scope)
        require(names is None or names == selected, "source selection changed before refresh")
        files, bodies = _sources(store, scope, names=selected, until=until)
        producer = _producer_identity()
        expected = _observed_inputs(revision, tracked, files, producer)
        with _bootstrap(store, scope) as (external, bootstrap):
            _time_left(until)
            if external is not None:
                bootstrap_pin = _bootstrap_stamp(Path(scope["bootstrap"]["path"]))
            policy_pin = graph._publication_policy(store, scope)
            parser_pin = digest([producer, policy_pin])
            cached = {}
            native_cache = {}
            input_pin = [scope, expected, parser_pin]
            identity = digest([bootstrap, input_pin])
            if previous:
                with closing(open_database(previous, 'ro', flags='&immutable=1')) as prior:
                    earlier = prior.execute("SELECT value FROM inventory_metadata WHERE key='input'").fetchone()
                    if earlier == (identity,):
                        return None
                    cached = {name: (source_hash, body) for name, source_hash, body in prior.execute(
                        "SELECT path,digest,body FROM inventory_extractions WHERE producer_pin=?", (parser_pin,))
                              if name in bodies and files[name]["digest"] == source_hash}
                    native_cache = _cached_native(prior, files, parser_pin)
            trees = _trees(files, bodies, until, cached=native_cache)
            parsed = {}
            reused = _parsed(store, scope, files, bodies, parsed, cached, until)
            inventory = _Inventory(store, scope, files)
            inventory.seed()
            native, reused_native = _native(inventory, trees, until, cached=native_cache, bodies=bodies)
            _structured(inventory, parsed, until)
            if external:
                indexed = _Inventory(store, scope, files)
                indexed.sources.update(inventory.sources)
                try:
                    bootstrap["coverage"] = _import_spanner(indexed, external, bootstrap, until)
                except (sqlite3.Error, ValueError, TypeError, KeyError):
                    bootstrap = {"status": "unavailable", "reason": "SpannerCG records incompatible with inventory"}
                    identity = digest([bootstrap, input_pin])
                else:
                    inventory.records.update(indexed.records)
                    inventory.edges.update(indexed.edges)
        details = dict(source_count=len(files), source_reads=sum(row["digest"] is not None for row in files.values()),
                       records=len(inventory.records), edges=len(inventory.edges),
                       reused_structured_extractions=reused, reused_native_symbols=len(native_cache),
                       reused_native_resolutions=reused_native,
                       bootstrap=bootstrap, refresh_ms=int((time.monotonic() - started) * 1000))
        with closing(open_database(path)) as db:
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
                _save_native(db, files, native, native_cache, parser_pin)
                census = _source_census(revision, tree, tracked, scope, files)
                db.executemany("INSERT OR REPLACE INTO inventory_metadata VALUES (?,?)",
                               [("input", identity), ("producer", encode(bootstrap)),
                                ("producer-identity", encode(producer)), ("source-census", encode(census)),
                                ("resolution-omissions", encode(inventory.omissions))])
        require(graph.owner_scope(store)[1] == binding, "inventory scope changed during refresh")
        return details

    def check_inputs():
        if admit is not None:
            admit()
        require(graph.owner_scope(store)[1] == binding, "inventory scope changed during refresh")
        revision = _git_head(store, until)
        tracked = _tracked_sources(store, until)
        selected = _admitted_paths(tracked, scope)
        files, _ = _sources(store, scope, names=selected, until=until, collect_bodies=False)
        require(_observed_inputs(revision, tracked, files, _producer_identity()) == expected,
                "source or producer change interrupted inventory refresh")
        if bootstrap_pin is not None:
            require(_bootstrap_stamp(Path(scope["bootstrap"]["path"])) == bootstrap_pin,
                    "SpannerCG snapshot changed before inventory publication")

    return graph.publish(store, member="inventory", expected=before, update_id=update_id,
                         prepare=prepare, admit=check_inputs, nonblocking=until is not None)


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
    token = digest([binding, snapshot, query, payload])[:48]
    row = encode(dict(binding=binding, snapshot=snapshot, query=query,
                      expires=int(time.time()) + CURSOR_TTL, payload=payload))
    with graph._locked(store):
        directory = private(graph.root(store) / "cursors")
        cutoff = time.time() - CURSOR_TTL
        for path in directory.iterdir():
            if path.suffix != ".json" or not _HANDLE.fullmatch(path.stem):
                continue
            info = path.lstat()
            if (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                    and not info.st_mode & 0o077 and info.st_mtime <= cutoff):
                path.unlink()
        path = directory / (token + ".json")
        if not path.exists():
            save(path, row)
        else:
            graph._json(path)
    return token


def _cursor_details(store, token):
    path = graph.root(store) / "cursors" / (token + ".json")
    saved = graph._json(path)
    storage = os.statvfs(path.parent)
    return dict(bytes=path.stat().st_size, lifetime_seconds=CURSOR_TTL, expires=saved["expires"],
                storage_bytes_available=storage.f_bavail * storage.f_frsize)


def _resume(store, token, binding, snapshot, query):
    require(type(token) is str and _HANDLE.fullmatch(token), "invalid project graph continuation")
    row = graph._json(graph.root(store) / "cursors" / (token + ".json"))
    require(isinstance(row, dict) and row.get("expires", 0) > time.time() and row.get("binding") == binding
            and row.get("snapshot") == snapshot and row.get("query") == query,
            "project graph continuation expired or scope changed; restart this read")
    payload = row.get("payload")
    require(digest([binding, snapshot, query, payload])[:48] == token, "project graph continuation changed; restart this read")
    return payload


def _check_source_pins(reader, pins):
    for path, expected in pins.items():
        require(reader.visible(path), "project graph continuation source unavailable; restart this read")
        try:
            current = reader.source_digest(path)
        except (OSError, ValueError):
            current = None
        require(current == expected, "project graph continuation source changed; restart this read")
        reader.current[path] = current


def _filter(db, scope):
    db.create_function("visible_path", 1, lambda path: graph.visible(scope, path) if path is not None else None,
                       deterministic=True)


def _records(db, *, kind=None, path=None, ident=None, after="", limit=None):
    rows = db.execute("""SELECT id,path,body FROM graph_records WHERE visible_path(path)
                         AND id > ? AND (? IS NULL OR kind=?) AND (? IS NULL OR path=?)
                         AND (? IS NULL OR id=?) ORDER BY id LIMIT ?""",
                      (after, kind, kind, path, path, ident, ident, -1 if limit is None else limit))

    return rows if limit is None else rows.fetchall()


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



def reference_reader(db, store, scope):
    """Qualify one inventory member, including staged members, without using pair selection."""
    def source_digest(path):
        return graph.source_page(store, scope, path, maximum=0)["digest"]

    return project_coherence.ReferenceReader(db, source_digest, lambda path: graph.visible(scope, path))

def read(store, *, mode="coverage", ident=None, path=None, kind=None, limit=40, after=None,
         command=None, expected_digest=None, expected_revision=None):
    """Read one inventory snapshot without requiring a roadmap or external graph."""
    scope, binding, declared = graph.owner_scope(store)
    require(type(limit) is int and limit > 0, "inventory page size must be a positive integer")
    # TODO: the code after this check must handle the missing value
    check_warning(command is None or mode == "coherence", "command selection requires coherence mode")
    require((expected_digest is None and expected_revision is None) or (
        mode == "source" and isinstance(expected_digest, str) and isinstance(expected_revision, str)
        and re.fullmatch(r"[0-9a-f]{64}", expected_digest) and re.fullmatch(r"[0-9a-f]{64}", expected_revision)),
        "exact source lookup requires both expected digest and revision")
    if path:
        require(graph.visible(scope, path), "project inventory record unavailable")
    manifest = graph.selection(store)
    artifact = manifest["members"].get("inventory", {})
    snapshot = artifact.get("digest")
    query = ["inventory", mode, ident, path, kind, limit, command, expected_revision, expected_digest]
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
            extraction_gaps = db.execute("""SELECT count(*) FROM graph_records WHERE kind='extraction_gap'
                                            AND visible_path(path) AND (? IS NULL OR path=?)""", (path, path)).fetchone()[0]
            current_scope = reply["scope_current"] and reply["policy_current"]
            selection = "all_eligible_tracked" if "." in scope["include"] else "owner_selected"
            reply["coverage_scope"] = dict(selection=selection if current_scope else "prior_snapshot",
                                           visible_records=sum(statuses.values()), extraction_gaps=extraction_gaps,
                                           checked_population="selected inventory snapshot",
                                           byte_access="exact scoped source pages", runtime_use="unobserved")
            producer = db.execute("SELECT value FROM inventory_metadata WHERE key='producer'").fetchone()
            hidden_sources = db.execute(
                "SELECT 1 FROM graph_records WHERE kind='source_file' AND NOT visible_path(path) LIMIT 1"
            ).fetchone()
            if producer and path is None and reply["scope_current"] and reply["policy_current"] and not hidden_sources:
                reply["bootstrap"] = json.loads(producer[0])
            reply["execution"] = "no runtime execution evidence"
            kind = "source_file"
        reader = reference_reader(db, store, scope)
        if mode == "coherence":
            # TODO: the code after this check must handle the missing value
            check_warning(ident is None and kind is None, "coherence accepts a source path or command")
            projection, remaining = project_coherence.inventory_navigation(
                db, reader, path=path, command=command, after=position or "", limit=limit)
            reply.update(projection, freshness="source_digest_checked_for_visible_links")
        elif mode == "source":
            require(path or ident, "supply a source path or ID")
            rows = _records(db, kind="source_file", path=path, ident=ident, limit=2)
            require(len(rows) == 1, "project source unavailable")
            row = json.loads(rows[0]["body"])
            if expected_digest is not None:
                require((expected_digest, expected_revision) == (row["source_sha256"], row["reference"]["revision"]),
                        "exact source revision unavailable")
            require(position is None or isinstance(position, dict) and position.keys() == {"offset", "stamp"},
                    "source continuation uses an earlier contract; reopen the exact source")
            offset = position["offset"] if position else 0
            checked = graph.source_page(store, scope, rows[0]["path"], offset=offset,
                                        stamp=position["stamp"] if position else None)
            require(row.get("source_sha256") and (position is not None or checked["digest"] == row["source_sha256"]),
                    "exact source revision unavailable")
            raw, total = checked["data"], checked["size"]
            reply.update(record=row, data=base64.b64encode(raw).decode(), content_encoding="base64",
                         freshness="source_digest_checked", offset=offset, total_bytes=total)
            following = offset + len(raw)
            remaining = dict(offset=following, stamp=checked["stamp"]) if following < total else None
        elif mode in ("record", "edge"):
            require(bool(ident), "supply a record ID")
            rows = (_edge_record(db, ident) if mode == "edge"
                    else _records(db, kind=kind, path=path, ident=ident, limit=1))
            require(bool(rows), "project inventory record unavailable")
            row = json.loads(rows[0]["body"])
            if mode == "edge":
                status = reader.edge(row)
                require(status != "HIDDEN", "project inventory record unavailable")
                if status != "PASS" and row["disposition"] == "verified":
                    row = dict(row, disposition="unresolved", freshness=status, stored_disposition="verified")
                reply["freshness"] = "source_digest_checked" if status == "PASS" else "source_unverified"
            data = encode(row)
            remaining = None
            content_pin = digest(data)
            offset = 0
            if position:
                require(position["digest"] == content_pin, "inventory record changed during continuation")
                offset = position["offset"]
            if len(data) <= INLINE_BYTES:
                reply["records"] = [row]
            else:
                raw = data[offset:offset + 8_192]
                reply.update(records=[], data=base64.b64encode(raw).decode(), content_encoding="base64-json",
                             offset=offset, total_bytes=len(data))
                remaining = dict(offset=offset + len(raw), digest=content_pin) if offset + len(raw) < len(data) else None
        else:
            require(mode in ("coverage", "records"), "unknown inventory mode")
            rows = _records(db, kind=kind, path=path, ident=ident, after=position or "")
            shown, used = [], 0
            remaining, last = None, None
            for index, row in enumerate(rows):
                if index >= limit:
                    remaining = last
                    break
                view = json.loads(row["body"])
                preview = _row_preview(view, "record")
                source = reader.source(row["path"])
                if source and source.get("source_sha256"):
                    preview["source_lookup"] = _open_response(project_coherence.source_arguments(source["reference"], row["path"]))
                size = len(encode(preview))
                if shown and used + size > REPLY_BYTES - 2_048:
                    remaining = last
                    break
                shown.append(preview)
                last = row["id"]
                used += size
            reply["records"] = shown
        reply["has_more"] = remaining is not None
        if remaining is not None:
            try:
                token = _cursor(store, binding, snapshot, query, remaining)
            except (OSError, ValueError):
                reply.update(status="INCOMPLETE", limit_reason="cursor-unavailable")
            else:
                fields = dict(mode=mode, id=ident, path=path, kind=query[4], limit=limit, after=token,
                              command=command, expected_revision=expected_revision, expected_digest=expected_digest)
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
    require(direction in ("forward", "reverse") and type(depth) is int and depth >= 1
            and type(limit) is int and limit >= 1 and type(work) is int and work >= 1,
            "project graph traversal limits unavailable")
    require(type(relations) in (tuple, list) and all(type(value) is str for value in relations),
            "invalid graph relation filter")
    return sorted(set(relations))


def _traversal_options(nodes, examined, reply_bytes, milliseconds, path_targets, path_work, database_work):
    for name, value in (("nodes", nodes), ("examined", examined), ("reply bytes", reply_bytes),
                        ("time", milliseconds), ("path work", path_work), ("database work", database_work)):
        require(value is None or type(value) is int and value > 0, f"{name} requires a positive integer")
    require(type(path_targets) in (tuple, list) and all(type(value) is str and value for value in path_targets),
            "path targets must name record IDs")
    return dict(nodes=nodes, examined=examined, reply_bytes=reply_bytes, milliseconds=milliseconds,
                path_targets=sorted(set(path_targets)), path_work=path_work, database_work=database_work)


class TraversalWork:
    """Stop an indivisible SQLite step without advancing the private frontier."""

    GRANULARITY = 100

    def __init__(self, budget, milliseconds, *, measure_physical=True):
        self.budget = budget
        self.measure_physical = measure_physical
        self.started = time.monotonic()
        self.deadline = self.started + milliseconds / 1000
        self.steps = 0
        self.statements = 0
        self.reason = None

    def statement(self, _sql):
        self.statements += 1

    def progress(self):
        self.steps += min(self.budget or self.GRANULARITY, self.GRANULARITY)
        if self.budget is not None and self.steps >= self.budget:
            self.reason = "database-work"
        elif time.monotonic() >= self.deadline:
            self.reason = "time"
        return self.reason is not None

    @contextmanager
    def observe(self, *databases):
        for db in databases:
            db.set_progress_handler(self.progress, min(self.budget or self.GRANULARITY, self.GRANULARITY))
            if self.measure_physical:
                db.set_trace_callback(self.statement)
        try:
            yield self
        finally:
            for db in databases:
                db.set_progress_handler(None, 0)
                if self.measure_physical:
                    db.set_trace_callback(None)


def _path_page(search, supports, anchor, depth, budget, byte_budget, deadline):
    """Enumerate complete simple paths without conflating cycles, alternate links or output pages."""
    complete, steps, used_bytes = [], 0, 0
    while search and steps < budget and time.monotonic() < deadline:
        trail, edges, index, offset = search[-1]
        if trail[-1] == anchor:
            path = list(reversed(edges))
            identity = digest([trail[0], path])
            entry = dict(id=identity, target=trail[0], edge_offset=offset, edge_count=len(path), edges=[])
            end = offset
            while end < len(path) and steps < budget and time.monotonic() < deadline:
                candidate = dict(entry, edges=[*entry["edges"], path[end]])
                if used_bytes + len(encode(candidate)) > byte_budget:
                    break
                entry = candidate
                end += 1
                steps += 1
            if end == offset and path:
                break
            if used_bytes + len(encode(entry)) > byte_budget:
                break
            complete.append(entry)
            used_bytes += len(encode(entry))
            if end < len(path):
                search[-1][3] = end
                break
            search.pop()
            if not path:
                steps += 1
            continue
        choices = supports.get(trail[-1], []) if len(trail) <= depth else ()
        if index == len(choices):
            search.pop()
            steps += 1
            continue
        parent, edge = choices[index]
        search[-1][2] += 1
        steps += 1
        if parent not in trail:
            search.append([[*trail, parent], [*edges, edge], 0, 0])
    return complete, steps


def _legacy_path(parents, parent, edge):
    path = [edge]
    while parent in parents:
        parent, edge = parents[parent]
        path.append(edge)
    return list(reversed(path))


def _bounded_trace(partial, neighbors, resolve, *, filters, depth, limit, work, candidates,
                   nodes=None, examined=None, reply_bytes=REPLY_BYTES, milliseconds=2_000, path_targets=(),
                   path_work=200, database_work=None, monitor=None, legacy_paths=False):
    """Traverse verified supports and retain the exact position and accumulated spend at every budget boundary."""
    queue = deque([list(row) for row in partial["queue"]])
    visited = set(partial["visited"])
    scope_targets = dict(partial.get("scope_targets", {}))
    supports = {key: list(value) for key, value in partial.get("supports", {}).items()}
    parents = dict(partial.get("parents", {}))
    edges, output_nodes, used, scans = [], [], 0, 0
    source_rows_omitted = False
    used_bytes = 0
    monitor = monitor or TraversalWork(database_work, milliseconds)
    reason = None
    cutoff = max(0, reply_bytes - 1_536)
    while queue:
        if len(edges) >= limit:
            reason = "edge-page"
            break
        if used >= work:
            reason = "work"
            break
        if examined is not None and scans >= examined:
            reason = "examined-rows"
            break
        if time.monotonic() >= monitor.deadline:
            reason = "time"
            break
        current, level, key = queue[0]
        used += 1
        try:
            found = neighbors(current, key)
            if found is None:
                queue.popleft()
                continue
            position, body, target = found[:3]
            require(position != key, "graph producer did not advance; restart this read")
            visible = found[3] if len(found) > 3 else True
            if visible:
                scans += 1
            else:
                used -= 1
                source_rows_omitted = True
            if body is None or filters and body["relation"] not in filters:
                queue[0][2] = position
                continue
            target_view = resolve(target) if target and target not in visited else None
        except sqlite3.OperationalError:
            if not monitor.reason:
                raise
            reason = monitor.reason
            break
        if target_view and nodes is not None and len(output_nodes) >= nodes:
            reason = "node-page"
            break
        path_edge = body.get("path_edge", body["reference"])
        if target_view and legacy_paths:
            target_view = dict(target_view, depth=level + 1, path=_legacy_path(parents, current, path_edge))
        view = _row_preview({key: value for key, value in body.items() if key != "path_edge"}, "edge")
        addition = len(encode(view)) + (len(encode(target_view)) if target_view else 0) + 2
        if used_bytes + addition > cutoff:
            view = {key: view[key] for key in ("reference", "relation", "source", "target", "disposition", "qualification", "expand")
                    if key in view}
            if target_view:
                had_path = "path" in target_view
                target_view = {key: target_view[key] for key in ("reference", "expand", "id", "kind", "kb") if key in target_view}
                if had_path:
                    target_view["path_projection"] = "request this ID in path_targets for paged paths"
            addition = len(encode(view)) + (len(encode(target_view)) if target_view else 0) + 2
            if used_bytes + addition > cutoff:
                reason = "reply-bytes"
                break
        used_bytes += addition
        queue[0][2] = position
        edges.append(view)
        if target_view:
            visited.add(target)
            if legacy_paths:
                parents[target] = [current, path_edge]
            output_nodes.append(target_view)
            if level + 1 < depth:
                queue.append([target, level + 1, ""])
        if target and path_targets and body.get("disposition", "verified") == "verified":
            supports.setdefault(target, []).append([current, path_edge])
            if target_view and target_view.get("reference", {}).get("id") in path_targets:
                scope_targets[target] = target_view["reference"]["id"]
    anchor = partial.get("anchor") or (partial["queue"][0][0] if partial["queue"] else None)
    search = partial.get("path_search")
    paths, checked_paths = [], 0
    if path_targets and not queue:
        if search is None:
            search = [[[target], [], 0, 0] for target in reversed(sorted(scope_targets))]
        paths, checked_paths = _path_page(search, supports, anchor, depth, path_work, max(0, cutoff - used_bytes),
                                          monitor.deadline)
        if search:
            reason = ("time" if time.monotonic() >= monitor.deadline else
                      "path-work" if checked_paths >= path_work else "reply-bytes")
    spent = partial["spent"] + used
    past_rows = partial.get("examined", 0) + scans
    past_path = partial.get("path_spent", 0) + checked_paths
    coverage = dict(visited=len(visited), graph_depth=depth, edge_queries=used,
                    accumulated_edge_queries=spent, examined_candidates=scans, accumulated_examined=past_rows,
                    path_steps=checked_paths, accumulated_path_steps=past_path,
                    elapsed_ms=round((time.monotonic() - monitor.started) * 1000, 3),
                    classification="candidate" if candidates else "verified")
    coverage["database_work"] = dict(limit=database_work, unit="SQLite VM instructions",
                                     granularity=min(monitor.budget or monitor.GRANULARITY, monitor.GRANULARITY))
    if monitor.measure_physical and not source_rows_omitted:
        coverage["database_work"].update(observed_minimum=monitor.steps, query_calls=monitor.statements)
    else:
        coverage["database_work"]["observation"] = "private"
    more = bool(queue or search)
    continuation = (dict(queue=list(queue), visited=sorted(visited), spent=spent, examined=past_rows, anchor=anchor,
                         supports=supports, scope_targets=scope_targets, parents=parents,
                         path_search=search, path_spent=past_path)
                    if more else None)
    result = dict(nodes=output_nodes, edges=edges, coverage=coverage, limit_reason=reason, has_more=more)
    if path_targets:
        result["paths"] = paths
        result["path_targets"] = dict(requested=path_targets, reached=sorted(set(scope_targets.values())),
                                      complete=not more)
    return result, continuation


def _qualified_edge(reader, body, candidates):
    quality = reader.edge(body)
    if quality == "HIDDEN":
        return None, False
    if quality == "PASS" and body["disposition"] == "verified":
        return dict(body, qualification="PASS"), True
    if not candidates:
        return None, True
    return dict(body, disposition="candidate" if body["disposition"] == "verified" else body["disposition"],
                qualification=quality), True


def impact(store, *, ident, direction="reverse", depth=4, limit=40, work=200,
           after=None, relations=(), candidates=False, nodes=None, examined=None, reply_bytes=REPLY_BYTES,
           milliseconds=2_000, path_targets=(), path_work=200, database_work=None):
    """Follow only currently qualified edges in the selected inventory's permitted scope."""
    scope, binding, declared = graph.owner_scope(store)
    filters = _trace_limits(direction, depth, limit, work, relations)
    options = _traversal_options(nodes, examined, reply_bytes, milliseconds, path_targets, path_work, database_work)
    manifest = graph.selection(store)
    artifact = manifest["members"].get("inventory", {})
    snapshot = artifact.get("digest")
    query = ["impact", ident, direction, depth, filters, candidates, options["path_targets"]]
    partial = (_resume(store, after, binding, snapshot, query) if after
               else dict(queue=[[ident, 0, ""]], visited=[ident], spent=0, anchor=ident))
    with graph.open_member(store, manifest, "inventory") as db:
        _filter(db, scope)
        reader = reference_reader(db, store, scope)
        _check_source_pins(reader, partial.get("source_pins", {}))

        def resolve(target):
            rows = _records(db, ident=target, limit=1)
            if rows:
                record = json.loads(rows[0]["body"])
                if reader.reference(record["reference"]) == "PASS":
                    return _row_preview(record, "record")
            return None

        require(resolve(ident) is not None, "current project graph start record unavailable")

        def neighbors(current, position):
            row = _neighbors(db, current, direction, position, candidate=candidates)
            if row is None:
                return None
            edge, visible = _qualified_edge(reader, json.loads(row["body"]), candidates)
            target = row["other"] if edge and edge["qualification"] == "PASS" and edge["disposition"] == "verified" else None
            return row["id"], edge, target, visible

        with TraversalWork(database_work, milliseconds, measure_physical=False).observe(db) as monitor:
            traced, remaining = _bounded_trace(partial, neighbors, resolve, filters=filters,
                                               depth=depth, limit=limit, work=work, candidates=candidates,
                                               monitor=monitor, **options)
        if remaining:
            remaining["source_pins"] = reader.current
    reply = dict(status="FOUND", operation_version="1", capability_id="project-impact",
                 encoding="json", snapshot=snapshot, scope_current=artifact["scope"] == declared,
                 freshness="current_qualified_source_references",
                 policy_current=artifact["policy_revision"] == graph._publication_policy(store, scope),
                 direction=direction, **traced)
    if remaining:
        try:
            token = _cursor(store, binding, snapshot, query, remaining)
            reply["coverage"]["cursor"] = _cursor_details(store, token)
        except (OSError, ValueError):
            reply.update(status="INCOMPLETE", limit_reason="cursor-storage", recovery="Restart the same scoped read when storage is available.")
        else:
            fields = dict(id=ident, direction=direction, depth=depth, limit=limit, work=work, relations=filters,
                          candidates=candidates, after=token, **{key: value for key, value in options.items() if value is not None})
            reply["next"] = dict(tool="eng_sk_project_impact", arguments=fields)
    require(graph.owner_scope(store)[1] == binding, "inventory access changed during delivery")
    return reply
