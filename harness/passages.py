"""Find the passages of the project files that agree with a request, and keep their words between two calls.

A passage is a heading, a paragraph, a list item, a table row or a block of code of a Markdown file, or one function,
method or class of a Python file. The search compares words and word forms. It runs no file, and it writes the words to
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
from urllib.parse import unquote

from .state import (
    FUNCTION_WORDS, GENERIC_WORDS, NAMED, PASSAGE_WORD, RelatedObjects, _identifiers, _one_edit, _same_number, _script, _word_forms,
    digest, object_terms, private, require, save,
)

VERSION = 4  # Raise it when the stored words or passages change.
SUFFIXES = {"documents": ".md", "helpers": ".py"}
EXCERPT = 600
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
PROGRAMS = frozenset(".c .cc .cpp .cs .go .java .jl .js .jsx .kt .lua .m .php .pl .py .r .rb .rs .scala .sh .swift .ts .tsx".split())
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


def python_passages(name, source):
    """Return a passage for each function, method and class, with its name and its first lines, and the labels of the file.

    The name and the docstring of a function weigh more than its body.
    """
    tree, lines, place, found = ast.parse(source), LINES.split(source), text_words(name), []

    def first_lines(node):
        start = min([node.body[0].lineno, *(row.lineno for row in getattr(node.body[0], "decorator_list", ()))])
        if start > node.lineno:
            signature = " ".join(line.strip() for line in lines[node.lineno - 1:start - 1] if not line.lstrip().startswith("#"))
        else:
            signature = lines[node.lineno - 1].encode()[node.col_offset:node.body[0].col_offset].decode(errors="replace")
        return " ".join([signature.strip(), *SENTENCE.split((ast.get_docstring(node) or "").replace("\n", " "), 1)[0].split()])

    def walk(node, parents):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                weights = Counter({word: 0.15 * min(count, 6) for word, count in Counter(
                    text_words("\n".join(lines[child.lineno - 1:child.end_lineno]))).items()})
                for words, weight in ((text_words(ast.get_docstring(child) or ""), 2), (text_words(child.name), 4)):
                    for word in words:
                        weights[word] += weight
                found.append([child.lineno, child.end_lineno, {word: round(weight, 2) for word, weight in weights.items()},
                              list(dict.fromkeys(text_words(" ".join(parents)) + place)), child.name, first_lines(child)])
                walk(child, [*parents, child.name])
            elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                walk(child, parents)

    walk(tree, [])
    labels = [Path(name).stem, *(node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))),
              *(key.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str))]
    return found, list(dict.fromkeys(labels))


def project_files(project, suffix, folder=None):
    """Return the files with one suffix, the paths that stay unread and each folder that holds a program.

    A Git checkout gives its tracked files and its new files that no ignore rule names. Another folder gives each file
    outside hidden folders. The state folder of the harness holds no project file. The value of a file is True for a link.
    A listed file that is absent is no file of the project. A file or a folder that gives another error stays unread.
    """
    files, unread, programs, folder = {}, [], set(), folder or project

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
            if ending == suffix:
                unread.append(name + " (file unavailable)")
            return
        if stat.S_ISLNK(mode):
            try:
                outside = not path.resolve().is_relative_to(project)
            except (OSError, RuntimeError):
                unread.append(name + " (link has no target)")
                return
            # `os.path.isdir` gives no error for a target in a folder without permission.
            if outside and (os.path.isdir(path) or ending == suffix):
                unread.append(name + " (link leaves the project)")
            elif not outside and ending == suffix and not os.path.isdir(path):
                files[name] = True
        elif stat.S_ISDIR(mode):
            more, gaps, places = project_files(project, suffix, path)
            files.update(more)
            unread.extend(gaps)
            programs.update(places)
        elif stat.S_ISREG(mode):
            if ending in PROGRAMS:
                programs.update(map(str, Path(name).parents))
            if ending == suffix:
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
        return files, unread, programs
    for place, folders, names in os.walk(folder, onerror=lambda error: unread.append(
            Path(error.filename).relative_to(project).as_posix() + " (folder unavailable)")):
        if suffix == ".py" and "pyvenv.cfg" in names:
            folders.clear()
            continue
        folders[:] = sorted(name for name in folders if not name.startswith(".") and (suffix != ".py" or name != "site-packages"))
        for name in sorted([*names, *(name for name in folders if os.path.islink(Path(place) / name))]):
            add(Path(place) / name)
    return files, unread, programs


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
    if source == "helpers":
        found, labels = python_passages(name, importlib.util.decode_source(raw))
        return dict(entry, passages=found, labels=labels)
    content = raw.decode("utf-8-sig")
    links = {posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(first or second)))
             for first, second in LINK.findall(content) if "://" not in (first or second)}
    return dict(entry, passages=document_passages(name, content), links=sorted(links))


class Passages:
    """The passages of one source of a project. The words of an unchanged file come from the user cache."""

    def __init__(self, store, source):
        self.project, self.source, self.files, self.changed, self.texts = store.project, source, {}, set(), {}
        names, self.unread, programs = project_files(store.project, SUFFIXES[source])
        if source == "helpers":
            for path in (store.project / "scripts").glob("*.py"):
                if (name := path.relative_to(store.project).as_posix()) + " (file unavailable)" not in self.unread:
                    names.setdefault(name, os.path.islink(path))
        cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
        target = Path(cache).resolve() / "engineering-skills" / "recall" / f"{store.key}-{source}.json"
        head = f'{{"version":{VERSION},"project":"{store.key}","sha256":"'
        kept, seen, new = self.stored(target, head), set(), False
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
                    entry, new = read_file(store.project, source, name), True
            except (OSError, RuntimeError, ValueError, SyntaxError, RecursionError):
                self.unread.append(name + (" (not a readable Python file)" if source == "helpers" else " (not a readable UTF-8 file)"))
                continue
            seen.add(place)
            self.files[name] = entry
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

    def request_words(self, clauses):
        """Return the words of a request that carry its content, in their order."""
        found = []
        for token in PASSAGE_WORD.findall(". ".join(clauses)):
            words = split_word(token)
            found += words[:1] if len(words) == 1 or words and words[0] in self.vocabulary else words[1:]
        return [word for word in dict.fromkeys(found) if len(word) > 1 or word.isdecimal() or not word.isascii()]


FEW_WORDS = "it holds few words of the request"


class Hit:
    """One passage that agrees with a request."""

    def __init__(self, index, name, first, last, match, *, score=0.0, named=False, text=None, row=None, weights=None, few=False,
                 held):
        self.index, self.name, self.first, self.last, self.match, self.score = index, name, first, last, match, score
        self.named, self.text, self.row, self.weights = named, text, row, weights or {}
        self.pin, self.exclusion, self.few = index.files[name]["sha256"], None, few
        self.words = held[2].keys() | set(held[3])  # The words of the passage and of its context.

    def order(self):
        # "stable 2" is similar to "table 2": a line that agrees by spelling only stands after the exact names.
        rank = self.match["rank"] + 3 * ("similar spelling only" in self.match["reason"]) if self.named else 0
        return not self.named, self.few, self.name in self.index.tests, rank, -self.score, self.name, self.first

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
    Then come the passages by their words. First stands a passage that holds two words of the request with one third of the
    weight of all its words that the files hold, or one word with this weight when the files hold no rarer word of the request.
    Each other passage with a word of the request comes after these, and its reason names the few words.
    A word that no passage holds removes no passage: the caller names it. One of the words is no action and no number. The
    weight of a word grows when fewer passages hold it. On 36 questions with a known
    answer, one third keeps the same answers in the first 40 hits as no minimum, with 180 in place of 299 passages of a
    document question. One half loses answers. The score is BM25: https://doi.org/10.1561/1500000019.
    """
    request, hits, taken = ask.request, [], set()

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
                        hits.append(Hit(index, name, row[0], row[1], match, named=True, row=row, held=row))
                        taken.add((name, row[0]))
            elif rows:
                lines = index.read(name)
                for row in index.files[name]["passages"]:
                    if possible(row):
                        for number in range(row[0], min(row[1], len(lines)) + 1):
                            if match := compare([lines[number - 1]]):
                                hits.append(Hit(index, name, number, number, match, named=True, text=lines[number - 1], held=row))
                                taken.add((name, row[0]))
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
    for name, row, held, above in found:
        if (name, row[0]) in taken and not (len(row) > 4 and row[4] is None):
            continue
        both = held.keys() | above
        weight = sum(weights[word] for word in both)
        size = sum(row[2].values())
        score = 0.0
        for word in both:
            count = held.get(word, 0) + (0.6 if word in above else 0)
            score += weights[word] * (0.5 if agreed[word][1] else 1) * count * 2.2 / (count + 1.2 * (0.6 + 0.4 * size / average))
        score *= (0.3 + weight / total) * (1.5 if name in paths else 1)
        if len(row) > 4 and row[4] is None:
            # The file of a script agrees by the comparison of its names, as each recorded object.
            matches = [(label, match) for label in row[5] if (match := ask(label))]
            if matches:
                best = min((match for _, match in matches), key=lambda match: match["rank"])
                hits.append(Hit(index, name, 1, 1, best, score=score, named=best["rank"] <= 2, row=[*row[:5], [label for label, _ in matches]],
                                held=row))
            continue
        if not subjects & held.keys():
            continue
        few = weight * 3 < present or len(both) == 1 and weight < rarest
        terms = [word for word in words if word in both]
        reason = "the passage holds " + ", ".join(terms)
        if close := [f"{word} ({', '.join(sorted(agreed[word][0]))})" for word in terms if agreed[word][1]]:
            reason += "; similar spelling only: " + ", ".join(close)
        if few:
            reason += "; " + FEW_WORDS
        hit = Hit(index, name, row[0], row[1], dict(rank=3, reason=reason, terms=terms), score=score, row=row, few=few,
                  weights={other: weights[word] for other, names in wanted.items() for word in names}, held=row)
        if request.identifiers and other_number(request, row[5] if len(row) > 4 else hit.passage()):
            continue
        hits.append(hit)
    hits.sort(key=Hit.order)
    # A range such as "bays 1 to 5" names bay 3 and does not hold the word 3. The reason of its hit gives this number.
    named = {word for hit in hits if hit.named for word in text_words(hit.match["reason"])}
    absent = [word for word in words if (not agreed[word][0] or agreed[word][1]) and word not in named]
    return hits, dict(absent=absent, near={word: index.near(word) for word in absent}, main=main_words(hits, agreed, weights, passages))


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
    if row is None or not all(index.agreeing(word)[0] & row[2].keys() for word in index.request_words([name])):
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
