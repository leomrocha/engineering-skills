"""Read selected Python sources for software dependency investigations."""
import ast
from importlib.util import resolve_name
import json
from pathlib import Path
import time

from . import planning
from .state import digest

MANIFEST = "engineering-package.json"
COMMANDS = "contracts/engineering-commands.json"
ENTRY = "scripts/eng_sk.py"
DYNAMIC = {"exec", "eval", "getattr", "__import__", "importlib.import_module"}
ERRORS = (OSError, ValueError, TypeError, KeyError, SyntaxError)


def _path(root, name):
    rel = Path(name)
    if rel.is_absolute() or ".." in rel.parts or str(rel) != name or name.startswith("."):
        raise ValueError("use a direct project-relative inventory path")
    path = root / rel
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("use a regular file owned by the project")
    return path


def _module(path):
    names = path.removesuffix(".py").split("/")
    if names[-1] == "__init__":
        names.pop()
    return ".".join(names)


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _name(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


class _Reader(ast.NodeVisitor):
    def __init__(self, path, modules, symbols):
        self.path = path
        self.module = _module(path)
        self.modules = modules
        self.symbols = symbols
        self.owners = [self.module]
        self.bindings = [{}]
        self.edges = []
        self.unknown = []
        self.returned = set()

    def _record(self, output, node, relation, **cells):
        output.append(dict(source=self.owners[-1], relation=relation, path=self.path,
                           line=node.lineno, **cells))

    def _bind(self, local, target):
        names = self.bindings[-1]
        names[local] = target if local not in names or names[local] == target else None

    def _target(self, name):
        if not name:
            return None
        first, dot, rest = name.partition(".")
        for bindings in reversed(self.bindings):
            if first in bindings:
                base = bindings[first]
                return f"{base}{dot}{rest}" if base else None
        local = f"{self.module}.{name}"
        return local if local in self.symbols else None

    def visit_Import(self, node):
        for item in node.names:
            first = item.name.partition(".")[0]
            self._bind(item.asname or first, item.name if item.asname else first)
            if item.name in self.modules:
                self._record(self.edges, node, "import", target=item.name, evidence="extracted")

    def visit_ImportFrom(self, node):
        package = self.module if self.path.endswith("/__init__.py") else self.module.rpartition(".")[0]
        try:
            parent = resolve_name("." * node.level + (node.module or ""), package) if node.level else node.module
        except (ValueError, ImportError):
            return
        for item in node.names:
            if item.name == "*":
                self._record(self.unknown, node, "wildcard import")
                continue
            target = f"{parent}.{item.name}"
            self._bind(item.asname or item.name, target)
            if target in self.modules or target in self.symbols:
                self._record(self.edges, node, "import", target=target, evidence="extracted")
            elif parent in self.modules:
                self._record(self.edges, node, "import", target=parent, evidence="extracted")

    def _body(self, node, parameters=()):
        owner = f"{self.owners[-1]}.{node.name}"
        self.owners.append(owner)
        self.bindings.append(dict.fromkeys(parameters))
        for child in node.body:
            self.visit(child)
        self.bindings.pop()
        self.owners.pop()

    def visit_ClassDef(self, node):
        self._body(node)

    def visit_FunctionDef(self, node):
        args = node.args
        parameters = [item.arg for item in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
        parameters.extend(item.arg for item in (args.vararg, args.kwarg) if item)
        self._body(node, parameters)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Return(self, node):
        if isinstance(node.value, ast.Call):
            self.returned.add(id(node.value))
        self.generic_visit(node)

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._bind(target.id, None)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = _name(node.func)
        target = self._target(name)
        relation = "return call" if id(node) in self.returned else "call"
        if target in self.symbols:
            self._record(self.edges, node, relation, target=target, evidence="inferred")
        elif not name or name in DYNAMIC or target in DYNAMIC:
            self._record(self.unknown, node, "dynamic call")
        elif name.startswith("self."):
            enclosing = self.owners[-1].rpartition(".")[0]
            method = enclosing + name.removeprefix("self")
            if method in self.symbols:
                self._record(self.edges, node, relation, target=method, evidence="inferred")
            else:
                self._record(self.unknown, node, "instance method")
        elif target and target.rpartition(".")[0] in self.modules:
            self._record(self.unknown, node, "unresolved project symbol")
        self.generic_visit(node)


def _symbols(module, tree, path):
    result = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{module}.{node.name}"
            result[name] = dict(path=path, line=node.lineno)
            if isinstance(node, ast.ClassDef):
                result.update(_symbols(name, node, path))
    return result


def _command(raw, text):
    family, _, suffix = text.partition(" ")
    registered = json.loads(raw)
    terminals = {row["name"]: row.get("interfaces", {}).get("terminal", {}).get("command")
                 for row in registered["operations"]}
    for row in registered["families"]:
        for route in row["routes"]:
            if (family, suffix) == (row["slash"], route.get("suffix", "")):
                return dict(command=text, handler=row["handler"], action=route["action"],
                            declared_entry=ENTRY, terminal=terminals.get("control"), evidence=COMMANDS)
    return dict(command=text, status="command not found", evidence=COMMANDS)


def _control_dispatch(trees, declaration, symbols):
    """Recognize the Engineering Skills terminal control registration."""
    path = "harness/interface.py"
    if not declaration or declaration.get("terminal") != "eng_sk control COMMAND" or path not in trees:
        return
    body = trees[path].body
    call = next((node for node in body if isinstance(node, ast.FunctionDef) and node.name == "call"), None)
    if call is None:
        return
    sites = [node for node in ast.walk(call) if isinstance(node, ast.Call) and
             isinstance(node.func, ast.Subscript) and _name(node.func.value) == "RUN" and _name(node.func.slice) == "name"]
    registries = [node.value for node in body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                  and any(_name(target) == "RUN" for target in node.targets)]
    if len(sites) != 1 or len(registries) != 1:
        return
    candidates = [value for key, value in zip(registries[0].keys, registries[0].values)
                  if isinstance(key, ast.Constant) and key.value == "control"]
    if len(candidates) != 1 or not isinstance(candidates[0], ast.Name):
        return
    target = f"harness.interface.{candidates[0].id}"
    if target in symbols:
        return dict(source="harness.interface.call", target=target, relation="registered dispatch", path=path,
                    line=sites[0].lineno, evidence="inferred", registration_line=candidates[0].lineno)


def _installed(root, files):
    try:
        # The binding uses only project-relative runtime paths.
        path = root / ".engineering-skills/binding.json"
        if path.resolve(strict=True) != path:
            return dict(status="indirect runtime binding")
        binding = json.loads(path.read_bytes())
        if binding.get("code_binding_version") != 1:
            return dict(status="runtime binding version unsupported")
        runtime = binding["runtime_path"]
        if not Path(runtime).is_relative_to(".engineering-skills/runtime") or ".." in Path(runtime).parts:
            return dict(status="invalid runtime path")
        pins = {}
        for file, pin in files.items():
            present = _path(root / runtime, file).read_bytes()
            pins[file] = ("changed installed file" if digest(present) != binding["code_sha256"].get(file)
                          else "matches selected source" if digest(present) == pin
                          else "different source revision")
        return dict(status="checked selected paths", paths=pins)
    except ERRORS:
        return dict(status="runtime or installed entry unavailable")


def _impact(symbol, edges, nodes):
    reverse = {}
    for row in edges:
        if row["relation"] in ("call", "return call", "registered dispatch"):
            reverse.setdefault(row["target"], set()).add(row["source"])
    nodes = set(nodes) | {name for names in reverse.values() for name in names}
    route = dict(stages=[dict(id=name, prerequisites=[], required_observations=[]) for name in sorted(nodes)])
    impacts = [dict(root=dict(stage_id=target), outcome="incomplete",
                    dependents=[dict(stage_id=name) for name in sorted(names)]) for target, names in reverse.items()]
    return planning.affected_stages(route, {}, [dict(stage_id=symbol)], impacts)


def read(store, request, *, until=None):
    """Trace one selected software symbol without importing or executing code."""
    paths, selected = request.get("files"), request.get("symbol")
    if (type(paths) is not list or not paths or any(
            not isinstance(name, str) or not name.endswith(".py") for name in paths)
            or not isinstance(selected, str) or not selected):
        return dict(status="missing Python paths or symbol")
    project = store.project
    files, trees, unknown = {}, {}, []
    for path in sorted(set(paths)):
        if until is not None and time.monotonic() >= until:
            unknown.append(dict(path=path, reason="inventory time budget exhausted"))
            continue
        try:
            raw = _path(project, path).read_bytes()
            files[path] = digest(raw)
            trees[path] = ast.parse(raw)
        except ERRORS as error:
            unknown.append(dict(path=path, reason=type(error).__name__))
    manifest, command = {}, None
    for name in (MANIFEST, COMMANDS):
        try:
            data = _path(project, name).read_bytes()
            files[name] = digest(data)
            if name == MANIFEST:
                manifest = json.loads(data)
            if name == COMMANDS and isinstance(request.get("command"), str):
                command = _command(data, request["command"])
        except ERRORS as error:
            unknown.append(dict(path=name, reason=type(error).__name__))
    revision = digest(files)
    if request.get("revision", revision) != revision:
        return dict(status="stale inventory revision", revision=revision)
    symbols = {ident: row for name, tree in trees.items() for ident, row in _symbols(_module(name), tree, name).items()}
    options = [selected] if selected in symbols else sorted(
        name for name in symbols if name.rpartition(".")[2] == selected)
    if len(options) != 1:
        return dict(status="ambiguous symbol" if options else "symbol unavailable", options=options,
                    revision=revision, unknown=unknown)
    symbol, = options
    edges = []
    for path, tree in trees.items():
        reader = _Reader(path, {_module(name) for name in trees}, symbols)
        reader.visit(tree)
        edges.extend(reader.edges)
        unknown.extend(reader.unknown)
    registered = _control_dispatch(trees, command, symbols)
    if registered:
        edges.append(registered)
    affected = _impact(symbol, edges, symbols)
    reached = {row["stage"] for row in affected} | {symbol}
    related = [row for row in edges if row["source"] in reached or row["target"] in reached]
    tests = [name for name in sorted(reached) if name.startswith("tests.") and name.rpartition(".")[2].startswith("test_")]
    packaged = {name: pin for name, pin in files.items() if name in manifest.get("files", [])}
    installed = _installed(project, {name: pin for name, pin in packaged.items() if name.endswith(".py")})
    try:
        if any(digest(_path(project, name).read_bytes()) != old for name, old in files.items()):
            return dict(status="inventory sources changed during read")
    except ERRORS:
        return dict(status="inventory source unavailable during read")
    return dict(status="partial static inventory", symbol=symbol, revision=revision, files=files,
                declaration=command, packaged=sorted(packaged), installed=installed,
                symbols={name: symbols[name] for name in sorted(reached & symbols.keys())},
                edges=related, affected=[row["stage"] for row in affected], tests=tests, unknown=unknown,
                execution="no revision-bound caller execution established")
