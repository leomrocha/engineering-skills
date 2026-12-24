"""Rank all text rules of a knowledge base for one task, and record which conditions the task meets.

Usage: rule_search.py DB TASK.txt [--answers ANSWERS.json] [--vectors auto|on|off] [--as-of DATE]
                      [--show NAME ...] [--from POSITION] [--page-size N|all] [--conditions]
                      [--order task|special]
       rule_search.py DB --build-vectors
TASK.txt holds the task as its writer wrote it, in any language. The knowledge base does not change.

The result holds every text rule. A position gives the reading order and never a reason to leave a rule out. A rule
leaves the open work only through an answer to its condition. ANSWERS.json is a list. Each answer holds
  condition   the condition_id of a rule, or the text of its condition
  answer      true (the task meets the condition), false (it does not) or "unknown" (the task does not say)
  evidence    the fact of the task that gives the answer (for true and false)
  question    the question to the owner of the task (for "unknown")
One answer decides every rule with this condition.

Result (JSON):
  rules       the count of the rules for each state: applies, open (the answer is unknown), not_judged, excluded
  entries     the rules in the reading order. Rules of several sources that state the same share one entry.
  questions   the open questions, the question that decides the most rules first
  total       the count of all entries (or conditions) of the request
  next_from   the position of the next page, or null at the end. A page has 1,000 entries by default. --page-size asks
              for another size, and --page-size all gives everything in one page.
  vectors     on, or the reason why the ranking used words only
--conditions lists the conditions without an answer in place of the entries, the condition with the most rules first.
--show selects states. Without it the result shows all states.
--order special numbers the shown entries again and puts the general conditions last ("A team develops software."). It
serves the rules that apply, after the answers: --show applies --order special. No entry leaves the result.
"""
from __future__ import annotations

import argparse
import collections
from contextlib import closing
import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

# The default page. No evidence supports a smaller one: expected rules stood behind position 5,000 of 10,457.
PAGE = 1000
STATES = ('applies', 'open', 'not_judged', 'excluded')
ORDERS = ('task', 'special')
# Two rules of different sources state the same when their full texts and their conditions reach these similarities.
SAME_RULE, SAME_CONDITION = .94, .85


def normal(text):
    return ' '.join(re.findall(r'\w+', text.casefold()))


def condition_id(text):
    return 'cond:' + hashlib.sha256((normal(text) or text).encode()).hexdigest()[:16]


def read_rules(db, as_of):
    """The text rules of one date with the source of each one, in the order of the ID."""
    rows = db.execute("""SELECT r.rule_id,r.version,r.condition,r.action,r.passage_id,p.locator,d.document_id,d.title,e.url
        FROM kb_inference_rule r LEFT JOIN src_source_passage p USING(passage_id)
        LEFT JOIN document_section s ON s.section_id=p.section_id LEFT JOIN document_edition e USING(edition_id)
        LEFT JOIN source_document d USING(document_id)
        WHERE r.kind='case' AND r.status='active' AND (r.valid_from IS NULL OR r.valid_from<=:d)
          AND (r.valid_until IS NULL OR r.valid_until>:d) ORDER BY r.rule_id,r.version""", dict(d=as_of))
    names = ('rule_id', 'version', 'condition', 'action', 'passage_id', 'locator', 'document_id', 'source', 'url')
    return [dict(zip(names, row), condition_id=condition_id(row[2])) for row in rows]


def sentences(task):
    """The whole task, and each sentence of more than three words when it has several."""
    parts = [part for part in re.split(r'(?<=[.!?;:])\s+|\n+', task.strip()) if len(part.split()) > 3]
    return [task] + (parts if len(parts) > 1 else [])


def words(text):
    return [word[:7] for word in re.findall(r'[^\W\d_]{3,}', text.casefold())]


def special_first(rows, rules):
    """The entries with the special conditions first and the general ones last, for example "A team develops software."

    A condition is special when it holds many words, or words that few conditions hold. The place of an entry is the sum
    of its place in the reading order and of its place by this weight."""
    count = collections.Counter(word for rule in rules for word in set(words(rule['condition'])))
    weight = [sum(math.log(len(rules) / count[word]) for word in sorted(set(words(row['rules'][0]['condition'])))) for row in rows]
    place = {number: place for place, number in enumerate(sorted(range(len(rows)), key=lambda number: (-weight[number], number)))}
    return [rows[number] for number in sorted(range(len(rows)), key=lambda number: (number + place[number], number))]


def word_scores(rules, texts):
    """BM25 of the word beginnings, one list of scores for each text. The condition counts two times."""
    documents = [words(rule['condition']) * 2 + words(rule['action']) for rule in rules]
    average = sum(map(len, documents)) / max(1, len(documents)) or 1
    places = collections.defaultdict(list)
    for number, document in enumerate(documents):
        for word, count in collections.Counter(document).items():
            places[word].append((number, count * 2.2 / (count + 1.2 * (.25 + .75 * len(document) / average))))
    result = []
    for text in texts:
        scores = [0.] * len(rules)
        for word in sorted(set(words(text))):
            found = places.get(word, ())
            weight = math.log(1 + (len(rules) - len(found) + .5) / (len(found) + .5))
            for number, value in found:
                scores[number] += weight * value
        result.append(scores)
    return result


def rule_texts(rule):
    return rule['condition'], rule['condition'].rstrip('.') + '. ' + rule['action']


def text_digest(text):
    return hashlib.sha256(text.encode()).digest()[:16]


def vector_file(path):
    import vector_index
    base = vector_index.index_path(path)
    return base.with_name(base.stem + '-rules.sqlite3')


def _model(name=None):
    import embedding
    from harness import local_models
    name = name or local_models.settings()['model'] or embedding.registry()['default']
    spec = embedding.registry()['models'][name]
    return name, f"{name}@{spec['commit']}", max(spec['sizes'])


def build_vectors(path, rules, encoder=None, target=None, name=None):
    """Add the absent vectors of the rules to a cache file. The knowledge base does not change."""
    import embedding
    import vector_index
    name, key, size = _model(name)
    with closing(vector_index.open_index(target or vector_file(path))) as db:
        have = {row[0] for row in db.execute('SELECT digest FROM embedding WHERE model=? AND size=?', (key, size))}
        absent = {text_digest(text): text for rule in rules for text in rule_texts(rule)}
        absent = [(digest, text) for digest, text in absent.items() if digest not in have]
        absent.sort(key=lambda item: len(item[1]))
        for start in range(0, len(absent), 512):
            encoder = encoder or embedding.load(name)
            batch = absent[start:start + 512]
            values = embedding.cut(encoder.texts([text for _, text in batch]), size).astype('<f2')
            with db:
                db.executemany("INSERT OR IGNORE INTO embedding VALUES(?,?,?,'float16',?)",
                               [(key, size, digest, value.tobytes()) for (digest, _), value in zip(batch, values)])
    return dict(added=len(absent), model=name, size=size)


def read_vectors(path, rules, target=None, name=None):
    """The matrix of the conditions and the matrix of the full rules, or a text with the reason of their absence."""
    import numpy as np
    import vector_index
    name, key, size = _model(name)
    target = Path(target or vector_file(path))
    if not target.is_file():
        return 'no vectors: run rule_search.py DB --build-vectors'
    with closing(vector_index.open_index(target)) as db:
        have = dict(db.execute('SELECT digest,value FROM embedding WHERE model=? AND size=?', (key, size)))
    digests = [[text_digest(text) for text in rule_texts(rule)] for rule in rules]
    absent = sum(any(digest not in have for digest in pair) for pair in digests)
    if absent:
        return f'{absent} rules have no vector: run rule_search.py DB --build-vectors'
    return tuple(np.array([np.frombuffer(have[pair[side]], '<f2') for pair in digests], dtype=np.float32).reshape(-1, size)
                 for side in (0, 1))


def reading_order(rules, task, vectors=None, encoder=None, name=None):
    """All rule numbers, the best match first. A rule keeps its best sentence, and half of its match with the whole task."""
    texts = sentences(task)
    places = lambda scores: {number: place for place, number in enumerate(
        sorted(range(len(rules)), key=lambda number: (-scores[number], rules[number]['rule_id'], rules[number]['version'])))}
    sides = []
    if vectors is not None:
        import embedding
        import numpy as np
        name, _, size = _model(name)
        query = embedding.cut((encoder or embedding.load(name)).texts(texts, 'query'), size)
        # Six decimals: the order must not depend on the last bits of a sum.
        sides = [(weight, np.round(matrix @ query.T, 6).T.tolist()) for weight, matrix in zip((.5, 1.), vectors)]
    total = []
    for number, scores in enumerate(word_scores(rules, texts)):
        place = places(scores)
        value = [.5 / (20 + place[rule]) if scores[rule] else 0. for rule in range(len(rules))]
        for weight, side in sides:
            place = places(side[number])
            value = [old + weight / (20 + place[rule]) for rule, old in enumerate(value)]
        total.append(value)
    final = [max(column) + .5 * column[0] for column in zip(*total)]
    place = places(final)
    return sorted(range(len(rules)), key=place.__getitem__)


def same_rules(rules, vectors=None):
    """One group number for each rule. A group holds at most one rule of a source, except for equal texts.

    Two rules share a group when their texts are equal, or when each one is the nearest rule of the other in its source,
    both reach the similarities and both state the same numbers."""
    parent = list(range(len(rules)))

    def root(number):
        while parent[number] != number:
            number = parent[number]
        return number

    first = {}
    for number, rule in enumerate(rules):
        parent[number] = first.setdefault((normal(rule['condition']), normal(rule['action'])), number)
    if vectors is not None and rules:
        import numpy as np
        conditions, full = vectors
        source = np.unique([rule['document_id'] or rule['rule_id'] for rule in rules], return_inverse=True)[1]
        numbers = [sorted(re.findall(r'\d+', rule['action'])) for rule in rules]
        nearest = {}
        for start in range(0, len(rules), 1024):
            near = full[start:start + 1024] @ full.T
            for row, other in zip(*np.nonzero(near >= SAME_RULE)):
                number, other, value = start + int(row), int(other), float(near[row, other])
                if source[number] != source[other] and value > nearest.get((number, int(source[other])), (0,))[0]:
                    nearest[number, int(source[other])] = value, other
        pairs = sorted((-value, number, other) for (number, _), (value, other) in nearest.items()
                       if number < other and nearest.get((other, int(source[number])), (0, None))[1] == number
                       and numbers[number] == numbers[other] and conditions[number] @ conditions[other] >= SAME_CONDITION)
        members = collections.defaultdict(set)
        for number in range(len(rules)):
            members[root(number)].add(int(source[number]))
        for _, number, other in pairs:
            a, b = root(number), root(other)
            if a != b and not members[a] & members[b]:
                parent[b] = a
                members[a] |= members.pop(b)
    return [root(number) for number in range(len(rules))]


def read_answers(rows, rules):
    """Check the answers and return them for each condition ID."""
    if not isinstance(rows, list):
        raise ValueError('expected a list of answers')
    known, result = {rule['condition_id'] for rule in rules}, {}
    for row in rows:
        name = row.get('condition') if isinstance(row, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError('each answer needs a condition')
        ident = name if name in known else condition_id(name)
        if ident not in known:
            raise ValueError(f'no rule has the condition {name}')
        answer = row.get('answer')
        if answer is not True and answer is not False and answer != 'unknown':
            raise ValueError(f'{name}: the answer is true, false or "unknown"')
        field = 'question' if answer == 'unknown' else 'evidence'
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError(f'{name}: the answer needs the field {field}')
        if ident in result and result[ident]['answer'] != answer:
            raise ValueError(f'{name}: two answers disagree')
        result[ident] = dict(answer=answer, state={True: 'applies', False: 'excluded'}.get(answer, 'open'), **{field: row[field]})
    return result


def search(rules, task, answers=(), vectors=None, encoder=None, name=None, show=STATES, start=1, page_size=PAGE,
           conditions=False, order='task'):
    """The result that the module text describes. page_size=None gives every entry."""
    if not isinstance(task, str) or not task.strip():
        raise ValueError('the task is empty')
    if start < 1 or page_size is not None and page_size < 1:
        raise ValueError('a position and a page size start at 1')
    if set(show) - set(STATES):
        raise ValueError('the states are ' + ', '.join(STATES))
    answers = read_answers(list(answers), rules)
    state = lambda rule: answers.get(rule['condition_id'], {}).get('state', 'not_judged')
    count = collections.Counter(map(state, rules))
    size = collections.Counter(rule['condition_id'] for rule in rules)
    if order not in ORDERS or order == 'special' and conditions:
        raise ValueError('the order of the entries is task or special, and conditions have no order special')
    reading, group = reading_order(rules, task, vectors, encoder, name), same_rules(rules, vectors)
    result = dict(rules=dict({key: count[key] for key in STATES}, total=len(rules)), questions=sorted(
        (dict(condition_id=ident, question=row['question'], rules=size[ident])
         for ident, row in answers.items() if row['state'] == 'open'), key=lambda row: (-row['rules'], row['condition_id'])))
    if conditions:
        text, left = {}, []
        for number in reading:
            rule = rules[number]
            if state(rule) == 'not_judged' and text.setdefault(rule['condition_id'], rule['condition']) is rule['condition']:
                left.append(rule['condition_id'])
        rows = [dict(condition_id=ident, condition=text[ident], rules=size[ident])
                for ident in sorted(dict.fromkeys(left), key=lambda ident: -size[ident])]
        rows = [dict(position=position, **row) for position, row in enumerate(rows, 1)]
    else:
        # A rule with a false condition leaves its group, so that it hides no rule that another source states.
        groups = {}
        for number in reading:
            rule = rules[number]
            groups.setdefault((group[number], state(rule) == 'excluded'), []).append(dict(rule, state=state(rule), **{
                key: value for key, value in answers.get(rule['condition_id'], {}).items() if key in ('evidence', 'question')}))
        rows = [dict(position=position, state=min((rule['state'] for rule in members), key=STATES.index), rules=members)
                for position, members in enumerate(groups.values(), 1)]
        rows = [row for row in rows if row['state'] in show]
        if order == 'special':
            rows = [dict(row, position=position) for position, row in enumerate(special_first(rows, rules), 1)]
    result['total'] = len(rows)
    rows = [row for row in rows if row['position'] >= start]
    page = rows if page_size is None else rows[:page_size]
    result['conditions' if conditions else 'entries'] = page
    result['next_from'] = rows[len(page)]['position'] if len(page) < len(rows) else None
    return result


def main(argv=None):
    from harness import local_models
    from ontology import open_db

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('db')
    parser.add_argument('task', nargs='?')
    parser.add_argument('--build-vectors', action='store_true')
    parser.add_argument('--answers')
    parser.add_argument('--vectors', choices=('auto', 'on', 'off'), default='auto',
                        help='auto follows the vector setting of the user')
    parser.add_argument('--as-of', default=datetime.date.today().isoformat())
    parser.add_argument('--show', nargs='+', choices=STATES, default=STATES)
    parser.add_argument('--from', dest='start', type=int, default=1)
    parser.add_argument('--page-size', type=lambda text: None if text == 'all' else int(text), default=PAGE)
    parser.add_argument('--conditions', action='store_true')
    parser.add_argument('--order', choices=ORDERS, default='task',
                        help='special puts the general conditions last, for the rules that apply')
    a = parser.parse_args(argv)
    with closing(open_db(a.db, 'read')) as db:
        rules = read_rules(db, a.as_of)
    if a.build_vectors:
        result = build_vectors(a.db, rules)
    elif a.task is None:
        parser.error('a search needs the file of the task')
    else:
        vectors, reason = None, 'off'
        if a.vectors == 'on' or a.vectors == 'auto' and local_models.settings()['vectors']:
            vectors, reason = read_vectors(a.db, rules), 'on'
            if isinstance(vectors, str):
                if a.vectors == 'on':
                    parser.exit(2, vectors + '\n')
                vectors, reason = None, vectors
        answers = json.loads(Path(a.answers).read_text(encoding='utf-8')) if a.answers else []
        try:
            result = search(rules, Path(a.task).read_text(encoding='utf-8'), answers, vectors, show=a.show, start=a.start,
                            page_size=a.page_size, conditions=a.conditions, order=a.order)
        except ValueError as error:
            parser.exit(2, f'{error}\n')
        result['vectors'] = reason
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()
