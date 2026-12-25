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
  as_of       the date of the request, or null. Without a date the result holds the ended rules too. dated then gives the
              start and end dates of the shown rules, and dated_text says that the question gives no date. With a date,
              rules_outside_date counts the active rules that are not valid on it.
--conditions lists the conditions without an answer in place of the entries, the condition with the most rules first.
--show selects states. Without it the result shows all states.
--order special numbers the shown entries again and puts the general conditions last ("A team develops software."). It
serves the rules that apply, after the answers: --show applies --order special. No entry leaves the result.
"""
from __future__ import annotations

import argparse
import collections
from contextlib import closing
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


def dated_fields(records, as_of=None):
    """The validity of a reply to a request without a date: the records with a start or end date, and a sentence about them.

    Each record holds id and can hold valid_from and valid_until. A request with a date gives an empty result, and so does
    a reply without a dated record."""
    dated = [dict(id=record['id'], valid_from=record.get('valid_from'), valid_until=record.get('valid_until'))
             for record in records if record.get('valid_from') or record.get('valid_until')]
    if as_of or not dated:
        return {}
    ends = [f"{record['id']} until {record['valid_until']}" for record in dated if record['valid_until']]
    return dict(validity='NO_DATE_IN_QUESTION', dated=dated, dated_text=(
        f'The question gives no date. {len(dated)} of the {len(records)} records of this reply have validity dates, so their '
        'validity for this question is unknown. ' + ('End dates: ' + '; '.join(ends) + '.' if ends else 'None of them has an end date.')))


def read_rules(db, as_of=None):
    """The text rules with the source of each one, in the order of the ID. A date selects the rules that are valid on it.

    Without a date, a rule keeps its place and shows its dates."""
    rows = db.execute("""SELECT r.rule_id,r.version,r.condition,r.action,r.passage_id,p.locator,d.document_id,d.title,e.url,
               r.valid_from,r.valid_until
        FROM kb_inference_rule r LEFT JOIN src_source_passage p USING(passage_id)
        LEFT JOIN document_section s ON s.section_id=p.section_id LEFT JOIN document_edition e USING(edition_id)
        LEFT JOIN source_document d USING(document_id)
        WHERE r.kind='case' AND r.status='active' AND (:d IS NULL OR (r.valid_from IS NULL OR r.valid_from<=:d)
          AND (r.valid_until IS NULL OR r.valid_until>:d)) ORDER BY r.rule_id,r.version""", dict(d=as_of))
    names = ('rule_id', 'version', 'condition', 'action', 'passage_id', 'locator', 'document_id', 'source', 'url')
    return [dict(zip(names, row), condition_id=condition_id(row[2]), **{
        name: value for name, value in zip(('valid_from', 'valid_until'), row[9:]) if value}) for row in rows]


def outside_date(db, rules, as_of):
    """The count of the active rules that a date leaves out, with a sentence about them. Empty when it leaves out none."""
    total = db.execute("SELECT count(*) FROM kb_inference_rule WHERE kind='case' AND status='active'").fetchone()[0] if as_of else 0
    left = total - len(rules)
    return dict(rules_outside_date=left, rules_outside_date_text=(
        f'{left} of {total} active rules are not valid on {as_of} and are absent from this reply. '
        'A request without a date holds them with their dates.')) if left > 0 else {}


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


def vector_file(path, key=None):
    from harness import local_models
    base = local_models.vector_index_path(path, key)
    return base.with_name(base.stem + '-rules.sqlite3')


def _model(path, name=None):
    """The record of the model of a knowledge base file, or of a model that the caller names, with its largest size."""
    from harness import local_models
    record = local_models.resolve(name) if name else local_models.vector_model(local_models.settings(), path)
    return dict(record, size=max(record['definition']['sizes']))


def choice(path):
    """The model of a knowledge base file, None with vector search OFF, or a text with the fault of the definition."""
    from harness import local_models
    try:
        return _model(path) if local_models.settings()['vectors'] else None
    except ValueError as error:
        return str(error)


def build_vectors(path, rules, encoder=None, target=None, name=None):
    """Add the absent vectors of the rules to a cache file. The knowledge base does not change."""
    import embedding
    import vector_index
    model = _model(path, name)
    key, size = model['key'], model['size']
    with closing(vector_index.open_index(target or vector_file(path, key))) as db:
        with db:
            db.execute("INSERT OR REPLACE INTO vector_state VALUES('source_path',?)", (str(Path(path).resolve()),))
        have = {row[0] for row in db.execute('SELECT digest FROM embedding WHERE model=? AND size=?', (key, size))}
        absent = {text_digest(text): text for rule in rules for text in rule_texts(rule)}
        absent = [(digest, text) for digest, text in absent.items() if digest not in have]
        absent.sort(key=lambda item: len(item[1]))
        for start in range(0, len(absent), 512):
            encoder = encoder or embedding.load(model)
            batch = absent[start:start + 512]
            values = embedding.cut(encoder.texts([text for _, text in batch]), size).astype('<f2')
            with db:
                db.executemany("INSERT OR IGNORE INTO embedding VALUES(?,?,?,'float16',?)",
                               [(key, size, digest, value.tobytes()) for (digest, _), value in zip(batch, values)])
    return dict(added=len(absent), model=model['label'], size=size)


def read_vectors(path, rules, target=None, name=None):
    """The matrix of the conditions and the matrix of the full rules, or a text with the reason of their absence."""
    import numpy as np
    import vector_index
    model = _model(path, name)
    key, size = model['key'], model['size']
    target = Path(target or vector_file(path, key))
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
    from catalog_ranking import sentence_points
    texts = sentences(task)
    ranked = lambda scores: sorted(range(len(rules)), key=lambda number: (
        -scores[number], rules[number]['rule_id'], rules[number]['version']))
    sides = []
    if vectors is not None:
        import embedding
        import numpy as np
        query = embedding.cut((encoder or embedding.load(name)).texts(texts, 'query'), vectors[0].shape[1])
        # Six decimals: the order must not depend on the last bits of a sum.
        sides = [(weight, np.round(matrix @ query.T, 6).T.tolist()) for weight, matrix in zip((.5, 1.), vectors)]
    points = sentence_points([[(.5, [rule for rule in ranked(scores) if scores[rule]]),
                               *((weight, ranked(side[number])) for weight, side in sides)]
                              for number, scores in enumerate(word_scores(rules, texts))])
    return ranked([points.get(number, 0.) for number in range(len(rules))])


def same_rules(rules, vectors=None, model=None):
    """One group number for each rule. A group holds at most one rule of a source, except for equal texts.

    Two rules share a group when their texts are equal, or when each one is the nearest rule of the other in its source,
    both reach the similarities and both state the same numbers. A measurement gave the similarities for the models of the
    registry only. With a complete definition file (it has the field version), only equal texts share a group."""
    parent = list(range(len(rules)))

    def root(number):
        while parent[number] != number:
            number = parent[number]
        return number

    first = {}
    for number, rule in enumerate(rules):
        parent[number] = first.setdefault((normal(rule['condition']), normal(rule['action'])), number)
    if vectors is not None and rules and not (model and 'version' in model['definition']):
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
           conditions=False, order='task', groups=None):
    """The result that the module text describes. page_size=None gives every entry. name is the record of the model."""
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
    reading = reading_order(rules, task, vectors, encoder, name)
    group = same_rules(rules, vectors, name) if groups is None else groups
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


# The tool of the knowledge server (kb/mcp_catalog.py): description, arguments, required arguments.
TOOLS = {'find_rules': (
    'Find the rules (condition, action, source) that apply to a task, a design or a problem. Give the whole request in '
    'task, in the words and the language of its writer. Call it before an engineering decision, for each KB that '
    'list_kbs shows with this tool. entries holds the rules, the best match first, and a position is no evidence. Read '
    'each condition and judge it against the task. Then call again with answers, show ["applies", "open"] and order '
    '"special": entries then holds the rules that apply, and questions holds what the owner of the task must answer. '
    'Rules of several sources that state the same share one entry. Continue with page.next_offset and page.snapshot. '
    'vectors says why the order used words only. Call passage_source with the passage_id to cite a rule. Nothing is '
    'stored, and the owner decides.', 'task answers show order as_of limit offset snapshot', 'task')}
# The default count of entries of a tool page. A caller can ask for any count.
TOOL_PAGE = 200
ARGUMENTS = {
    'task': 'The request, the design or the problem as its writer wrote it, in any language. '
            'Example: "We build a web portal for a hospital pharmacy. The source code holds the database password."',
    'answers': 'One answer for each judged condition; it decides every rule with this condition. Example: [{"condition": '
               '"Code needs a secret.", "answer": true, "evidence": "the source code holds the database password"}].',
    'show': 'States of the returned rules: applies, open, not_judged, excluded. Default: all. Example: ["applies", "open"].',
    'order': 'task (the best match first) or special (general conditions last, for the rules that apply). Example: "special".',
    'as_of': 'Date in the form YYYY-MM-DD: the reply holds the rules that are valid on it, and rules_outside_date counts the '
             'others. Without a date it holds every active rule, and dated gives the start and end dates. Example: "2026-12-20".',
    'limit': f'Count of entries in a page; 0 gives every entry. Default {TOOL_PAGE}. Example: 1000.',
    'offset': 'Entry offset of the page; take it from page.next_offset. Example: 200.',
    'snapshot': 'Continuation from page.snapshot, with the same other arguments. Example: "92ce...".',
}
SHAPES = {'show': {'items': {'type': 'string', 'enum': list(STATES)}}, 'answers': {'items': {
    'type': 'object', 'required': ['condition', 'answer'], 'properties': {
        'condition': {'type': 'string', 'description': 'The text of the condition, as entries gives it.'},
        'answer': {'enum': [True, False, 'unknown']},
        'evidence': {'type': 'string', 'description': 'The fact of the task. Required for true and false.'},
        'question': {'type': 'string', 'description': 'The question to the owner of the task. Required for unknown.'}}}}}
# Seconds that a call waits for the first load of the model. After it, the order uses words only.
MODEL_WAIT = 25
_READ = {}      # file -> (revision, date, model, state of the vector file) and the rules, vectors and groups of the last call


class _LoadedModel:
    """The encoder of the resident model process (harness/local_models.py)."""

    def __init__(self, model):
        self.model = model

    def texts(self, texts, task='query'):
        import numpy as np
        from harness import local_models
        answer = local_models.request('encode', MODEL_WAIT, wait=True, model=self.model, texts=list(texts))
        if answer is None:
            raise ValueError('the vector model gave no answer in time')
        return np.array(answer['vectors'], dtype=np.float32)


def _prepared(db, file, revision, day, model):
    """The rules, their vectors (or the reason of their absence) and their groups, kept for the next call.

    model is a value of choice()."""
    key = revision, day, model
    if isinstance(model, dict):
        try:
            info = vector_file(file, model['key']).stat()
            state = info.st_ino, info.st_size, info.st_mtime_ns
        except OSError:
            state = None
        key = revision, day, model['label'], model['digest'], state
    if _READ.get(file, (None,))[0] != key:
        rules, vectors = read_rules(db, day), 'off: the user can turn vector search on (eng_sk vectors)'
        if isinstance(model, str):
            vectors = model
        elif model:
            try:
                vectors = read_vectors(file, rules, name=model)
            except (ImportError, OSError, ValueError, KeyError) as error:
                vectors = f'{type(error).__name__}: {error}'
        _READ[file] = key, rules, vectors, same_rules(rules, None if isinstance(vectors, str) else vectors, model)
    return _READ[file][1:]


def tool_query(db, args, revision):
    """Answer one call of find_rules. revision() gives the revision of the file of the connection db."""
    from catalog_search import _token
    from passages import valid_as_of
    from settings import count_limit

    day = valid_as_of(args['as_of']) if 'as_of' in args else None
    limit, offset = count_limit(args.get('limit'), TOOL_PAGE), args.get('offset', 0)
    if offset < 0:
        raise ValueError('offset must be nonnegative')
    before, file = revision(), db.execute('PRAGMA database_list').fetchone()[2]
    if before is None or not file:
        raise ValueError('database revision unavailable, repeat the call')
    model = choice(file)
    rules, vectors, groups = _prepared(db, file, before, day, model)
    options = dict(answers=args.get('answers', ()), show=args.get('show') or STATES, order=args.get('order', 'task'),
                   start=offset + 1, page_size=limit)
    reason = vectors if isinstance(vectors, str) else 'on'
    result = None
    if reason == 'on':
        try:
            result = search(rules, args['task'], vectors=vectors, encoder=_LoadedModel(model), groups=groups, **options)
        except (ImportError, OSError) as error:
            reason = f'{type(error).__name__}: {error}'
        except ValueError as error:
            if 'model' not in str(error):
                raise
            reason = str(error)
    if result is None:
        result = search(rules, args['task'], groups=groups, **options)
    request = {key: item for key, item in args.items() if key not in ('limit', 'offset', 'snapshot')}
    snapshot = _token(['find_rules', dict(request, as_of=day), before, reason, model['label'] if isinstance(model, dict) else None])
    if (offset or 'snapshot' in args) and args.get('snapshot') != snapshot:
        raise ValueError('missing or stale find_rules snapshot, restart at offset 0 without snapshot')
    if revision() != before:
        raise ValueError('database changed during the call, restart at offset 0 without snapshot')
    keep = ('rule_id', 'condition', 'action', 'passage_id', 'source', 'locator', 'evidence', 'question', 'valid_from', 'valid_until')
    following = result.pop('next_from')
    entries = [dict(position=row['position'], state=row['state'], rules=[
        {key: rule[key] for key in keep if rule.get(key)} for rule in row['rules']]) for row in result['entries']]
    dates = dated_fields([dict(rule, id=rule['rule_id']) for row in entries for rule in row['rules']], day)
    return dict(as_of=day, **dates, **outside_date(db, rules, day), rules=result['rules'], questions=result['questions'], entries=entries, vectors=reason,
                page=dict(total=result['total'], offset=offset, limit=limit or 0, has_more=following is not None,
                          next_offset=following and following - 1, snapshot=snapshot))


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
    parser.add_argument('--as-of', metavar='DATE', help='the rules that are valid on this date (default: every active rule, with its dates)')
    parser.add_argument('--show', nargs='+', choices=STATES, default=STATES)
    parser.add_argument('--from', dest='start', type=int, default=1)
    parser.add_argument('--page-size', type=lambda text: None if text == 'all' else int(text), default=PAGE)
    parser.add_argument('--conditions', action='store_true')
    parser.add_argument('--order', choices=ORDERS, default='task',
                        help='special puts the general conditions last, for the rules that apply')
    a = parser.parse_args(argv)
    with closing(open_db(a.db, 'read')) as db:
        rules = read_rules(db, a.as_of)
        outside = outside_date(db, rules, a.as_of)
    if a.build_vectors:
        try:
            result = build_vectors(a.db, rules)
        except ValueError as error:
            parser.exit(1, f'{error}\n')
    elif a.task is None:
        parser.error('a search needs the file of the task')
    else:
        vectors, reason, model = None, 'off', None
        if a.vectors == 'on' or a.vectors == 'auto' and local_models.settings()['vectors']:
            reason = 'on'
            try:
                model = _model(a.db)
                vectors = read_vectors(a.db, rules, name=model)
            except ValueError as error:
                vectors = str(error)
            if isinstance(vectors, str):
                if a.vectors == 'on':
                    parser.exit(2, vectors + '\n')
                vectors, reason = None, vectors
        answers = json.loads(Path(a.answers).read_text(encoding='utf-8')) if a.answers else []
        try:
            result = search(rules, Path(a.task).read_text(encoding='utf-8'), answers, vectors, name=model, show=a.show,
                            start=a.start, page_size=a.page_size, conditions=a.conditions, order=a.order)
        except ValueError as error:
            parser.exit(2, f'{error}\n')
        result['vectors'] = reason
        shown = [dict(rule, id=rule['rule_id']) for row in result.get('entries', ()) for rule in row['rules']]
        result = dict(as_of=a.as_of, **dated_fields(shown, a.as_of), **outside, **result)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()
