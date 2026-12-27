"""Read permitted source bytes into narrow, revision-independent inventory declarations."""

import ast
from bisect import bisect_right
import csv
import hashlib
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import PurePosixPath
import posixpath
import re
from threading import Lock
import tomllib
from tokenize import detect_encoding
from urllib.parse import unquote, urlsplit

PRODUCER_VERSION = "6"
STREAM_FAMILIES = {"jsonl", "csv", "tsv"}
_CSV_LIMIT = Lock()
FAMILY = {
    ".md": "markdown", ".py": "python", ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".js": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".sh": "bash", ".bash": "bash", ".sql": "sql",
    ".jsonl": "jsonl", ".ndjson": "jsonl", ".csv": "csv", ".tsv": "tsv",
}
LOCKED_PARSERS = frozenset({"markdown", "yaml", "javascript", "typescript", "bash", "sql"})
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\r\n]*)")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+([^\r\n]+)")
PRIVATE_PARTS = {".git", ".env", ".engineering-skills", ".venv"}
DECLARATION_KEYS = {"id", "name", "kind", "revision", "version", "owner", "requires-python"}
METADATA_BUDGET = 8192
PATH_KEYS = {"file", "path", "script", "skill", "profile", "implementation", "tests", "files"}
HOOK_EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStop", "SessionEnd"}
SKILL_SCRIPT = re.compile(r"(?:\$\{?SKILL_DIR\}?|SKILL_DIR)/(scripts/[A-Za-z0-9_./-]+\.py)\b")



def source_family(path):
    pp = PurePosixPath(path)
    return "uv-lock" if pp.name == "uv.lock" else FAMILY.get(pp.suffix.casefold())


class _SequenceRead:
    def __init__(self, path, stream, check):
        self.path, self.stream, self.check = path, stream, check
        self.digest = hashlib.sha256()
        self.line, self.start, self.stop = 0, 0, 0

    def __iter__(self):
        for raw in self.stream:
            self.check()
            self.digest.update(raw)
            self.line += 1
            self.start, self.stop = self.stop, self.stop + len(raw)
            yield raw

    def text(self, raw):
        return raw.decode("utf-8-sig" if self.line == 1 else "utf-8")

    def location(self, start_line=1, start_byte=0):
        return dict(path=self.path, start_line=start_line, end_line=max(start_line, self.line),
                    start_byte=start_byte, end_byte=self.stop)


def _non_json_constant(_):
    raise ValueError("non-JSON numeric constant")


def _jsonl(scan):
    counts = dict(valid_values=0, blank_lines=0, invalid_values=0)
    first_invalid = None
    for raw in scan:
        if not raw.strip():
            counts["blank_lines"] += 1
            continue
        try:
            json.loads(scan.text(raw), object_pairs_hook=unique_fields, parse_constant=_non_json_constant)
        except (ValueError, RecursionError, MemoryError):
            if first_invalid is None:
                first_invalid = scan.location(scan.line, scan.start)
            counts["invalid_values"] += 1
        else:
            counts["valid_values"] += 1
    gaps = [dict(reason="JSON Lines values invalid or could not be decoded", location=first_invalid,
                 count=counts["invalid_values"])] if first_invalid else []
    return counts, gaps


def _delimited(scan, delimiter, size):
    counts = dict(valid_rows=0, min_columns=None, max_columns=None, unclassified_physical_lines=0)
    gaps = []
    from_line, from_byte = 1, 0
    # The standard reader has a process default field limit. Set it to the observed source size so an
    # eligible row is not dropped by that default, then restore it for other readers.
    with _CSV_LIMIT:
        previous_limit = csv.field_size_limit(max(csv.field_size_limit(), size))
        try:
            source = (scan.text(raw) for raw in scan)
            for row in csv.reader(source, delimiter=delimiter, strict=True):
                fields = len(row)
                counts["valid_rows"] += 1
                smallest, largest = counts["min_columns"], counts["max_columns"]
                counts["min_columns"] = fields if smallest is None else min(smallest, fields)
                counts["max_columns"] = fields if largest is None else max(largest, fields)
                from_line, from_byte = scan.line + 1, scan.stop
        except (UnicodeError, csv.Error, MemoryError):
            for _ in scan:
                pass
            counts["unclassified_physical_lines"] = scan.line - from_line + 1
            gaps.append(dict(reason="Delimited row could not be checked; subsequent row boundaries are uncertain",
                             location=scan.location(from_line, from_byte),
                             count=counts["unclassified_physical_lines"]))
        finally:
            csv.field_size_limit(previous_limit)
    return counts, gaps


def extract_stream(path, stream, *, size, check=lambda: None):
    """Check every input row without retaining field values or constructing a dataset copy."""
    family = source_family(path)
    if family not in STREAM_FAMILIES:
        raise ValueError("no streaming inventory reader for the source family")
    scan = _SequenceRead(path, stream, check)
    counts, gaps = _jsonl(scan) if family == "jsonl" else _delimited(scan, "\t" if family == "tsv" else ",", size)
    counts["physical_lines"] = scan.line
    record = dict(kind="delimited-source-summary", key=f"{family}-structure", role=role_of(path),
                  location=scan.location(), counts=counts)
    result = dict(parser=f"stdlib-{family}", parser_version=PRODUCER_VERSION, language=family,
                  status="partial" if gaps else "complete", records=[record], links=[], gaps=gaps)
    return scan.digest.hexdigest(), result


def relative_target(path, raw):
    """Keep local paths and fragments. Network links and paths beyond the project have no inventory target."""
    if not isinstance(raw, str) or not raw or any(c in raw for c in "\\\r\n"):
        return None
    try:
        split = urlsplit(raw)
    except ValueError:
        return None
    if split.scheme or split.netloc or split.path.startswith("/") or split.query:
        return None
    decoded = unquote(split.path)
    if any(ord(char) < 32 or char == "\\" for char in decoded):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), decoded)) if decoded else path
    if target in {"", ".", ".."} or target.startswith(("../", "/")) or any(
        part in PRIVATE_PARTS or part.startswith(".env.") for part in PurePosixPath(target).parts
    ):
        return None
    return target, unquote(split.fragment) or None


class Source:
    def __init__(self, path, raw, family):
        self.path, self.raw, self.family = path, raw, family
        self.starts = [0]
        self.starts.extend(match.end() for match in re.finditer(rb"\r\n|\n|\r", raw))
        self.records, self.links, self.gaps = [], [], []
        self.metadata_left = METADATA_BUDGET

    def loc(self, first=0, stop=None):
        stop = len(self.raw) if stop is None else stop
        return dict(path=self.path, start_line=bisect_right(self.starts, first),
                    end_line=bisect_right(self.starts, max(first, stop - 1)), start_byte=first, end_byte=stop)

    def lines(self, first, stop):
        return self.loc(self.starts[first], self.starts[stop] if stop < len(self.starts) else len(self.raw))

    def gap(self, reason, location=None):
        self.gaps.append(dict(reason=reason, location=location or self.loc()))

    def record(self, kind, key, role, location, **metadata):
        self.records.append(dict(kind=kind, key=key, role=role, location=location, **metadata))

    def link(self, raw, relation, role, location, *, from_root=False, **metadata):
        target = relative_target("root" if from_root else self.path, raw)
        if target:
            path, fragment = target
            self.links.append(dict(relation=relation, target=path, fragment=fragment, role=role, location=location,
                                   **metadata))


def unique_fields(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("duplicate structured field")
        values[key] = value
    return values


def yaml_data(text):
    import yaml

    class UniqueLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node):
        return unique_fields(loader.construct_pairs(node))

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return yaml.load(text, Loader=UniqueLoader)


def role_of(path):
    parts = PurePosixPath(path).parts
    if parts[0] == "tests" or "fixtures" in parts:
        return "fixture"
    if path == "contracts/route-sections.json" or path.endswith("-index.json"):
        return "generated"
    if path == "ROADMAP.md" or "plans" in parts:
        return "plan"
    return "prose" if path.endswith(".md") else "declaration"


def record_metadata(source, value, location, pointer="", depth=0):
    """Record selected metadata and declared pointers. Never serialize arbitrary configuration values."""
    if source.metadata_left == 0:
        source.metadata_left -= 1
        source.gap("structured record work limit", location)
        return
    if source.metadata_left < 0:
        return
    source.metadata_left -= 1
    if depth > 12:
        source.gap("structured depth limit", location)
        return
    if isinstance(value, dict):
        role = role_of(source.path)
        safe = {key: value[key] for key in DECLARATION_KEYS & value.keys()
                if type(value[key]) in (str, int) and len(str(value[key])) < 160}
        kind = "structured-declaration"
        if source.path == "contracts/engineering-commands.json":
            if isinstance(value.get("slash"), str) and re.fullmatch(r"/eng_sk_[a-z0-9_]+", value["slash"]):
                kind = "command-family"
                safe["slash"] = value["slash"]
                if value.get("handler") and re.fullmatch(r"[a-z0-9_-]+", str(value["handler"])):
                    safe["handler"] = value["handler"]
            elif pointer.startswith(("/operations/", "/families/")) and isinstance(value.get("effect"), str):
                kind = "command-effect"
                safe["effect"] = value["effect"] if value["effect"] in {"read", "write"} else "unspecified"
                if re.fullmatch(r"/operations/[0-9]+", pointer) and re.fullmatch(r"[a-z][a-z0-9.-]*", str(safe.get("name"))):
                    declared = value.get("navigation")
                    if declared is not None and not isinstance(declared, dict):
                        source.gap("invalid command navigation declaration", dict(location, pointer=pointer))
                    for purpose, target in (declared.items() if isinstance(declared, dict) else ()):
                        if purpose in {"skill", "code", "test", "instruction"}:
                            source.link(target, f"command-{purpose}", "declaration", dict(location, pointer=pointer),
                                        from_root=True, command=safe["name"], declaration=pointer)
        if source.path == "engineering-package.json" and pointer.startswith("/components/") and safe.get("kind") in {"skill", "profile"}:
            kind = safe["kind"] + "-declaration"
        if safe:
            source.record(kind, pointer or "/", role, location, fields=safe)
        if pointer == "/hooks":
            for event in sorted(HOOK_EVENTS & value.keys()):
                source.record("hook-declaration", event, "declaration", location, event=event,
                              runtime_evidence="unknown")
        if source.path == "kb/mcp-catalog.json" and not pointer:
            for alias, item in sorted(value.items()):
                if isinstance(alias, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", alias):
                    target = relative_target("root", item)
                    if target and target[0].endswith((".sqlite", ".sqlite3", ".db")):
                        source.record("knowledge-catalog-alias", alias, "declaration", location,
                                      declared_source=target[0], observed_availability="unknown")
        if source.path.endswith("/agents/openai.yaml") and not pointer:
            parts = PurePosixPath(source.path).parts
            if len(parts) == 4 and parts[0] == "skills":
                source.record("skill-client-sidecar", parts[1], "metadata", location)
                source.link("../SKILL.md", "describes-skill", "metadata", location)
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            nested = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            if key in PATH_KEYS:
                for name in item if isinstance(item, list) else (item,):
                    if (isinstance(name, str) and PurePosixPath(name).suffix in FAMILY
                            and (key != "files" or source.path == "engineering-package.json")):
                        source.link(name, "declares-file", role, location,
                                    from_root=source.path.startswith("contracts/") or source.path == "engineering-package.json")
            if isinstance(item, (list, dict)):
                record_metadata(source, item, location, nested, depth + 1)
    elif isinstance(value, list):
        for index, row in enumerate(value):
            if isinstance(row, (list, dict)):
                record_metadata(source, row, location, f"{pointer}/{index}", depth + 1)


def python_locations(source):
    """Convert AST UTF-8 columns to line and byte spans in the declared input encoding."""
    encoding, _ = detect_encoding(BytesIO(source.raw).readline)
    text = source.raw.decode(encoding)
    lines = re.split(r"\r\n|\n|\r", text)

    def byte_position(line, column):
        start = source.starts[line - 1]
        if encoding == "utf-8":
            return start + column
        codec = "utf-8" if encoding == "utf-8-sig" else encoding
        if encoding == "utf-8-sig" and line == 1:
            start += 3
        utf8 = lines[line - 1].encode("utf-8")
        prefix = utf8[:column].decode("utf-8").encode(codec)
        if not source.raw.startswith(prefix, start):
            raise ValueError("Python source encoding has no exact byte span")
        return start + len(prefix)

    def locate(first_line, first_column, last_line, last_column):
        return source.loc(byte_position(first_line, first_column), byte_position(last_line, last_column))

    return locate


def python_declarations(source):
    tree = ast.parse(source.raw, filename=source.path)
    role = role_of(source.path)
    locate = python_locations(source)

    def location_for(node):
        return locate(node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)

    def hook(literal, **metadata):
        if isinstance(literal, ast.Constant) and literal.value in HOOK_EVENTS:
            source.record("hook-declaration", f"{literal.value}@{literal.lineno}", "declaration",
                          location_for(literal), event=literal.value, runtime_evidence="unknown", **metadata)

    for node in ast.walk(tree):
        if isinstance(node, ast.Dict) and source.path.startswith("installers/"):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(value, (ast.List, ast.Dict)):
                    hook(key)
        if source.path == "installers/native/activate_local.py" and isinstance(node, ast.Assign):
            if (any(isinstance(t, ast.Name) and t.id == "LIFECYCLE_EVENTS" for t in node.targets)
                    and isinstance(node.value, ast.Dict)):
                for host, events in zip(node.value.keys, node.value.values, strict=True):
                    if (isinstance(host, ast.Constant) and host.value in ("claude", "codex")
                            and isinstance(events, (ast.List, ast.Tuple))):
                        for event in events.elts:
                            hook(event, host=host.value)
        if (source.path == "installers/native/build.py" and isinstance(node, ast.For)
                and isinstance(node.iter, (ast.Tuple, ast.List)) and isinstance(node.target, ast.Name)
                and any(isinstance(item, ast.Starred) and isinstance(item.value, ast.Subscript)
                        and isinstance(item.value.value, ast.Name) and item.value.value.id == "LIFECYCLE_EVENTS"
                        for item in node.iter.elts)):
            for event in node.iter.elts:
                hook(event)
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Import, ast.ImportFrom)):
            continue
        location = location_for(node)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            source.record("python-import", f"{node.lineno}:{node.col_offset}", role, location,
                          bindings=[dict(name=part.name, alias=part.asname) for part in node.names],
                          module=getattr(node, "module", None), level=getattr(node, "level", 0))
        else:
            source.record("python-definition", f"{node.name}@{node.lineno}", role, location, name=node.name)


def front_matter(source, text, qualified):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."}), None)
    if end is None:
        source.gap("unclosed metadata preamble", source.lines(0, 1))
        return text
    location = source.lines(0, end + 1)
    source.record("front-matter", "front-matter", "metadata", location)
    if qualified:
        record_metadata(source, yaml_data("".join(lines[1:end])), location, "/front-matter")
    else:
        source.gap("YAML front matter values require a qualified parser", location)
    return "".join("\n" for _ in range(end + 1)) + "".join(lines[end + 1:])


def section(source, label, level, location):
    anchor = re.sub(r"[^\w -]", "", label.casefold()).strip().replace(" ", "-")
    source.record("document-section", f"{anchor}@{location['start_line']}", role_of(source.path),
                  location, anchor=anchor, level=level)


def example(source, language, location):
    language = language.casefold() if re.fullmatch(r"[a-zA-Z0-9_+.-]+", language) else ""
    source.record("embedded-source", f"example@{location['start_line']}", "example", location,
                  language=language or "unspecified")
    if language:
        source.gap("embedded content requires its own parser and source role", location)


def basic_markdown(source, text):
    """Available fallback for ATX headings and outer fences."""
    opened = None
    for i, line in enumerate(text.splitlines(keepends=True)):
        marker = FENCE.match(line)
        if opened is not None:
            start, token, language = opened
            if marker and marker[1][0] == token[0] and len(marker[1]) >= len(token) and not marker[2].strip():
                example(source, language, source.lines(start, i + 1))
                opened = None
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            opened = i, marker[1], next(iter(marker[2].split()), "")
        else:
            loc = source.lines(i, i + 1)
            heading = HEADING.match(line)
            if heading:
                section(source, heading[2].rstrip(" #\t"), len(heading[1]), loc)
    if opened is not None:
        example(source, opened[2], source.lines(opened[0], len(text.splitlines())))
    source.gap("Markdown fallback covers outer fences and ATX headings only")


def markdown(source, text, qualified):
    try:
        body = front_matter(source, text, qualified)
    except Exception as error:
        source.gap(f"invalid metadata preamble ({type(error).__name__})")
        body = front_matter(source, text, False)
    if not qualified:
        basic_markdown(source, body)
        return "stdlib-markdown"
    from markdown_it import MarkdownIt

    tokens = MarkdownIt("commonmark").parse(body)
    for i, token in enumerate(tokens):
        if not token.map:
            continue
        loc = source.lines(*token.map)
        if token.type == "heading_open":
            section(source, tokens[i + 1].content, int(token.tag[1:]), loc)
        elif token.type == "fence":
            example(source, next(iter(token.info.split()), ""), loc)
        elif token.type == "inline":
            for child in token.children or ():
                if child.type == "link_open":
                    source.link(child.attrGet("href"), "documents", role_of(source.path), loc)
                elif child.type == "code_inline":
                    parts = PurePosixPath(source.path).parts
                    if len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
                        for script in SKILL_SCRIPT.finditer(child.content):
                            target = relative_target(source.path, script[1])
                            if target and target[0].startswith(f"skills/{parts[1]}/scripts/"):
                                source.link(script[1], "documents-script", "prose", loc)
    return f"markdown-it-py@{version('markdown-it-py')}"


def ecmascript(source):
    from tree_sitter import Language, Parser

    if source.family == "javascript":
        import tree_sitter_javascript as grammar
        parser = Parser(Language(grammar.language()))
    else:
        import tree_sitter_typescript as grammar
        parser = Parser(Language(grammar.language_tsx() if source.path.endswith(".tsx") else grammar.language_typescript()))
    tree = parser.parse(source.raw)
    nodes = [tree.root_node]
    while nodes:
        node = nodes.pop()
        loc = source.loc(node.start_byte, node.end_byte)
        if node.is_error or node.is_missing:
            source.gap("invalid or unsupported syntax", loc)
        elif node.type in {"function_declaration", "class_declaration", "interface_declaration"}:
            name = node.child_by_field_name("name")
            if name is not None:
                identifier = source.raw[name.start_byte:name.end_byte].decode()
                source.record("code-definition", f"{identifier}@{node.start_byte}", role_of(source.path), loc,
                              name=identifier)
        elif node.type in {"import_statement", "export_statement"}:
            module = node.child_by_field_name("source")
            if module is not None:
                value = source.raw[module.start_byte + 1:module.end_byte - 1].decode()
                if value.startswith("./") or value.startswith("../"):
                    source.link(value, "imports", role_of(source.path), loc)
                else:
                    source.gap("module import has no local resolved file", loc)
        nodes.extend(reversed(node.children))
    source.gap("dynamic calls and package module resolution require separate evidence")
    return f"{grammar.__name__}@{version(grammar.__name__.replace('_', '-'))}"


_SQL_NAME = rb'(?:[A-Za-z_][A-Za-z_0-9]*|"(?:""|[^"])+")'
_SQL_VALUE = rb"""(?:[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[A-Za-z_][A-Za-z_0-9]*|'(?:''|[^'])*'|"(?:""|[^"])*")"""
_SQLITE_PRAGMA = re.compile(rb"PRAGMA\s+" + _SQL_NAME + rb"(?:\s*\.\s*" + _SQL_NAME
                            + rb")?(?:\s*=\s*" + _SQL_VALUE + rb"|\s*\(\s*" + _SQL_VALUE
                            + rb"\s*\))?\s*;?", re.I)
_SQLITE_TABLE_OPTIONS = re.compile(
    rb"(?:WITHOUT\s+ROWID(?:\s*,\s*STRICT)?|STRICT(?:\s*,\s*WITHOUT\s+ROWID)?)\s*;?", re.I)
_SQLITE_KEY_COLUMN = re.compile(rb"^[\s,]*(key)\s+(?:text|integer|real|blob|numeric|int|any)\b", re.I)


def _sqlite_table_option(raw, node):
    previous = node.prev_named_sibling
    return (node.parent.type == "program" and previous is not None and previous.type == "statement"
            and not raw[previous.end_byte:node.start_byte].strip()
            and any(child.type == "create_table" for child in previous.named_children)
            and _SQLITE_TABLE_OPTIONS.fullmatch(raw[node.start_byte:node.end_byte].strip()))


def _sqlite_key_column(raw, node, parser):
    """Check a non-reserved SQLite column name with an equivalent quoted parser input."""
    match = _SQLITE_KEY_COLUMN.match(raw[node.start_byte:node.end_byte])
    if not match or node.parent.type not in {"column_definitions", "constraints"}:
        return False
    table = node.parent
    while table is not None and table.type != "create_table":
        table = table.parent
    if table is None:
        return False
    start, end = (node.start_byte + offset for offset in match.span(1))
    quoted = raw[table.start_byte:start] + b'"' + raw[start:end] + b'"' + raw[end:table.end_byte]
    return not parser.parse(quoted).root_node.has_error


def dialect_structure(source):
    """Read Bash and SQL syntax, including selected SQLite forms, without execution."""
    from tree_sitter import Language, Parser

    if source.family == "bash":
        import tree_sitter_bash as grammar
    else:
        import tree_sitter_sql as grammar

    parser = Parser(Language(grammar.language()))
    root = parser.parse(source.raw).root_node
    sqlite_forms = {}
    if source.family == "sql":
        for node in root.named_children:
            if node.is_error and _SQLITE_PRAGMA.fullmatch(source.raw[node.start_byte:node.end_byte].strip()):
                sqlite_forms[node.start_byte] = "sqlite-pragma"
            elif node.is_error and _sqlite_table_option(source.raw, node):
                sqlite_forms[node.start_byte] = "sqlite-table-option"
    pending = [root]
    while pending:
        node = pending.pop()
        loc = source.loc(node.start_byte, node.end_byte)
        if node.is_error or node.is_missing:
            syntax = sqlite_forms.get(node.start_byte) if node.is_error else None
            if syntax:
                source.record("syntax-statement", f"{syntax}@{node.start_byte}", role_of(source.path), loc, syntax=syntax)
                continue
            if sqlite_forms and node.is_error and _sqlite_key_column(source.raw, node, parser):
                source.record("syntax-statement", f"sqlite-column@{node.start_byte}", role_of(source.path), loc,
                              syntax="sqlite-column")
                continue
            source.gap("invalid or unsupported dialect syntax", loc)
        elif node.type == "heredoc_body":
            source.record("shell-literal", f"heredoc@{node.start_byte}", "literal", loc)
            continue
        elif node.type in {"command", "create_table", "create_view", "alter_table", "select", "insert", "update", "delete"}:
            source.record("syntax-statement", f"{node.type}@{node.start_byte}", role_of(source.path), loc,
                          syntax=node.type)
        pending.extend(reversed(node.children))
    source.gap("runtime behavior and dialect semantics need separate evidence")
    return f"{grammar.__name__}@{version(grammar.__name__.replace('_', '-'))}"


def extract(path, data, *, qualified=LOCKED_PARSERS):
    """Extract normal source structure after the caller checks permission. Keep original bytes at their owner."""
    family = source_family(path) or "unknown"
    if family in STREAM_FAMILIES:
        return extract_stream(path, BytesIO(data), size=len(data))[1]
    source = Source(path, data, family)
    parser = "none"
    try:
        text = data.decode("utf-8") if family != "python" else None
        if family == "python":
            parser = "python-ast"
            python_declarations(source)
        elif family == "markdown":
            try:
                parser = markdown(source, text, family in qualified)
            except ImportError:
                source.gap("MarkdownIt is unavailable in this runtime")
                parser = markdown(source, text, False)
        elif family == "uv-lock":
            parser = "stdlib-tomllib"
            metadata = tomllib.loads(text)
            fields = {key: metadata[key] for key in ("version", "revision", "requires-python")
                      if type(metadata.get(key)) in (str, int) and len(str(metadata[key])) < 160}
            if fields:
                source.record("lock-metadata", "uv-lock-header", "metadata", source.loc(), fields=fields)
            source.gap("lock dependencies and installed package state need separate evidence")
        elif family in {"json", "toml", "yaml"} and (family != "yaml" or family in qualified):
            parser = {"json": "stdlib-json", "toml": "stdlib-tomllib", "yaml": "pyyaml"}[family]
            decoder = {"json": lambda text: json.loads(text, object_pairs_hook=unique_fields),
                       "toml": tomllib.loads, "yaml": yaml_data}[family]
            record_metadata(source, decoder(text), source.loc())
            if family == "yaml":
                parser = f"pyyaml@{version('pyyaml')}"
        elif family in {"javascript", "typescript"} and family in qualified:
            parser = ecmascript(source)
        elif family in {"bash", "sql"} and family in qualified:
            parser = dialect_structure(source)
        else:
            reason = "parser lacks package qualification for this caller" if family in LOCKED_PARSERS else "no supported parser"
            source.gap(reason)
    except (UnicodeError, ValueError, SyntaxError, ImportError) as error:
        source.gap(f"source extraction unavailable ({type(error).__name__})")
    except Exception as error:
        if not type(error).__module__.startswith("yaml."):
            raise
        source.gap(f"source extraction unavailable ({type(error).__name__})")
    status = "complete" if not source.gaps else "partial" if parser != "none" or source.records else "unsupported"
    return dict(parser=parser, parser_version=PRODUCER_VERSION, language=family, status=status,
                records=source.records, links=source.links, gaps=source.gaps)
