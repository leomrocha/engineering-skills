"""Find the passages of the project files that agree with a request, and keep their words between two calls.

A passage is a heading, a paragraph, a list item, a table row or a block of code of a Markdown file, or one function,
method or class of a Python, TypeScript or JavaScript file. The search compares words and word forms. It runs no file, and it writes the words to
the user cache only.
"""

import ast
from collections import Counter
import importlib.util
import json
import math
import os
from pathlib import Path
import posixpath
import re
import stat
import subprocess
import textwrap
import time
from urllib.parse import unquote

from .state import (
    FUNCTION_WORDS, GENERIC_WORDS, NAMED, PASSAGE_WORD, RelatedObjects, _identifiers, _one_edit, _same_number, _script, _word_forms,
    digest, object_terms, private, require, save,
)

VERSIONS = {"documents": 4, "helpers": 7}  # Raise the number of a source when its stored words or passages change.
LANGUAGES = {**dict.fromkeys((".ts", ".tsx", ".mts", ".cts"), "TypeScript"), **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs"), "JavaScript")}
SUFFIXES = {"documents": (".md",), "helpers": (".py", ".sh", *LANGUAGES)}
TOOLS = Path("_local/tools")  # Programs that agents share. The Git of the project ignores them.
REUSE = """A program of the results does it: use it.
It fits: use it.
It almost fits, and it stands in _local/tools/ or in a file of your order: change it, keep its callers working and commit it. The project Git does not track _local/tools/, so each agent can improve these functions.
It almost fits, and its file is outside your order: leave it unchanged. Write a new function in _local/tools/, name the similar one in your report, and continue.
Nothing fits: write a new function in _local/tools/. Request an absent program or library in one entry of the project log with the component pyproject.toml. The user answers it."""
EXCERPT = 600
UNREAD_NAMES = 100  # The paths without a reader that one reply names for each suffix.
PAGE = 40  # The hits of the first page of a reply. A reader looks at the first 3 to 5 references of a search by words.
QUESTION_WORDS = frozenset("between could many may might much must out shall who whom whose".split())
# An action of a request tells little about an object. In a passage it can carry the content: "search", "update", "verify".
ACTIONS = frozenset("""
check compare continue correct examine execute fix inspect open plan prepare propose read redo repair resume retry review
search update use verify work
""".split())
STOP_WORDS = (FUNCTION_WORDS | QUESTION_WORDS) - ACTIONS
# A request names the kind of its answer with these words: "the function that ...", "which document ...".
KIND_WORDS = GENERIC_WORDS | frozenset("class document documents function functions helper helpers method methods script scripts".split())
TEST_WORDS = frozenset("test tests testing testdata fixture fixtures benchmark benchmarks".split())
PROGRAMS = frozenset(
    ".c .cc .cjs .cpp .cs .cts .go .java .jl .js .jsx .kt .lua .m .mjs .mts .php .pl .py .r .rb .rs .scala .sh .swift .ts .tsx".split())
# The label of a function that `opens_for_write` finds, and the words of a request for such functions.
WRITER = "Writer: it opens a database file to write it, or states no read-only mode."
WRITERS = frozenset(("writer", "writers"))
WRITING = WRITERS | frozenset(("write", "writes", "writing"))
DATABASE_WORDS = frozenset("base bases database databases db sqlite".split())
LINK = re.compile(r"\]\(\s*<?([^)\s>#?]+)|^\s{0,3}\[[^\]]+\]:\s*<?([^\s>#?]+)", re.M)
CAPITAL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n")
FENCE = re.compile(r"\s*(`{3,}(?!.*`)|~{3,})")
CLOSED = re.compile(rb"could not open directory '(.*?)/?': ")
LINES = re.compile(r"\r\n|\r|\n")
_SPLIT = {}


def split_word(token):
    """Return the search words of one written word. A name such as `PassageMatch` gives the name first and then its parts."""
    if token not in _SPLIT:
        if not token.isascii():
            found = [term.text for term in object_terms(token)]
        elif token.isdecimal():
            found = [token.lstrip("0") or "0"]
        elif token[0].isdecimal():
            found = [token]
        else:
            parts = CAPITAL.split(token)
            found = [part.lower() for part in ([token, *parts] if len(parts) > 1 else parts)]
        # A single letter stays: it can be the code of an object, such as the A of A-12.
        _SPLIT[token] = [word for word in found if len(word) == 1 or word not in STOP_WORDS]
    return _SPLIT[token]


def text_words(text):
    return [word for token in PASSAGE_WORD.findall(text) for word in split_word(token)]


def document_passages(name, content):
    """Return each passage: first line, last line, count of each word, and the words of its context.

    The context of a passage is the path of the file, the headings above it and the first row of its table.
    """
    found, headings, columns, lines, fence = [], [], None, [], None
    place = text_words(name)

    def close():
        if lines:
            context = [word for _, words in headings for word in words] + (columns or [])
            found.append([lines[0][0], lines[-1][0], Counter(text_words("\n".join(line for _, line in lines))),
                          list(dict.fromkeys(context + place))])
            lines.clear()

    for number, line in enumerate(LINES.split(content), 1):
        table = line.lstrip().startswith("|") and not fence
        if columns is not None and not table:
            close()
            columns = None
        if fence:
            lines.append((number, line))
            # A line of the same sign closes the block when it is at least as long and holds no other text.
            mark = line.strip()
            fence = None if len(mark) >= len(fence) and not mark.strip(fence[0]) else fence
        elif opening := FENCE.match(line):
            fence = opening[1]
            lines.append((number, line))
        elif heading := re.match(r"(#{1,6})\s+(.*)", line):
            close()
            while headings and headings[-1][0] >= len(heading[1]):
                headings.pop()
            lines.append((number, line))
            close()
            headings.append((len(heading[1]), text_words(heading[2])))
        elif not line.strip():
            close()
        else:
            if table or re.match(r"\s*(?:[-*+]|\d+[.)])\s", line):
                close()
            lines.append((number, line))
            if table and columns is None:
                close()
                columns = text_words(line)
    close()
    return found


def function_row(first, last, body, name, description, context, signature, label=""):
    """Return one function, method or class. Its name, its description and its label weigh more than its body.

    The last value is the digest of the code. Equal code has the same digest.
    """
    weights = Counter({word: 0.15 * min(count, 6) for word, count in Counter(text_words(body)).items()})
    for words, weight in ((text_words(description), 2), (text_words(label), 2), (text_words(name), 4)):
        for word in words:
            weights[word] += weight
    return [first, last, {word: round(weight, 2) for word, weight in weights.items()}, list(dict.fromkeys(context)), name,
            " ".join([signature, *SENTENCE.split(description.replace("\n", " "), 1)[0].split(), *label.split()]),
            digest(textwrap.dedent(body).strip().encode())[:20]]


def opens_for_write(node):
    """True when a function calls `connect` of SQLite and the call states no read-only mode, or a function such as `open_writer`.

    A mode that a variable gives is no stated mode. A function inside the function keeps its own calls. A function that
    receives an open connection stays without a label.
    """
    waiting = list(ast.iter_child_nodes(node))
    while waiting:
        child = waiting.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        waiting.extend(ast.iter_child_nodes(child))
        if not isinstance(child, ast.Call):
            continue
        called = child.func.attr if isinstance(child.func, ast.Attribute) else getattr(child.func, "id", "")
        if called == "connect" and "sqlite" in ast.unparse(child.func).lower():
            texts = [part.value for row in child.args for part in ast.walk(row) if isinstance(part, ast.Constant) and isinstance(part.value, str)]
            if not any(re.search(r"mode=(?:ro|memory)\b|immutable=1|^:memory:$|^$", text) for text in texts):
                return True
        words = set(text_words(called))
        if "open" in words and words & WRITING:
            return True
    return False


def program_row(name, source, description):
    """Return one row for a complete program without a function."""
    return function_row(1, len(LINES.split(source)), source, Path(name).stem, description, text_words(name), Path(name).name)


def python_passages(name, source):
    """Return a passage for each function, method and class, with its name and its first lines, and the labels of the file."""
    tree, lines, place, found = ast.parse(source), LINES.split(source), text_words(name), []

    def signature(node):
        start = min([node.body[0].lineno, *(row.lineno for row in getattr(node.body[0], "decorator_list", ()))])
        if start > node.lineno:
            return " ".join(line.strip() for line in lines[node.lineno - 1:start - 1] if not line.lstrip().startswith("#")).strip()
        return lines[node.lineno - 1].encode()[node.col_offset:node.body[0].col_offset].decode(errors="replace").strip()

    def walk(node, parents):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.append(function_row(
                    child.lineno, child.end_lineno, "\n".join(lines[child.lineno - 1:child.end_lineno]), child.name,
                    ast.get_docstring(child) or "", text_words(" ".join(parents)) + place, signature(child),
                    WRITER if not isinstance(child, ast.ClassDef) and opens_for_write(child) else ""))
                walk(child, [*parents, child.name])
            elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                walk(child, parents)

    walk(tree, [])
    if not found and tree.body:
        found.append(program_row(name, source, ast.get_docstring(tree) or ""))
    labels = [Path(name).stem, *(node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))),
              *(key.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str))]
    return found, list(dict.fromkeys(labels))


class NoReader(ValueError):
    """The environment holds no reader for the language of a file."""


def script_passages(name, source):
    """Return the passages of a TypeScript or a JavaScript file as `python_passages`, and True when the file has a syntax error.

    The comment directly above a function gives its description. A constant, a field and a property that hold a function count
    as a function with their name. The reader keeps the functions beside a syntax error. The last value of a row is the column
    of a function that starts on the line of an earlier function, and 0 for each other function.
    """
    try:
        import tree_sitter
        if LANGUAGES[Path(name).suffix.lower()] == "TypeScript":
            import tree_sitter_typescript
            grammar = getattr(tree_sitter_typescript, "language_tsx" if name.lower().endswith(".tsx") else "language_typescript")()
        else:
            import tree_sitter_javascript
            grammar = tree_sitter_javascript.language()
    except ImportError:
        raise NoReader("no reader for this language is installed") from None
    lines, place, found, labels = LINES.split(source), text_words(name), [], [Path(name).stem]
    raw = "\n".join(lines).encode()
    root = tree_sitter.Parser(tree_sitter.Language(grammar)).parse(raw).root_node

    def named(node):
        """Return the name and the function of a node, or None."""
        if node.type in SCRIPT_FUNCTIONS:
            key, value = node.child_by_field_name("name"), node
        elif node.type == "export_statement" and (value := node.child_by_field_name("value")) and value.type in SCRIPT_VALUES:
            key = value.child_by_field_name("name")  # "export default function () { ... }" gives no name.
        elif node.type in SCRIPT_HOLDERS:
            key, value = map(node.child_by_field_name, SCRIPT_HOLDERS[node.type])
            if value is None or value.type not in SCRIPT_VALUES:
                return None
            if key.type == "member_expression":
                key = key.child_by_field_name("property")
        else:
            return None
        return (raw[key.start_byte:key.end_byte].decode().strip("'\"`#") if key else "default"), value

    waiting = [(root, [], True)]
    while waiting:
        node, parents, top = waiting.pop()
        if function := named(node):
            title, value = function
            # The comment and the start of the text belong to the complete statement: "export const name = () => ...".
            whole = node
            # A further name of "var a = ..., b = ..." starts at its own text.
            while (whole.parent and whole.parent.type in SCRIPT_STATEMENTS and whole.parent.start_point[0] == whole.start_point[0]
                   and (whole.type != "variable_declarator" or whole.prev_named_sibling is None)):
                whole = whole.parent
            comments, before, line = [], whole.prev_named_sibling, whole.start_point[0]
            while before and before.type in {"comment", "decorator"} and before.end_point[0] in (line - 1, line):
                line = before.start_point[0]
                # A comment at the end of a line of code belongs to this code.
                if before.type == "comment":
                    if (left := before.prev_sibling) and left.end_point[0] == line:
                        break
                    comments.insert(0, raw[before.start_byte:before.end_byte].decode())
                before = before.prev_named_sibling
            description = "\n".join(re.sub(r"^\s*(?:/\*+|\*+/|\*|//+)\s?|\s*\*+/\s*$", "", row)
                                    for comment in comments for row in comment.split("\n")).strip()
            first, last = node.start_point[0] + 1, node.end_point[0] + 1
            body = value.child_by_field_name("body")
            signature = " ".join(raw[whole.start_byte:body.start_byte if body else node.end_byte].decode().split())
            # Several functions can stand on one line, so the words come from the text of the function.
            body = raw[node.start_byte:node.end_byte].decode()
            found.append((node.start_byte, function_row(first, last, body, title, description,
                                                        text_words(" ".join(parents)) + place, signature)))
            if top and not value.type.startswith(("class", "abstract")):
                labels.append(title)
            parents, top = [*parents, title], False
        elif node.type == "statement_block":
            top = False
        waiting.extend((child, parents, top) for child in reversed(node.named_children))
    found.sort(key=lambda pair: pair[0])
    line, begin, column = 0, 0, 1
    for start, row in found:
        if row[0] != line:
            line, begin, column = row[0], start, len(raw[raw.rfind(b"\n", 0, start) + 1:start].decode()) + 1
            row.append(0)
            continue
        column += len(raw[begin:start].decode())
        begin = start
        row.append(column)
    return [row for _, row in found], list(dict.fromkeys(labels)), root.has_error


SCRIPT_FUNCTIONS = frozenset("""
function_declaration generator_function_declaration method_definition class_declaration abstract_class_declaration
""".split())
SCRIPT_VALUES = frozenset("arrow_function function_expression generator_function class".split())
SCRIPT_HOLDERS = dict(  # The fields that give the name and the function.
    variable_declarator=("name", "value"), public_field_definition=("name", "value"), field_definition=("property", "value"),
    pair=("key", "value"), assignment_expression=("left", "right"))
SCRIPT_STATEMENTS = frozenset("export_statement lexical_declaration variable_declaration expression_statement".split())


def project_files(project, suffixes, folder=None):
    """Return the files with the given suffixes, the paths that stay unread, each folder that holds a program and each other program.

    A Git checkout gives its tracked files and its new files that no ignore rule names. Another folder gives each file
    outside hidden folders. The state folder of the harness holds no project file. The value of a file is True for a link.
    A listed file that is absent is no file of the project. A file or a folder that gives another error stays unread.
    """
    files, unread, programs, others, folder = {}, [], set(), [], folder or project
    installed = {"site-packages", "node_modules"} if ".py" in suffixes else set()

    def git(*arguments):
        # The settings of a checkout can name a program. The listing starts none.
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment["LC_ALL"] = "C"  # The names of the closed folders come from an English message.
        return subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(folder), *arguments], env=environment,
                              stdin=subprocess.DEVNULL, capture_output=True, check=False)

    def add(path):
        name = path.relative_to(project).as_posix()
        ending = path.suffix.lower()
        if ".engineering-skills" in name.split("/"):
            return
        try:
            mode = path.lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            return
        except OSError:
            if ending in suffixes:
                unread.append(name + " (file unavailable)")
            return
        if stat.S_ISLNK(mode):
            try:
                outside = not path.resolve().is_relative_to(project)
            except (OSError, RuntimeError):
                unread.append(name + " (link has no target)")
                return
            # `os.path.isdir` gives no error for a target in a folder without permission.
            if outside and (os.path.isdir(path) or ending in suffixes):
                unread.append(name + " (link leaves the project)")
            elif not outside and ending in suffixes and not os.path.isdir(path):
                files[name] = True
        elif stat.S_ISDIR(mode):
            more, gaps, places, rest = project_files(project, suffixes, path)
            files.update(more)
            unread.extend(gaps)
            programs.update(places)
            others.extend(rest)
        elif stat.S_ISREG(mode):
            if ending in PROGRAMS:
                programs.update(map(str, Path(name).parents))
                if ending not in suffixes:
                    others.append(name)
            if ending in suffixes:
                files[name] = False

    try:
        # An outer checkout can ignore the whole folder. Its listing would then be empty.
        listing = git("ls-files", "-z", "-co", "--exclude-standard", "--", ":(exclude,glob)**/.engineering-skills/**"
                      ) if git("check-ignore", "-q", ".").returncode == 1 else None
    except OSError:
        listing = None
    if listing is not None and listing.returncode == 0:
        if closed := CLOSED.findall(listing.stderr):
            # Git names a closed folder from the top of the checkout.
            top = os.fsdecode(git("rev-parse", "--show-prefix").stdout.rstrip(b"\n"))
            unread.extend((folder / os.fsdecode(name).removeprefix(top)).relative_to(project).as_posix() + " (folder unavailable)"
                          for name in closed)
        for name in sorted(set(listing.stdout.split(b"\0")) - {b""}):
            add(folder / os.fsdecode(name))
        return files, unread, programs, others
    for place, folders, names in os.walk(folder, onerror=lambda error: unread.append(
            Path(error.filename).relative_to(project).as_posix() + " (folder unavailable)")):
        if installed and "pyvenv.cfg" in names:
            folders.clear()
            continue
        folders[:] = sorted(name for name in folders if not name.startswith(".") and name not in installed)
        for name in sorted([*names, *(name for name in folders if os.path.islink(Path(place) / name))]):
            add(Path(place) / name)
    return files, unread, programs, others


def test_data(names, programs, links=None):
    """Return the files that belong to the tests of a program, each with the test folder.

    The name of the folder holds a word such as `tests` or `benchmarks`, and a program lies below it. With `links`, a file
    that a project document reaches through links stays a project document.
    """
    found = {}
    for name in names:
        parts = name.split("/")
        folder = next((place for depth, part in enumerate(parts[:-1], 1) if TEST_WORDS & set(re.split(r"[^a-z]+", part.lower()))
                       and (place := "/".join(parts[:depth])) in programs), None)
        if folder:
            found[name] = folder
    if links:
        ready = [name for name in names if name not in found]
        while ready:
            for name in links.get(ready.pop(), ()):
                if found.pop(name, None):
                    ready.append(name)
    return found


def file_stamp(path):
    row = path.stat()
    return [row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns]


def read_file(project, source, name):
    """Return the stored values of one file. A file that changes during the read gets no stamp, so the next call reads it again."""
    path = project / name
    require(path.is_file(), "no regular file")
    before, raw = file_stamp(path), path.read_bytes()
    entry = dict(stamp=before if file_stamp(path) == before else None, sha256=digest(raw))
    if source == "helpers" and Path(name).suffix.lower() == ".sh":
        content = raw.decode("utf-8-sig")
        about = next((line[1:].strip() for line in LINES.split(content) if re.match(r"#[^!]", line)), "")
        return dict(entry, passages=[program_row(name, content, about)], labels=[Path(name).stem])
    if source == "helpers" and Path(name).suffix.lower() not in LANGUAGES:
        found, labels = python_passages(name, importlib.util.decode_source(raw))
        return dict(entry, passages=found, labels=labels)
    content = raw.decode("utf-8-sig")
    if source == "helpers":
        found, labels, damaged = script_passages(name, content)
        return dict(entry, passages=found, labels=labels, **({"damaged": True} if damaged else {}))
    links = {posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(first or second)))
             for first, second in LINK.findall(content) if "://" not in (first or second)}
    return dict(entry, passages=document_passages(name, content), links=sorted(links))


def without_reader(names):
    """Name the programs that the search does not read, one text for each suffix."""
    found = {}
    for name in sorted(names):
        found.setdefault(Path(name).suffix.lower(), []).append(name)
    return [f"{len(rows)} {suffix} file{'s' * (len(rows) > 1)} (no reader for this language is installed): " + ", ".join(rows[:UNREAD_NAMES]) + (
        f" and {len(rows) - UNREAD_NAMES} more; find . -iname '*{suffix}' names each one" if len(rows) > UNREAD_NAMES else "")
        for suffix, rows in sorted(found.items())]


class Passages:
    """The passages of one source of a project. The words of an unchanged file come from the user cache."""

    def __init__(self, store, source):
        start = time.perf_counter()
        self.project, self.source, self.files, self.changed, self.texts = store.project, source, {}, set(), {}
        self.agreements, self.names = {}, {}
        names, self.unread, programs, others = project_files(store.project, SUFFIXES[source])
        if source == "helpers":
            for path in (store.project / "scripts").glob("*.py"):
                if (name := path.relative_to(store.project).as_posix()) + " (file unavailable)" not in self.unread:
                    names.setdefault(name, os.path.islink(path))
            if (store.project / TOOLS).is_dir():
                more, gaps, places, rest = project_files(store.project, SUFFIXES[source], store.project / TOOLS)
                names.update(more)
                self.unread.extend(gaps)
                programs.update(places)
                others.extend(rest)
        cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
        target = Path(cache).resolve() / "engineering-skills" / "recall" / f"{store.key}-{source}.json"
        head = f'{{"version":{VERSIONS[source]},"project":"{store.key}","sha256":"'
        kept, seen, new = self.stored(target, head), set(), 0
        for name in sorted(names, key=lambda name: (names[name], name)):
            path = store.project / name
            try:
                if source == "helpers" and names[name] and path.parent == store.project / "scripts":
                    require(False, "indirect helper")
                place = str(path.resolve() if names[name] else path)
                if place in seen:
                    continue
                entry = kept.get(name)
                if entry is None or entry["stamp"] != file_stamp(path):
                    entry, new = read_file(store.project, source, name), new + 1
            except NoReader:
                others.append(name)
                continue
            except (OSError, RuntimeError, ValueError, SyntaxError, RecursionError):
                language = {**LANGUAGES, ".sh": "Shell"}.get(path.suffix.lower(), "Python" if source == "helpers" else "UTF-8")
                self.unread.append(f"{name} (not a readable {language} file)")
                continue
            if entry.get("damaged"):
                self.unread.append(name + " (syntax error; the functions of the damaged part can be absent)")
            seen.add(place)
            self.files[name] = entry
        if source == "helpers":
            self.unread.extend(without_reader(others))
        if new or kept.keys() != self.files.keys():
            body = json.dumps(self.files, separators=(",", ":")).encode()
            try:
                private(target.parent)
                save(target, f'{head}{digest(body)}","files":'.encode() + body + b"}")
            except (OSError, ValueError):
                pass  # The cache saves time only. The next call calculates the values again.
        self.tests = test_data(self.files, programs, None if source == "helpers" else {
            name: entry["links"] for name, entry in self.files.items()})
        self.vocabulary = set().union(*(row[2] for entry in self.files.values() for row in entry["passages"]),
                                      *(text_words(" ".join(entry["labels"])) for entry in self.files.values() if "labels" in entry))
        self.reading = dict(files_read=new, files_stored=len(self.files) - new, seconds=round(time.perf_counter() - start, 2))
        self.languages = sorted({{**LANGUAGES, ".sh": "Shell"}.get(Path(name).suffix.lower(), "Python") for name in self.files}) if source == "helpers" else None

    @staticmethod
    def stored(target, head):
        """Return the stored files. An absent, damaged or foreign cache gives none."""
        try:
            raw = target.read_bytes()
        except OSError:
            return {}
        start = len(head) + 64
        lead = b'","files":'
        body = raw[start + len(lead):-1]
        if not raw.startswith(head.encode()) or raw[start:start + len(lead)] != lead or digest(body) != raw[len(head):start].decode(
                "ascii", "replace"):
            return {}
        return json.loads(body)

    def read(self, name):
        """Return the lines of a file and keep them for this search. A file that changed after the listing gets its new passages."""
        if name not in self.texts:
            self.texts[name] = []
            try:
                raw = (self.project / name).read_bytes()
                if digest(raw) != self.files[name]["sha256"]:
                    self.files[name] = read_file(self.project, self.source, name)
                    raw = (self.project / name).read_bytes()
                    require(digest(raw) == self.files[name]["sha256"], "the file changes")
                self.texts[name] = LINES.split(raw.decode("utf-8-sig", "strict" if self.source == "documents" else "replace"))
            except (OSError, RuntimeError, ValueError, SyntaxError, RecursionError):
                self.changed.add(name)
        return self.texts[name]

    def agreeing(self, word):
        """Return the words of the files that agree with one word of the request, and True when they agree by spelling only."""
        if word not in self.agreements:
            self.agreements[word] = self.compared(word)
        return self.agreements[word]

    def compared(self, word):
        if word[0].isdecimal():
            return {word} & self.vocabulary, False
        if _script(word[0]) != "word":
            return {other for other in self.vocabulary if not other.isascii() and (
                word in other or len(other) > 1 and other in word)}, False
        forms = _word_forms(word)
        found = {other for other in self.vocabulary if other[:2] == word[:2] and (other == word or forms & _word_forms(other))}
        if found:
            return found, False
        found = {other for other in self.vocabulary if not other.isdecimal() and _one_edit(word, other)}
        return found, bool(found)

    def near(self, word):
        """Return the words of the files with the beginning of a word: 4 equal letters or more, and half of the longer word."""
        def equal(other):
            return next((at for at, (left, right) in enumerate(zip(word, other)) if left != right), min(len(word), len(other)))

        if word[0].isdecimal():
            return []
        found = [(equal(other), other) for other in self.vocabulary if other[:4] == word[:4] and other != word]
        return [other for same, other in sorted(found, key=lambda row: (-row[0], len(row[1]), row[1]))
                if same >= max(4, len(word) / 2, len(other) / 2)]

    def name_words(self, name):
        """Return the words of a recorded name. Each hit of a search asks for them."""
        if name not in self.names:
            self.names[name] = self.request_words([name])
        return self.names[name]

    def request_words(self, clauses):
        """Return the words of a request that carry its content, in their order."""
        found = []
        for token in PASSAGE_WORD.findall(". ".join(clauses)):
            words = split_word(token)
            found += words[:1] if len(words) == 1 or words and words[0] in self.vocabulary else words[1:]
        return [word for word in dict.fromkeys(found) if len(word) > 1 or word.isdecimal() or not word.isascii()]


FEW_WORDS = "it holds few words of the request"


class ProgramWords(Passages):
    """The names and the descriptions of programs or libraries, for `search`. It reads no file and keeps no cache."""

    def __init__(self, rows):
        self.source, self.agreements, self.names, self.tests = "helpers", {}, {}, {}
        self.files = {name: dict(sha256="", passages=[function_row(1, 1, "", name, text, [], name)[:6]]) for name, text in rows.items()}
        self.vocabulary = set().union(*(entry["passages"][0][2] for entry in self.files.values()))


class Hit:
    """One passage that agrees with a request."""

    def __init__(self, index, name, first, last, match, *, score=0.0, named=False, text=None, row=None, weights=None, few=False,
                 held, identifier=False, writer=False):
        self.index, self.name, self.first, self.last, self.match, self.score = index, name, first, last, match, score
        self.named, self.text, self.row, self.weights = named, text, row, weights or {}
        self.pin, self.exclusion, self.few = index.files[name]["sha256"], None, few
        self.column = row[7] if row and len(row) > 7 else 0
        self.equal = 0  # The number of the other functions with the same code.
        self.identifier = named or identifier  # True when the passage names an identifier of the request.
        self.writer = writer  # True when the request asks for the writers of a database and the function has this label.
        self.words = held[2].keys() | set(held[3])  # The words of the passage and of its context.

    def order(self):
        # "stable 2" is similar to "table 2": a line that agrees by spelling only stands after the exact names.
        rank = self.match["rank"] + 3 * ("similar spelling only" in self.match["reason"]) if self.named else 0
        return not self.named, not self.writer, self.few, self.name in self.index.tests, rank, -self.score, self.name, self.first, self.column

    def passage(self):
        """Return the text of the passage from its file."""
        if self.text is None:
            self.text = "\n".join(self.index.read(self.name)[self.first - 1:self.last])
        return self.text


def other_number(request, text):
    """True when a text gives another number after the same word than the request, and no number of the request."""
    differs = False
    for row in _identifiers(object_terms(text)):
        others = [other for other in request.identifiers if _word_forms(other.word) & _word_forms(row.word)]
        if any((other.suffix == row.suffix or not other.suffix or not row.suffix) and _same_number(other, row) for other in others):
            return False
        differs |= bool(others) and not row.basis
    return differs


def search(index, ask):
    """Return the hits of one request in their order, and what the files hold of its words.

    The second value gives `absent`, the words that no passage holds, `near`, the words of the files with the same beginning as
    each absent word, and `main`. The main words are the rarest subject words of the request that give two thirds of the weight
    of all its subject words, and at least two. A similar spelling holds no word. `together` counts the hits that hold all of
    them, and `fewer` counts each other hit. A request with one subject word gives no main words.

    A line or a function that names an identifier of the request comes first, by the comparison of the recorded objects.
    With equal names, the other words of the request give the order. An identifier in more hits than the first page shows (`PAGE`) separates
    nothing when more passages hold its words than hold the rarest other subject word: its passages then come by their words.
    Then come the writers of a database, when the request holds a word of `WRITING` and a word for a database, outside the test folders.
    Then come the passages by their words. First stands a passage that holds two words of the request with one third of the
    weight of all its words that the files hold, or one word with this weight when the files hold no rarer word of the request.
    Each other passage with a word of the request comes after these, and its reason names the few words.
    A word that no passage holds removes no passage: the caller names it. One of the words is no action and no number. The
    weight of a word grows when fewer passages hold it. On 36 questions with a known
    answer, one third keeps the same answers in the first 40 hits as no minimum, with 180 in place of 299 passages of a
    document question. One half loses answers. The score is BM25: https://doi.org/10.1561/1500000019.
    """
    request, named, taken = ask.request, [], {}

    def compare(texts):
        return min((match for text in texts if (match := ask(text)) and match["rank"] <= 2), key=lambda match: match["rank"], default=None)

    if request.identifiers:
        codes = {row.word for row in request.identifiers}
        codes |= set().union(*(index.agreeing(word)[0] for word in codes),
                             (other for other in index.vocabulary if any(_one_edit(word, other) for word in codes)))
        numbers = {row.number for row in request.identifiers}
        wide = not all(map(str.isdecimal, numbers))

        def possible(row):
            """True when a passage holds the word and the number, or two numbers that can give a range or a list."""
            if not codes & row[2].keys():
                return False
            given = {word for word in row[2] if word[0].isdecimal()}
            return bool(given & numbers) or len(given) > 1 or wide and bool(given)

        for name in list(index.files):
            rows = [row for row in index.files[name]["passages"] if possible(row)]
            if index.source == "helpers":
                for row in rows:
                    if match := compare([row[4], row[5]]):
                        named.append(Hit(index, name, row[0], row[1], match, named=True, row=row, held=row))
                        taken.setdefault((name, row[0], *row[6:]), []).append(named[-1])
            elif rows:
                lines = index.read(name)
                for row in index.files[name]["passages"]:
                    if possible(row):
                        for number in range(row[0], min(row[1], len(lines)) + 1):
                            if match := compare([lines[number - 1]]):
                                named.append(Hit(index, name, number, number, match, named=True, text=lines[number - 1], held=row))
                                taken.setdefault((name, row[0]), []).append(named[-1])
    words = index.request_words(ask.clauses)
    agreed = {word: index.agreeing(word) for word in words}
    wanted = {}
    for word, (others, _) in agreed.items():
        for other in others:
            wanted.setdefault(other, []).append(word)
    found, counts, passages, length = [], Counter(), 0, 0
    for name, entry in index.files.items():
        rows = entry["passages"]
        if name.startswith("scripts/") and name.count("/") == 1 and "labels" in entry:
            rows = [*rows, [1, 1, Counter(text_words(" ".join(entry["labels"]))), text_words(name), None, entry["labels"]]]
        for row in rows:
            passages += 1
            length += sum(row[2].values())
            own = wanted.keys() & row[2].keys()
            near = wanted.keys() & set(row[3])
            label = row[4] is None if len(row) > 4 else False
            if own or near or label:
                held = {}
                for other in own:
                    for word in wanted[other]:
                        held[word] = held.get(word, 0) + row[2][other]
                above = {word for other in near for word in wanted[other]}
                counts.update(held.keys() | above)
                found.append((name, row, held, above))
    weights = {word: math.log(1 + (passages - counts[word] + 0.5) / (counts[word] + 0.5)) for word in words}
    # A single digit tells nothing about a subject, unless it belongs to a name such as "bay 4".
    codes = {part for row in request.identifiers for number in row.source for part in text_words(number)}
    weights.update((word, 0) for word in words if len(word) == 1 and word.isdecimal() and word not in codes)
    total = sum(weights.values()) or 1
    present = sum(weights[word] for word in words if counts[word])
    # A number or an action alone names no subject.
    subjects = {word for word in words if not word.isdecimal() and word not in ACTIONS} or {
        word for word in words if not word.isdecimal()}
    rarest = max((weights[word] for word in words if counts[word]), default=0)
    paths = {token.strip(".,;:!?()`'\"") for token in " ".join(ask.clauses).split()} & index.files.keys()
    average = length / passages if passages else 1
    # A match by identifiers alone names each of them in its terms.
    shares = Counter(term for hit in named if hit.match["rank"] == 2 for term in set(hit.match["terms"]))
    letters = {word for row in request.identifiers for part in (row.word, *row.source) for word in text_words(part)}
    rarest_other = min((word for word in words if word in subjects - letters and counts[word] and not agreed[word][1]),
                       key=lambda word: counts[word], default=None)
    common = {term for term, count in shares.items() if rarest_other and count > PAGE
              and min((counts[word] for word in words if word in text_words(term)), default=0) > counts[rarest_other]}

    def separates(match):
        return match["rank"] < 2 or match["rank"] == 2 and not common.issuperset(match["terms"])

    asks_writers = index.source == "helpers" and WRITING & set(words) and DATABASE_WORDS & set(words)
    # A range such as "bays 1 to 5" names bay 3 and does not hold the word 3. The reason of its hit gives this number.
    stated = {word for hit in named for word in text_words(hit.match["reason"])}
    hits, spread = [hit for hit in named if separates(hit.match)], set()
    for name, row, held, above in found:
        both = held.keys() | above
        weight = sum(weights[word] for word in both)
        size = sum(row[2].values())
        score = 0.0
        for word in both:
            count = held.get(word, 0) + (0.6 if word in above else 0)
            score += weights[word] * (0.5 if agreed[word][1] else 1) * count * 2.2 / (count + 1.2 * (0.6 + 0.4 * size / average))
        score *= (0.3 + weight / total) * (1.5 if name in paths else 1)
        script = len(row) > 4 and row[4] is None
        same = () if script else taken.get((name, row[0], *row[6:]), ())
        if clear := [hit for hit in same if separates(hit.match)]:
            more = [word for word in words if word in both and word not in letters and weights[word]]
            for hit in clear:
                hit.score = sum(weights[word] for word in more)
                if more:
                    hit.match = dict(hit.match, reason=f"{hit.match['reason']}; the passage also holds {', '.join(more)}")
            continue
        if same and rarest_other in both:
            score *= 1.5  # The passage names the identifier and holds the rarest other subject word.
        if script:
            # The file of a script agrees by the comparison of its names, as each recorded object.
            matches = [(label, match) for label in row[5] if (match := ask(label))]
            if matches:
                best = min((match for _, match in matches), key=lambda match: match["rank"])
                hits.append(Hit(index, name, 1, 1, best, score=score, named=separates(best), identifier=best["rank"] <= 2,
                                row=[*row[:5], [label for label, _ in matches]], held=row))
            continue
        if not subjects & held.keys():
            continue
        few = weight * 3 < present or len(both) == 1 and weight < rarest
        writer = asks_writers and name not in index.tests and row[5].endswith(WRITER)
        terms = [word for word in words if word in both]
        reason = "the passage holds " + ", ".join(terms)
        if close := [f"{word} ({', '.join(sorted(agreed[word][0]))})" for word in terms if agreed[word][1]]:
            reason += "; similar spelling only: " + ", ".join(close)
        if few and not writer:
            reason += "; " + FEW_WORDS
        hit = Hit(index, name, row[0], row[1], dict(rank=3, reason=reason, terms=terms), score=score, row=row, few=few and not writer,
                  weights={other: weights[word] for other, names in wanted.items() for word in names}, held=row, identifier=bool(same), writer=writer)
        if request.identifiers and other_number(request, row[5] if len(row) > 4 else hit.passage()):
            continue
        hits.append(hit)
        spread.add((name, row[0], *row[6:]))
    for key, same in taken.items():
        # The words of a passage can give no hit. Its identifier still does.
        for hit in same:
            if key not in spread and not separates(hit.match):
                hit.named = False
                hits.append(hit)
    hits.sort(key=Hit.order)
    if index.source == "helpers":
        hits = one_of_equal(index, hits)
        # A script of `scripts` that its names give stands there for the complete program too.
        given = {hit.name for hit in hits if hit.row is not None and len(hit.row) > 4 and hit.row[4] is None}
        hits = [hit for hit in hits if not (hit.name in given and hit.row is not None and len(hit.row) > 6
                                            and hit.row[5].startswith(Path(hit.name).name))]
    absent = [word for word in words if (not agreed[word][0] or agreed[word][1]) and word not in stated]
    return hits, dict(absent=absent, near={word: index.near(word) for word in absent}, main=main_words(hits, agreed, weights, passages))


def one_of_equal(index, hits):
    """Return the hits with each equal code one time, at the place of its first hit.

    The shown function is in a file of the project, or else in the file of `TOOLS` with the newest date.
    """
    same = {}
    for name, entry in index.files.items():
        for row in entry["passages"]:
            if len(row) > 6:
                same.setdefault(row[6], []).append((name, row))

    def rank(place):
        name, row = place
        return Path(name).is_relative_to(TOOLS), -(index.files[name]["stamp"] or [0] * 5)[3], name, row[0]

    found, shown = [], set()
    for hit in hits:
        key = hit.row[6] if hit.row is not None and len(hit.row) > 6 else None
        if key is None or len(same.get(key, ())) < 2:
            found.append(hit)
            continue
        if key in shown:
            continue
        shown.add(key)
        name, row = min(same[key], key=rank)
        hit.name, hit.row, hit.first, hit.last, hit.pin = name, row, row[0], row[1], index.files[name]["sha256"]
        hit.column, hit.equal, hit.text = row[7] if len(row) > 7 else 0, len(same[key]) - 1, None
        found.append(hit)
    return found


def record_search(store, text, page, total, programs=()):
    """Append one search to `searches.jsonl` of `TOOLS`. Return its call ID, or None when the file takes no line."""
    call = f"search-{time.time_ns() // 1000000}"
    row = dict(call=call, at=time.strftime("%Y-%m-%dT%H:%M:%S"), session=store.session, question=text,
               functions=[row["reference"]["id"] for row in page if row["source"] == "helpers"], programs=list(programs), total=total)
    try:
        with (store.project / TOOLS / "searches.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        return None
    return call


def main_words(hits, agreed, weights, passages):
    """Return the main words of a request with the number of hits that hold them together, or None for one subject word."""
    # The weight of a word that agrees by spelling only is the weight of an absent word.
    rare = {word: math.log(2 * passages + 2) if agreed[word][1] else weights[word]
            for word in agreed if not word.isdecimal() and word not in ACTIONS}
    subjects = {word: weight for word, weight in rare.items() if not _word_forms(word) & (KIND_WORDS | ACTIONS)}
    subjects = subjects or rare
    if len(subjects) < 2:
        return None
    main = []
    for word in sorted(subjects, key=lambda word: -subjects[word]):
        main.append(word)
        if len(main) > 1 and sum(subjects[word] for word in main) * 3 >= sum(subjects.values()) * 2:
            break
    together = sum(all(not agreed[word][1] and agreed[word][0] & hit.words for word in main) for hit in hits)
    return dict(words=main, together=together, fewer=len(hits) - together)


def names_in(hit, name):
    """True when a passage names a recorded object with all of its words."""
    index, row = hit.index, hit.row
    if row is None or not all(index.agreeing(word)[0] & row[2].keys() for word in index.name_words(name)):
        return False
    match = RelatedObjects([hit.passage()]).match(name)
    return bool(match and match["reason"].startswith(NAMED))


def excerpt(text, weights):
    """Return a text of at most `EXCERPT` characters, or the part around the sentence with the greatest weight."""
    if len(text) <= EXCERPT:
        return text
    best, start, place = (-1.0, 0, 0), 0, 0
    for mark in [*SENTENCE.finditer(text), None]:
        end = mark.start() if mark else len(text)
        value = sum(weights.get(word, 0) for word in set(text_words(text[start:end])))
        if value > best[0]:
            best = value, start, end
        start = mark.end() if mark else end
    _, start, end = best
    place = max(0, min(start - max(0, EXCERPT - (end - start)) // 2, len(text) - EXCERPT))
    return text[place:place + EXCERPT]


def complete(rows):
    """Write the text of each shown passage. Return the names of the files that changed after the search; their rows get no text."""
    changed = set()
    for row in rows:
        if (hit := row.get("hit")) is None:
            continue
        hit.index.read(hit.name)
        if hit.name in hit.index.changed or hit.index.files[hit.name]["sha256"] != hit.pin:
            changed.add(hit.name)
            row["reason"] = "the file changed during the search; read the file"
            continue
        text = hit.passage() if hit.row is None or len(hit.row) == 4 else hit.row[5]
        if isinstance(text, str):
            row["finding"] = excerpt(text, hit.weights)
            if len(row["finding"]) < len(text):
                row["finding_characters"] = len(text)
    return changed
