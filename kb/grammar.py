"""Read a text with a versioned language: GBNF grammar, fields, records, and checks apart from the syntax.

GBNF means GGML Backus-Naur Form. A language definition is one file NAME.language.json that names its grammar files, its
fields and its records. The verdict of a grammar proves that a text fits this grammar, and no more. The program writes no
file, starts no model and runs no text of a grammar, a definition or a sentence. docs/controlled-language.md describes the
definition format and each reply.

Usage: python -B kb/grammar.py COMMAND
  languages                        the known languages, the unreadable definitions and the conflicts
  read --language ID@REVISION      tree, fields and records of the text of --text, --file or standard input
  check --language ID@REVISION --case FILE   the reply of read, and nine checks apart from the syntax
  test --language ID@REVISION      the problems of the grammar and the cases of the definition
  compare --old ID@REVISION --new ID@REVISION [--texts FILE]   the difference of two revisions on the same texts
  compose --language ID@REVISION   the joined grammar text of all components
Definitions: kb/controlled-language/ of the package, engineering-languages/ of the current folder, and --definition FILE.
--native PROGRAM or GBNF_VALIDATOR names test-gbnf-validator of llama.cpp for a comparison of the verdicts.
"""
import argparse
from collections import deque
from decimal import Decimal
import hashlib
from itertools import combinations
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import resource_model
from checks import record_stop
from resource_store import parse_json, read_json
import units
sys.path.append(str(Path(__file__).resolve().parents[1]))
from harness.flags import flags, sentence

PACKAGE = Path(__file__).resolve().parent / 'controlled-language'
PROJECT = 'engineering-languages'
PROVES = 'the text fits this grammar, and no more'
SECONDS = 600
LAYERS = ('user', 'expression', 'procedure', 'interface')
STATEMENTS = ('instruction', 'claim', 'observation', 'inference', 'decision')
TYPES = ('text', 'number', 'integer', 'boolean', 'unit', 'string')
NOTES = ('unused_rule', 'no_digest')


class Refusal(Exception):
    """The command gives no reply. The message is one line."""


class Fault(Exception):
    """A form outside the GBNF subset: the offset in the grammar text and the reason."""


class OutOfTime(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# GBNF text to rules

BLANK, LINES = re.compile(r'(?:[ \t]|#[^\r\n]*)*'), re.compile(r'(?:[ \t\r\n]|#[^\r\n]*)*')
NAME, HEAD = re.compile(r'[A-Za-z0-9-]+'), re.compile(r'^[ \t]*[A-Za-z0-9-]+[ \t]*::=', re.M)
COUNT = re.compile(r'\{[ \t]*([0-9]+)[ \t]*(?:(,)[ \t]*([0-9]+)?[ \t]*)?\}')
HEX = {'x': 2, 'u': 4, 'U': 8}
ESCAPE = {'t': '\t', 'r': '\r', 'n': '\n', '\\': '\\', '"': '"', '[': '[', ']': ']'}


class Rule:
    """One production. alternatives is a list of sequences, and an item of a sequence is (kind, value, low, high).

    The kinds: text (string), set (negated, ranges, source), rule (name) and group (Group). high is None without an upper
    bound. tokens is the form that two equal definitions share. spans holds the places of the rule names in source."""

    def __init__(self, name, line):
        self.name, self.line, self.file = name, line, None
        self.alternatives, self.groups, self.tokens, self.spans, self.source = [[]], [], [], [], ''


class Group:
    def __init__(self, alternatives, owner):
        self.alternatives, self.name, self.line, self.file = alternatives, owner.name, owner.line, None


def _char(text, at):
    """(character, next offset) of a literal or of a character class."""
    if at >= len(text):
        raise Fault(at, 'the grammar ends inside a literal or a character class')
    if text[at] != '\\':
        return text[at], at + 1
    kind = text[at + 1:at + 2]
    if kind in ESCAPE:
        return ESCAPE[kind], at + 2
    if kind not in HEX:
        raise Fault(at, f'unknown escape \\{kind}')
    digits = text[at + 2:at + 2 + HEX[kind]]
    if not re.fullmatch('[0-9A-Fa-f]{%d}' % HEX[kind], digits):
        raise Fault(at, f'\\{kind} needs {HEX[kind]} hexadecimal digits')
    if int(digits, 16) > sys.maxunicode:
        raise Fault(at, f'\\{kind}{digits} is no code point')
    return chr(int(digits, 16)), at + 2 + HEX[kind]


def _literal(text, at):
    found = []
    at += 1
    while text[at:at + 1] != '"':
        char, at = _char(text, at)
        found.append(char)
    return ''.join(found), at + 1


def _set(text, start):
    at = start + 1
    negated = text[at:at + 1] == '^'
    at += negated
    ranges = []
    while text[at:at + 1] != ']':
        place = at
        low, at = _char(text, at)
        high = low
        if text[at:at + 1] == '-' and text[at + 1:at + 2] != ']':
            high, at = _char(text, at + 1)
        if high < low:
            raise Fault(place, f'the range {text[place:at]} ends before its start')
        ranges.append((low, high))
    if not ranges:
        raise Fault(start, 'an empty character class')
    return (negated, tuple(ranges), text[start:at + 1]), at + 1


def _rule(text, start):
    """(rule, offset after it) of the definition at start."""
    name = NAME.match(text, start)
    if not name:
        raise Fault(start, f'a rule name is expected, and {text[start]!r} stands there')
    rule = Rule(name.group(), text.count('\n', 0, start) + 1)
    at = BLANK.match(text, name.end()).end()
    if text[at:at + 3] != '::=':
        raise Fault(at, f"'::=' is expected after the rule name {rule.name}")
    rule.spans.append((0, name.end() - start))
    end, at = at + 3, LINES.match(text, at + 3).end()
    sequences, opened = rule.alternatives, []

    def add(kind, value, token):
        sequences[-1].append((kind, value, 1, 1))
        rule.tokens.append(token)

    while at < len(text):
        char, place = text[at], at
        if char == '"':
            value, at = _literal(text, at)
            add('text', value, ('text', value))
        elif char == '[':
            value, at = _set(text, at)
            add('set', value, ('set', value[:2]))
        elif char == '.':
            at += 1
            add('set', (True, (), '.'), ('set', (True, ())))
        elif found := NAME.match(text, at):
            at = found.end()
            rule.spans.append((place - start, at - start))
            add('rule', found.group(), ('rule', found.group()))
        elif char == '(':
            at += 1
            opened.append((sequences, place))
            sequences = [[]]
            rule.tokens.append(char)
        elif char == '|':
            at += 1
            sequences.append([])
            rule.tokens.append(char)
        elif char == ')' and opened:
            at += 1
            group = Group(sequences, rule)
            rule.groups.append(group)
            sequences = opened.pop()[0]
            add('group', group, char)
        elif char in '*+?{':
            if char == '{':
                found = COUNT.match(text, at)
                if not found:
                    raise Fault(at, 'a repetition has the form {m}, {m,} or {m,n}')
                at = found.end()
                low = int(found[1])
                high = low if not found[2] else int(found[3]) if found[3] else None
                if high is not None and high < low:
                    raise Fault(place, f'the repetition {found.group()} ends below its start')
            else:
                at += 1
                low, high = {'*': (0, None), '+': (1, None), '?': (0, 1)}[char]
            if not sequences[-1] or sequences[-1][-1][:2] == ('text', ''):
                raise Fault(place, f'the repetition {text[place:at]} needs an item before it')
            kind, value, *counts = sequences[-1].pop()
            if counts != [1, 1]:
                group = Group([[(kind, value, *counts)]], rule)
                rule.groups.append(group)
                kind, value = 'group', group
            sequences[-1].append((kind, value, low, high))
            rule.tokens.append(('repeat', low, high))
        else:
            break
        end = at
        # A line break continues a rule inside a group and after a bar.
        at = (LINES if opened or char == '|' else BLANK).match(text, at).end()
    if opened:
        raise Fault(opened[-1][1], 'the parenthesis has no end')
    if at < len(text) and text[at] not in '\r\n':
        raise Fault(at, f'{text[at]!r} is no GBNF form at this place')
    rule.source = text[start:end]
    return rule, LINES.match(text, at).end()


def read_grammar(text, name):
    """(rules, problems) of one GBNF text. The rules keep their order, and a repeated rule stands twice."""
    rules, problems, at = [], [], LINES.match(text).end()
    while at < len(text):
        try:
            rule, after = _rule(text, at)
            rule.file = name
            for group in rule.groups:
                group.file = name
            rules.append(rule)
            at = after
        except Fault as fault:
            offset, reason = fault.args
            problems.append(_problem('grammar_syntax', name, text.count('\n', 0, offset) + 1, reason=reason))
            following = HEAD.search(text, max(text.find('\n', at) + 1 or len(text), text.rfind('\n', 0, offset) + 1))
            at = following.start() if following else len(text)
            at = BLANK.match(text, at).end()
    return rules, problems


def _problem(kind, file, line=None, rule=None, reason=None, **more):
    row = dict(kind=kind, file=str(file), line=line, rule=rule, reason=reason, stops=kind not in NOTES, **more)
    return {key: value for key, value in row.items() if value is not None}


# Composition and the check of a grammar

def compose(components):
    """Join (name, text, prefix) components: dict(text, rules, shared, problems).

    With a prefix, the rule root gets the name of the prefix, and each other rule gets the prefix before its name."""
    chosen, shared, problems = {}, [], []
    for index, (name, text, prefix) in enumerate(components):
        found, faults = read_grammar(text, name)
        problems += faults
        own = {}
        for rule in found:
            def renamed(old):
                return old if prefix is None else prefix if old == 'root' else f'{prefix}-{old}'
            if rule.name in own:
                problems.append(_problem('repeated_rule', name, rule.line, rule.name,
                                         f'{name} line {own[rule.name]} defines the same rule'))
                continue
            own[rule.name] = rule.line
            parts, at = [], 0
            for start, end in rule.spans:
                parts += [rule.source[at:start], renamed(rule.source[start:end])]
                at = end
            source = ''.join(parts) + rule.source[at:]
            tokens = [('rule', renamed(token[1])) if token[0] == 'rule' else token for token in rule.tokens]
            key = renamed(rule.name)
            earlier = chosen.get(key)
            if earlier is None:
                chosen[key] = dict(source=source, tokens=tokens, file=name, line=rule.line, index=index)
            elif earlier['tokens'] == tokens:
                shared.append(dict(rule=key, files=[earlier['file'], name]))
            else:
                problems.append(_problem('repeated_rule', name, rule.line, key,
                                         f"{earlier['file']} line {earlier['line']} gives this rule another definition"))
    joined = ''.join(row['source'] + '\n' for row in chosen.values())
    rules = {}
    for rule in read_grammar(joined, '')[0]:
        place = chosen[rule.name]
        for part in (rule, *rule.groups):
            part.file, part.line = place['file'], place['line']
        rules[rule.name] = rule
    # A line that is no rule explains each absent rule.
    if not any(row['kind'] == 'grammar_syntax' for row in problems):
        problems += _faults(rules, chosen, components[0][0] if components else '')
    return dict(text=joined, rules=rules, shared=shared, problems=problems)


def _nullable(rules):
    """The rules and the groups that can hold the empty text."""
    empty, parts = set(), [part for rule in rules.values() for part in (*rule.groups, rule)]
    changed = True
    while changed:
        changed = False
        for part in parts:
            if part not in empty and any(all(_skips(item, rules, empty) for item in row) for row in part.alternatives):
                empty.add(part)
                changed = True
    return empty


def _inner(item, rules):
    return rules.get(item[1]) if item[0] == 'rule' else item[1] if item[0] == 'group' else None


def _skips(item, rules, empty):
    return item[2] == 0 or item[1] == '' or _inner(item, rules) in empty


def _references(rule):
    return [value for kind, value in (token for token in rule.tokens if len(token) == 2) if kind == 'rule']


def _faults(rules, chosen, first):
    problems = []
    if 'root' not in rules or chosen['root']['index'] != 0:
        problems.append(_problem('no_root', first, rule='root', reason='the first component defines no rule root'))
    for rule in rules.values():
        for name in dict.fromkeys(_references(rule)):
            if name not in rules:
                problems.append(_problem('undefined_rule', rule.file, rule.line, name, f'the rule {rule.name} uses it, and no component defines it'))
    empty, edges = _nullable(rules), {}
    looped = {}
    for rule in rules.values():
        for part in (rule, *rule.groups):
            edges[part] = set()
            for row in part.alternatives:
                leading = True
                for item in row:
                    inner = _inner(item, rules)
                    if item[3] is None and (item[1] == '' or inner in empty):
                        looped.setdefault(rule.name, (rule, 'an unlimited repetition holds an item that can be empty'))
                    if leading and inner is not None:
                        edges[part].add(inner)
                    leading = leading and _skips(item, rules, empty)
    # A part without a way in or without a way out belongs to no cycle.
    kept = dict(edges)
    while True:
        targets = set().union(*kept.values()) if kept else set()
        before, kept = kept, {part: out & kept.keys() for part, out in kept.items() if part in targets and out & kept.keys()}
        if len(before) == len(kept):
            break
    for part in kept:
        seen, work = set(), [part]
        while work:
            for target in kept[work.pop()]:
                if target not in seen:
                    seen.add(target)
                    work.append(target)
        if part in seen:
            looped.setdefault(part.name, (part, 'the rule starts with itself'))
    problems += [_problem('left_recursion', part.file, part.line, name, reason) for name, (part, reason) in looped.items()]
    if 'root' in rules:
        used, work = {'root'}, ['root']
        while work:
            for name in _references(rules[work.pop()]):
                if name in rules and name not in used:
                    used.add(name)
                    work.append(name)
        problems += [_problem('unused_rule', rule.file, rule.line, name, 'the rule root does not reach it')
                     for name, rule in rules.items() if name not in used]
    return problems


# Parser: a chart after Earley over the states of an automaton for each rule

class Automaton:
    """The rules as states. A repetition is a loop of states, so its length needs no nested call."""

    def __init__(self, rules, length, clock):
        # A move is (negated, ranges, source or rest of the literal, True for a literal, target).
        self.silent, self.moves, self.calls, self.owner = [], [], [], []
        self.entry, self.exit, self.nested, self.rows, self.steps = {}, set(), set(), {}, {}
        empty = _nullable(rules)
        self.empty = {part.name for part in empty if isinstance(part, Rule)}
        for rule in rules.values():
            first, last = self.state(rule.name), self.state(rule.name)
            self.entry[rule.name] = first
            self.exit.add(last)
            work = [(rule.alternatives, first, last)]
            while work:
                alternatives, start, end = work.pop()
                for row in alternatives:
                    at = start
                    for item in row:
                        clock()
                        kind, value, low, high = item
                        if value != '' and _inner(item, rules) not in empty:
                            # Each copy takes a character, so a text holds no more copies than characters.
                            low, high = min(low, length + 1), None if high is None else min(high, length + 1)

                        def copy(source, target):
                            if kind == 'group':
                                work.append((value.alternatives, source, target))
                            elif kind == 'rule':
                                self.calls[source].append((value, target))
                                self.nested.add(rule.name)
                            elif kind == 'set':
                                self.moves[source].append((*value, False, target))
                            else:
                                for place, char in enumerate(value):
                                    after = target if place == len(value) - 1 else self.state(rule.name)
                                    self.moves[source].append((False, ((char, char),), value[place:], True, after))
                                    source = after
                                if not value:
                                    self.silent[source].append(target)

                        for _ in range(low):
                            clock()
                            after = self.state(rule.name)
                            copy(at, after)
                            at = after
                        if high is None:
                            loop = self.state(rule.name)
                            self.silent[at].append(loop)
                            copy(loop, loop)
                            at = loop
                        elif high > low:
                            done = self.state(rule.name)
                            for _ in range(high - low):
                                clock()
                                after = self.state(rule.name)
                                self.silent[at].append(done)
                                copy(at, after)
                                at = after
                            self.silent[at].append(done)
                            at = done
                    self.silent[at].append(end)

    def state(self, rule):
        for table in (self.silent, self.moves, self.calls):
            table.append([])
        self.owner.append(rule)
        return len(self.owner) - 1

    def row(self, state):
        """(moves, calls, final) of a state with each state that it reaches without a character."""
        found = self.rows.get(state)
        if found is None:
            seen, work, moves, calls = {state}, [state], [], []
            while work:
                at = work.pop()
                moves += self.moves[at]
                calls += self.calls[at]
                for target in self.silent[at]:
                    if target not in seen:
                        seen.add(target)
                        work.append(target)
            found = self.rows[state] = moves, calls, not seen.isdisjoint(self.exit)
        return found

    def step(self, state, char):
        found = self.steps.get((state, char))
        if found is None:
            found = self.steps[state, char] = tuple({
                target for negated, ranges, _, _, target in self.row(state)[0]
                if any(low <= char <= high for low, high in ranges) != negated})
        return found


def _clock(seconds):
    """A function that raises OutOfTime after the limit. It reads the time at each 256th call."""
    end, count = time.monotonic() + seconds if seconds else math.inf, 0

    def clock():
        nonlocal count
        count += 1
        if count % 256 == 0 and time.monotonic() > end:
            raise OutOfTime
    return clock


def parse(rules, text, seconds=SECONDS):
    """Parse a complete text: dict(verdict, reached, complete, expected, trees, ambiguous). Offsets count code points.

    reached is the first code point that no derivation reads, or the length. complete is the end of the longest complete
    text, or None. A tree is a list of nodes (rule, start, end, parent) in the order of the text. Two trees with different
    named rules give both, and ambiguous names the node where they differ. The parser keeps all alternatives."""
    clock, reached, complete = _clock(seconds), 0, None
    answer = dict(verdict='not_run', reached=0, complete=None, expected=[], trees=[], ambiguous=None)
    try:
        auto = Automaton(rules, len(text), clock)
        ends, waiting, items = {}, [], {(auto.entry['root'], 0)}
        for at in range(len(text) + 1):
            answer['reached'] = at
            wait, seen, work = {}, set(items), list(items)
            waiting.append(wait)

            def add(item):
                if item not in seen:
                    seen.add(item)
                    work.append(item)

            while work:
                clock()
                state, origin = work.pop()
                _, calls, final = auto.row(state)
                if final:
                    name = auto.owner[state]
                    found = ends.setdefault((name, origin), set())
                    if at not in found:
                        found.add(at)
                        if origin < at:
                            for item in waiting[origin].get(name, ()):
                                clock()
                                add(item)
                for name, target in calls:
                    if name in wait:
                        wait[name].append((target, origin))
                    else:
                        wait[name] = [(target, origin)]
                        add((auto.entry[name], at))
                    if name in auto.empty:
                        add((target, origin))
            if at in ends.get(('root', 0), ()):
                answer['complete'] = at
            items = {(target, origin) for state, origin in seen for target in auto.step(state, text[at])} if at < len(text) else ()
            if not items:
                break
        reached, complete = answer['reached'], answer['complete']
        if complete != len(text):
            answer['expected'] = sorted({json.dumps(source, ensure_ascii=False) if literal else source
                                         for state, _ in seen for _, _, source, literal, _ in auto.row(state)[0]})
            answer['verdict'] = 'rejected'
            return answer
        answer.update(_trees(auto, text, ends, clock), verdict='accepted')
    except OutOfTime:
        answer.update(verdict='not_run', trees=[], ambiguous=None)
    return answer


def _children(auto, text, ends, node, clock):
    """(children, other children or None) of one node. A child is (rule, start, end).

    The configurations (state, position) of the rule form a graph, and a child is the label of an edge. Two different
    label sequences from the start to the end are two readings."""
    rule, start, end = node
    if rule not in auto.nested:
        return (), None
    first = auto.entry[rule], start
    edges, back, work, distance = {}, {}, [first], {}
    edges[first] = None
    while work:
        clock()
        place = state, at = work.pop()
        _, calls, final = auto.row(state)
        out = [(None, (target, at + 1)) for target in auto.step(state, text[at])] if at < end else []
        out += [((name, at, stop), (target, stop)) for name, target in calls for stop in ends.get((name, at), ()) if stop <= end]
        edges[place] = out
        if final and at == end:
            distance[place] = 0
        for _, target in out:
            back.setdefault(target, []).append(place)
            if target not in edges:
                edges[target] = None
                work.append(target)
    queue = deque(distance)
    while queue:
        clock()
        place = queue.popleft()
        for source in back.get(place, ()):
            if source not in distance:
                distance[source] = distance[place] + 1
                queue.append(source)

    def options(places):
        """The next children [(distance, child, targets)], the shortest way first. The child None ends the node."""
        seen, work, found, last = set(places), list(places), {}, False
        while work:
            clock()
            place = work.pop()
            last = last or place[1] == end and auto.row(place[0])[2]
            for child, target in edges[place]:
                if target not in distance:
                    continue
                if child is not None:
                    found.setdefault(child, set()).add(target)
                elif target not in seen:
                    seen.add(target)
                    work.append(target)
        rows = [(1 + min(map(distance.get, targets)), child, targets) for child, targets in found.items()]
        return ([(0, None, ())] if last else []) + sorted(rows, key=lambda row: row[:2])

    def follow(children, choice, other):
        while choice[1] is not None:
            children.append(choice[1])
            rows = options(choice[2])
            if other is not None and not other and len(rows) > 1:
                other.append((list(children), rows[1]))
            choice = rows[0]
        return tuple(children)

    other, rows = [], options({first})
    if len(rows) > 1:
        other.append(([], rows[1]))
    children = follow([], rows[0], other)
    return children, follow(*other[0], None) if other else None


def _trees(auto, text, ends, clock):
    known = {}

    def tree(change=None):
        nodes, work, found = [], [('root', 0, len(text), None)], None
        while work:
            clock()
            *node, parent = work.pop()
            node = tuple(node)
            place = len(nodes)
            nodes.append((*node, parent))
            if node not in known:
                known[node] = _children(auto, text, ends, node, clock)
            children, other = known[node]
            if other is not None and found is None:
                found = place
            work += [(*child, place) for child in reversed(other if place == change else children)]
        return nodes, found

    nodes, found = tree()
    if found is None:
        return dict(trees=[nodes])
    return dict(trees=[nodes, tree(found)[0]], ambiguous=nodes[found][:3])


# Language definitions

class Language:
    """One definition with its composed grammar. problems holds the notes and the problems that stop the language."""

    def __init__(self, path):
        self.path = Path(path)
        try:
            raw = self.path.read_bytes()
            data = parse_json(raw.decode('utf-8'))
        except OSError as error:
            raise ValueError(f'the file is not readable: {error.strerror or error}') from None
        except UnicodeDecodeError:
            raise ValueError('the file holds no UTF-8 text') from None
        self.definition_sha256 = sha256(raw)
        self.unknown_fields = []
        self._define(data)
        self._compose()

    def _keys(self, row, known, place):
        _need(isinstance(row, dict), f'{place or "the definition"} is no object')
        self.unknown_fields += [f'{place}.{key}' if place else key for key in row if key not in known]
        return row

    def _define(self, data):
        self._keys(data, ('format_version', 'id', 'revision', 'layer', 'tag', 'title', 'components', 'files', 'fields',
                          'records', 'names', 'statement', 'cases', 'references'), '')
        version = data.get('format_version')
        _need(type(version) is int and version == 1, f'format_version {version!r} is unsupported, and this program reads 1')
        self.id, self.revision = data.get('id'), data.get('revision')
        _need(isinstance(self.id, str) and re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', self.id),
              'id needs lower-case letters, digits and single hyphens')
        _need(type(self.revision) is int and self.revision >= 1, 'revision needs an integer from 1')
        self.name = f'{self.id}@{self.revision}'
        for key, words in (('layer', LAYERS), ('statement', STATEMENTS), ('tag', None), ('title', None)):
            value = data.get(key)
            _need(value is None or isinstance(value, str) and (not words or value in words),
                  f"{key} needs {'one of ' + ', '.join(words) if words else 'a text'}")
            setattr(self, key, value)
        self.components = []
        _need(isinstance(data.get('components'), list) and data['components'], 'components needs a list with one grammar file or more')
        folder = self.path.resolve().parent
        for index, row in enumerate(data['components']):
            self._keys(row, ('path', 'as'), f'components[{index}]')
            name, prefix = row.get('path'), row.get('as')
            _need(isinstance(name, str) and name, f'components[{index}].path needs a text')
            _need(not Path(name).is_absolute() and '..' not in Path(name).parts and '\0' not in name
                  and (folder / name).resolve().is_relative_to(folder), f'the component {name!r} leaves the folder of the definition')
            _need(prefix is None or isinstance(prefix, str) and NAME.fullmatch(prefix), f'components[{index}].as needs a rule name')
            _need(index or prefix is None, 'the first component holds root, so it has no key as')
            self.components.append({'path': name, 'sha256': None, 'as': prefix})
        self.files = data.get('files', {})
        _need(isinstance(self.files, dict) and all(isinstance(value, str) for value in self.files.values()), 'files needs an object of digests')
        self.fields = data.get('fields', {})
        _need(isinstance(self.fields, dict), 'fields needs an object')
        for name, row in self.fields.items():
            place = f'fields.{name}'
            self._keys(row, ('rule', 'type', 'values', 'decimal', 'optional'), place)
            _need(isinstance(row.get('rule'), str), f'{place}.rule needs a rule name')
            _need(row.get('type') in TYPES, f"{place}.type needs one of {', '.join(TYPES)}")
            _need(row.get('decimal', '.') in ('.', ','), f"{place}.decimal needs '.' or ','")
            _need(isinstance(row.get('values', {}), dict), f'{place}.values needs an object')
            _need(type(row.get('optional', False)) is bool, f'{place}.optional needs true or false')
        self.records, self.uses = data.get('records', []), []
        _need(isinstance(self.records, list), 'records needs a list')
        for index, row in enumerate(self.records):
            place = f'records[{index}]'
            self._keys(row, ('rule', 'record'), place)
            _need(isinstance(row.get('rule'), str) and 'record' in row, f'{place} needs the keys rule and record')
            used = set(_used(row['record']))
            _need(used <= self.fields.keys(), f"{place} uses the unknown field {', '.join(sorted(used - self.fields.keys()))}")
            self.uses.append(used)
        self.names = data.get('names', [])
        _need(isinstance(self.names, list), 'names needs a list')
        for index, row in enumerate(self.names):
            place = f'names[{index}]'
            self._keys(row, ('declare', 'use'), place)
            _need(isinstance(row.get('declare'), str) and isinstance(row.get('use', []), list)
                  and all(isinstance(name, str) for name in row.get('use', [])), f'{place} needs the rule declare and the list use')
        self.cases = data.get('cases', [])
        _need(isinstance(self.cases, list), 'cases needs a list')
        for index, row in enumerate(self.cases):
            self._keys(row, ('text', 'accepted', 'records'), f'cases[{index}]')
            _need(isinstance(row.get('text'), str) and type(row.get('accepted')) is bool and isinstance(row.get('records', []), list),
                  f'cases[{index}] needs text, accepted and, optionally, the list records')
        self.references = data.get('references', [])
        self.absent = [key for key in ('layer', 'tag', 'files', 'cases') if key not in data]

    def _compose(self):
        self.problems, texts = [], []
        for row in self.components:
            name = row['path']
            try:
                raw = (self.path.parent / name).read_bytes()
            except OSError as error:
                self.problems.append(_problem('absent_file', name, reason=f'the grammar file is not readable: {error.strerror or error}'))
                continue
            row['sha256'], stated = sha256(raw), self.files.get(name)
            if stated is None:
                self.problems.append(_problem('no_digest', name, reason='files holds no digest of this grammar file'))
            elif stated.lower() != row['sha256']:
                self.problems.append(_problem('changed_file', name, reason=f"files states {stated}, and the file has {row['sha256']}",
                                              stated=stated, present=row['sha256']))
            try:
                texts.append((name, raw.decode('utf-8'), row['as']))
            except UnicodeDecodeError as error:
                self.problems.append(_problem('grammar_syntax', name, raw.count(b'\n', 0, error.start) + 1, reason='the grammar holds no UTF-8 text'))
        joined = compose(texts)
        whole = len(texts) == len(self.components)
        self.rules, self.shared, self.grammar = joined['rules'], joined['shared'], joined['text'] if whole else None
        # An absent file explains each absent rule.
        self.problems += [row for row in joined['problems'] if whole or row['kind'] in ('grammar_syntax', 'repeated_rule')]
        self.grammar_sha256 = sha256(self.grammar.encode('utf-8', 'surrogatepass')) if whole else None
        if whole:
            wanted = [(f'fields.{name}', row['rule']) for name, row in self.fields.items()]
            wanted += [(f'records[{index}]', row['rule']) for index, row in enumerate(self.records)]
            wanted += [(f'names[{index}]', name) for index, row in enumerate(self.names) for name in (row['declare'], *row.get('use', []))]
            self.problems += [_problem('undefined_rule', self.path.name, rule=name, reason=f'{place} uses it, and no component defines it')
                              for place, name in wanted if name not in self.rules]

    def stopping(self):
        return [row for row in self.problems if row['stops']]

    def identity(self):
        return self.definition_sha256, tuple(row['sha256'] for row in self.components)

    def head(self):
        return dict(id=self.id, revision=self.revision, layer=self.layer, tag=self.tag, path=str(self.path),
                    definition_sha256=self.definition_sha256, grammar_sha256=self.grammar_sha256, components=self.components)


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


def _used(template):
    """The names of the fields that a record template takes."""
    if isinstance(template, str) and template[:1] == '$' and template[:2] != '$$':
        yield template[1:]
    elif isinstance(template, (dict, list)):
        for value in template.values() if isinstance(template, dict) else template:
            yield from _used(value)


def load(path):
    """The language of one definition file. A file that is no definition raises ValueError with the reason."""
    try:
        return Language(path)
    except RecursionError:
        raise ValueError('the JSON text has too many nested parts') from None


def definitions(paths=()):
    """dict(languages, unreadable): each known language by ID@REVISION, with a list of the files that define it."""
    places = [*sorted(PACKAGE.glob('*.language.json')), *sorted(Path(PROJECT).glob('*.language.json')), *map(Path, paths)]
    languages, unreadable, seen = {}, [], set()
    for path in places:
        if path.resolve() in seen:
            continue
        seen.add(path.resolve())
        try:
            language = load(path)
        except ValueError as error:
            unreadable.append(dict(path=str(path), reason=str(error)))
            continue
        rows = languages.setdefault(language.name, [])
        if all(language.identity() != row.identity() for row in rows):
            rows.append(language)
    return dict(languages=languages, unreadable=unreadable)


def select(name, known):
    """The one language of ID@REVISION, or of ID when one revision is known."""
    languages = known['languages']
    unreadable = ''.join(f"; unreadable: {row['path']} ({row['reason']})" for row in known['unreadable'])
    if '@' in name:
        rows = languages.get(name)
        if rows is None:
            of_id = [key for key in languages if key.rpartition('@')[0] == name.rpartition('@')[0]]
            raise Refusal(f"unknown language {name}; known: {', '.join(of_id or languages) or 'none'}{unreadable}")
    else:
        found = [key for key in languages if key.rpartition('@')[0] == name]
        if not found:
            raise Refusal(f"unknown language {name}; known: {', '.join(languages) or 'none'}{unreadable}")
        if len(found) > 1:
            raise Refusal(f"{name} has several revisions; name one of {', '.join(found)}")
        rows = languages[found[0]]
    if len(rows) > 1:
        raise Refusal(f"{rows[0].name} has different content in {' and '.join(str(row.path) for row in rows)}; no place has priority")
    return rows[0]


def usable(language):
    """The language, or a refusal that names each problem that stops it."""
    stops = language.stopping()
    if stops:
        raise Refusal(f'{language.name} is not usable: ' + '; '.join(
            f"{row['kind']} in {row['file']}" + (f" line {row['line']}" if 'line' in row else '') +
            (f", rule {row['rule']}" if 'rule' in row else '') + f": {row['reason']}" for row in stops))
    return language


# Reading: tree, fields, records and problems

def _value(field, text):
    """(value, kind of the problem, reason) of the text of a field."""
    if 'values' in field:
        if text in field['values']:
            return field['values'][text], None, None
        return None, 'unknown_value', f'the language holds no value for {text!r}'
    kind = field['type']
    if kind == 'text' or kind == 'unit' and text[:1] != '"':
        return text, None, None
    if kind == 'boolean':
        return (text == 'true', None, None) if text in ('true', 'false') else (None, 'wrong_type', f'{text!r} is no boolean')
    if kind in ('string', 'unit'):
        try:
            value = json.loads(text)
            if isinstance(value, str):
                value.encode('utf-8')
                return value, None, None
        except (ValueError, RecursionError):
            pass
        return None, 'wrong_type', f'{text!r} is no JSON string'
    try:
        if re.fullmatch('[+-]?[0-9]+', text):
            return int(text), None, None
        mark = field.get('decimal', '.')
        plain = text.replace(',', '.') if mark == ',' else text
        if kind == 'number' and units.NUMBER.fullmatch(plain) and (mark == '.' or '.' not in text):
            value = float(plain)
            if math.isfinite(value) and Decimal(repr(value)) == Decimal(plain):
                return value, None, None
            return None, 'wrong_type', f'the record cannot hold {text!r} without a change of its value'
    except (ValueError, ArithmeticError):
        return None, 'wrong_type', f'{text!r} has more digits than the program reads'
    return None, 'wrong_type', f'{text!r} is no {kind}'


GONE = object()


def _fill(template, values):
    if isinstance(template, str) and template[:1] == '$':
        return template[1:] if template[:2] == '$$' else values.get(template[1:])
    if isinstance(template, dict):
        return {key: _fill(value, values) for key, value in template.items()
                if not (isinstance(value, str) and values.get(value[1:]) is GONE and value[:1] == '$' and value[:2] != '$$')}
    if isinstance(template, list):
        return [None if value is GONE else value for value in (_fill(value, values) for value in template)]
    return template


class Places:
    """The byte offset, the line and the column of each code point of a text."""

    def __init__(self, text):
        self.text, self.bytes = text, None
        if not text.isascii():
            self.bytes, count = [0], 0
            for char in text:
                count += len(char.encode('utf-8'))
                self.bytes.append(count)

    def byte(self, at):
        return at if self.bytes is None else self.bytes[at]

    def line(self, at):
        return dict(line=self.text.count('\n', 0, at) + 1, column=at - self.text.rfind('\n', 0, at))

    def problem(self, stage, kind, start, end, reason, **more):
        row = dict(stage=stage, kind=kind, start=self.byte(start), end=self.byte(end), **self.line(start),
                   text=self.text[start:end], reason=reason, **more)
        return {key: value for key, value in row.items() if value is not None}


def _extract(language, nodes, places):
    """dict(tree, fields, records, problems) of one tree."""
    text, problems = places.text, []
    by_rule, templates = {}, {}
    for name, field in language.fields.items():
        by_rule.setdefault(field['rule'], []).append(name)
    for index, row in enumerate(language.records):
        templates.setdefault(row['rule'], []).append(index)
    records, holders, built, fields = [], [], [], []
    for rule, start, end, parent in nodes:
        # A holder is a node with records: its records and the holder around it.
        holder = holders[parent] if parent is not None else None
        if rule in templates:
            own = []
            for index in templates[rule]:
                own.append(len(records))
                records.append(dict(template=index, start=start, end=end, found={}))
            holder = own, holder
        holders.append(holder)
        node = dict(rule=rule, start=places.byte(start), end=places.byte(end), children=[])
        if parent is not None:
            built[parent]['children'].append(node)
        built.append(node)
        for name in by_rule.get(rule, ()):
            place, users = holder, []
            while place is not None and not users:
                users = [number for number in place[0] if name in language.uses[records[number]['template']]]
                place = place[1]
            row = dict(name=name, rule=rule, text=text[start:end], value=None, start=places.byte(start), end=places.byte(end),
                       record=users[0] if users else holder[0][0] if holder else None)
            row['value'], kind, reason = _value(language.fields[name], row['text'])
            for number in users:
                records[number]['found'].setdefault(name, []).append((row, start, end, kind))
            if kind:
                problems.append((start, places.problem('types', kind, start, end, reason, field=name, rule=rule, record=row['record'])))
            fields.append(row)
    answer = []
    for number, record in enumerate(records):
        values, missing = {}, []
        for name in sorted(language.uses[record['template']], key=list(language.fields).index):
            rows = record['found'].get(name, [])
            if not rows and language.fields[name].get('optional'):
                values[name] = GONE
                continue
            if len(rows) > 1:
                _, start, end, _ = rows[1]
                problems.append((start, places.problem('types', 'several_values', start, end,
                                                       f'the record holds {len(rows)} texts for the field {name}', field=name,
                                                       rule=language.fields[name]['rule'], record=number)))
                for row, *_ in rows:
                    row['value'] = None
            values[name] = rows[0][0]['value'] if len(rows) == 1 else None
            if len(rows) != 1 or rows[0][3]:
                missing.append(name)
        filled = _fill(language.records[record['template']]['record'], values)
        answer.append(dict(record=None if filled is GONE else filled, missing=missing,
                           start=places.byte(record['start']), end=places.byte(record['end']), status='candidate'))

    def around(index):
        holder = holders[index]
        return holder[0][0] if holder else None

    for row in language.names:
        declared = {}
        for index, (rule, start, end, _) in enumerate(nodes):
            name = text[start:end]
            if rule == row['declare']:
                if name in declared:
                    line = places.line(declared[name])
                    problems.append((start, places.problem('names', 'repeated_name', start, end,
                                                           f"line {line['line']} column {line['column']} declares {name!r} before", rule=rule, record=around(index))))
                else:
                    declared[name] = start
            elif rule in row.get('use', ()) and name not in declared:
                problems.append((start, places.problem('names', 'unknown_reference', start, end,
                                                       f'no earlier text declares {name!r}', rule=rule, record=around(index))))
    problems.sort(key=lambda row: row[0])
    return dict(tree=built[0], fields=fields, records=answer, problems=[row for _, row in problems])


def reading(language, data, native=None, seconds=SECONDS):
    """The reply of the command read for the bytes of one text."""
    reply = dict(language=language.head(), text=dict(content=None, sha256=sha256(data), bytes=len(data)),
                 syntax=dict(verdict='rejected', proves=PROVES), tree=None, fields=[], records=[], problems=[], readings=[],
                 statement=language.statement)
    reached = None
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError as error:
        text, before = None, data[:error.start].decode('utf-8')
        reply['problems'].append(dict(stage='encoding', kind='invalid_encoding', start=error.start, end=error.end, **Places(before).line(len(before)),
                                      reason=f"the bytes {data[error.start:error.end].hex(' ').upper()} are no UTF-8 text"))
    if text is not None:
        reply['text']['content'], places = text, Places(text)
        found = parse(language.rules, text, seconds)
        reply['syntax']['verdict'], at, last = found['verdict'], found['reached'], found['complete']
        reached = places.byte(at)
        if found['verdict'] == 'not_run':
            reply['problems'].append(places.problem('syntax', 'time_limit', at, at, f'the parser reached the byte {reached} in {seconds:g} s. '
                                                    '--seconds N sets another limit, and --seconds 0 sets none', reached=reached))
        elif found['verdict'] == 'rejected':
            expected = found['expected'] + (['end of the text'] if last == at else [])
            if at == len(text):
                kind, start, end, reason = 'unexpected_end', at, at, 'the text ends before a complete sentence of the grammar'
            elif last is not None:
                kind, start, end, reason = 'trailing_text', last, len(text), 'a complete text of the grammar stands before this text'
            else:
                kind, start, end, reason = 'unexpected_text', at, at + 1, f'no sentence of the grammar has {text[at]!r} here'
            reply['problems'].append(places.problem('syntax', kind, start, end, reason, expected=expected, reached=reached))
        elif found['ambiguous']:
            rule, start, end = found['ambiguous']
            reply['problems'].append(places.problem('tree', 'ambiguous', start, end, 'the grammar gives this text two trees or more, and the program '
                                                    'selects none', rule=rule))
            reply['readings'] = [{key: value for key, value in _extract(language, nodes, places).items() if key != 'problems'} for nodes in found['trees']]
        else:
            reply.update(_extract(language, found['trees'][0], places))
    reply['native'] = _native(native, language, data, text, reply['syntax']['verdict'], reached, seconds)
    return reply


# Native recognizer

VERDICT = {b'Input string is valid according to the grammar.': 'accepted', b'Input string is invalid according to the grammar.': 'rejected'}
POSITION = re.compile(rb"Error: Unexpected (?:character '.*?'|end of input) at position ([0-9]+)\n", re.S)


def recognize(program, grammar, data, seconds=SECONDS):
    """dict(verdict, position, reason) of the native program. verdict is None when it gives no verdict."""
    with tempfile.TemporaryDirectory(prefix='grammar-') as folder:
        paths = Path(folder, 'grammar.gbnf'), Path(folder, 'text')
        paths[0].write_bytes(grammar.encode('utf-8', 'surrogatepass'))
        paths[1].write_bytes(data)
        try:
            done = subprocess.run([program, *paths], capture_output=True, timeout=seconds or None)
        except subprocess.TimeoutExpired:
            return dict(verdict=None, position=None, reason=f'the program {program} gave no verdict in {seconds:g} s')
        except (OSError, ValueError) as error:
            return dict(verdict=None, position=None, reason=f"the program {program} did not start: {getattr(error, 'strerror', None) or error}")
    first, _, rest = done.stdout.partition(b'\n')
    verdict = VERDICT.get(first) if done.returncode == 0 else None
    if verdict is None:
        said = b' '.join((done.stderr or done.stdout).split())[-300:].decode('utf-8', 'replace')
        return dict(verdict=None, position=None, reason=f'the program {program} gave no verdict, exit code {done.returncode}: {said}')
    found = POSITION.match(rest)
    return dict(verdict=verdict, position=int(found[1]) if found and verdict == 'rejected' else None, reason=None)


def _native(program, language, data, text, verdict, reached, seconds):
    if not program:
        return dict(state='did_not_run', verdict=None, byte=None,
                    reason='no native recognizer is named: --native or GBNF_VALIDATOR gives the path of test-gbnf-validator')
    found = recognize(program, language.grammar, data, seconds)
    answer = dict(state='did_not_run', verdict=found['verdict'], byte=None, reason=found['reason'])
    if found['verdict'] is None:
        return answer
    if found['position'] is not None and text is not None and found['position'] <= len(text):
        answer['byte'] = Places(text).byte(found['position'])
    if verdict == 'not_run':
        return dict(answer, state='not_compared', reason='the parser gave no verdict')
    if text is None:
        return dict(answer, state='differs' if found['verdict'] != verdict else 'agrees',
                    reason='the native program takes a wrong byte as text, and the parser reads UTF-8 text only')
    if found['verdict'] != verdict:
        return dict(answer, state='differs', reason=f"the native program gives {found['verdict']}, and the parser gives {verdict}")
    if verdict == 'rejected' and answer['byte'] != reached:
        return dict(answer, state='differs', reason=f"the native program stops at the byte {answer['byte']}, and the parser stops at the byte {reached}")
    return dict(answer, state='agrees')


# Checks apart from the syntax

OPERATORS = ('eq', 'eq_field', 'ge', 'le', 'present', 'yyyymmdd', 'abs_diff_le')
ORDER = {'ge': '>=', 'le': '<=', 'eq': '='}
CASE = dict(scope=(str, 'a text'), as_of=(str, 'a text'), facts=(dict, 'an object'), quantities=(dict, 'an object'), statement=(dict, 'an object'),
            evidence=(list, 'a list'), premises=(list, 'a list'), authority=(list, 'a list'))
NOT_RUN = 'The check did not run, because the parser gives no accepted text.'


def is_check(record):
    """True for a record in the form of a check of kb/resource_model.py."""
    return isinstance(record, dict) and isinstance(record.get('field'), str) and record.get('op') in OPERATORS and 'type' in record


def is_filter(record):
    """True for a rule filter of kb/rule_evaluation.py: [left, operator, right]."""
    return isinstance(record, list) and len(record) == 3 and isinstance(record[0], str) and isinstance(record[1], str) and record[1] in units.COMPARE


def _fields_of(check):
    """[(field, True for a tolerance)] that a check reads."""
    names = [(check['field'], False)]
    if check['op'] in ('eq_field', 'abs_diff_le') and isinstance(check.get('value'), str):
        names.append((check['value'], False))
    if check['op'] == 'abs_diff_le' and isinstance(check.get('limit_field'), str):
        names.append((check['limit_field'], True))
    return names


def _quantity(value, unit):
    return f'{value} {unit}' if unit else str(value)


def bound(record):
    """(field, operator, value, unit, type) of a record that limits one field with a constant, or None."""
    if is_check(record) and record['op'] in ORDER:
        kind, value = record['type'], record.get('value')
        if kind in ('number', 'text', 'boolean') and resource_model.valid(value, kind):
            return record['field'], ORDER[record['op']], value, record.get('unit'), kind
    if is_filter(record):
        field, sign, value = record
        if resource_model.valid(value, 'number'):
            return field, sign, value, None, 'number'
        if units.known(value):
            found = units.NUMBER.match(value.strip())
            if abs(Decimal(found.group()).adjusted()) > sys.float_info.max_10_exp:
                return None  # The exact fraction of such a number needs too much memory.
            return field, sign, found.group(), value.strip()[found.end():].strip(), 'number'
        if isinstance(value, str) and value[:1] != '?':
            return field, sign, value, None, 'text'
    return None


def _say(row):
    words = {'>=': 'at least', '<=': 'at most', '=': 'equal to', '>': 'above', '<': 'below', '<>': 'different from'}
    return f'{row[0]} {words[row[1]]} {_quantity(row[2], row[3])}'


def clash(first, second):
    """True when no value meets both bounds of one field, False when one does, or the reason why they do not compare."""
    if first[4] != second[4]:
        return f'one bound is a {first[4]}, and the other one is a {second[4]}'
    signs = {first[1], second[1]}
    if first[4] != 'number':
        if not signs <= {'=', '<>'}:
            return f'an order of a {first[4]} has no meaning'
        return first[2] != second[2] if signs == {'='} else first[2] == second[2] if '=' in signs else False
    a, b = units.base(first[2], first[3]), units.base(second[2], second[3])
    if a[0] != b[0]:
        absent = [row for row in (first, second) if not row[3]]
        return f'{_say(absent[0])} states no unit' if absent else f'{first[3]} and {second[3]} do not convert'
    if first[1] == '=':
        return not units.COMPARE[second[1]](a[1], b[1])
    if second[1] == '=':
        return not units.COMPARE[first[1]](b[1], a[1])
    if '<>' in signs or first[1][0] == second[1][0]:
        return False
    low, high = (a[1], b[1]) if first[1][0] == '>' else (b[1], a[1])
    return low > high or low == high and signs != {'>=', '<='}


def _joined(parts, empty):
    """(result, text, missing) of the parts of one check. empty is the text without a part."""
    results = [part['result'] for part in parts]
    result = next((word for word in ('CONFLICT', 'FAIL', 'UNKNOWN', 'PASS') if word in results), 'NOT_APPLICABLE')
    return result, ' '.join(dict.fromkeys(part['text'] for part in parts)) or empty, [item for part in parts for item in part.get('missing', ())]


def _reply(result, text, missing=(), records=(), sources=(), asked=None, **more):
    return dict(flags(result, missing, sources, asked), text=text, records=list(records), **more)


def _part(result, text, *missing, **more):
    return dict(result=result, text=text, **(dict(missing=list(missing)) if missing else {}), **more)


def _missing(field, affects):
    return dict(field=field, affects=affects)


def _over(parts, empty):
    result, text, missing = _joined(parts, empty)
    return _reply(result, text, missing, parts)


def _units(records, case):
    parts = []
    for index, record in enumerate(records):
        if is_filter(record):
            row = bound(record)
            named = row[4] == 'number' and (row[0], row[3] or None) if row else None
        elif is_check(record):
            named = record['type'] == 'number' and (record['field'], record.get('unit'))
        else:
            continue
        if not named:
            continue
        field, unit = named
        if unit is None:
            parts.append(_part('UNKNOWN', f'The unit of {field} is missing. The check of the unit gives no result.',
                               _missing(f'unit of {field}', 'the check of the unit'), record=index))
        elif unit in units.UNITS:
            parts.append(_part('PASS', f'The unit table holds {unit}, a unit of {units.UNITS[unit][0]}.', record=index))
        else:
            parts.append(_part('UNKNOWN', f'The unit table holds no unit {unit}. The check of this unit gives no result.',
                               _missing(f'unit {unit} in kb/units.py', 'the check of the unit'), record=index))
    return _over(parts, 'The text holds no number with a unit.')


def _dimensions(records, case):
    parts, stated = [], case.get('quantities', {})
    for index, record in enumerate(records):
        if not is_check(record) or record['type'] != 'number':
            continue
        unit = record.get('unit')
        for field, tolerance in _fields_of(record):
            wanted = stated.get(field)
            if not isinstance(wanted, str) or not isinstance(unit, str):
                name = f'unit of {field} in the text' if isinstance(wanted, str) else f'quantity of {field}'
                parts.append(_part('UNKNOWN', f'The {name} is missing. The comparison of the dimensions gives no result.',
                                   _missing(name, 'the check of the dimension'), record=index, field=field))
                continue
            pair = [units.UNITS[name][0] if name in units.UNITS else None for name in (
                [units.DIFFERENCE.get(name, name) for name in (unit, wanted)] if tolerance else (unit, wanted))]
            if unit == wanted or None not in pair and pair[0] == pair[1]:
                parts.append(_part('PASS', f'{unit} and {wanted} have one dimension for {field}.', record=index, field=field))
            elif None in pair:
                absent = [name for name in (unit, wanted) if name not in units.UNITS]
                parts.append(_part('UNKNOWN', f"The unit table does not hold {' and '.join(absent)}. The comparison of {unit} with {wanted} for {field} gives no result.",
                                   *(_missing(f'unit {name} in kb/units.py', 'the check of the dimension') for name in absent), record=index, field=field))
            else:
                parts.append(_part('FAIL', f'{field} has the unit {unit} ({pair[0]}) in the text, and the case states {wanted} ({pair[1]}).', record=index, field=field))
    return _over(parts, 'The text holds no check of a number.')


def _expressions(records, case):
    parts, bounds = [], []
    for index, record in enumerate(records):
        reason, unknown = None, None
        if is_filter(record):
            row = bound(record)
            if row and row[4] != 'number' and record[1] not in ('=', '<>'):
                reason = f'The order {record[1]} of {record[0]} needs a number, and {record[2]!r} is none.'
            elif not row and not (isinstance(record[2], str) and record[2][:1] == '?'):
                unknown = f'The value {record[2]!r} of {record[0]} is not usable. The check of the expression gives no result.'
        elif is_check(record):
            op, kind, value = record['op'], record['type'], record.get('value')
            limit = record.get('limit_field')
            if op in ('ge', 'le', 'abs_diff_le') and kind != 'number':
                reason = f"The comparison {op} of {record['field']} needs a number, and the record holds the type {kind}."
            elif op in ORDER and value is None or op in ('eq_field', 'abs_diff_le') and not isinstance(value, str) or \
                    op == 'abs_diff_le' and not isinstance(limit, str):
                unknown = f"The value of {record['field']} is missing. The check of the expression gives no result."
            elif op in ORDER and not (kind in ('number', 'text', 'boolean') and resource_model.valid(value, kind)):
                reason = f"The value {value!r} of {record['field']} is no usable {kind}."
            elif op == 'abs_diff_le':
                facts = case.get('facts', {}).get(limit)
                below = [row for row in (facts if isinstance(facts, list) else [facts]) if isinstance(row, dict)
                         and resource_model.valid(row.get('value'), 'number') and row['value'] < 0]
                if below:
                    reason = f"The tolerance {limit} is {_quantity(below[0]['value'], below[0].get('unit'))}, and a tolerance is not below 0."
        else:
            continue
        if reason:
            parts.append(_part('FAIL', reason, record=index))
        elif unknown:
            parts.append(_part('UNKNOWN', unknown, _missing(f"value of {record[0] if is_filter(record) else record['field']}", 'the check of the expression'), record=index))
        else:
            parts.append(_part('PASS', 'The expression has the operands that its operator needs.', record=index))
            if row := bound(record):
                bounds.append((index, row))
    for (one, first), (two, second) in combinations(bounds, 2):
        if first[0] != second[0]:
            continue
        found = clash(first, second)
        if found is True:
            parts.append(_part('FAIL', f'No value of {first[0]} is {_say(first).removeprefix(first[0] + " ")} and {_say(second).removeprefix(second[0] + " ")}.', record=one, other=two))
        elif found:
            parts.append(_part('UNKNOWN', f'The two bounds of {first[0]} do not compare: {found}.', _missing(f'common unit or type of {first[0]}', 'the check of the range'), record=one, other=two))
    return _over(parts, 'The text holds no expression.')


def _evidence(case, folder):
    parts = []
    for index, row in enumerate(case.get('evidence', [])):
        row = row if isinstance(row, dict) else {}
        name, path = str(row.get('id', f'row {index}')), row.get('path')
        lost = 'The identity of the evidence gives no result.'
        if not isinstance(path, str) or not path:
            parts.append(_part('UNKNOWN', f'The path of the evidence {name} is missing. {lost}', _missing(f'path of {name}', 'the identity of the evidence'), id=name))
            continue
        try:
            raw = Path(folder, path).read_bytes()
        except (OSError, ValueError) as error:
            parts.append(_part('UNKNOWN', f"The file {path} of the evidence {name} is not readable: {getattr(error, 'strerror', None) or error}. {lost}",
                               _missing(f'file {path} of {name}', 'the identity of the evidence'), id=name))
            continue
        present, stated, quote, start = sha256(raw), row.get('sha256'), row.get('quote'), row.get('start')
        found = dict(id=name, path=path, present=present, stated=stated)
        failed, said, missing = False, [], []
        if not isinstance(stated, str):
            missing.append(_missing(f'sha256 of {name}', 'the identity of the evidence'))
            said.append(f'The stated digest of the evidence {name} is missing. {lost}')
        elif stated.lower() != present:
            failed = True
            said.append(f'The file {path} of the evidence {name} has the digest {present}, and the case states {stated}.')
        else:
            said.append(f'The file {path} has the stated digest of the evidence {name}.')
        if not isinstance(quote, str) or not quote:
            missing.append(_missing(f'quote of {name}', 'the place of the quotation'))
            said.append(f'The quotation of the evidence {name} is missing. The check of its place gives no result.')
        else:
            wanted = quote.encode('utf-8', 'surrogatepass')
            place = raw.find(wanted)
            found['found_at'] = place if place >= 0 else None
            if start is not None and not (type(start) is int and start >= 0):
                missing.append(_missing(f'start of {name}', 'the place of the quotation'))
                said.append(f'The start {start!r} of the evidence {name} is no byte offset. The check of its place gives no result.')
            elif place < 0:
                failed = True
                said.append(f'The file {path} does not hold the quotation {quote!r}.')
            elif start is not None and raw[start:start + len(wanted)] != wanted:
                failed = True
                said.append(f'The quotation {quote!r} does not stand at the byte {start} of {path}. Its first place is the byte {place}.')
            else:
                said.append(f'The quotation stands at the byte {place if start is None else start}.')
        known = isinstance(stated, str) and not any(item['field'].startswith('start of') for item in missing)
        parts.append(_part('FAIL' if failed else 'PASS' if known else 'UNKNOWN', ' '.join(said), *missing, **found))
    if not parts:
        parts.append(_part('UNKNOWN', 'The evidence of the statement is missing. The check of its identity gives no result.',
                           _missing('evidence', 'the identity of the evidence')))
    return _over(parts, '')


def _premises(records, case):
    if 'premises' not in case:
        return _reply('UNKNOWN', 'The premises are missing. The search for a conflict gives no result.', [_missing('premises', 'the search for a conflict')], not_compared=[])
    scope = case.get('statement', {}).get('scope')
    apart, rows = [], [(f'record {index}', row, index) for index, record in enumerate(records) if (row := bound(record))]
    names, unscoped = {row[0] for _, row, _ in rows}, []
    for index, premise in enumerate(case['premises']):
        premise = premise if isinstance(premise, dict) else {}
        name, row = str(premise.get('id', f'row {index}')), bound(premise.get('record'))
        if not isinstance(premise.get('scope'), str) or not isinstance(scope, str):
            unscoped.append(name)
            apart.append(dict(id=name, reason='the premise states no scope' if isinstance(scope, str) else 'the statement states no scope'))
        elif premise['scope'] != scope:
            apart.append(dict(id=name, reason=f"the premise holds for the scope {premise['scope']}"))
        elif row is None:
            apart.append(dict(id=name, reason='the record of the premise limits no field with a constant'))
        elif row[0] not in names:
            apart.append(dict(id=name, reason=f'the text states nothing on {row[0]}'))
        else:
            rows.append((name, row, None))
    parts = []
    for (one, first, number), (two, second, other) in combinations(rows, 2):
        if first[0] != second[0] or number is not None and other is not None:
            continue
        found, pair = clash(first, second), dict(between=[one, two], **(dict(record=number) if number is not None else {}))
        said = f'{one} states {_say(first)}, and {two} states {_say(second)}.'
        if found is True:
            parts.append(_part('CONFLICT', f'{said} No value meets both.', **pair))
        elif found:
            parts.append(_part('UNKNOWN', f'{said} The comparison gives no result: {found}.', _missing(f'common unit or type of {first[0]}', 'the search for a conflict'), **pair))
        else:
            parts.append(_part('PASS', f'{said} A value meets both.', **pair))
    if unscoped:
        parts.append(_part('UNKNOWN', f"A scope is missing. The comparison with {', '.join(unscoped)} gives no result.", _missing('scope of the statement or of a premise', 'the search for a conflict')))
    result, text, missing = _joined(parts, 'No premise of the same scope limits a field of the text.')
    text += ''.join(f" {row['id']} did not enter the comparison: {row['reason']}." for row in apart if row['id'] not in unscoped)
    return _reply(result, text, missing, parts, not_compared=apart)


def _scopes(case):
    """(scope of the case, scope of the statement, missing items). unknown is no scope."""
    found = [value if isinstance(value, str) and value and value != 'unknown' else None for value in (case.get('scope'), case.get('statement', {}).get('scope'))]
    return (*found, [f'scope of the {name}' for name, value in zip(('case', 'statement'), found) if value is None])


def _dates(rows):
    late = [f"The validity of {row.get('source', 'the source')} is {row['validity']}." for row in rows if row['validity'] in ('EXPIRED', 'NOT_YET_VALID')]
    return ''.join(' ' + line for line in late)


def _applicability(case):
    asked, stated, missing = _scopes(case)
    sources = [case['statement']] if 'statement' in case else []
    if missing:
        result, text = 'UNKNOWN', f"The {' and the '.join(missing)} {'are' if missing[1:] else 'is'} missing. The choice of the statement for this case gives no result."
    elif asked == stated:
        result, text = 'PASS', f'The statement and the case have the scope {stated}.'
    else:
        result, text = 'NOT_APPLICABLE', f'The statement holds for the scope {stated}, and the case has the scope {asked}.'
    reply = _reply(result, text, [_missing(name, 'the applicability of the statement') for name in missing], (), sources, case.get('as_of'))
    reply['text'] += _dates(reply['validity'])
    return reply


def _authority(case, defined):
    stated = case.get('statement', {}).get('kind')
    scope, lost = _scopes(case)[1], 'The check of the authority gives no result.'
    if stated is not None and stated not in STATEMENTS:
        return _reply('UNKNOWN', f'The kind {stated!r} of the statement is unknown. {lost}', [_missing('kind of the statement', 'the check of the authority')])
    if stated and defined and stated != defined:
        return _reply('CONFLICT', f'The case states the kind {stated}, and the language gives the kind {defined}.')
    kind = stated or defined
    if kind is None:
        return _reply('UNKNOWN', f'The kind of the statement is missing. {lost}', [_missing('kind of the statement', 'the check of the authority')])
    if kind not in ('instruction', 'decision'):
        return _reply('NOT_APPLICABLE', f'The text is a statement of the kind {kind}, and this kind needs no authority.')
    rows = [row for row in case.get('authority', []) if isinstance(row, dict)]
    absent = ['scope of the statement'] * (scope is None) + [f'authority for the {kind}'] * (not rows)
    if absent:
        return _reply('UNKNOWN', ' '.join(f'The {name} is missing.' for name in absent) + ' ' + lost, [_missing(name, 'the check of the authority') for name in absent])
    found = [row for row in rows if (row.get('kind'), row.get('scope')) == (kind, scope)]
    partial = [row for row in rows if not all(isinstance(row.get(key), str) for key in ('kind', 'scope'))]
    parts = [dict(id=row.get('id'), kind=row.get('kind'), scope=row.get('scope'), matches=row in found) for row in rows]
    if found:
        reply = _reply('PASS', f"{', '.join(str(row.get('id', 'a row')) for row in found)} gives the authority for the {kind} in the scope {scope}. This result runs nothing.",
                       (), parts, found, case.get('as_of'))
        reply['text'] += _dates(reply['validity'])
        return reply
    if partial:
        return _reply('UNKNOWN', f'A row of the authority states no kind or no scope. {lost}', [_missing('kind and scope of the authority', 'the check of the authority')], parts)
    held = ', '.join(f"{row.get('id', 'a row')} ({row['kind']}, {row['scope']})" for row in rows)
    return _reply('FAIL', f'The {kind} needs an authority for the scope {scope}. The case holds {held}.', (), parts)


def _facts(records, case, name):
    lost = 'The comparison with the facts gives no result.'
    checks = [(index, record) for index, record in enumerate(records) if is_check(record)]
    if not checks:
        return _reply('UNKNOWN', f'The language gives no check record. {lost}', [_missing('check record', 'the comparison with the facts')], evaluation=None)
    sound, parts = [], []
    for index, record in checks:
        op, kind = record['op'], record['type']
        usable = kind in ('number', 'text', 'boolean') and not (op in ('ge', 'le', 'abs_diff_le') and kind != 'number') and not (op == 'yyyymmdd' and kind != 'text')
        usable = usable and (op not in ORDER or resource_model.valid(record.get('value'), kind)) and \
            (op not in ('eq_field', 'abs_diff_le') or isinstance(record.get('value'), str)) and (op != 'abs_diff_le' or isinstance(record.get('limit_field'), str))
        if usable:
            sound.append((index, record))
        else:
            parts.append(_part('UNKNOWN', f"The record of {record['field']} is incomplete or not usable. {lost}", _missing(f"record {index} of {record['field']}", 'the comparison with the facts'), record=index))
    asked, stated, _ = _scopes(case)
    answer = None
    if sound:
        resource = dict(id=name, rev=1, goal='comparison of a text with facts', scope=stated or asked or 'unknown', citation=None, checks=[record for _, record in sound])
        answer = resource_model.evaluate(resource, dict(scope=asked, facts=case.get('facts', {})))
        for (index, record), row in zip(sound, answer['comparisons']):
            target = _quantity(record['value'], record.get('unit')) if record['op'] in ORDER else record['value'] if 'value' in record else \
                {'present': 'the form present', 'yyyymmdd': 'the form yyyymmdd'}[record['op']]
            said = [f'The measurement of {field} is missing.' for field in row['missing']]
            said.append(f"The comparison{' of ' + record['field'] if not row['missing'] else ''} with {target} gives {'no result' if row['outcome'] == 'UNKNOWN' else row['outcome']}.")
            parts.append(dict(record=index, result=row['outcome'], text=' '.join(said)))
    result, text, missing = _joined(parts, '')
    if answer:
        missing = [*answer['missing'], *missing]
        if stated is None:
            missing.append(_missing('scope of the statement', 'the choice of the checks'))
            text += ' The scope of the statement is missing. The comparisons hold for the scope of the case only.'
        # A scope decides before the comparisons, and an unusable record leaves no complete PASS.
        result = 'UNKNOWN' if stated is None else answer['outcome'] if answer['outcome'] in ('NOT_APPLICABLE', 'CONFLICT', 'FAIL') or len(sound) == len(checks) else 'UNKNOWN'
        text += ' ' + answer['text'] if answer['text'] else ''
        if result == 'NOT_APPLICABLE':
            text += f' The statement holds for the scope {stated}, and the case has the scope {asked}.'
    return _reply(result, text, missing, parts, evaluation=answer)


def check(reply, case, folder='.'):
    """The reply of reading with the checks of a case. folder is the place of the evidence paths."""
    if not isinstance(case, dict):
        raise Refusal('the case is no JSON object')
    unusable = [dict(field=key, reason=f'this key needs {words}') for key, (kind, words) in CASE.items() if key in case and not isinstance(case[key], kind)]
    unknown = [key for key in case if key not in CASE]
    case = {key: value for key, value in case.items() if key in CASE and isinstance(value, CASE[key][0])}
    verdict = reply['syntax']['verdict']
    checks = dict(syntax=_reply(dict(accepted='PASS', rejected='FAIL').get(verdict, 'UNDETERMINED'),
                                {'accepted': 'The text fits the grammar. This proves the syntax only.', 'rejected': 'The text does not fit the grammar.'}.get(
                                    verdict, 'The parser stopped at its time limit.')))
    others = ('units', 'dimensions', 'expressions', 'evidence', 'premises', 'applicability', 'authority', 'facts')
    if verdict != 'accepted':
        checks.update({key: _reply('UNDETERMINED', NOT_RUN) for key in others})
    else:
        records = [row['record'] for row in reply['records']]
        checks.update(units=_units(records, case), dimensions=_dimensions(records, case), expressions=_expressions(records, case),
                      evidence=_evidence(case, folder), premises=_premises(records, case), applicability=_applicability(case),
                      authority=_authority(case, reply['statement']), facts=_facts(records, case, f"{reply['language']['id']}@{reply['language']['revision']}"))
        if reply['readings']:
            # The program selects no reading, so no check has a record.
            said = 'The text has two readings or more. One selected reading is missing. The check gives no result.'
            for key in ('units', 'dimensions', 'expressions', 'premises', 'facts'):
                more = dict(not_compared=[]) if key == 'premises' else dict(evaluation=None) if key == 'facts' else {}
                checks[key] = _reply('UNKNOWN', said, [_missing('one reading of the text', 'the check')], **more)
    for row in checks.values():
        row['sentence'] = sentence(row)
    return dict(reply, checks=checks, open=[key for key, row in checks.items() if row['result'] not in ('PASS', 'NOT_APPLICABLE')],
                case=dict(unusable=unusable, unknown_fields=unknown))


# Tests and revisions of a language

def test(language, native=None, seconds=SECONDS):
    """The reply of the command test."""
    reply = dict(language=language.head(), proves=PROVES, grammar=dict(problems=language.problems, usable=not language.stopping()), absent=language.absent,
                 cases=[], passed=0, not_run=0, total=len(language.cases),
                 native=dict(state='did_not_run', compared=0, differences=0, reason='the definition holds no case'))
    if language.stopping():
        reply.update(not_run=reply['total'], native=dict(reply['native'], reason='a problem stops the language'))
        return reply
    states = []
    for index, case in enumerate(language.cases):
        found = reading(language, case['text'].encode('utf-8', 'surrogatepass'), native, seconds)
        got = [row['record'] for row in found['records']]
        same = found['syntax']['verdict'] == ('accepted' if case['accepted'] else 'rejected') and ('records' not in case or _equal(got, case['records']))
        row = dict(case=index, text=case['text'], state='PASS' if same else 'FAIL', native=found['native']['state'])
        if not same:
            row.update(expected={key: case[key] for key in ('accepted', 'records') if key in case},
                       found=dict(verdict=found['syntax']['verdict'], records=got, problems=found['problems']))
        reply['cases'].append(row)
        states.append(found['native'])
    reply['passed'] = sum(row['state'] == 'PASS' for row in reply['cases'])
    if states:
        ran, reasons = [row for row in states if row['state'] in ('agrees', 'differs')], [row['reason'] for row in states if row['reason']]
        differ = sum(row['state'] == 'differs' for row in ran)
        reply['native'] = dict(state='differs' if differ else 'agrees' if len(ran) == len(states) else 'did_not_run', compared=len(ran), differences=differ,
                               reason=reasons[0] if reasons else None)
    return reply


def _equal(first, second):
    """Equal JSON values. true and 1 are different, and 8 and 8.0 are equal."""
    if isinstance(first, dict) and isinstance(second, dict):
        return first.keys() == second.keys() and all(_equal(value, second[key]) for key, value in first.items())
    if isinstance(first, list) and isinstance(second, list):
        return len(first) == len(second) and all(map(_equal, first, second))
    return isinstance(first, bool) == isinstance(second, bool) and first == second


def compare(old, new, texts=None, seconds=SECONDS):
    """The reply of the command compare. Without texts it takes the cases of both definitions."""
    if texts is None:
        texts = list(dict.fromkeys(case['text'] for language in (old, new) for case in language.cases))
    rows, counts = [], dict.fromkeys(('same', 'newly_accepted', 'newly_rejected', 'records_changed'), 0)
    for text in texts:
        data = text.encode('utf-8', 'surrogatepass')
        first, second = (reading(language, data, None, seconds) for language in (old, new))
        verdicts = [reply['syntax']['verdict'] for reply in (first, second)]
        if 'not_run' in verdicts:
            change = None
        elif verdicts[0] != verdicts[1]:
            change = 'newly_' + verdicts[1]
        else:
            held = [[dict(record=row['record'], missing=row['missing']) for row in reply['records']] +
                    [[row['record'] for row in reading_['records']] for reading_ in reply['readings']] for reply in (first, second)]
            change = 'same' if _equal(*held) else 'records_changed'
        if change:
            counts[change] += 1
        rows.append(dict(text=text, old=verdicts[0], new=verdicts[1], change=change))
    return dict(old=old.head(), new=new.head(), proves=PROVES, rows=rows, counts=counts, not_compared=sum(row['change'] is None for row in rows), total=len(rows))


# Command line

class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message)


def _seconds(text):
    if not re.fullmatch('[0-9]+([.][0-9]+)?', text):
        raise argparse.ArgumentTypeError(f'{text!r} is no number of seconds from 0')
    return float(text)


def _arguments(argv):
    parser = Arguments(prog='grammar.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True, parser_class=Arguments)
    for name in ('languages', 'read', 'check', 'test', 'compare', 'compose'):
        part = commands.add_parser(name, allow_abbrev=False)
        part.add_argument('--definition', action='append', default=[], metavar='FILE', help='a further language definition')
        if name in ('read', 'check', 'test', 'compose'):
            part.add_argument('--language', required=True, metavar='ID@REVISION')
        if name in ('read', 'check'):
            source = part.add_mutually_exclusive_group()
            source.add_argument('--text')
            source.add_argument('--file')
        if name in ('read', 'check', 'test'):
            part.add_argument('--native', default=os.environ.get('GBNF_VALIDATOR'), metavar='PROGRAM', help='test-gbnf-validator of llama.cpp')
        if name in ('read', 'check', 'test', 'compare'):
            part.add_argument('--seconds', type=_seconds, default=SECONDS, metavar='N', help='time limit of one text, 0 for none')
        if name == 'check':
            part.add_argument('--case', required=True, metavar='FILE')
        if name == 'compare':
            part.add_argument('--old', required=True, metavar='ID@REVISION')
            part.add_argument('--new', required=True, metavar='ID@REVISION')
            part.add_argument('--texts', metavar='FILE', help='a JSON list of texts')
    return parser.parse_args(argv)


def _json(path, label):
    try:
        return read_json(Path(path), label)
    except OSError as error:
        raise Refusal(f'{label} is not readable: {error.strerror or error}') from None
    except (ValueError, RecursionError) as error:
        raise Refusal(str(error)) from None


def _run(options):
    known = definitions(options.definition)
    if options.command == 'languages':
        rows = [dict(row.head(), title=row.title, absent=row.absent, unknown_fields=row.unknown_fields, problems=row.stopping())
                for name in sorted(known['languages']) for row in known['languages'][name]]
        return dict(languages=rows, unreadable=known['unreadable'],
                    conflicts=[dict(language=name, paths=[str(row.path) for row in rows]) for name, rows in sorted(known['languages'].items()) if len(rows) > 1])
    if options.command == 'compare':
        old, new = (usable(select(name, known)) for name in (options.old, options.new))
        texts = _json(options.texts, options.texts) if options.texts else None
        if texts is not None and not (isinstance(texts, list) and all(isinstance(text, str) for text in texts)):
            raise Refusal(f'{options.texts} holds no JSON list of texts')
        return compare(old, new, texts, options.seconds)
    language = select(options.language, known)
    if options.command == 'test':
        return test(language, options.native, options.seconds)
    usable(language)
    if options.command == 'compose':
        return dict(language=language.head(), proves=PROVES, grammar=language.grammar, grammar_sha256=language.grammar_sha256,
                    components=language.components, shared=language.shared)
    case = _json(options.case, options.case) if options.command == 'check' else None
    if options.text is not None:
        data = os.fsencode(options.text)
    elif options.file is not None:
        try:
            data = Path(options.file).read_bytes()
        except (OSError, ValueError) as error:
            raise Refusal(f"{options.file} is not readable: {getattr(error, 'strerror', None) or error}") from None
    else:
        data = sys.stdin.buffer.read()
    reply = reading(language, data, options.native, options.seconds)
    return reply if case is None else check(reply, case, Path(options.case).parent)


def encode(value):
    """The JSON text of a reply. A tree with many levels needs no nested call."""
    try:
        return json.dumps(value, ensure_ascii=False)
    except RecursionError:
        pass
    parts, work = [], [(False, value)]
    while work:
        ready, part = work.pop()
        if ready:
            parts.append(part)
        elif isinstance(part, dict):
            rows = [[(True, (', ' if index else '') + json.dumps(key, ensure_ascii=False) + ': '), (False, item)] for index, (key, item) in enumerate(part.items())]
            work += reversed([(True, '{'), *(row for pair in rows for row in pair), (True, '}')])
        elif isinstance(part, (list, tuple)):
            rows = [[(True, ', ')] * bool(index) + [(False, item)] for index, item in enumerate(part)]
            work += reversed([(True, '['), *(row for pair in rows for row in pair), (True, ']')])
        else:
            parts.append(json.dumps(part, ensure_ascii=False))
    return ''.join(parts)


def main(argv=None):
    try:
        text = encode(_run(_arguments(argv)))
    except Refusal as error:
        record_stop(error)
        print(' '.join(str(error).split()), file=sys.stderr)
        return 2
    sys.stdout.buffer.write(text.encode('utf-8', 'backslashreplace') + b'\n')
    sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
