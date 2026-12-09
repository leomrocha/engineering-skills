"""skillcheck: list each table name, command and option that a SKILL.md names and the code lacks.

Usage: uv run python kb/skillcheck.py SKILL.md [SKILL.md ...]
Output: a line '# FILE', one line per finding, 'KIND<TAB>NAME', then a count line per file. Exit code 1 when a finding exists.

What the code reads from a SKILL.md (text between backticks, called a span):
  command  a span with a path 'kb/NAME.py' or 'scripts/NAME.py' followed by a word that starts with a lowercase
           letter. The finding 'module' names a path with no file under the repository root. The finding 'command'
           names a word that the file of the module does not hold between quotes.
  option   a token '--NAME' in a span that holds such a path. The finding 'option' names a token that the file of the
           module does not hold.
  table    a span that holds one lowercase identifier, in a sentence that holds the word table, tables, view or views.
           The finding 'table' names an identifier that no kb/*.sql file holds as a word outside comments and text
           literals (a table, a view, a column or a keyword).
The span of a placeholder (an uppercase word, a dollar sign) gives no command.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
SPAN = re.compile(r'`([^`\n]+)`')
MODULE = re.compile(r'(?<![\w/])((?:kb|scripts)/[\w.-]+\.py)\b(.*)')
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


def check_span(span, root, sources):
    """Findings (kind, name) of one span that names a command and options."""
    found = MODULE.search(span)
    if not found:
        return []
    module, rest = found.groups()
    path = root / module
    if not path.is_file():
        return [('module', module)]
    source = sources.setdefault(module, path.read_text())
    out = []
    words = rest.split()
    if words and re.fullmatch(r'[a-z][a-z0-9-]*', words[0]) and not re.search(rf'[\'"]{re.escape(words[0])}[\'"]', source):
        out.append(('command', f'{module} {words[0]}'))
    for option in OPTION.findall(rest):
        if option not in source:
            out.append(('option', f'{module} {option}'))
    return out


def check_text(text, root=ROOT):
    """The findings of one SKILL.md text: a sorted list of (kind, name), each once."""
    words, sources, found = sql_words(root), {}, set()
    for sentence in SENTENCE.split(text):
        spans = SPAN.findall(sentence)
        for span in spans:
            found.update(check_span(span, root, sources))
        if TABLE_WORD.search(sentence):
            for span in spans:
                if IDENT.fullmatch(span) and span not in words:
                    found.add(('table', span))
    return sorted(found)


def main(argv):
    status = 0
    for name in argv:
        findings = check_text(Path(name).read_text())
        print(f'# {name}')
        for kind, item in findings:
            print(f'{kind}\t{item}')
        print(f'# {len(findings)} findings')
        status = status or int(bool(findings))
    return status


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
