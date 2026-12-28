"""skillcheck: list each table name, command and option that a SKILL.md names and the code lacks.

Usage: uv run python kb/skillcheck.py SKILL.md [SKILL.md ...]
Output: a line '# FILE', one line per finding, 'KIND<TAB>NAME', then a count line per file: the findings, the commands and
the commands that the code did not check, with their names. Exit code 1 when a finding exists.

What the code reads from a SKILL.md (text between backticks and each line of a fenced block, called a span):
  command  a path 'NAME.py' below kb/, scripts/, tools/, skills/, benchmarks/, installers/ or SKILL_DIR/ (the folder of
           a skill), also after a variable for a root folder such as "$PROJECT_ROOT/.agents/", with
           the words after it up to the next path or the next shell command. The finding 'module' names a path with no
           file under the repository root. The finding 'owner' names a SKILL_DIR reference without a direct owning skill.
           The finding 'command' names a first word in lower case that the file of the
           module does not hold between quotes.
  option   a token '--NAME' of a command. The finding 'option' names a token that is no option of the main parser and
           none of the subcommand that the command names. The code reads the options from the argparse calls of the file
           (parser_words). A command without a subcommand is compared with the options of each subcommand.
  table    a span that holds one lowercase identifier, in a sentence that holds the word table, tables, view or views.
           The finding 'table' names an identifier that no kb/*.sql file holds as a word outside comments and text
           literals (a table, a view, a column or a keyword).
The span of a placeholder (an uppercase word, a dollar sign) gives no command.
A file without argparse calls gives no finding for a word or an option that it does not hold. An option that a loop or a
helper of a file adds gives a finding only when the file holds no such token. The count line names each such command, and
each command with a path below another folder, as not checked.
"""
import ast
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
SPAN = re.compile(r'`([^`\n]+)`')
FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1[ \t]*$', re.M | re.S)
# A variable for a root folder and the skill folder of a client can come before the path.
MODULE = re.compile(r'(?<![\w/.${}-])(?:(?:\$?\{?(?!SKILL_DIR\b)[A-Z][A-Z_]*\}?/)?(?:\.[a-z]+/)?'
                    r'((?:kb|scripts|tools|skills|benchmarks|installers)/[\w./-]+\.py)|(\$?\{?SKILL_DIR\}?/[\w./-]+\.py))\b')
# Each path of a script. The code checks no path outside the folders of MODULE. LAUNCHER starts the script after it.
SCRIPT = re.compile(r'(?<![\w/.${}-])[$/{.\w][\w./${}-]*/[\w-]+\.py\b')
LAUNCHER = '.engineering-skills/run.py'
# The end of the words of one command. A bar before an option belongs to a usage text, for example [--a | --b].
COMMAND_END = re.compile(r'&&|\|\||;|\|(?=\s+[A-Za-z])')
SENTENCE = re.compile(r'(?<=[.!?])\s+|\n')
TABLE_WORD = re.compile(r'\b(tables?|views?)\b')
IDENT = re.compile(r'[a-z][a-z0-9_]*')
OPTION = re.compile(r'(?<![\w-])--[a-z][a-z0-9-]*')


def sql_words(root=ROOT):
    """The set of words of the kb/*.sql files, without comments and text literals: table names, view names, column
    names and SQL keywords."""
    words = set()
    for path in sorted((root / 'kb').glob('*.sql')):
        text = re.sub(r"--[^\n]*|'[^']*'", ' ', path.read_text())
        words |= set(re.findall(r'[A-Za-z_][A-Za-z0-9_]*', text))
    return words


def parser_words(source):
    """The options of each argparse parser of a file: a dict from a subcommand (None: the main parser) to its options.
    The second value is the set of options whose parser the code does not find. The third value tells that a name of an
    option or of a subcommand is no constant text. None when the file holds no argparse parser."""
    named, loose, parsers, unread = {}, set(), {}, False

    def constants(call):
        return [arg.value for arg in call.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]

    def owner(node):
        """The options set of the parser that an expression gives, or None."""
        nonlocal unread
        if isinstance(node, ast.Name):
            return parsers.get(node.id)
        if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Attribute, ast.Name)):
            return None
        if id(node) in calls:
            return calls[id(node)]
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
        keywords = {word.arg: word.value for word in node.keywords}
        found = None
        if name == 'ArgumentParser':
            helper = isinstance(keywords.get('add_help'), ast.Constant) and keywords['add_help'].value is False
            found = set() if helper else named.setdefault(None, set())
        elif name == 'add_parser':
            words = constants(node)
            unread = unread or not words
            found = named.setdefault(words[0], set()) if words else loose
        elif name in ('add_mutually_exclusive_group', 'add_argument_group'):
            found = owner(node.func.value)
        if name in ('ArgumentParser', 'add_parser'):
            parents = keywords.get('parents')
            for parent in getattr(parents, 'elts', [parents] if parents else []):
                known = owner(parent)
                # A parent can get an option after this call, so its options count for each parser.
                if known is None:
                    unread = True
                else:
                    shared.append((found, known))
        calls[id(node)] = found
        return found

    calls, shared = {}, []
    nodes = [node for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Assign, ast.Call, ast.For, ast.arg))]
    # An assignment comes before the calls of its own line, so a call reads the parser of the present variable.
    order = lambda node: ((node.lineno, 0) if not isinstance(node, ast.Call) else (node.lineno, 1))
    for node in sorted(nodes, key=order):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    parsers[target.id] = owner(node.value)
        elif isinstance(node, ast.arg):
            parsers[node.arg] = None
        elif isinstance(node, ast.For):
            for target in ast.walk(node.target):
                if isinstance(target, ast.Name):
                    parsers[target.id] = None
        elif isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument':
            words = [word for word in constants(node) if word.startswith('--')]
            unread = unread or len(constants(node)) < len(node.args)
            if any(word.arg == 'action' and ast.unparse(word.value).endswith('BooleanOptionalAction')
                   for word in node.keywords):
                words += ['--no-' + word[2:] for word in words]
            options = owner(node.func.value)
            (loose if options is None else options).update(words)
        else:
            owner(node)
    if not named:
        return None
    for options, known in shared:
        options |= known
    return named, loose, unread


def skill_owner(skill_file, root):
    """Select the direct skill file supplied by the caller."""
    if skill_file is None:
        return None
    skill = Path(skill_file).absolute()
    if (skill.name != 'SKILL.md' or skill.resolve() != skill or not skill.is_file()
            or skill.parent.parent != root / 'skills'):
        return None
    return skill.parent


def module_path(module, root, owner):
    """Resolve SKILL_DIR under its supplied owner. Explicit skill paths resolve from the root."""
    head, tail = module.split('/', 1)
    if 'SKILL_DIR' in head and owner is None:
        return None
    base = owner if 'SKILL_DIR' in head else root
    path = base / (tail if 'SKILL_DIR' in head else module)
    resolved = path.resolve()
    return resolved if resolved == path and path.is_relative_to(base) else None


def check_span(span, root, sources, commands, owner):
    """Findings (kind, name) of one span that names commands and options. commands gets each command and True when the
    code checked it."""
    paths = {match.start(): match for match in MODULE.finditer(span)}
    found = {match.start(): match for match in SCRIPT.finditer(span) if not match.group().endswith(LAUNCHER)}
    found, out = [match for _, match in sorted({**found, **paths}.items())], []
    for match, after in zip(found, [*(m.start() for m in found[1:]), len(span)]):
        module = next(filter(None, match.groups()), match.group())
        rest = COMMAND_END.split(span[match.end():after])[0].removeprefix('"')
        if re.search(r'(?<![A-Za-z])[A-Z]{2,}(?![A-Za-z])', re.sub(r'\$\{?[A-Z_]+|SKILL_DIR', '', module)):
            continue
        name = ' '.join((module + rest).split())
        if match.start() not in paths:
            commands[name] = False
            continue
        path = module_path(module, root, owner)
        if path is None or not path.is_file():
            commands[name] = True
            out.append(('owner' if path is None and 'SKILL_DIR' in module.split('/', 1)[0] else 'module', module))
            continue
        raw = path.read_bytes()
        key = owner, path, hashlib.sha256(raw).digest()
        if key not in sources:
            source = raw.decode('utf-8')
            sources[key] = source, parser_words(source)
        source, parser = sources[key]
        checked = True
        words = rest.split()
        if words and re.fullmatch(r'[a-z][a-z0-9-]*', words[0]) and \
                not re.search(rf'[\'"]{re.escape(words[0])}[\'"]', source):
            checked = parser is not None
            if checked:
                out.append(('command', f'{module} {words[0]}'))
        named, loose, unread = parser or ({}, set(), True)
        chosen = [word for word in words if word in named] or list(named)
        known = loose.union(named.get(None, ()), *(named[word] for word in chosen))
        for option in OPTION.findall(rest):
            if option in known or option == '--help' and parser:
                continue
            if parser is None or unread and re.search(rf'(?<![\w-]){option}(?![\w-])', source):
                checked = False
                continue
            out.append(('option', f'{module} {option}'))
        commands[name] = commands.get(name, True) and checked
    return out


def check_text(text, root=ROOT, commands=None, *, skill_file=None):
    """The findings of one SKILL.md text: a sorted list of (kind, name), each once. commands is an optional dict that
    gets each command of the text and True when the code checked it."""
    root = Path(root).resolve()
    owner = skill_owner(skill_file, root)
    words, sources, found = sql_words(root), {}, set()
    commands = {} if commands is None else commands
    blocks = [block for _, block in FENCE.findall(text)]
    for block in blocks:
        for line in re.sub(r'\\\n', ' ', block).splitlines():
            found.update(check_span(line, root, sources, commands, owner))
    for sentence in SENTENCE.split(FENCE.sub('', text)):
        spans = SPAN.findall(sentence)
        for span in spans:
            found.update(check_span(span, root, sources, commands, owner))
        if TABLE_WORD.search(sentence):
            for span in spans:
                if IDENT.fullmatch(span) and span not in words:
                    found.add(('table', span))
    return sorted(found)


def main(argv):
    status = 0
    for name in argv:
        commands = {}
        path = Path(name)
        findings = check_text(path.read_text(encoding='utf-8'), commands=commands, skill_file=path)
        print(f'# {name}')
        for kind, item in findings:
            print(f'{kind}\t{item}')
        unchecked = sorted(command for command, checked in commands.items() if not checked)
        print(f'# {len(findings)} findings, {len(commands)} commands, {len(unchecked)} not checked'
              + (': ' + '; '.join(unchecked) if unchecked else ''))
        status = status or int(bool(findings))
    return status


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
