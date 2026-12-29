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
import functools
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]
from checks import record_stop  # noqa: E402
from file_cache import file_stamp, file_value, same_file, store, stored_path  # noqa: E402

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


def _active_rules(db):
    """[(rule, start date, end date)] of the active text rules, in the order of the ID."""
    rows = db.execute("""SELECT r.rule_id,r.version,r.condition,r.action,r.passage_id,p.locator,d.document_id,d.title,e.url,
               r.valid_from,r.valid_until
        FROM kb_inference_rule r LEFT JOIN src_source_passage p USING(passage_id)
        LEFT JOIN document_section s ON s.section_id=p.section_id LEFT JOIN document_edition e USING(edition_id)
        LEFT JOIN source_document d USING(document_id)
        WHERE r.kind='case' AND r.status='active' ORDER BY r.rule_id,r.version""")
    names = ('rule_id', 'version', 'condition', 'action', 'passage_id', 'locator', 'document_id', 'source', 'url')
    return [(dict(zip(names, row), condition_id=condition_id(row[2]), **{
        name: value for name, value in zip(('valid_from', 'valid_until'), row[9:]) if value}), *row[9:]) for row in rows]


def read_rules(db, as_of=None):
    """The text rules with the source of each one, in the order of the ID. A date selects the rules that are valid on it.

    Without a date, a rule keeps its place and shows its dates. The process reads the rules one time for each state of the
    file, and each date uses the same rules. Callers must not change a rule."""
    return [rule for rule, start, end in file_value(db, 'active rules', _active_rules)
            if as_of is None or (start is None or start <= as_of) and (end is None or end > as_of)]


def outside_date(db, rules, as_of):
    """The count of the active rules that a date leaves out, with a sentence about them. Empty when it leaves out none."""
    total = len(file_value(db, 'active rules', _active_rules)) if as_of else 0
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


# ---------------------------------------------------------------- general rules beside the records of a search

# The default count of related rules in one reply. related_limit asks for another count, and 0 gives each of them.
RELATED = 50
# The default count beside compact references. The rules with the strongest relation come first, and the page gives the total
# and the call for the other ones.
RELATED_REFERENCES = 10
GENERAL_RULES_VERSION = 1       # a change of general_rules, of its word functions or of their word lists gets a new number
# Statement kinds that state a rule. A statement of another kind counts when the title of its document names rules.
RULE_KINDS = ('requirement', 'recommendation', 'definition')
RULE_TITLE = re.compile(
    r'\b(?:rules?|requirements?|polic(?:y|ies)|regulations?|standards?|guidelines?|directives?|procedures?|specifications?|'
    r'code of practice|r[eè]gles?|r[eè]glements?|exigences?|politiques?|normes?|proc[ée]dures?|\w*regeln?|\w*anforderung(?:en)?|'
    r'\w*richtlinien?|\w*vorschrift(?:en)?|\w*norm(?:en)?|reglas?|requisitos?|normas?|pol[ií]ticas?|procedimientos?|'
    r'regol[ae]|requisiti|norm[ae]|politiche|regras?)\b', re.I)
# Words that name a part of a document or a rule, and no subject.
STRUCTURE_WORDS = frozenset('section chapter page table figure annex appendix part paragraph clause edition document version line '
                            'chapitre tableau annexe partie paragraphe alinéa édition abschnitt kapitel seite tabelle anhang '
                            'ausgabe capítulo página tabla anexo edición capitolo pagina tabella allegato edizione'.split())
# The vocabularies whose terms say nothing about the subject of a fact, and those whose predicates say nothing about it.
COMMON_VOCABULARY = ('rdf:', 'rdfs:', 'owl:', 'kb:')
COMMON_PREDICATES = ('dcterms:', 'skos:', 'prov:')
# The fields of a found record that name its subject, by record kind.
RECORD_TEXTS = {'statement': ('statement_text', 'scope', 'title', 'locator'), 'passage': ('summary', 'section_locator', 'title'),
                'fact': ('subject', 'predicate', 'object'), 'resource': ('title', 'goal', 'scope'), 'media': ('title',),
                'discovery': ('title', 'excerpt')}


# A word, or a sign that ends a sequence of words.
SUBJECT_PART = re.compile(r'[^\W_]+|[.:!?](?=\s|$)|[;|()\[\]\n。；：！？]')


@functools.lru_cache(maxsize=1 << 17)
def _subject_word(word):
    """The comparison forms of one normalized word. None for a word that ends a sequence, and () for a word without a subject."""
    from discovery import QUESTION_WORDS
    from search_index import _unspaced
    if not word.isascii() and _unspaced(word):
        word = unicodedata.normalize('NFC', word)
        return tuple(word[at:at + 2] for at in range(max(1, len(word) - 1)))
    if not word[0].isalnum() or any(char.isdigit() for char in word):
        return None
    if len(word) < 2 or word in QUESTION_WORDS or word in STRUCTURE_WORDS or RULE_TITLE.fullmatch(word):
        return ()
    return (word[:-1] if len(word) > 4 and word[-1] == 's' and word[-2] != 's' else word,)


def _subject_words(text):
    """The sequences of the words of a text that name a subject, as (comparison form, word). A word with a digit, a mark of a
    sentence and a table line end a sequence. A script without spaces gives each two neighbouring characters."""
    # A name such as bm:ratedCurrent or rated_current holds words.
    text = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', re.sub(r'(?<![\w.-])[\w.-]+:(?=\w)', ' ', text))
    if text.isascii():
        text = text.lower()
    else:
        text = ''.join(char for char in unicodedata.normalize('NFKD', text).casefold() if not unicodedata.combining(char))
    result, sequence = [], []
    for word in SUBJECT_PART.findall(text):
        forms = _subject_word(word)
        if forms is None:
            if sequence:
                result.append(sequence)
            sequence = []
        else:
            sequence += [(form, word if len(forms) == 1 else form) for form in forms]
    return [*result, sequence] if sequence else result


def _pairs(sequences):
    """The pairs of neighbouring subject words, in any order: sorted comparison forms -> the written words."""
    from search_index import UNSPACED_SCRIPT
    result = {}
    for sequence in sequences:
        for (one, first), (other, second) in zip(sequence, sequence[1:]):
            if one != other:
                pair = (one, other) if one < other else (other, one)
                if pair not in result:
                    joined = UNSPACED_SCRIPT.search(first) and first[1:] == second[:-1]
                    result[pair] = first + second[-1] if joined else f'{first} {second}'
    return result


def replaced_editions(db):
    """The recorded later editions of each replaced edition: edition ID -> [edition ID, edition, publication date when stored].

    A successor is no end date: a fact of the replaced edition keeps the dates that its source states."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if not {'edition_successor', 'document_edition'} <= tables:
        return {}
    date, timing = (('t.publication_date', 'LEFT JOIN edition_timing t ON t.edition_id=x.next_edition_id') if 'edition_timing' in tables
                    else ('NULL', ''))
    result = collections.defaultdict(list)
    for edition, *later in db.execute(f"""SELECT x.previous_edition_id,x.next_edition_id,e.revision,{date} FROM edition_successor x
            LEFT JOIN document_edition e ON e.edition_id=x.next_edition_id {timing} ORDER BY 1,2"""):
        result[edition].append({name: value for name, value in zip(('edition_id', 'edition', 'publication_date'), later) if value})
    return dict(result)


def name_replaced(db, rows):
    """Give each record of a replaced edition the key replaced_by_editions. A fact has the edition of its passage."""
    later = replaced_editions(db)
    for row in rows if later else ():
        edition = row.get('edition_id')
        if 'edition_id' not in row and row.get('passage_id'):
            found = db.execute('SELECT s.edition_id FROM src_source_passage p JOIN document_section s USING(section_id) '
                               'WHERE p.passage_id=?', (row['passage_id'],)).fetchone()
            edition = found and found[0]
        if edition in later:
            row['replaced_by_editions'] = later[edition]
    return rows


RULE_SOURCE = """LEFT JOIN document_section s ON s.section_id={0}.section_id LEFT JOIN document_edition e ON e.edition_id=s.edition_id
        LEFT JOIN source_document d ON d.document_id=e.document_id"""


def rule_rows(read, chosen='', values=()):
    """The active text rules in the order of their IDs. read(part, sql, values) gives rows, and chosen is a condition on rule_id."""
    exceptions = collections.defaultdict(list)
    for rule, version, text in read('exceptions of the rules', 'SELECT rule_id,version,description FROM kb_rule_exception '
                                    f"{f'WHERE {chosen} ' if chosen else ''}ORDER BY rule_id,version,position", values):
        exceptions[rule, version].append(text)
    names = ('id', 'version', 'condition', 'action', 'passage_id', 'locator', 'edition_id', 'edition', 'document_id', 'source',
             'valid_from', 'valid_until', 'pattern')
    return [dict(zip(names, row), kind='rule', exceptions=exceptions.get((row[0], row[1]))) for row in read(
        'text rules', f"""SELECT r.rule_id,r.version,r.condition,r.action,r.passage_id,p.locator,e.edition_id,e.revision,d.document_id,
            d.title,r.valid_from,r.valid_until,r.body_pattern FROM kb_inference_rule r LEFT JOIN src_source_passage p USING(passage_id)
            {RULE_SOURCE.format('p')} WHERE r.kind IN ('case','kb') AND r.status='active'{f' AND {chosen}' if chosen else ''} ORDER BY r.rule_id,r.version""", values)]


def statement_rows(read, chosen='', values=()):
    """The source statements in the order of their IDs, for read and chosen as in rule_rows with a condition on t.statement_id."""
    names = ('id', 'statement_kind', 'text', 'scope', 'status', 'locator', 'edition_id', 'edition', 'document_id', 'source')
    return (dict(zip(names, row), kind='statement') for row in read(
        'source statements', f"""SELECT t.statement_id,t.statement_kind,t.statement_text,t.scope,t.status,s.locator,e.edition_id,
            e.revision,d.document_id,d.title FROM source_statement t {RULE_SOURCE.format('t')}{f' WHERE {chosen}' if chosen else ''} ORDER BY t.statement_id""", values))


def unread_rows(patterns, without_kind, example):
    """({term: the rules whose pattern reads it}, the texts on the rows that the comparison cannot use).

    patterns holds (rule, its ID, its pattern). without_kind counts the statements without a kind, and example is the ID of the first one."""
    terms, unread, no_pattern = collections.defaultdict(list), [], []
    for rule, ident, pattern in patterns:
        if not pattern:
            continue
        try:
            pattern = json.loads(pattern)
            triples = [triple for group in (pattern.get('body') or [], *(pattern.get('negated') or [])) for triple in group]
            read_terms = {term for triple in triples for term in triple[:3] if isinstance(term, str) and term[:1] != '?'
                          and not term.startswith(COMMON_VOCABULARY)}
        except (ValueError, TypeError, AttributeError):
            no_pattern.append(ident)
            continue
        for term in read_terms:
            terms[term].append(rule)
    if no_pattern:
        unread.append(f'count of rules with an unreadable pattern: {len(no_pattern)} (for example {no_pattern[0]}). The '
                      'comparison used their words and passages, and no term of their patterns')
    if without_kind:
        unread.append(f'count of statements without a recorded kind: {without_kind} (for example {example}). The titles of '
                      'their documents name no rules, so a rule among these statements is absent here')
    return dict(terms), unread


def general_rules(db):
    """The stored rules and the statements that state a rule, with the places of their words, terms and passages.

    A date selects no row: each row shows its dates. missing names a part that the schema of the file does not hold, and
    unread states which stored rows the comparison cannot use."""
    missing = []

    def read(part, sql, values=()):
        try:
            return db.execute(sql, values).fetchall()
        except sqlite3.OperationalError as error:
            if 'no such' not in str(error):
                raise
            if 'no such table' not in str(error):       # a file without the table stores no such record
                missing.append(part)
            return []
    rows, no_kind = rule_rows(read), []
    for row in statement_rows(read):
        if row['statement_kind'] in RULE_KINDS or RULE_TITLE.search(row['source'] or ''):
            rows.append(row)
        elif not row['statement_kind']:
            no_kind.append(row['id'])
    links = read('links of the statements', 'SELECT subject_id,predicate,object_id FROM statement_relationship ORDER BY 1,2,3')
    pairs, documents, singles, passages, near = (collections.defaultdict(list) for _ in range(5))
    terms, unread = unread_rows([(number, row['id'], row.pop('pattern', None)) for number, row in enumerate(rows)], len(no_kind), no_kind[0] if no_kind else None)
    statements = {row['id']: number for number, row in enumerate(rows) if row['kind'] == 'statement'}
    for number, row in enumerate(rows):
        texts = [row.get(name) or '' for name in ('condition', 'action', 'text', 'locator')] + (row.get('exceptions') or [])
        sequences = [sequence for text in texts for sequence in _subject_words(text)]
        for pair in _pairs(sequences):
            pairs[pair].append(number)
        for word in {word for sequence in sequences for word, _ in sequence}:
            singles[word].append(number)
        documents[row['document_id'], row['source']].append(number)
        if row.get('passage_id'):
            passages[row['passage_id']].append(number)
    name_replaced(db, rows)
    titles = collections.defaultdict(list)
    for key in documents:
        for word in {word for sequence in _subject_words(key[1] or '') for word, _ in sequence}:
            titles[word].append(key)
    for one, predicate, other in links:
        for found, rule in ((one, other), (other, one)):
            if rule in statements:
                near[found].append((statements[rule], predicate))
    return dict(rows=rows, pairs=dict(pairs), titles=dict(titles), documents=dict(documents), singles=dict(singles),
                terms=terms, passages=dict(passages), links=dict(near), missing=missing, unread=unread)


def _packed(value):
    """The bytes of a result of general_rules. A list of pairs keeps each key that is a tuple."""
    return zlib.compress(json.dumps({name: part if isinstance(part, list) else list(part.items()) for name, part in value.items()},
                                    ensure_ascii=False).encode(), 3)


def _unpacked(content):
    value = json.loads(zlib.decompress(content))
    result = {name: value[name] for name in ('rows', 'missing', 'unread')}
    result.update({name: {tuple(key): numbers for key, numbers in value[name]} for name in ('pairs', 'documents')})
    result.update({name: dict(value[name]) for name in ('singles', 'terms', 'passages')})
    result.update({name: {key: [tuple(item) for item in items] for key, items in value[name]} for name in ('titles', 'links')})
    return result


def _rules_header(stamp):
    return json.dumps(dict(version=GENERAL_RULES_VERSION, stamp=stamp[1])).encode()


def store_general_rules(db):
    """Keep the result of general_rules for the present state of the file, for each later process. Return True when it is stored.

    mcp_catalog.store_file_check calls this function. A search only reads the result."""
    stamp = file_stamp(db)
    if stamp is None:
        return False
    try:
        value = general_rules(db)
        content = _packed(value)
        if _unpacked(content) != value or file_stamp(db) != stamp:
            return False
        store(stored_path(stamp[0], '.rules'), _rules_header(stamp) + b'\n' + content)
    except (sqlite3.Error, TypeError, ValueError):
        return False        # a search computes the rules and gives the reason of an error
    return True


def stored_general_rules(db):
    """The stored result of general_rules, or a new one when the file, the version or the store differs.

    The result stays for a file with another device number, for example after a restart. Another change time computes it again:
    a program can change a rule and set the modification time back, and the file check finds only damage, not other rules."""
    stamp = file_stamp(db)
    if stamp is not None:
        try:
            with open(stored_path(stamp[0], '.rules'), 'rb') as file:
                header = json.loads(file.readline())
                if header['version'] == GENERAL_RULES_VERSION and same_file(header['stamp'], stamp[1], inode_time=True):
                    return _unpacked(file.read())
        except (OSError, ValueError, KeyError, TypeError, zlib.error):
            pass
    return general_rules(db)


def subject_of(kind, record, sequences=_subject_words):
    """The sequences of the subject words of a found record."""
    forms = (record.get('object_entity') or {}).get('canonical_forms', ()) if kind == 'fact' else ()
    texts = [str(record.get(name) or '') for name in RECORD_TEXTS.get(kind, ())] + [form['written_form'] for form in forms]
    return [sequence for text in texts for sequence in sequences(text)]


def related_rules(db, found, term, shown=(), stopped=lambda: False, limit=None):
    """The general rules that relate to the found records of one file: (rules, best first, the read state).

    limit: the count of the first rules that the caller needs, and None for each rule. A server collection compares the rules on the
    server and gives these rules only (kb/postgres_rules.py). The key relations of the state counts all of them.

    found holds (record kind, ID, record). shown holds the (kind, ID) of each record that the reply shows. A relation is a
    stored link, a term that the pattern of the rule reads, one passage, a pair of neighbouring words, or one word of the
    title of the rule document, in this order. Neighbouring words with a word of the term come before other ones.
    When no record has such a relation, one word of the rule counts.
    Shared words say that both texts name one subject, and not that the rule applies."""
    if hasattr(db, 'relation'):
        import postgres_rules
        result = postgres_rules.related_rules(db, found, term, shown, stopped, limit)
        if result is not None:
            return result
    known = file_value(db, 'general_rules', stored_general_rules, across_calls=True)
    rows, shown, best, count, read = known['rows'], set(shown), {}, collections.Counter(), 0
    shown |= {('statement', record['statement_id']) for kind, _, record in found
              if kind == 'passage' and record.get('statement_id') and record.get('summary')}
    asked = {word for sequence in _subject_words(term or '') for word, _ in sequence}
    weight = lambda numbers, total=len(rows): math.log(1 + total / len(numbers))
    titled = {}         # document of a rule -> (points, words, record kind, ID, count of records) of its title

    def add(kind, ident, relations):
        """relations: rule number -> (rank of the relation, points, name, reason)."""
        for number, value in relations.items():
            row = rows[number]
            if (row['kind'], row['id']) in shown:
                continue
            count[number] += 1
            if number not in best or value[:2] > best[number][0][:2]:
                best[number] = value, kind, ident

    sequences = functools.lru_cache(maxsize=None)(_subject_words)
    subject = lambda kind, record: subject_of(kind, record, sequences)

    def single_words(found_words, place, total):
        points, shared = collections.Counter(), collections.defaultdict(list)
        for word, written in {item[0]: item[1] for sequence in found_words for item in sequence}.items():
            entries = known[place].get(word, ())
            value = entries and weight(entries, total)
            for entry in entries:
                points[entry] += value
                shared[entry].append(written)
        return {entry: (value, '; '.join(sorted(shared[entry]))) for entry, value in points.items()}
    for kind, ident, record in found if rows else ():
        if stopped():
            break
        read += 1
        relations, found_words = {}, subject(kind, record)
        for key, (value, named) in single_words(found_words, 'titles', len(known['documents'])).items():
            before = titled.get(key, (0, '', '', '', 0))
            titled[key] = (*((value, named, kind, ident) if value > before[0] else before[:4]), before[4] + 1)
        points, shared, close = collections.Counter(), collections.defaultdict(list), set()
        for pair, words_ in _pairs(found_words).items():
            numbers = known['pairs'].get(pair, ())
            value = numbers and weight(numbers)
            if numbers and not asked.isdisjoint(pair):
                close.update(numbers)
            for number in numbers:
                points[number] += value
                shared[number].append((value, words_))
        for number, value in points.items():
            named = [words_ for _, words_ in sorted(shared[number], key=lambda item: (-item[0], item[1]))]
            relations[number] = 2 if number in close else 1, value, 'shared words', (
                f'The rule and the {kind} {ident} share the words: ' + '; '.join(named) + '.')
        for number in known['passages'].get(ident if kind == 'passage' else record.get('passage_id'), ()):
            relations[number] = 3, points[number], 'one passage', (
                f"The rule and the {kind} {ident} come from the passage {rows[number]['passage_id']}.")
        if kind == 'fact':
            for name in ('subject', 'predicate', 'object'):
                general = name == 'predicate' and str(record.get(name)).startswith(COMMON_PREDICATES)
                for number in () if general else known['terms'].get(record.get(name), ()):
                    relations[number] = 4, points[number] + weight(known['terms'][record[name]]), 'term of the pattern', (
                        f'The pattern of the rule reads {record[name]}, the {name} of the fact {ident}.')
        if kind in ('statement', 'passage'):
            for number, predicate in known['links'].get(ident if kind == 'statement' else record.get('statement_id'), ()):
                relations[number] = 5, points[number], 'stored link', f'A stored link {predicate} connects the rule and the {kind} {ident}.'
        add(kind, ident, relations)
    for key, (value, named, kind, ident, records) in titled.items():
        for number in known['documents'][key]:
            if number not in best and (rows[number]['kind'], rows[number]['id']) not in shown:
                count[number] = records
                best[number] = (0, value, 'word of the title',
                                f'The title of the rule document and the {kind} {ident} share the words: {named}.'), kind, ident
    if not best and rows:
        for kind, ident, record in found:
            if stopped():
                read = 0
                break
            add(kind, ident, {number: (-1, value, 'one word', f'The rule and the {kind} {ident} share the words: {named}.')
                              for number, (value, named) in single_words(subject(kind, record), 'singles', len(rows)).items()})
    further = collections.Counter(row.get('document_id') for number, row in enumerate(rows)
                                  if number not in best and (row['kind'], row['id']) not in shown)
    result = []
    for number, (value, kind, ident) in sorted(best.items(), key=lambda item: (-item[1][0][0], -item[1][0][1], item[0])):
        row = {key: item for key, item in rows[number].items() if item not in (None, '', [])}
        if row.get('document_id') and further[row['document_id']]:
            row['further_rules_of_document'] = further[row['document_id']]
        result.append((-value[0], -value[1], dict(row, relation=value[2], reason=value[3], record=dict(kind=kind, id=ident),
                                                  related_records=count[number])))
    return result[:limit], dict(rules=len(rows), records=len(found), records_read=read if rows else len(found), missing=known['missing'],
                        unread=known['unread'],
                        relations=collections.Counter(row['relation'] for *_, row in result))


def related_part(args):
    """(limit, offset) of the related rules that a request asks for. The limit None gives each rule."""
    from settings import count_limit
    limit = count_limit(args.get('related_limit'), RELATED_REFERENCES if args.get('detail') == 'references' else RELATED)
    offset = args.get('related_offset', 0)
    if type(offset) is not int or offset < 0:
        raise ValueError('related_offset must be a nonnegative integer')
    return limit, offset


def related_first(args):
    """The count of the first rules that the page of a request can hold, or None for each rule."""
    limit, offset = related_part(args)
    return None if limit is None else offset + limit


def related_reply(parts, args):
    """The key related_rules of a search reply. parts holds (alias, result of related_rules, or a text with the reason of its absence)."""
    limit, offset = related_part(args)
    rows, gaps, relations = [], [], collections.Counter()
    for alias, part in parts:
        if isinstance(part, str):
            gaps.append(dict(kb=alias, reason=part))
            continue
        rows += [(rank, points, alias, place, dict(row, kb=alias)) for place, (rank, points, row) in enumerate(part[0])]
        state = part[1]
        relations.update(state['relations'])
        if state['missing']:
            gaps.append(dict(kb=alias, reason='the file holds no ' + ', no '.join(state['missing'])))
        gaps += [dict(kb=alias, reason=reason) for reason in state['unread']]
        if state['records_read'] < state['records']:
            gaps.append(dict(kb=alias, reason=f"the time limit ended the comparison after {state['records_read']} of {state['records']} records"))
    rows = [row[-1] for row in sorted(rows, key=lambda row: row[:4])]
    return related_page(rows[offset:None if limit is None else offset + limit], dict(
        total=sum(relations.values()), offset=offset, limit=limit or 0, relations=dict(relations)), gaps)


# The start of the text of a short rule, in characters.
SHORT_RULE = 160
SOURCE_OBLIGATION = re.compile(r'\bobligation word of the source: ([^)]*)\)', re.I)
# The month May has a date after it or a word of time before it, and it is no obligation word.
MONTH = re.compile(r'\b(?:May(?=,?\s+\d)|((?:\d|\b(?i:in|from|of|by|since|until|till|before|after|during|between|through|early|late|mid|next|last))[\s-]+)May)\b(?!\s+not\b)')
CONDITION = re.compile(r'\b(?:if|when|whenever|where|unless|while|until|provided that)\b(?:[^,;:.]|(?<=\d)[.,](?=\d))*', re.I)
# The obligation words, the strongest first.
OBLIGATIONS = [re.compile(rf'\b(?:{words})\b', re.I) for words in (
    'shall not|shall|must not|must|is prohibited|is required', 'should not|should', 'may not', 'may')]


def obligation_word(text):
    """The strongest obligation word of a rule, or None. A word of a condition counts only when the rest of the text has none."""
    named = SOURCE_OBLIGATION.search(text)
    if named:
        return named[1].strip()
    text = MONTH.sub(r'\1', text)
    return next((found[0] for part in (CONDITION.sub(' ', text), text) for words in OBLIGATIONS if (found := words.search(part))), None)


def short_rule(row):
    """The short form of a related rule beside compact references: its identity, its relation, the start of its text, its
    obligation word and each stored field of its validity. A cut text has its complete length in text_total."""
    text = ' '.join(' '.join(filter(None, (row.get('condition'), row.get('action'), row.get('text')))).split())
    obligation, start = obligation_word(row.get('action') or '') or obligation_word(text), text[:SHORT_RULE + 1]
    if len(text) > SHORT_RULE:
        start = (start.rpartition(' ')[0] or text[:SHORT_RULE]) + ' …'
    short = {name: row[name] for name in ('kb', 'kind', 'id', 'version', 'relation') if name in row}
    short['text'] = start if len(text) > SHORT_RULE else text
    if len(text) > SHORT_RULE:
        short['text_total'] = len(text)
    if obligation:
        short['obligation'] = obligation
    if row.get('exceptions'):
        short['exceptions_total'] = len(row['exceptions'])
    return {**short, **{name: row[name] for name in ('status', 'valid_from', 'valid_until', 'replaced_by_editions') if row.get(name)}}


def related_page(page, state, gaps):
    """The reply with some of the related rules, and the way to the rest. state gives the counts of all of them, and it can
    give next_call: the call for the rules after this page, without its offset. It can also give complete_call: the call for the
    complete rows of this page, without its place. The rows are short then."""
    following, complete = state.get('next_call'), state.get('complete_call')
    state = {name: value for name, value in state.items() if name not in ('next_call', 'complete_call')}
    total, offset = state['total'], state['offset']
    more = offset + len(page) < total
    text = (f'Stored rules and rule statements that relate to the found records and stand outside the matches of this page: {total} (' + '; '.join(
                f'{name}: {count}' for name, count in state['relations'].items()) + '). '
            f"This reply shows {len(page)}{' in a short form, and complete_call gives their complete rows' if complete and page else ''}. "
            f"{'relation' if complete else 'reason'} names the relation of each one. A relation does not say that the rule applies."
            if total else 'The comparison gave no rule with a relation to the found records.' if gaps
            else 'No stored rule and no rule statement has a relation to the found records.')
    if more and not page:
        text += (' The size limit of this reply leaves no place for a rule. The argument reply_bytes gives the limit, and '
                 'reply_bytes 0 sets no limit.')
    elif more:
        text += (f' The same call with related_offset {offset + len(page)} gives the next ones, and with related_limit 0 it '
                 'gives all of them' + (' that fit in reply_bytes; reply_bytes 0 sets no size limit.' if following else '.'))
    documents = {} if complete else {(row['kb'], row['document_id']): f"{row.get('source') or row['document_id']} ({row['further_rules_of_document']})"
                 for row in page if 'further_rules_of_document' in row}
    if documents:
        text += (' These documents hold further rules without such a relation, with the count of each document: '
                 + '; '.join(documents.values()) + '.')
    if gaps:
        text += ' The comparison is incomplete: ' + '; '.join(f"{gap['kb']}: {gap['reason']}" for gap in gaps) + '.'
    dates = dated_fields(page)
    if complete:
        page = [short_rule(row) for row in page]
        dates.pop('dated', None)        # each short row holds its dates
    return dict(text=text, rules=page, **dates, information='INCOMPLETE' if gaps else 'COMPLETE',
                **({'gaps': gaps} if gaps else {}),
                **({'complete_call': dict(complete, arguments=dict(complete['arguments'], related_limit=len(page), related_offset=offset))}
                   if complete and page else {}),
                page=dict(state, has_more=more, next_offset=offset + len(page) if more and page else None,
                          **({'next_call': dict(following, arguments=dict(following['arguments'], related_offset=offset + len(page)))}
                             if following and more and page else {})))


# The tool of the knowledge server (kb/mcp_catalog.py): description, arguments, required arguments.
TOOLS = {'find_rules': (
    'Find the rules (condition, action, source) that apply to a task, a design or a problem. Give the whole request in '
    'task, in the words and the language of its writer. Call it before an engineering decision, for each KB that '
    'list_kbs shows with this tool. entries holds the rules, the best match first, and a position is no evidence. Read '
    'each condition and judge it against the task. Then call again with answers, show ["applies", "open"] and order '
    '"special": entries then holds the rules that apply, and questions holds what the owner of the task must answer. '
    'Rules of several sources that state the same share one entry. Continue with page.next_offset and page.snapshot. '
    'vectors says why the order used words only. Call passage_source with the passage_id to cite a rule. Nothing is '
    'stored, and the owner decides.', 'task answers show order as_of limit offset snapshot deterministic', 'task')}
# The default count of entries of a tool page. A caller can ask for any count.
TOOL_PAGE = 200
ARGUMENTS = {
    'deterministic': 'Use lexical rule ranking and return exact rule versions. Example: true.',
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
VECTORS_OFF = 'off: the user can turn vector search on (eng_sk vectors)'
COPY_VECTORS = 'off: the copy postgresql holds no vectors of the rules; the order uses the words'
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


INACTIVE = ('Published rules wait for the activation of this project, and they answer no question. kb/publication.py received --kb ALIAS lists them, and '
            'kb/publication.py activate --kb ALIAS --publication ID --save activates them.')


def withheld(db):
    """The published rules that the project did not activate. A source without a publication gives none."""
    from publication import withheld as found
    return found(db)


def _prepared(db, file, revision, day, model):
    """The rules, their vectors (or the reason of their absence) and their groups, kept for the next call.

    model is a value of choice()."""
    waiting = str(withheld(db))
    key = revision, day, model, waiting
    if isinstance(model, dict):
        try:
            info = vector_file(file, model['key']).stat()
            state = info.st_ino, info.st_size, info.st_mtime_ns
        except OSError:
            state = None
        key = revision, day, model['label'], model['digest'], state, waiting
    if _READ.get(file, (None,))[0] != key:
        rules, vectors = read_rules(db, day), VECTORS_OFF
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
    copy = hasattr(db, 'open_index')        # a server collection, which holds no vectors of the rules
    if before is None or not (file or copy):
        raise ValueError('database revision unavailable, repeat the call')
    deterministic = args.get('deterministic', False)
    model = None if copy or deterministic else choice(file)
    if copy:
        from harness import local_models
        rules, vectors = read_rules(db, day), COPY_VECTORS if not deterministic and local_models.settings()['vectors'] else VECTORS_OFF
        groups = same_rules(rules, None, None)
    else:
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
    if deterministic:
        keep += ('version', 'condition_id', 'document_id')
    following = result.pop('next_from')
    entries = [dict(position=row['position'], state=row['state'], rules=[
        {key: rule[key] for key in keep if rule.get(key)} for rule in row['rules']]) for row in result['entries']]
    dates = dated_fields([dict(rule, id=rule['rule_id']) for row in entries for rule in row['rules']], day)
    waiting = sum(kind == 'case' for *_, kind in withheld(db))
    inactive = dict(inactive_candidates=waiting, inactive_note=INACTIVE) if waiting else {}
    return dict(as_of=day, **dates, **outside_date(db, rules, day), **inactive, rules=result['rules'], questions=result['questions'], entries=entries, vectors=reason,
                page=dict(total=result['total'], offset=offset, limit=limit or 0, has_more=following is not None,
                          next_offset=following and following - 1, snapshot=snapshot))


def main(argv=None):
    from collection_store import name_unread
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
    name_unread(a.db)
    with closing(open_db(a.db, 'read')) as db:
        rules = read_rules(db, a.as_of)
        outside = outside_date(db, rules, a.as_of)
    if a.build_vectors:
        try:
            result = build_vectors(a.db, rules)
        except ValueError as error:
            record_stop(error)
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
            record_stop(error)
            parser.exit(2, f'{error}\n')
        result['vectors'] = reason
        shown = [dict(rule, id=rule['rule_id']) for row in result.get('entries', ()) for rule in row['rules']]
        result = dict(as_of=a.as_of, **dated_fields(shown, a.as_of), **outside, **result)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()
