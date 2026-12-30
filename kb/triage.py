"""Bulk triage rules of the ontology layer: a rule engine and the rule files triage_rules.json.

Two rule files give the rules of a command on a database file (read_rule_set). The generic rule file
kb/triage_rules.json (RULES_FILE), next to kb/checks.json, holds the generic rules of all knowledge bases. The rule
file of the knowledge base, triage_rules.json in the folder of the database file (kb_rules_path), holds the rules of
that knowledge base. A rule of the knowledge base comes before the generic rules. Git keeps the versions of both
files. A rule file holds one JSON object with the key 'rules': a list of rule records. A rule record has these keys:
  triage_rule_id  text; a changed test or a changed reason needs a new ID
  test            JSON object with one or more conditions (TEST_KEYS); a candidate matches when each condition holds
  decision        'not_a_term'
  reason          text; the reason of each form decision of the rule is 'triage rule ID: REASON'
  sample          optional JSON object: seed (text), size (strings read), terms (strings of the sample that are terms
                  of the KB subject), checked_on (YYYY-MM-DD)
The conditions of a test:
  noise, method, language, document_id: list of texts; the column value of the candidate is one of them
  prefix: list of texts; the normalized string starts with one of them
  passage_prefix: list of texts; the passage_id of the candidate starts with one of them
  max_occurrences: integer 1 or more; the occurrences of the candidate are at most this value. A candidate without a
    stored count does not meet the condition
The candidates of a rule: the candidates (tmp_build_term_candidate) whose normalized string has no meaning, that match
the test of the rule and that match the test of no earlier rule of the rule list. The first rule of the rule list that
matches a candidate decides the candidate, and a rule acts only on its candidates. The strings of a rule: the distinct
normalized strings of its candidates. A form decision of a rule: one row of tmp_build_form_decision with the document
of the candidate, the normalized string as written form, the decision and the reason of the rule. The database holds
no rule record. The code of this module computes the strings and the decisions of each rule from the rule files.

The fixture of the generic rules. Each knowledge base holds the file triage_fixture.json (FIXTURE_NAME) in the folder
of the database file. The fixture holds sample strings of the knowledge base for each generic rule. read_rule_set runs
the generic rules on the fixture (fixture_samples) and gives each generic rule with a fixture entry the sample of the
fixture. The fixture holds one JSON object with the key 'fixtures': a list of entries. An entry has these keys:
  triage_rule_id  the ID of a generic rule
  checked_on      YYYY-MM-DD: the date of the reading of the strings
  strings         list of fixture candidates: strings of the knowledge base that are no term of the KB subject
  terms           list of fixture candidates: terms of the KB subject (for example forms with a meaning in the KB)
                  that resemble the strings of the rule
A fixture candidate is a JSON object with the key normalized and optional other keys of CANDIDATE_COLUMNS; the code
gives each absent key the value of FIXTURE_DEFAULTS. The sample of a generic rule: seed 'triage_fixture.json', size
the count of fixture candidates of all entries whose first matching generic rule is the rule, terms the count of
these candidates that come from the lists terms, checked_on the date of the entry. A generic rule that decides a term
of the fixture has a sample with terms 1 or more: the check triage_rule_unchecked lists the rule when it has strings.
"""
from datetime import date
import hashlib
import json
from pathlib import Path

import settings
from checks import check_warning
from row_write import write

RULES_FILE = settings.path('RULES_FILE', 'kb/triage_rules.json')
KB_RULES_NAME = 'triage_rules.json'
DECISIONS = ('not_a_term',)
LIST_KEYS = ('noise', 'method', 'language', 'document_id', 'prefix', 'passage_prefix')
TEST_KEYS = LIST_KEYS + ('max_occurrences',)
SAMPLE_KEYS = ('seed', 'size', 'terms', 'checked_on')
# A sample must hold min(strings of the rule, SAMPLE_MIN) strings.
SAMPLE_MIN = 100
CANDIDATES = ('SELECT c.document_id,c.normalized,c.language,c.method,c.occurrences,c.passage_id,c.noise '
              'FROM tmp_build_term_candidate c WHERE NOT EXISTS(SELECT 1 FROM kb_lexical_form f JOIN kb_meaning_form mf USING(form_id) '
              'WHERE f.normalized=c.normalized) ORDER BY 1,2,3')
CANDIDATE_COLUMNS = ('document_id', 'normalized', 'language', 'method', 'occurrences', 'passage_id', 'noise')
FIXTURE_NAME = 'triage_fixture.json'
FIXTURE_KEYS = ('triage_rule_id', 'checked_on', 'strings', 'terms')
# The language of a fixture candidate without the key language is 'und' (undetermined, BCP 47): the code gives no
# candidate the tag en by default.
FIXTURE_DEFAULTS = dict(document_id='', language='und', method='statistical', occurrences=1, passage_id=None,
                        noise=None)


def kb_rules_path(db_path, path=None):
    """The rule file of the knowledge base: path, else triage_rules.json (KB_RULES_NAME) in the folder of the database
    file db_path."""
    return Path(path).resolve() if path is not None else Path(db_path).resolve().parent / KB_RULES_NAME


def _check_rule(path, rule, seen):
    if not isinstance(rule, dict):
        raise ValueError(f'{path}: a rule is not a JSON object')
    rule_id = rule.get('triage_rule_id')
    if not isinstance(rule_id, str) or not rule_id.strip():
        raise ValueError(f'{path}: a rule has no triage_rule_id')
    if rule_id in seen:
        raise ValueError(f'{path}: rule {rule_id} occurs twice')
    seen.add(rule_id)
    unknown = set(rule) - {'triage_rule_id', 'test', 'decision', 'reason', 'sample'}
    if unknown:
        # TODO: the code after this check must handle the missing value
        check_warning(False, f'{path}: rule {rule_id} has the unknown keys {sorted(unknown)}')
    test = rule.get('test')
    if not isinstance(test, dict) or not test:
        raise ValueError(f'{path}: rule {rule_id} has no test')
    for key, value in test.items():
        if key not in TEST_KEYS:
            raise ValueError(f'{path}: rule {rule_id}: unknown test condition {key}')
        if key == 'max_occurrences':
            if type(value) is not int or value < 1:
                raise ValueError(f'{path}: rule {rule_id}: max_occurrences is no integer 1 or more')
        elif not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
            raise ValueError(f'{path}: rule {rule_id}: {key} is no list of texts')
    if rule.get('decision') not in DECISIONS:
        raise ValueError(f'{path}: rule {rule_id}: decision is not one of {list(DECISIONS)}')
    if not isinstance(rule.get('reason'), str) or not rule['reason'].strip():
        raise ValueError(f'{path}: rule {rule_id} has no reason')
    sample = rule.get('sample')
    if sample is None:
        return
    if not isinstance(sample, dict) or set(sample) != set(SAMPLE_KEYS):
        raise ValueError(f'{path}: rule {rule_id}: sample needs the keys {list(SAMPLE_KEYS)}')
    if not isinstance(sample['seed'], str) or not sample['seed']:
        raise ValueError(f'{path}: rule {rule_id}: sample seed is no text')
    if type(sample['size']) is not int or sample['size'] < 0:
        raise ValueError(f'{path}: rule {rule_id}: sample size is no integer 0 or more')
    if type(sample['terms']) is not int or not 0 <= sample['terms'] <= sample['size']:
        raise ValueError(f'{path}: rule {rule_id}: sample terms is no integer from 0 to the sample size')
    try:
        date.fromisoformat(sample['checked_on'])
    except (TypeError, ValueError):
        # TODO: the code after this check must handle the missing value
        check_warning(False, f'{path}: rule {rule_id}: sample checked_on is no date YYYY-MM-DD')


def check_rules(rules, path='triage rules'):
    """ValueError for a rule record with a missing or wrong key. Result: the rules."""
    if not isinstance(rules, list):
        raise ValueError(f'{path}: rules is not a list')
    seen = set()
    for rule in rules:
        _check_rule(path, rule, seen)
    return rules


def read_rules(path):
    """The rule file: dict(file, sha256, rules). An absent file gives dict(file=None, sha256=None, rules=[])."""
    path = Path(path)
    if not path.exists():
        return dict(file=None, sha256=None, rules=[])
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or set(data) != {'rules'}:
        raise ValueError(f'{path}: not a JSON object with the one key rules')
    return dict(file=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                rules=check_rules(data['rules'], path))


def _fixture_candidate(path, rule_id, item):
    if not isinstance(item, dict) or not isinstance(item.get('normalized'), str) or not item['normalized']:
        raise ValueError(f'{path}: entry {rule_id}: a fixture candidate has no text normalized')
    unknown = set(item) - set(CANDIDATE_COLUMNS)
    if unknown:
        # TODO: the code after this check must handle the missing value
        check_warning(False, f'{path}: entry {rule_id}: a fixture candidate has the unknown keys {sorted(unknown)}')
    return dict(FIXTURE_DEFAULTS, **item)


def read_fixture(db_path):
    """The fixture of the generic rules: triage_fixture.json (FIXTURE_NAME) in the folder of the database file
    db_path (module text). Result: dict(file, sha256, entries). An entry holds triage_rule_id, checked_on, and the
    lists strings and terms of complete candidates (CANDIDATE_COLUMNS). An absent file gives
    dict(file=None, sha256=None, entries=[]). ValueError for a missing or wrong key."""
    path = Path(db_path).resolve().parent / FIXTURE_NAME
    if not path.exists():
        return dict(file=None, sha256=None, entries=[])
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or set(data) != {'fixtures'} or not isinstance(data['fixtures'], list):
        raise ValueError(f'{path}: not a JSON object with the one key fixtures that holds a list')
    entries, seen = [], set()
    for entry in data['fixtures']:
        if not isinstance(entry, dict) or set(entry) != set(FIXTURE_KEYS):
            raise ValueError(f'{path}: an entry needs the keys {list(FIXTURE_KEYS)}')
        rule_id = entry['triage_rule_id']
        if not isinstance(rule_id, str) or not rule_id or rule_id in seen:
            raise ValueError(f'{path}: an entry has no triage_rule_id or a triage_rule_id that occurs twice')
        seen.add(rule_id)
        try:
            date.fromisoformat(entry['checked_on'])
        except (TypeError, ValueError):
            # TODO: the code after this check must handle the missing value
            check_warning(False, f'{path}: entry {rule_id}: checked_on is no date YYYY-MM-DD')
        lists = {}
        for key in ('strings', 'terms'):
            if not isinstance(entry[key], list):
                raise ValueError(f'{path}: entry {rule_id}: {key} is no list')
            lists[key] = [_fixture_candidate(path, rule_id, item) for item in entry[key]]
        entries.append(dict(triage_rule_id=rule_id, checked_on=entry['checked_on'], **lists))
    return dict(file=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), entries=entries)


def fixture_samples(generic, entries):
    """Run the generic rules (generic) on the fixture entries (read_fixture). Result: rule ID to the sample of the
    rule (module text), for each generic rule with an entry."""
    rows = [(c, False) for e in entries for c in e['strings']] + [(c, True) for e in entries for c in e['terms']]
    found = {}
    for candidate, term in rows:
        rule = first_rule(generic, candidate)
        if rule is not None:
            size, terms = found.get(rule['triage_rule_id'], (0, 0))
            found[rule['triage_rule_id']] = (size + 1, terms + term)
    ids = {rule['triage_rule_id'] for rule in generic}
    return {e['triage_rule_id']: dict(seed=FIXTURE_NAME, size=found.get(e['triage_rule_id'], (0, 0))[0],
                                      terms=found.get(e['triage_rule_id'], (0, 0))[1], checked_on=e['checked_on'])
            for e in entries if e['triage_rule_id'] in ids}


def read_rule_set(db_path, path=None):
    """The rules of a command on the database file db_path: the rules of the rule file of the knowledge base
    (kb_rules_path(db_path, path)), then the generic rules of RULES_FILE. When the rule file of the knowledge base is
    RULES_FILE, the result holds the generic rules once. ValueError for a triage_rule_id in both files. The code runs
    the generic rules on the fixture of the folder of db_path (read_fixture, fixture_samples): a generic rule with a
    fixture entry gets the sample of the fixture.
    Result: dict(file, sha256, generic_file, generic_sha256, fixture_file, fixture_sha256, rules). file and sha256
    name the rule file of the knowledge base (None for an absent file); generic_file and generic_sha256 name
    RULES_FILE; fixture_file and fixture_sha256 name the fixture (None for an absent file)."""
    generic = read_rules(RULES_FILE)
    kb_file = kb_rules_path(db_path, path)
    kb = dict(file=None, sha256=None, rules=[]) if kb_file == Path(RULES_FILE).resolve() else read_rules(kb_file)
    fixture = read_fixture(db_path)
    samples = fixture_samples(generic['rules'], fixture['entries'])
    generic_rules = [dict(rule, sample=samples[rule['triage_rule_id']]) if rule['triage_rule_id'] in samples else rule
                     for rule in generic['rules']]
    rules = check_rules(kb['rules'] + generic_rules, f'{kb_file} and {RULES_FILE}')
    return dict(file=kb['file'], sha256=kb['sha256'], generic_file=generic['file'], generic_sha256=generic['sha256'],
                fixture_file=fixture['file'], fixture_sha256=fixture['sha256'], rules=rules)


def matches(test, candidate):
    """True when the candidate (a dict of CANDIDATE_COLUMNS) meets each condition of the test."""
    for key, value in test.items():
        if key == 'max_occurrences':
            if candidate['occurrences'] is None or candidate['occurrences'] > value:
                return False
        elif key == 'prefix':
            if not candidate['normalized'].startswith(tuple(value)):
                return False
        elif key == 'passage_prefix':
            if candidate['passage_id'] is None or not candidate['passage_id'].startswith(tuple(value)):
                return False
        elif candidate[key] not in value:
            return False
    return True


def candidates(db):
    """The candidates whose normalized string has no meaning, as dicts of CANDIDATE_COLUMNS."""
    return [dict(zip(CANDIDATE_COLUMNS, row)) for row in db.execute(CANDIDATES)]


def reason_of(rule):
    return f"triage rule {rule['triage_rule_id']}: {rule['reason']}"


def first_rule(rules, candidate):
    """The first rule of rules whose test the candidate matches, else None."""
    return next((rule for rule in rules if matches(rule['test'], candidate)), None)


def rule_strings(rules, rows):
    """Rule ID to the set of the strings of the rule: the normalized strings of the candidates (rows) whose first
    matching rule of rules is the rule."""
    out = {rule['triage_rule_id']: set() for rule in rules}
    for c in rows:
        rule = first_rule(rules, c)
        if rule is not None:
            out[rule['triage_rule_id']].add(c['normalized'])
    return out


def strings(db, rule, rows=None, rules=None):
    """The sorted strings of the rule: the distinct normalized strings of the candidates whose first matching rule of
    rules is the rule. rules: the rule list (default: the rule alone)."""
    rows = candidates(db) if rows is None else rows
    rules = [rule] if rules is None else rules
    return sorted(rule_strings(rules, rows)[rule['triage_rule_id']])


def sample_is_valid(rule, decided):
    """True when the rule has a sample of min(decided, SAMPLE_MIN) strings or more with no term."""
    sample = rule.get('sample')
    return sample is not None and sample['terms'] == 0 and sample['size'] >= min(decided, SAMPLE_MIN)


def unchecked(db, rules):
    """Each rule with strings and without a valid sample: [triage_rule_id, sample size, sample terms, strings]."""
    found = rule_strings(rules, candidates(db))
    out = []
    for rule in rules:
        decided = len(found[rule['triage_rule_id']])
        if decided and not sample_is_valid(rule, decided):
            sample = rule.get('sample') or {}
            out.append([rule['triage_rule_id'], sample.get('size'), sample.get('terms'), decided])
    return out


def decisions(db, rules):
    """The form decisions that the rules give: decision key (document_id, normalized, language, written_form) to
    (decision, reason, triage_rule_id). The first rule of the file that matches a candidate gives its decision."""
    out = {}
    for c in candidates(db):
        rule = first_rule(rules, c)
        if rule is not None:
            key = (c['document_id'], c['normalized'], c['language'], c['normalized'])
            out.setdefault(key, (rule['decision'], reason_of(rule), rule['triage_rule_id']))
    return out


def sample(db, rules, rule_id, size, seed):
    """A reproducible sample of the strings of one rule: the first `size` strings in the order of
    SHA-256(seed + string). The strings of the rule come from the rule list rules (rule_strings). Read each string
    and write seed, size, terms and checked_on into the sample record of the rule in its rule file."""
    rule = next((r for r in rules if r['triage_rule_id'] == rule_id), None)
    if rule is None:
        raise ValueError(f'no triage rule {rule_id} in the rule files')
    found = strings(db, rule, rules=rules)
    found.sort(key=lambda n: hashlib.sha256((seed + n).encode()).hexdigest())
    return dict(triage_rule_id=rule_id, seed=seed, decided=len(found), sample=found[:size])


def apply(db, rules):
    """Insert the form decisions of each rule with a valid sample for the candidates without meaning and without
    form decision (view untriaged_candidate). The first rule of rules that matches a candidate decides the
    candidate. A rule without a valid sample writes nothing, also for a candidate that a later rule matches.
    Result: inserted (rule ID to the count of new decisions) and skipped (the IDs of the rules with strings and
    without a valid sample)."""
    found = rule_strings(rules, candidates(db))
    checked = {r['triage_rule_id'] for r in rules if sample_is_valid(r, len(found[r['triage_rule_id']]))}
    skipped = [r['triage_rule_id'] for r in rules if found[r['triage_rule_id']] and r['triage_rule_id'] not in checked]
    open_keys = {tuple(row) for row in db.execute('SELECT document_id,normalized,language FROM untriaged_candidate')}
    inserted = {}
    with db:
        db.execute('BEGIN IMMEDIATE')
        for key, (decision, reason, rule_id) in sorted(decisions(db, rules).items()):
            if rule_id not in checked or key[:3] not in open_keys:
                continue
            write(db, 'tmp_build_form_decision', key + (decision, reason))
            inserted[rule_id] = inserted.get(rule_id, 0) + 1
    return dict(inserted=inserted, skipped=skipped)
