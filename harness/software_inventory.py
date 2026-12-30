"""Read selected Python sources for software dependency investigations."""
import ast
from importlib.util import resolve_name
import json
from pathlib import Path
import time

from . import planning
from .state import binding_damage, digest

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


class _LexicalScope:
    def __init__(self, owner, body, parent=None, kind="module"):
        self.parent = parent
        self.kind = kind
        self.owner = owner
        # A branch-local import dominates later statements only within the same suite.
        self.direct_imports = {}
        suites = [(body, None)]
        while suites:
            statements, end = suites.pop()
            for node in statements:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    self.direct_imports[node] = end
                elif isinstance(node, ast.If):
                    for branch in (node.body, node.orelse):
                        if branch:
                            suites.append((branch, _position(branch[-1])[2:]))
        self.imports = {}
        self.bindings = set()
        self.globals = set()
        self.nonlocals = set()
        self.mutations = set()

    def binding_scope(self, name):
        scope = self
        while scope is not None:
            if scope.parent is None:
                return scope
            if name in scope.globals:
                while scope.parent is not None:
                    scope = scope.parent
                return scope
            if name not in scope.nonlocals and (name in scope.bindings or name in scope.imports):
                return scope
            scope = scope.parent
        return None

    def declaring_import(self, name):
        scope = self
        while scope is not None:
            if name in scope.imports:
                return True
            scope = scope.parent
        return False


def _position(node):
    return node.lineno, node.col_offset, node.end_lineno, node.end_col_offset


class _ModuleReceivers(ast.NodeVisitor):
    """Collect Python bindings by execution scope for explicit module member calls."""

    def __init__(self, path, tree):
        module = _module(path)
        self.package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
        self.scope = _LexicalScope(module, tree.body)
        self.scopes = [self.scope]
        self.calls = []

    def _body(self, kind, runtime_nodes, parameters=(), name=None):
        outer = self.scope
        parent = outer.parent if outer.kind == "class" else outer
        owner = f"{outer.owner}.{name}" if name else outer.owner
        scope = _LexicalScope(owner, runtime_nodes, parent, kind)
        scope.bindings.update(parameters)
        self.scope = scope
        self.scopes.append(scope)
        for node in runtime_nodes:
            self.visit(node)
        self.scope = outer

    def _defaults(self, args):
        for node in (*args.defaults, *(node for node in args.kw_defaults if node is not None)):
            self.visit(node)
        return [node.arg for node in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if node]

    def visit_FunctionDef(self, node):
        self.scope.bindings.add(node.name)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._body("function", node.body, self._defaults(node.args), name=node.name)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.scope.bindings.add(node.name)
        for expression in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(expression)
        self._body("class", node.body, name=node.name)

    def visit_Lambda(self, node):
        self._body("function", [node.body], self._defaults(node.args))

    def _comprehension(self, node, value):
        first, *rest = node.generators
        self.visit(first.iter)
        self._body("comprehension", [first.target, *first.ifs, *rest, *value])

    def visit_ListComp(self, node):
        self._comprehension(node, [node.elt])

    visit_SetComp = visit_GeneratorExp = visit_ListComp

    def visit_DictComp(self, node):
        self._comprehension(node, [node.key, node.value])

    def visit_NamedExpr(self, node):
        scope = self.scope
        while scope.kind == "comprehension":
            scope = scope.parent
        scope.bindings.add(node.target.id)
        self.visit(node.value)

    def visit_Import(self, node):
        parent = None
        if isinstance(node, ast.ImportFrom):
            try:
                parent = resolve_name("." * node.level + (node.module or ""), self.package) if node.level else node.module
            except (ValueError, ImportError):
                return
        for part in node.names:
            local = part.asname or part.name.partition(".")[0]
            if part.name == "*" or node not in self.scope.direct_imports:
                self.scope.bindings.add(local)
                continue
            module = f"{parent}.{part.name}" if parent else part.name
            prefix = module if parent or part.asname else local
            self.scope.imports.setdefault(local, set()).add(
                (prefix, module, _position(node)[:2], self.scope.direct_imports[node]))

    visit_ImportFrom = visit_Import

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.scope.bindings.add(node.id)

    def visit_Global(self, node):
        self.scope.globals.update(node.names)

    def visit_Nonlocal(self, node):
        self.scope.nonlocals.update(node.names)

    def _capture(self, node, name):
        if name:
            self.scope.bindings.add(name)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        self._capture(node, node.name)

    visit_MatchAs = visit_MatchStar = visit_ExceptHandler

    def visit_MatchMapping(self, node):
        self._capture(node, node.rest)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)) and (name := _name(node)):
            self.scope.mutations.add(name.partition(".")[0])
        self.generic_visit(node)

    def visit_Call(self, node):
        name = _name(node.func)
        if name:
            self.calls.append((self.scope, node, name))
        if name in {"setattr", "delattr"} and node.args and (target := _name(node.args[0])):
            self.scope.mutations.add(target.partition(".")[0])
        self.generic_visit(node)


def _module_calls(path, tree, modules):
    """Return exact call locations grounded in one unmodified explicit module import."""
    walker = _ModuleReceivers(path, tree)
    walker.visit(tree)
    root = walker.scopes[0]
    for scope in walker.scopes[1:]:
        changed = scope.bindings | scope.imports.keys()
        root.bindings.update(scope.globals & changed)
        for name in scope.nonlocals & changed:
            owner = scope.parent.binding_scope(name)
            if owner:
                owner.bindings.add(name)
        for name in tuple(scope.mutations):
            owner = scope.binding_scope(name)
            if owner:
                owner.mutations.add(name)

    mutated_modules = {module for scope in walker.scopes for alias in scope.mutations
                       for _, module, _, _ in scope.imports.get(alias, ())}
    resolved = []
    for scope, node, name in walker.calls:
        local, dot, member = name.partition(".")
        if not dot or not scope.declaring_import(local):
            continue
        owner = scope.binding_scope(local)
        call = dict(position=_position(node), source=scope.owner)
        imports = owner.imports.get(local, ()) if owner else ()
        if not imports or "*" in root.bindings or local in owner.bindings or local in owner.mutations:
            resolved.append(dict(call, reason="receiver binding is shadowed or ambiguous"))
            continue
        earlier = {(prefix, module) for prefix, module, position, end in imports
                   if position < call["position"][:2]
                   and (end is None or (owner is scope and call["position"][2:] <= end))}
        matches = [(target, module) for prefix, module in earlier if (
            target := f"{prefix}.{member}").rpartition(".")[0] == module]
        if not earlier:
            resolved.append(dict(call, reason="no preceding import binds this receiver"))
        elif len({prefix for prefix, _, _, _ in imports}) > 1:
            resolved.append(dict(call, reason="receiver binding is shadowed or ambiguous"))
        elif len(matches) != 1 or matches[0][1] not in modules:
            resolved.append(dict(call, reason="receiver module is unavailable in the selected source scope"))
        elif matches[0][1] in mutated_modules:
            resolved.append(dict(call, reason="imported module may have been modified"))
        else:
            resolved.append(dict(call, target=matches[0][0]))
    return resolved


class _Reader(ast.NodeVisitor):
    def __init__(self, path, modules, symbols, *, checked_calls=()):
        self.checked_calls = {row["position"]: row for row in checked_calls}
        self.path = path
        self.module = _module(path)
        self.modules = modules
        self.symbols = symbols
        self.owners = [self.module]
        self.function_scope = False
        self.bindings = [{}]
        self.edges = []
        self.unknown = []
        self.returned = set()

    def _record(self, output, node, relation, **cells):
        output.append(dict(source=self.owners[-1], relation=relation, path=self.path,
                           line=node.lineno, position=_position(node), **cells))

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
        outer_function = self.function_scope
        if outer_function:
            self._bind(node.name, owner)
        self.function_scope = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        self.owners.append(owner)
        self.bindings.append(dict.fromkeys(parameters))
        for child in node.body:
            self.visit(child)
        self.bindings.pop()
        self.owners.pop()
        self.function_scope = outer_function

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
        checked = self.checked_calls.get(_position(node))
        if checked is not None:
            if checked.get("target") in self.symbols:
                self._record(self.edges, node, relation, target=checked["target"], evidence="inferred")
            else:
                self._record(self.unknown, node, relation,
                             reason=checked.get("reason", "unresolved project symbol"))
        elif target in self.symbols:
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
    pending = [(module, tree)]
    while pending:
        owner, node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner = f"{owner}.{node.name}"
            result[owner] = dict(path=path, line=node.lineno)
        pending.extend((owner, child) for child in reversed(list(ast.iter_child_nodes(node)))
                       if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)))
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
        if binding_damage(path):
            return dict(status="damaged runtime binding")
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
    modules = {_module(name) for name in trees}
    for path, tree in trees.items():
        reader = _Reader(path, modules, symbols, checked_calls=_module_calls(path, tree, modules))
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
