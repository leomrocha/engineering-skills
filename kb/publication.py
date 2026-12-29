"""Publish selected records of a project to a shared collection, and compare a local variant with this collection.

Commands (one JSON object on stdout; --kb ALIAS names the records of the project, --profile and --collection the shared collection):
  publish SELECTION.json   show one release: each selected record with its evidence, its prerequisites, the present record of the
                           collection and the readers. --release TOKEN --save writes exactly this release in one transaction
  received                 the publications that the identity of the profile can read. --save writes the shared library members into
                           the project as inactive imports
  activate                 --publication ID [--member MEMBER]: let the rules of a publication answer in this project
  refresh                  compare the original shared record, the present shared record and the local record. --save applies each
                           change that meets no local change, and keeps the local record in the other cases

SELECTION.json: {"publish": {"facts": [ID], "rules": [{"rule_id": ID, "version": N}], "meanings": [ID], "entities": [ID], "domains": [ID],
"passages": [ID], "statements": [ID]}, "withdraw": {"facts": [ID], "rules": [...], "publication": ID}, "valid_until": DATE,
"library": {"name": LIBRARY, "members": [ID]}}. Each key is optional.

Without --save a command writes nothing. Exit 0: complete. Exit 1: complete, and the reply names a held, competing, changed or refused
item. Exit 2: a fault, with {"error", "cause"} on stderr. kb/RESOURCES.md, section "Choose the storage of a project", gives the use.
"""
import argparse
import base64
from contextlib import closing, contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

import collection_store as store
from collection_store import StoreFault

# {kind: (table, key columns, further columns of an exact change)}
KINDS = {
    'domain': ('kb_domain', ('domain_id',), ('label', 'parent_domain_id')),
    'entity': ('kb_entity', ('entity_id',), ('iri', 'kind', 'status', 'replaced_by', 'valid_from', 'valid_until')),
    'statement': ('source_statement', ('statement_id',), ('section_id', 'statement_kind', 'statement_text', 'scope', 'limits', 'status',
                                                          'acquisition', 'procedure_choice')),
    'passage': ('src_source_passage', ('passage_id',), ('section_id', 'statement_id', 'ordinal', 'locator', 'summary', 'span_sha256')),
    'meaning': ('kb_meaning', ('meaning_id',), ('entity_id', 'domain_id', 'definition_kind', 'authority', 'passage_id', 'reference_title', 'reference_uri',
                                                'reference_edition', 'reference_locator', 'valid_from', 'valid_until')),
    'rule': ('kb_inference_rule', ('rule_id', 'version'), ('kind', 'stratum', 'priority', 'condition', 'action', 'head_predicate', 'body_pattern', 'body_sql',
                                                           'passage_id', 'status', 'valid_from', 'valid_until')),
    'fact': ('kb_fact', ('fact_id',), ())}
LISTS = {'facts': 'fact', 'rules': 'rule', 'meanings': 'meaning', 'entities': 'entity', 'domains': 'domain', 'passages': 'passage', 'statements': 'statement'}
FIELDS = {kind: name for name, kind in LISTS.items()}       # the list of ontology.load for each kind
# A row of this table belongs to the record of its first column, so it leaves with this record.
OWNED = {'kb_meaning_form': 'meaning', 'src_fact_passage': 'fact', 'kb_fact_trace': 'fact', 'kb_fact_premise': 'fact', 'kb_rule_exception': 'rule'}
STANDARD = ('rdf', 'rdfs', 'owl', 'xsd', 'skos')
VALIDITY = ('status', 'valid_from', 'valid_until')          # the columns of a rule that change without another text of the rule
BASE_TABLE = 'kb_shared_base'
BASE = f"""CREATE TABLE IF NOT EXISTS {BASE_TABLE}(collection_id TEXT NOT NULL, identity TEXT, revision TEXT NOT NULL, member TEXT NOT NULL,
  record TEXT NOT NULL, _created_at TEXT, _last_updated_at TEXT, PRIMARY KEY(collection_id, member))"""
INACTIVE = 'kb_inactive_rule'       # temporary table of a file: the rule versions that the project did not activate
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
WITHHELD_TEXT = 'the text of the passage: select the passage'
WITHHELD_STATEMENT = 'the statement of the passage: select the statement and the passage'
RESTRICTED = 'the stated rights of the source restrict its redistribution'
# Words of the evidence that state a restriction. A reader of the reply judges each other text: the reply shows the rights.
RESTRICTED_STATUS = {'restricted', 'confidential', 'proprietary', 'private', 'internal', 'secret'}
DENIED = {'no', 'false', 'none', 'denied', 'forbidden', 'prohibited', 'restricted', 'not allowed', 'not permitted'}
NO_REDISTRIBUTION = re.compile(r'\b(no (re)?distribution(?! (restriction|limit))|(do|must|may|shall|can)( not|not) (be )?(re)?distribut|not for (re)?distribution|(re)?distribution '
                               r'(is )?(not (allowed|permitted)|forbidden|prohibited)|internal use only)', re.I)


def text_of(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def sha(value):
    return hashlib.sha256(text_of(value).encode()).hexdigest()


def member_of(kind, key):
    return ':'.join([kind, *map(str, key)])


def key_of(member):
    """(kind, key) of the text of a member."""
    kind, _, rest = member.partition(':')
    if kind == 'rule':
        rule, _, version = rest.rpartition(':')
        return kind, (rule, int(version))
    return kind, (rest,)


# Records in the form of ontology.load

def condition_of(kind):
    return ' AND '.join(f'{name}=?' for name in KINDS[kind][1])


def holds(db, kind, key):
    return db.execute(f'SELECT 1 FROM {KINDS[kind][0]} WHERE {condition_of(kind)}', key).fetchone() is not None


def record_of(db, kind, key):
    """The record of one key in the form of ontology.load, or None. A derived fact gives no record.

    A fact with several statements has the further ones in supports, and a meaning has its written forms in forms. subject_id of a domain
    and the statement of a passage without this statement stay out: the reader of the record cannot use them."""
    import ontology
    if kind == 'fact':
        found = ontology.fact_records(db, 'AND fact_id=?', key)
        if not found:
            return None
        records = [{name: value for name, value in record.items() if name != 'support_key'} for record in found[0][1]]
        first, further = records[0], [{name: value for name, value in record.items() if name in SUPPORT} for record in records[1:]]
        return dict(first, **({'supports': sorted(further, key=text_of)} if further else {}))
    if kind == 'meaning':
        found = ontology.meaning_records(db, 'WHERE meaning_id=?', key)
        if found:
            forms = ontology.form_records(db, 'WHERE mf.meaning_id=? ORDER BY 2,3,4', key)
            return dict(found[0], **({'forms': [{name: value for name, value in form.items() if name != 'meaning_id'} for form in forms]} if forms else {}))
    elif kind == 'rule':
        found = ontology.rule_records(db, 'WHERE rule_id=? AND version=?', key)
    else:
        table, keys, columns = KINDS[kind]
        found = ontology._table_records(db, f"SELECT {','.join((*keys, *columns))} FROM {table} WHERE {condition_of(kind)}", key)
        if kind == 'passage' and found and 'statement_id' in found[0] and not holds(db, 'statement', (found[0]['statement_id'],)):
            del found[0]['statement_id']
    return found[0] if found else None


SUPPORT = ('passage_id', 'status', 'valid_from', 'valid_until', 'annotations')


def supports_of(record):
    """Each statement of a fact record."""
    return [{name: record[name] for name in SUPPORT if name in record}, *record.get('supports', ())]


def compared(kind, record):
    """The value that two equal records share: the order of the statements of a fact has no meaning."""
    if kind != 'fact' or record is None:
        return record
    return dict({name: value for name, value in record.items() if name not in (*SUPPORT, 'supports')}, supports=sorted(supports_of(record), key=text_of))


def same(kind, one, other):
    return compared(kind, one) == compared(kind, other)


def with_supports(record, supports):
    """A fact record with other statements."""
    first, *further = supports
    return dict({name: value for name, value in record.items() if name not in (*SUPPORT, 'supports')}, **first,
                **({'supports': sorted(further, key=text_of)} if further else {}))


def applies(support):
    value = (support.get('annotations') or {}).get('applicability')
    return text_of(value) if isinstance(value, dict) and value else ''


def support_key(support):
    return support['passage_id'], support.get('valid_from'), applies(support)


def joined_supports(before, new):
    """The statements of both records. A statement of new replaces the one with the same passage, start and applicability. A single
    statement of a passage on each side is one statement, also with another start."""
    result = supports_of(before)
    for support in supports_of(new):
        places = [number for number, held in enumerate(result) if support_key(held) == support_key(support)]
        same_passage = [number for number, held in enumerate(result) if held['passage_id'] == support['passage_id']]
        if not places and len(same_passage) == 1 and sum(other['passage_id'] == support['passage_id'] for other in supports_of(new)) == 1:
            places = same_passage
        if places:
            result[places[0]] = support
        else:
            result.append(support)
    return with_supports(new, result)


def terms_of(record):
    return (*record['triple'], record.get('object_kind', 'entity'), record.get('datatype'), record.get('language'))


def place_of(db, kind, key, record):
    """The key under which a store holds the record: an equal triple can have another fact ID."""
    if kind != 'fact' or record is None or holds(db, kind, key):
        return key
    import reasoning
    return (reasoning.stored_fact_id(db, terms_of(record)) or key[0],)


def rule_text(record):
    """The content of a rule that an activation names: each value without its status and its dates."""
    return {name: value for name, value in record.items() if name not in VALIDITY}


def passages_of(kind, record):
    """The passages that a record names."""
    if kind == 'fact':
        rows = supports_of(record)
    elif kind == 'passage':
        rows = [record]
    else:
        rows = [record, *record.get('forms', ()), *record.get('exceptions', ())]
    return list(dict.fromkeys(row['passage_id'] for row in rows if row.get('passage_id')))


def evidence_of(db, passage=None, section=None):
    """The rows of a passage or of a section up to the document: {table: {column: value}}, and the rights of the edition as a list."""
    import ontology
    one = lambda sql, *key: next(iter(ontology._table_records(db, sql, key)), None)
    rows = {}
    if passage is not None:
        rows['src_source_passage'] = one('SELECT passage_id,section_id,ordinal,locator,span_sha256 FROM src_source_passage WHERE passage_id=?', passage)
        if rows['src_source_passage'] is None:
            return None
        section = rows['src_source_passage']['section_id']
    rows['document_section'] = one('SELECT section_id,edition_id,locator FROM document_section WHERE section_id=?', section)
    edition = rows['document_section'] and one('SELECT edition_id,document_id,revision,publication_type,url FROM document_edition WHERE edition_id=?',
                                               rows['document_section']['edition_id'])
    rows['document_edition'] = edition
    rows['source_document'] = edition and one('SELECT document_id,issuer,title FROM source_document WHERE document_id=?', edition['document_id'])
    rows['src_edition_evidence'] = edition and ontology._table_records(
        db, 'SELECT edition_id,source_sha256,registration_sha256,language,rights_json,acquisition_json FROM src_edition_evidence WHERE edition_id=? '
            'ORDER BY registration_sha256', (edition['edition_id'],)) or []
    return rows


def shown_evidence(rows):
    """The evidence of a reply. An absent right is null."""
    passage, section, edition, document = (rows.get(name) or {} for name in ('src_source_passage', 'document_section', 'document_edition', 'source_document'))
    rights = [value for row in rows['src_edition_evidence'] for value in [json.loads(row['rights_json'])] if value and value != {'status': 'unknown'}]
    return dict(passage_id=passage.get('passage_id'), locator=passage.get('locator') or section.get('locator'), document=document.get('title'),
                edition=edition.get('revision'), url=edition.get('url') or None, rights=rights[-1] if rights else None)


def restricted(rows):
    """True when the evidence of an edition states that its text must not be redistributed."""
    def word(value):
        return str(value).strip().lower().replace('_', ' ')

    def states(value, name=''):
        if isinstance(value, dict):
            return any(states(part, word(key)) for key, part in value.items())
        if isinstance(value, list):
            return any(states(part, name) for part in value)
        if value is None:
            return False        # an absent value states nothing
        return (name in ('redistribution', 'redistributable', 'distribution') and word(value) in DENIED or name == 'status' and word(value) in RESTRICTED_STATUS
                or isinstance(value, str) and NO_REDISTRIBUTION.search(value) is not None)
    return any(states(json.loads(row['rights_json'])) for row in rows['src_edition_evidence'])


# Writes of one record. The caller holds the transaction.

def write_evidence(db, rows):
    from row_write import write
    for table in ('source_document', 'document_edition', 'document_section', 'src_edition_evidence', 'src_source_passage'):
        row = rows.get(table)
        for values in row if isinstance(row, list) else [row] if row else []:
            write(db, table, list(values.values()), columns=list(values), conflict='IGNORE')


def write_record(db, kind, key, record, corrections=None):
    """Give one record exactly this content."""
    import ontology
    import reasoning
    from row_write import write
    if kind == 'fact':
        return write_fact(db, key[0], record)
    table, keys, columns = KINDS[kind]
    if not holds(db, kind, key):
        if kind == 'statement':
            return write(db, table, [key[0], *(record.get(name) for name in columns)], columns=[*keys, *columns])
        ontology._load_record(db, FIELDS[kind], {'kind': None, **record} if kind == 'entity' else record, corrections or {})
    else:
        values = reasoning.rule_record(record) if kind == 'rule' else record
        changes = {name: values.get(name) for name in columns}
        if kind == 'meaning':
            text, definitions, examples = ontology.meaning_definitions(record)
            changes.update(definition=text, definitions=definitions, examples=examples)
        if kind == 'rule':
            if values.get('body_sql') is not None:
                reasoning.validate(db, values['body_sql'])
            changes.update(stratum=values.get('stratum', 0), priority=values.get('priority', 0), status=values.get('status', 'active'))
        write(db, table, changes=changes, where=condition_of(kind), params=key)
        if kind == 'rule':
            write(db, 'kb_rule_exception', delete=True, where=condition_of(kind), params=key)
            for number, row in enumerate(values.get('exceptions', ())):
                write(db, 'kb_rule_exception', [*key, number, row['negated_predicate'], row['description'], row.get('passage_id')],
                      columns=['rule_id', 'version', 'position', 'negated_predicate', 'description', 'passage_id'])
    if kind == 'meaning':
        held = ontology.form_records(db, 'WHERE mf.meaning_id=?', key)
        wanted = [dict(form, meaning_id=key[0]) for form in record.get('forms', ())]
        for form in held:
            if form not in wanted:
                write(db, 'kb_meaning_form', delete=True, where='meaning_id=? AND form_id=? AND form_type=?',
                      params=(key[0], ontology.form_id(form['written_form'], form['language']), form['form_type']))
        for form in wanted:
            if form not in held:
                ontology._load_record(db, 'forms', form, {})


def write_fact(db, ident, record):
    import ontology
    from relational import identity
    from row_write import write
    supports, noted = supports_of(record), lambda row: json.dumps(row['annotations'], ensure_ascii=False, sort_keys=True) if row.get('annotations') else None
    first = supports[0]
    values = dict(origin='asserted', passage_id=first['passage_id'], run_id=None, valid_from=first.get('valid_from'), valid_until=first.get('valid_until'),
                  annotations=noted(first))
    ontology.add_support_table(db)
    write(db, 'src_fact_passage', delete=True, where='fact_id=?', params=(ident,))
    if holds(db, 'fact', (ident,)):
        write(db, 'kb_fact', changes=values, where='fact_id=?', params=(ident,))
    else:
        names = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language')
        write(db, 'kb_fact', [ident, *terms_of(record), *values.values()], columns=['fact_id', *names, *values])
    if len(supports) > 1 or first.get('status', 'active') != 'active':
        seen = set()
        for row in supports:
            passage, status = row['passage_id'], row.get('status', 'active')
            mark = '' if passage not in seen else identity('sup', ident, passage, row.get('valid_from') or '', row.get('valid_until') or '', noted(row) or '', status)
            seen.add(passage)
            write(db, 'src_fact_passage', [ident, passage, status, row.get('valid_from'), row.get('valid_until'), noted(row), mark],
                  columns=['fact_id', 'passage_id', 'status', 'valid_from', 'valid_until', 'annotations', 'support_key'])
        ontology.settle_fact(db, ident)
    ontology._drop_trace(db, ident)


def derived_from(db, ident):
    """The derived facts whose stored proof needs a fact, with their own ones."""
    found, waiting = [], [ident]
    while waiting:
        for other, in db.execute('SELECT DISTINCT fact_id FROM kb_fact_premise WHERE premise_fact_id=? ORDER BY fact_id', (waiting.pop(),)).fetchall():
            if other not in found and other != ident:
                found.append(other)
                waiting.append(other)
    return found


def remove_record(db, kind, key):
    from row_write import write
    if kind == 'fact':
        for ident in [*derived_from(db, key[0]), key[0]]:
            write(db, 'kb_fact_premise', delete=True, where='fact_id=? OR premise_fact_id=?', params=(ident, ident))
            for table in ('kb_fact_trace', 'src_fact_passage'):
                write(db, table, delete=True, where='fact_id=?', params=(ident,))
            if ident != key[0]:
                write(db, 'kb_fact', delete=True, where="fact_id=? AND origin='derived'", params=(ident,))
    if kind == 'meaning':
        write(db, 'kb_meaning_form', delete=True, where='meaning_id=?', params=key)
    write(db, KINDS[kind][0], delete=True, where=condition_of(kind), params=key)


# The selection

def read_selection(path):
    """{'publish': {kind: [key]}, 'withdraw': {kind: [key]}, 'publication', 'valid_until', 'library'} of a selection file. An unknown key is a fault."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    known = {'publish', 'withdraw', 'valid_until', 'library'}

    def check(value, names, place):
        if not isinstance(value, dict):
            raise ValueError(f'{place}: expected a JSON object')
        unknown = sorted(value.keys() - set(names))
        if unknown:
            raise ValueError(f'{place}: unknown key {", ".join(unknown)}. Known keys: {", ".join(names)}')
        return value

    def texts(value, place):
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            raise ValueError(f'{place}: expected a list of IDs')
        return value

    def keys(name, value, place):
        if name != 'rules':
            return [(ident,) for ident in dict.fromkeys(texts(value, place))]
        if not isinstance(value, list):
            raise ValueError(f'{place}: expected a list')
        found = []
        for item in value:
            if isinstance(item, str) and item:
                found.append((item, None))
            else:
                check(item, ('rule_id', 'version'), place)
                if not isinstance(item.get('rule_id'), str) or not item['rule_id'] or type(item.get('version')) not in (int, type(None)):
                    raise ValueError(f'{place}: a rule needs rule_id, a text, and version, a whole number')
                found.append((item['rule_id'], item.get('version')))
        return list(dict.fromkeys(found))

    check(data, sorted(known), 'selection')
    publish = check(data.get('publish') or {}, tuple(LISTS), 'publish')
    withdraw = check(data.get('withdraw') or {}, ('facts', 'rules', 'publication'), 'withdraw')
    result = dict(publish={LISTS[name]: keys(name, value, f'publish.{name}') for name, value in publish.items()},
                  withdraw={LISTS[name]: keys(name, withdraw[name], f'withdraw.{name}') for name in ('facts', 'rules') if name in withdraw},
                  publication=withdraw.get('publication'), valid_until=data.get('valid_until'), library=None)
    if result['publication'] is not None and (not isinstance(result['publication'], str) or not result['publication']):
        raise ValueError('withdraw.publication: expected the ID of a publication')
    if result['valid_until'] is not None:
        if not isinstance(result['valid_until'], str) or date.fromisoformat(result['valid_until']).isoformat() != result['valid_until']:
            raise ValueError('valid_until: expected a date YYYY-MM-DD')
    if data.get('library') is not None:
        library = check(data['library'], ('name', 'members'), 'library')
        if not isinstance(library.get('name'), str) or not library['name']:
            raise ValueError('library.name: expected the ID of a library')
        result['library'] = dict(name=library['name'], members=list(dict.fromkeys(texts(library.get('members') or [], 'library.members'))))
    if not (any(result['publish'].values()) or any(result['withdraw'].values()) or result['publication'] or result['library']):
        raise ValueError('the selection names no record')
    return result


# One release

class Item:
    """One member of a release."""

    def __init__(self, kind, key, action, content=None, before=None):
        self.kind, self.key, self.action, self.content, self.before = kind, key, action, content, before
        self.given, self.place, self.member = content, key, member_of(kind, [part for part in key if part is not None])
        self.reasons, self.effects, self.withheld, self.evidence, self.needs, self.closed, self.reopened = [], [], [], [], [], [], []
        self.archive = None

    def hold(self, reason):
        if reason not in self.reasons:
            self.reasons.append(reason)


def constants(rule):
    """(predicates, further names) of the pattern of a rule. A name with the prefix of a standard vocabulary stays out."""
    groups = [rule.get('body') or [], [rule['head']] if rule.get('head') else [], *(rule.get('negated') or [])]
    predicates, names = set(), set()
    for number, group in enumerate(groups):
        for triple in group:
            for place, term in enumerate(triple[:3]):
                if isinstance(term, str) and re.match(r'[A-Za-z][\w.-]*:', term) and term.partition(':')[0] not in STANDARD:
                    (predicates if place == 1 and number != 1 else names if place != 1 else set()).add(term)
    return predicates, names


class Release:
    """The members of one release with their state, from one state of the source and one state of the shared collection.

    source: a connection with the records of the project. target: a connection with the records of the collection, or None for a new
    collection. unseen(members) gives the members of the collection that a reader of the audience cannot read."""

    def __init__(self, source, target, selection, *, project, unseen=lambda members: set(), library=None):
        self.source, self.target, self.selection, self.unseen = source, target, selection, unseen
        from harness.library import own_places
        self.own_paths, self.items, self.prerequisites, self.private, self.sets = own_places(project), {}, [], [], []
        self.corrections = None
        for kind, keys in selection['publish'].items():
            for key in keys:
                self.select(kind, key)
        for kind, keys in selection['withdraw'].items():
            for key in keys:
                self.withdraw(kind, key)
        if selection['publication']:
            self.take_back(selection['publication'])
        for item in library or ():
            self.add(item)
        for item in self.items.values():
            self.look(item)
        self.hold_removed()
        self.close()

    def add(self, item):
        if item.member in self.items:
            raise ValueError(f'the selection names {item.member} two times')
        self.items[item.member] = item

    def held(self, kind, key):
        return None if self.target is None else record_of(self.target, kind, key)

    # The members

    def select(self, kind, key):
        db = self.source
        if kind == 'rule' and key[1] is None:
            found = db.execute("SELECT version FROM kb_inference_rule WHERE rule_id=? ORDER BY status='active' DESC,version DESC", key[:1]).fetchone()
            key = key[0], found and found[0]
        record = None if key[-1] is None else record_of(db, kind, key)
        if record is None:
            item = Item(kind, key, 'addition')
            if kind == 'fact' and holds(db, kind, key):
                item.action, item.content = 'derived', self.proof(item, key[0])
            else:
                item.hold('the project holds no record with this ID')
                self.prerequisites.append(dict(member=item.member, needed_by=[item.member], state='missing', holds=True))
            return self.add(item)
        item = Item(kind, key, 'addition', record)
        if kind == 'domain' and any(row[0] for row in db.execute('SELECT subject_id FROM kb_domain WHERE domain_id=?', key).fetchall()):
            item.withheld.append('subject_id: the collection gets no table of subjects')
        if kind == 'passage' and record.get('statement_id') and (record['statement_id'],) not in self.selection['publish'].get('statement', ()) and (
                self.target is None or not holds(self.target, 'statement', (record['statement_id'],))):
            item.content = {name: value for name, value in record.items() if name != 'statement_id'}
            item.withheld.append(WITHHELD_STATEMENT)
        self.compare(item)
        self.add(item)

    def proof(self, item, ident):
        db = self.source
        found = db.execute('SELECT subject,predicate,object,object_kind,datatype,language FROM kb_fact WHERE fact_id=?', (ident,)).fetchone()
        content = dict(triple=list(found[:3]), object_kind=found[3], **{name: value for name, value in zip(('datatype', 'language'), found[4:]) if value}, origin='derived')
        rule, premises = self.trace(ident)
        if rule is None:
            item.hold('the project holds no proof of this derived fact: run kb/ontology.py reason')
            return content
        item.effects.append('the collection stores the rule and the premises, and each reader computes this fact')
        return dict(content, rule=dict(rule_id=rule[0], version=rule[1]), premises=premises)

    def trace(self, ident):
        rule = self.source.execute('SELECT rule_id,version FROM kb_fact_trace WHERE fact_id=?', (ident,)).fetchone()
        rows = self.source.execute('SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position', (ident,)).fetchall()
        return rule and tuple(rule), [row[0] for row in rows]

    def compare(self, item):
        """Set the action of a selected record from the present record of the collection."""
        db, kind = self.target, item.kind
        if db is None:
            return
        item.place = place_of(db, kind, item.key, item.content)
        before = item.before = record_of(db, kind, item.place)
        if before is None:
            if kind == 'fact' and holds(db, kind, item.place):
                item.effects.append('the collection holds this fact as a derived one: a source now states it')
            elif kind == 'fact':
                if self.corrections is None:
                    import ontology
                    self.corrections = ontology._literal_correction_index(db)
                if self.corrections.get(terms_of(item.content)):
                    item.hold('a correction of the collection replaced this triple')
            elif kind == 'entity' and item.content.get('iri') and db.execute('SELECT 1 FROM kb_entity WHERE iri=?', (item.content['iri'],)).fetchone():
                item.hold('another entity of the collection has this IRI')
            if kind == 'rule' and item.content.get('valid_from'):
                rows = db.execute('SELECT version FROM kb_inference_rule WHERE rule_id=? AND version<? AND valid_until IS NULL ORDER BY version', item.key).fetchall()
                item.closed = [row[0] for row in rows]
                item.effects += [f"{member_of('rule', (item.key[0], version))} ends on {item.content['valid_from']}" for version in item.closed]
                rows = db.execute("SELECT version,valid_until FROM kb_inference_rule WHERE rule_id=? AND version<? AND status='active' AND valid_until>? ORDER BY version",
                                  (*item.key, item.content['valid_from'])).fetchall()
                item.effects += [f"{member_of('rule', (item.key[0], version))} ends on {item.content['valid_from']} in each project that uses this version. Its own end date "
                                 f"{end} stays in the collection" for version, end in rows]
        elif kind == 'fact':
            item.content = joined_supports(before, item.content)
        elif kind == 'passage' and 'summary' not in item.content and 'summary' in before:
            item.content = dict(item.content, summary=before['summary'])
        elif kind == 'rule' and rule_text(before) != rule_text(item.content):
            following = db.execute('SELECT max(version) FROM kb_inference_rule WHERE rule_id=?', item.key[:1]).fetchone()[0] + 1
            item.hold(f'the collection holds another text for this version of the rule. The next free version is {following}')
        if before is not None:
            item.action = 'reference' if same(kind, before, item.content) else 'revision'
        if kind == 'fact':
            for ident, value in db.execute('SELECT fact_id,object FROM kb_fact WHERE subject=? AND predicate=? AND fact_id<>? ORDER BY fact_id',
                                           (*item.content['triple'][:2], item.place[0])).fetchall():
                item.effects.append(f"{member_of('fact', (ident,))} gives another object for the same subject and predicate: {value}. Both facts stay")

    def withdraw(self, kind, key):
        db = self.target
        if db is not None and kind == 'rule' and key[1] is None:
            found = db.execute("SELECT version FROM kb_inference_rule WHERE rule_id=? ORDER BY status='active' DESC,version DESC", key[:1]).fetchone()
            key = key[0], found and found[0]
        item, day = Item(kind, key, 'withdrawal'), self.selection['valid_until']
        before = None if key[-1] is None else self.held(kind, key)
        self.add(item)
        if before is None:
            item.hold('the collection holds no record with this ID that a publication can withdraw')
            return
        item.before = before
        if kind == 'rule':
            item.content = dict(before, status='withdrawn', **({'valid_until': min(day, before.get('valid_until') or day)} if day else {}))
            ended = db.execute('SELECT version FROM kb_inference_rule WHERE rule_id=? AND version<? AND valid_until=? ORDER BY version',
                               (*key, before.get('valid_from'))).fetchall()
            item.effects += [f"{member_of('rule', (key[0], version))} keeps the end date {before['valid_from']} in each project where this version answered"
                             for version, in ended]
            rows = db.execute('SELECT fact_id FROM kb_fact_trace WHERE rule_id=? AND version=? ORDER BY fact_id', key).fetchall()
            item.effects += [f"{member_of('fact', row)} is a conclusion of this rule in the last run. It stays until the next run" for row in rows]
        elif day:
            item.content = with_supports(before, [dict(row, status='withdrawn', valid_until=min(day, row.get('valid_until') or day)) for row in supports_of(before)])
        else:
            item.effects.append('no date: the record leaves the collection, and the publication keeps its content')
        if kind == 'fact':
            item.effects += [f"{member_of('fact', (ident,))} is derived from this fact and leaves with it" for ident in ([] if day else derived_from(db, key[0]))]

    def take_back(self, ident):
        """Add the members that end one earlier publication."""
        db = self.target
        rows = [] if db is None or not published(db.session) else db.session.run(
            'SELECT member,kind,record_key,action,sha256,closed,before FROM kb_publication_member WHERE publication_id=%s ORDER BY position', [ident])
        if not rows:
            raise StoreFault('operation', f'the collection holds no publication {ident}')
        for row in rows:
            kind, key = row['kind'], tuple(row['record_key'])
            if kind == 'library':
                item = Item(kind, key, 'withdrawal')
                item.member = row['member']
                self.add(item)
                continue
            if row['action'] in ('reference', 'derived'):
                continue
            item, present = Item(kind, key, 'withdrawal'), record_of(db, kind, key)
            item.member, item.before = row['member'], present
            self.add(item)
            if present is None and row['action'] == 'withdrawal' and row['sha256'] is None and row['before'] is not None:
                item.action, item.content = 'addition', row['before']
            elif (None if present is None else sha(compared(kind, present))) != row['sha256']:
                item.hold('a later write changed this record')
            elif row['before'] is not None:
                item.action, item.content = 'revision', row['before']
            elif kind == 'rule':
                item.content = dict(present, status='withdrawn')
                item.reopened = [version for version in row['closed'] if (
                    self.held('rule', (key[0], version)) or {}).get('valid_until') == present.get('valid_from')]
                item.effects += [f"{member_of('rule', (key[0], version))} has no end date again" for version in item.reopened]
            else:
                item.effects += [f"{member_of('fact', (other,))} is derived from this fact and leaves with it" for other in (
                    derived_from(db, key[0]) if kind == 'fact' else ())]

    def hold_removed(self):
        """Hold a record that leaves the collection while another record needs it."""
        removed = {(item.kind, tuple(item.key)) for item in self.items.values() if item.action == 'withdrawal' and item.content is None and item.kind in KINDS}
        gone = {('fact', (ident,)) for kind, key in removed if kind == 'fact' for ident in derived_from(self.target, key[0])} | removed
        owners = {**{table: kind for kind, (table, *_) in KINDS.items()}, **OWNED}
        for item in self.items.values():
            if (item.kind, tuple(item.key)) not in removed or item.reasons:
                continue
            for name, table in self.target.tables.items():
                for columns, parent, targets in table['references']:
                    if parent != KINDS[item.kind][0] or OWNED.get(name) == item.kind and item.kind != 'fact':
                        continue
                    keys = KINDS[owners[name]][1] if name in owners else tuple(table['key'])
                    for row in self.target.execute(f"SELECT {','.join(keys) or columns[0]} FROM {name} WHERE {' AND '.join(f'{column}=?' for column in columns)}",
                                                   item.key).fetchall():
                        if name in owners and (owners[name], tuple(row)) in gone:
                            continue
                        item.hold(f"{member_of(owners[name], tuple(row)) if name in owners else name} needs this record")

    # Evidence, private texts and prerequisites

    def look(self, item):
        from harness.library import private_findings
        if item.kind not in KINDS or item.action in ('withdrawal', 'derived') or item.content is None or item.reasons and item.before is None and item.action != 'addition':
            return
        record, sources = item.content, []
        chosen = self.selection['publish']
        for passage in passages_of(item.kind, record):
            rows = evidence_of(self.source, passage=passage) or (evidence_of(self.target, passage=passage) if self.target is not None else None)
            if rows is None:
                item.hold(f'the project does not hold the passage {passage}')
                self.need(member_of('passage', (passage,)), item.member, 'missing', True)
                continue
            sources.append(rows)
            text = self.source.execute('SELECT summary FROM src_source_passage WHERE passage_id=?', (passage,)).fetchone()
            if (passage,) not in chosen.get('passage', ()) and text and text[0] and WITHHELD_TEXT not in item.withheld:
                item.withheld.append(WITHHELD_TEXT)
        if item.kind == 'statement':
            sources.append(evidence_of(self.source, section=record['section_id']))
        for rows in sources:
            edition = rows['document_edition']
            if edition is None or rows['source_document'] is None:
                item.hold('the project holds no document for the passage')
                continue
            if edition['url'].startswith('file:') or private_findings('url', edition['url'].encode(), self.own_paths):
                edition['url'] = ''
                item.withheld.append('url: it names a private place')
            for row in rows['src_edition_evidence']:
                if private_findings('acquisition_json', row['acquisition_json'].encode(), self.own_paths):
                    row['acquisition_json'] = '{}'
                    item.withheld.append('acquisition: it names a private place')
            self.compare_evidence(item, rows)
            item.evidence.append(rows)
            if restricted(rows):
                if item.action != 'reference' and (item.kind == 'statement' or item.kind == 'passage' and record.get('summary')):
                    item.hold(f'{RESTRICTED}, and this record holds a text of the source')
                elif RESTRICTED not in item.effects:
                    item.effects.append(RESTRICTED)
        item.withheld = list(dict.fromkeys(item.withheld))

        def texts(value, place):
            if isinstance(value, dict):
                for name, part in value.items():
                    yield from texts(part, f'{place}.{name}' if place else name)
            elif isinstance(value, list):
                for number, part in enumerate(value):
                    yield from texts(part, f'{place}[{number}]')
            elif isinstance(value, str):
                yield place, value
        for place, text in texts([record, *item.evidence], ''):
            for row in private_findings('text', text.encode(), self.own_paths):
                place_name = re.sub(r'^\[0\]\.', '', place)
                place_name = re.sub(r'^\[\d+\]\.', 'evidence.', place_name)
                finding = dict(member=item.member, field=place_name, rule=row['rule'])
                if finding not in self.private:
                    self.private.append(finding)
                item.hold('a text of the record or of its evidence is private: private_text names the field')

    def compare_evidence(self, item, rows):
        """Hold a record whose passage has the ID of another passage of the collection."""
        if self.target is None:
            return
        import ontology
        for table, key, names in (('source_document', 'document_id', ('issuer', 'title')), ('document_edition', 'edition_id', ('document_id', 'revision')),
                                  ('document_section', 'section_id', ('edition_id', 'locator')), ('src_source_passage', 'passage_id', ('section_id', 'ordinal', 'locator'))):
            row = rows.get(table)
            held = row and next(iter(ontology._table_records(self.target, f"SELECT {','.join(names)} FROM {table} WHERE {key}=?", (row[key],))), None)
            if held and held != {name: row[name] for name in names if name in row} and not (item.kind == 'passage' and table == 'src_source_passage'):
                item.hold(f'the collection holds another {table} with the ID {row[key]}')
        row = rows.get('src_source_passage')
        other = row and self.target.execute('SELECT passage_id FROM src_source_passage WHERE section_id=? AND ordinal=? AND locator=? AND passage_id<>?',
                                            (row['section_id'], row['ordinal'], row['locator'], row['passage_id'])).fetchone()
        if other:
            item.hold('the collection holds this passage under another ID')

    def need(self, member, by, state, holding):
        row = next((row for row in self.prerequisites if (row['member'], row['holds']) == (member, holding)), None)
        if row is None:
            self.prerequisites.append(dict(member=member, needed_by=[by], state=state, holds=holding))
        elif by not in row['needed_by']:
            row['needed_by'].append(by)

    def required(self, kind, key, content):
        """The members without which a record gives no result in the collection."""
        if kind == 'fact':
            if content is not None and content.get('origin') != 'derived':
                return []
            rule, premises = self.trace(key[0])
            return ([('rule', rule)] if rule else []) + [('fact', (ident,)) for ident in premises]
        if kind == 'meaning':
            return [('entity', (content['entity_id'],)), ('domain', (content['domain_id'],))]
        if kind == 'entity' and content.get('replaced_by'):
            return [('entity', (content['replaced_by'],))]
        if kind == 'domain' and content.get('parent_domain_id'):
            return [('domain', (content['parent_domain_id'],))]
        return []

    def close(self):
        """Find the prerequisites of each member, hold the members without them, and build the sets that one publication can hold alone."""
        gone = {item.member for item in self.items.values() if item.action == 'withdrawal' and item.kind in KINDS}
        graph, waiting = {}, []
        for item in self.items.values():
            if item.kind in KINDS and item.action != 'withdrawal' and item.content is not None:
                graph[item.member] = [member_of(*need) for need in self.required(item.kind, item.key, item.content)]
                item.needs = graph[item.member]
                waiting += item.needs
        present, open_, inner = set(), {}, set()
        while waiting:
            member = waiting.pop()
            if member in graph or member in present or member in open_ or member in self.items and member not in gone:
                continue
            kind, key = key_of(member)
            if member not in gone and self.target is not None and holds(self.target, kind, key) and (
                    kind != 'rule' or (self.held('rule', key) or {}).get('status') == 'active'):
                present.add(member)
            elif member not in gone and kind == 'fact' and holds(self.source, kind, key) and record_of(self.source, kind, key) is None and self.trace(key[0])[0]:
                graph[member] = [member_of(*need) for need in self.required(kind, key, None)]
                inner.add(member)
                waiting += graph[member]
            else:
                open_[member] = 'not_selected' if holds(self.source, kind, key) else 'missing'
        references = {member_of(item.kind, item.place): item.member for item in self.items.values() if item.action in ('reference', 'revision') and item.kind in KINDS}
        stated = {item.member: {member_of('passage', (passage,)) for passage in passages_of(item.kind, item.content) if holds(self.target, 'passage', (passage,))}
                  for item in self.items.values() if self.target is not None and item.evidence and item.kind != 'passage'}
        asked = present | references.keys() | set().union(*stated.values())
        hidden = self.unseen([key_of(member) for member in sorted(asked)]) if asked else set()
        for member in hidden:
            if member in references:
                self.items[references[member]].hold('a reader of the audience cannot read this record of the collection')
                self.need(member, references[member], 'not_visible_to_audience', True)
            elif member in present:
                present.discard(member)
                open_[member] = 'not_visible_to_audience'
            else:
                for item in self.items.values():
                    if member in stated.get(item.member, ()):
                        self.need(member, item.member, 'not_visible_to_audience', False)

        def reached(member):
            seen, todo = set(), list(graph.get(member, ()))
            while todo:
                other = todo.pop()
                if other not in seen:
                    seen.add(other)
                    todo += graph.get(other, ())
            return seen
        reach = {member: reached(member) for member in graph}
        # The smallest set that is complete: a circle of premises without a stated fact never enters it.
        ready, changed = present | {item.member for item in self.items.values() if item.member not in graph and not item.reasons}, True
        while changed:
            changed = False
            for member, needs in graph.items():
                if member not in ready and not (member in self.items and self.items[member].reasons) and all(need in ready for need in needs):
                    ready.add(member)
                    changed = True
        for item in self.items.values():
            if item.member not in graph:
                continue
            for member in sorted(reach[item.member] & open_.keys()):
                self.need(member, item.member, open_[member], True)
            blocked = [member for member in sorted(reach[item.member]) if member in open_ or member in self.items and self.items[member].reasons]
            if item.member not in ready and not item.reasons and not blocked:
                blocked = [member for member in item.needs if member not in ready]
            item.reasons += [member for member in blocked if member != item.member]
        self.names()
        self.prerequisites.sort(key=lambda row: (not row['holds'], row['member']))
        parts = {item.member: {item.member} for item in self.items.values() if not item.reasons}
        archive = [item.member for item in self.items.values() if item.kind == 'library']
        links = [(member, other) for member in parts for other in reach.get(member, ()) if other in parts] + [(archive[0], other) for other in archive[1:]]
        for one, other in links:
            if one in parts and other in parts and parts[one] is not parts[other]:
                parts[one] |= parts[other]
                for member in parts[one]:
                    parts[member] = parts[one]
        order = list(self.items)
        self.sets = sorted((sorted(part, key=order.index) for part in {id(part): part for part in parts.values()}.values()), key=lambda part: order.index(part[0]))

    def names(self):
        """Name each entity of a triple and each predicate of a rule that the collection would not hold. They hold nothing."""
        facts = {item.content['triple'][1] for item in self.items.values() if item.kind == 'fact' and item.content and item.action != 'withdrawal'}
        found = lambda db, predicate: db is not None and db.execute('SELECT 1 FROM kb_fact WHERE predicate=?', (predicate,)).fetchone() is not None
        for item in self.items.values():
            if item.action == 'withdrawal' or not item.content or item.kind not in ('fact', 'rule'):
                continue
            predicates, names = set(), set()
            if item.kind == 'fact':
                triple = item.content['triple']
                names = {term for term in (*triple[:2], *(triple[2:] if item.content.get('object_kind', 'entity') == 'entity' else ()))
                         if re.match(r'[A-Za-z][\w.-]*:\S', term) and term.partition(':')[0] not in STANDARD}
            else:
                predicates, names = constants(item.content)
            for name in sorted(names):
                member = member_of('entity', (name,))
                if member not in self.items and not (self.target is not None and holds(self.target, 'entity', (name,))):
                    self.need(member, item.member, 'not_selected' if holds(self.source, 'entity', (name,)) else 'missing', False)
            for name in sorted(predicates - facts):
                if not found(self.target, name):
                    self.need(member_of('entity', (name,)), item.member, 'not_selected' if found(self.source, name) else 'missing', False)

    # The reply

    @property
    def held_items(self):
        return [item for item in self.items.values() if item.reasons]

    def row(self, item):
        content = item.content or {}
        conditions = ([content['condition'], *(row['description'] for row in content.get('exceptions', ()))] if item.kind == 'rule' and content else
                      [dict(applicability=value) for row in supports_of(content) for value in [(row.get('annotations') or {}).get('applicability')] if value]
                      if item.kind == 'fact' and content and item.action != 'derived' else [])
        return dict(member=item.member, action=item.action, state='held' if item.reasons else 'ready', content=item.content, before=item.before,
                    evidence=[shown_evidence(rows) for rows in item.evidence], requires=item.needs, held_by=item.reasons, conditions=conditions,
                    effects=item.effects, valid_from=content.get('valid_from'), valid_until=content.get('valid_until'), withheld=item.withheld)

    def parts(self):
        """[(action, digest of the content, digest of the present record)] of each member, in the order of the members."""
        return [(item.action, sha([compared(item.kind, item.given), item.evidence, item.withheld, item.archive and hashlib.sha256(item.archive).hexdigest()])[:12],
                 sha([compared(item.kind, item.before), item.closed, item.reopened])[:12]) for item in self.items.values()]

    def missing(self):
        """The items without a value, for the flags."""
        rows = [dict(field='prerequisite', id=row['member'], affects=', '.join(row['needed_by'])) for row in self.prerequisites]
        for item in self.items.values():
            if any(shown_evidence(evidence)['rights'] is None for evidence in item.evidence):
                rows.append(dict(field='rights', id=item.member, affects='the permission to share the source'))
        return rows


ACTIONS = ('addition', 'revision', 'withdrawal', 'reference', 'derived')


def token_of(release, base, settings):
    """The text that names one exact release: its base revision, its digest, and for each member the action and two short digests.

    The short digests name the changed member when the collection or the project changes after the preview."""
    parts = release.parts()
    whole = sha([settings, [[item.member, *part] for item, part in zip(release.items.values(), parts)]])
    raw = b''.join(bytes([ACTIONS.index(action)]) + bytes.fromhex(one) + bytes.fromhex(two) for action, one, two in parts)
    return f"{base or 'new'}.{whole}.{base64.urlsafe_b64encode(raw).decode().rstrip('=')}"


def read_token(value):
    """The token of --release: the text itself, or a file with the reply of the preview."""
    if value is None:
        return None
    if os.path.isfile(value):        # false for a token, also when it is longer than a file name can be
        value = json.loads(Path(value).read_text(encoding='utf-8')).get('release') or ''
    if not re.fullmatch(r'[\w.]+\.[0-9a-f]{64}\.[\w-]*', value):
        raise fault('release', '--release takes the value of release in the reply of the preview, or a file with this reply')
    return value


def fault(cause, text):
    return StoreFault(cause, text)


def changed_members(token, release):
    """The members that differ from the approved release."""
    raw = token.rpartition('.')[2]
    raw = base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4))
    items = list(release.items.values())
    if len(raw) != 13 * len(items):
        return [dict(member=item.member, approved=None, present=item.before) for item in items]
    found = []
    for number, (item, (action, content, before)) in enumerate(zip(items, release.parts())):
        part = raw[13 * number:13 * number + 13]
        was = ACTIONS[part[0]] if part[0] < len(ACTIONS) else None
        if (was, part[1:7].hex(), part[7:].hex()) != (action, content, before):
            found.append(dict(member=item.member, approved=dict(action=was, changed=[name for name, differs in (
                ('project', part[1:7].hex() != content), ('collection', part[7:].hex() != before)) if differs]), present=item.before))
    return found


# The shared collection

def published(session):
    """True when the schema of the session holds the tables of the publications."""
    from collection_load import present
    return present(session, 'kb_publication', session.schema)


def recipients(target, profiles):
    """{profile name: open collection or StoreFault} of the audience."""
    found = {}
    for name in dict.fromkeys(profiles):
        try:
            found[name] = store.connect_collection(store.server_profile(name, target.storage.profiles), target.collection)
        except StoreFault as error:
            found[name] = error
    return found


def unread(server, members):
    """The members of the collection that the identity of an open collection cannot read."""
    hidden = set()
    for kind, key in members:
        if kind not in KINDS:
            continue
        table, names, _ = KINDS[kind]
        if table not in server.fields or not server.session.run(f"SELECT 1 FROM {table} WHERE {' AND '.join(f'{name}=%s' for name in names)}", list(key)):
            hidden.add(member_of(kind, key))
    return hidden


class Audience:
    """The readers of one release: the profiles of --audience, the roles of --grant, and the present readers of the collection."""

    def __init__(self, target, args, session, exists):
        from collection_load import readers
        self.target, self.asked, self.roles, self.hidden = target, list(dict.fromkeys(args.audience)), list(dict.fromkeys(args.grant)), {}
        self.present = readers(session, target.storage.profiles) if exists else dict(readers=[], other_readers=0)
        users = {}
        for name in self.asked:
            profile = store.server_profile(name, target.storage.profiles)
            if [profile[field] for field in ('host', 'port', 'database')] != [session.profile[field] for field in ('host', 'port', 'database')]:
                raise fault('profile', f'the profile {name} names another server than the collection')
            users[name] = profile['user']
        for place, role in enumerate([*users.values(), *self.roles], 1):
            if not session.one('SELECT 1 FROM pg_roles WHERE rolname=%s', [role]):
                raise fault('permission', f'the server has no role with the name of audience number {place}')
        readable = lambda role: exists and bool(session.one(
            "SELECT has_schema_privilege(%s::name, %s, 'USAGE') AND has_table_privilege(%s::name, (quote_ident(%s) || '.kb_search_text')::regclass, 'SELECT')",
            [role, session.schema, role, session.schema]))
        self.users, self.new = users, [role for role in dict.fromkeys([*users.values(), *self.roles]) if role != session.profile['user'] and not readable(role)]
        self.reasons = []
        if exists and (self.asked or self.roles):
            others = [name for name in self.present['readers'] if store.server_profile(name, target.storage.profiles)['user'] not in (*users.values(), *self.roles)]
            named = {store.server_profile(name, target.storage.profiles)['user'] for name in self.present['readers']}
            further = self.present['other_readers'] - sum(readable(role) for role in dict.fromkeys(self.roles) if role not in named)
            if others or further > 0:
                self.reasons.append('the collection has more readers than the named audience' + (f": {', '.join(others)}" if others else '') + (
                    f'{" and" if others else ":"} {further} roles without a profile' if further > 0 else '') + (
                        '. The right to read belongs to the complete collection: name each reader, or publish into another collection'))
        self.known = [name for name in ([*self.asked] or self.present['readers'])]
        self.open = recipients(target, [name for name in self.known if exists and users.get(name) not in self.new])

    def unseen(self, members):
        hidden = set()
        for name, server in self.open.items():
            if not isinstance(server, StoreFault):
                found = unread(server, members)
                self.hidden.setdefault(name, set()).update(found)
                hidden |= found
        return hidden

    def settings(self):
        return [sorted(self.users.values()), sorted(self.roles), sorted(self.new)]

    def close(self):
        for server in self.open.values():
            if not isinstance(server, StoreFault):
                server.close()

    def reply(self):
        rows = []
        for name in self.known:
            server = self.open.get(name)
            row = dict(profile=name, gets_the_right=self.users.get(name) in self.new)
            if isinstance(server, StoreFault):
                row.update(result='UNKNOWN', cause=server.cause, reason=str(server))
            elif server is None:
                row.update(result='UNDETERMINED', reason='this identity gets the right with the publication, and the check runs after it')
            else:
                hidden = sorted(self.hidden.get(name, ()))
                row.update(result='FAIL' if hidden else 'PASS', not_visible=hidden)
            rows.append(row)
        return dict(profiles=rows, other_readers=self.present['other_readers'], granted_roles=[
            dict(number=number, result='UNDETERMINED', gets_the_right=role in self.new, reason='no profile of this computer opens the collection with this role')
            for number, role in enumerate(self.roles, 1)])


@contextmanager
def project_records(target, destination):
    """One state of the records of the project: its file, or the visible records of its server collection."""
    route = target.route
    if not route.local:
        profile = store.server_profile(route.profile, target.storage.profiles)
        if [profile[name] for name in ('host', 'port', 'database', 'schema')] == [destination[name] for name in ('host', 'port', 'database', 'schema')] and (
                route.collection == target.collection):
            raise fault('writer', 'the project and the release name one collection: name another --collection')
        with closing(store.connect_collection(profile, route.collection)) as server:
            yield server.copy()
        return
    with closing(sqlite3.connect(target.file().as_uri() + '?mode=ro', uri=True, timeout=store.lock_wait(destination['lock_seconds']), isolation_level=None)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        import ontology
        if not ontology.has_layer(db):
            raise fault('schema', f'{target.kb} holds no ontology layer, so no selection can name a record of it')
        yield db


def offered_libraries(session):
    """[(publication ID, member)] of the library archives that no later publication withdrew, in the order of the publications."""
    rows = session.run("SELECT m.publication_id,m.member,m.action,p.revision,p.replaces FROM kb_publication_member m JOIN kb_publication p USING(publication_id) "
                       "WHERE m.kind='library' AND m.member='library:' || (m.record_key ->> 0)")
    rows.sort(key=publication_order)
    ended = {(row['replaces'], row['member']) for row in rows if row['action'] == 'withdrawal'}
    return [(row['publication_id'], row['member']) for row in rows if row['action'] == 'addition' and (row['publication_id'], row['member']) not in ended]


def publication_order(row):
    return [int(part) if part.isdigit() else 0 for part in row['revision'].split('.')], row['publication_id']


@contextmanager
def published_archive(session, publication, member):
    """The path of a temporary file with the archive of a published library."""
    raw = session.run('SELECT content FROM kb_publication_member WHERE publication_id=%s AND member=%s', [publication, member])
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'library.zip'
        path.write_bytes(raw[0]['content'])
        yield path


def unshared_libraries(session, project, found):
    """The required libraries that resolve finds on this computer, and that neither the package nor the collection gives to a recipient."""
    from harness import library
    given = {row['id'] for row in found['libraries'] if 'package' in (row['origin'], *(place['origin'] for place in row.get('also_in', ())))}
    offered, absent = offered_libraries(session) if session is not None and published(session) else [], []

    def fits(need, publication, member):
        with published_archive(session, publication, member) as path:
            try:
                held = library.locate(project, str(path), ROOT)['library']
            except (ValueError, OSError):
                return False
        return (not need['versions'] or held['version'] in need['versions']) and set(need['members'] or ()) <= {row['id'] for row in held['members'] if not row['invalid']}
    for need in found['requirements']:
        member = f"library:{need['library']}"
        if need['state'] == 'met' and need['library'] not in given and member not in absent and not any(
                fits(need, publication, name) for publication, name in offered if name == member):
            absent.append(member)
    return absent


def library_items(target, wanted, session):
    """(items, prerequisites) of the selected members of a subject library. harness/library.py finds the dependencies and packs the archive."""
    if wanted is None:
        return [], []
    if str(ROOT / 'scripts') not in sys.path:
        sys.path.append(str(ROOT / 'scripts'))
    from harness import library
    from harness.state import Store
    from package import write_archive
    project, name, open_ = Store(target.project), wanted['name'], []
    archive = Item('library', (name,), 'addition')
    items = [archive]
    try:
        found = library.resolve(project, name, ROOT)
        for need in found['requirements']:
            if need['state'] != 'met' and not need.get('optional'):
                open_.append(dict(member=f"library:{need['library']}", needed_by=[archive.member], state='missing', holds=True))
                archive.hold(f"library:{need['library']}")
        open_ += [dict(member=member, needed_by=[archive.member], state='not_selected', holds=False) for member in unshared_libraries(session, project, found)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'library.zip'
            built = library.build(project, name, path, ROOT, write_archive, members=wanted['members'])
            archive.archive = path.read_bytes()
        members = library.locate(project, name, ROOT)['library']['members']
        chosen = [member for member in members if not member['invalid'] and member['id'] in (built.get('members') or [row['id'] for row in members if not row['invalid']])]
        archive.key = archive.place = (name, built['digest'])
        archive.content = dict(id=built['id'], version=built['version'], digest=built['digest'], sha256=hashlib.sha256(archive.archive).hexdigest(),
                               files=built['files'], omitted=built.get('omitted', []), left_out=built['left_out'])
        for member in chosen:
            item = Item('library', (name, member['id']), 'addition', dict(id=member['id'], kind=member['kind']))
            item.needs = [archive.member]
            items.append(item)
    except (ValueError, OSError) as error:
        archive.hold(str(error))
        for ident in wanted['members']:
            item = Item('library', (name, ident), 'addition')
            item.hold(archive.member)
            items.append(item)
        return items, open_
    archive.given = archive.content
    for item in items[1:]:
        for reason in archive.reasons:
            item.hold(reason)
    return items, open_


def counts_of(db, release):
    """How many records of the project stay outside the release, for each kind."""
    chosen = {}
    for item in release.items.values():
        if item.kind in KINDS and item.action != 'withdrawal' and holds(db, item.kind, item.key):
            chosen[item.kind] = chosen.get(item.kind, 0) + 1
    return {name: db.execute(f'SELECT count(*) FROM {KINDS[kind][0]}').fetchone()[0] - chosen.get(kind, 0) for name, kind in LISTS.items()}


def one_transaction(session, folder=None):
    """A ServerConnection whose steps stay in one transaction until end()."""
    from postgres_writer import ServerConnection

    class Whole(ServerConnection):
        ended = new = False      # new: the tables of the collection came in this transaction

        def commit(self):
            if self.ended:
                super().commit()

        def end(self):
            self.ended = True
            self.commit()

        def rollback(self):
            if self.new and self.in_transaction:
                self.in_transaction = False
                self.session.rollback()
            else:
                super().rollback()

    db = Whole(session, folder)
    db.always = True
    return db


def empty_collection(target, session, generation):
    """Make the empty tables of a new collection in the transaction of the caller. A reader sees it after the commit only."""
    from collection_load import empty_layer
    empty_layer(target, session, generation)
    session.generation = generation
    session.run('SELECT set_config(%s, %s, true)', ['engineering_skills.generation', str(generation)])
    db = one_transaction(session)
    db.new, db.in_transaction, db.revision, db.known = True, True, f'{generation}.1', f'{generation}.0'
    session.run('SELECT set_config(%s, %s, true)', ['engineering_skills.revision', db.revision])
    return db


def reply_of(target, release, audience, *, status, base, token, exists, **more):
    from harness.flags import flags
    held = release.held_items
    missing = release.missing() + [dict(field='recipient check', id=row['profile'], affects='the check that this reader gets the release') for row in audience['profiles']
                                   if row['result'] in ('UNKNOWN', 'UNDETERMINED')]
    dated = [dict(id=item.member, valid_from=item.content.get('valid_from'), valid_until=item.content.get('valid_until')) for item in release.items.values()
             if item.kind in ('fact', 'rule') and item.content and item.action != 'derived']
    result = 'FAIL' if held or more.get('held_by') or any(row['result'] == 'FAIL' for row in audience['profiles']) else 'PASS'
    return dict(dict(status=status, saved=False, kb=target.kb, collection=target.collection, collection_state='existing' if exists else 'new', base_revision=base,
                     revision=None, release=token, publication_id=None, held_by=[], members=[release.row(item) for item in release.items.values()],
                     prerequisites=release.prerequisites, sets=release.sets, target_changes=[], private_text=release.private, audience=audience,
                     flags=flags(result, missing, dated)), **more)


def publish(target, args, operation):
    """Show one release, or write exactly the approved one. operation is None for a preview."""
    from collection_load import Settled, active_copy, last_generation, operation_rows, prepare, present, server_identity, session_of, session_state, staged_copy
    from postgres_writer import ServerConnection
    selection, token = read_selection(args.file), read_token(args.release)
    if operation is not None:
        operation.look_for_open()
    with session_of(target) as session, project_records(target, session.profile) as source:
        row = active_copy(session) if present(session, 'kb_collection') else None
        if row is None:
            if present(session, 'kb_copy') and staged_copy(session):
                raise fault('writer', f'the server holds a staged copy of the collection {target.collection}: end its change of the writer first')
            if selection['publication'] or any(selection['withdraw'].values()):
                raise fault('absent', f'the server holds no active collection {target.collection}, so the selection has nothing to withdraw')

        def plan(db):
            readers = Audience(target, args, session, row is not None)
            try:
                release = Release(source, db, selection, project=target.project, unseen=readers.unseen, library=library[0])
                release.prerequisites[:0] = library[1]
                base = session.one('SELECT revision FROM kb_state') if row is not None else None
                return release, readers, base, token_of(release, base, [target.collection, row is not None, readers.settings()])
            finally:
                readers.close()

        if row is not None:
            session.enter(row['schema_name'])
        library = library_items(target, selection['library'], None if row is None else session)
        if operation is None:
            if row is None:
                release, readers, base, present_token = plan(None)
            else:
                with session_state(session):
                    release, readers, base, present_token = plan(ServerConnection(session))
            held = bool(release.held_items or readers.reasons)
            return dict(reply_of(target, release, readers.reply(), status='held' if held else 'planned', base=base, token=present_token, exists=row is not None,
                                 held_by=readers.reasons), not_selected=counts_of(source, release))
        if token is None:
            raise fault('release', 'publish --save needs --release: run the command without --save, read the release, and give the value of its key release')
        # The write
        if row is None:
            prepare(session)
            session.begin()
            if active_copy(session) is not None:
                session.rollback()
                return publish(target, args, operation)
            operation.session = session
            operation.identity = server_identity(session)
            db = empty_collection(target, session, last_generation(session) + 1)
            operation.begin()
        else:
            session.generation = row['generation']
            db = one_transaction(session)
            operation.prepare(db)
            db.operation = operation
            db.start()
        db.operation = operation
        try:
            earlier = published(session) and session.run('SELECT publication_id FROM kb_publication WHERE release_sha256=%s', [sha(token)])
            if earlier:
                operation.ident = earlier[0]['publication_id']
                raise Settled(operation_rows(session, operation.ident))
            release, readers, base, present_token = plan(None if row is None else db)
            shown = lambda status, audience=None, **more: dict(reply_of(target, release, audience or readers.reply(), status=status, base=base, token=present_token,
                                                                        exists=row is not None, held_by=readers.reasons, **more), not_selected=counts_of(source, release))
            if present_token.partition('.')[2].split('.')[-2:] != token.split('.')[-2:]:
                db.rollback()
                return shown('changed', target_changes=changed_members(token, release))
            if release.held_items or readers.reasons:
                db.rollback()
                return shown('held')
            checks = [dict(check='prerequisites', result='PASS'), dict(check='private texts', result='PASS')]
            write_release(target, db, release, readers, operation, base, sha(token), checks)
            db.end()
        except BaseException:
            db.rollback()
            raise
        audience = read_again(target, readers, release)
        reply = dict(shown('published', audience, saved=True, publication_id=operation.ident), revision=db.revision)
        try:
            session.run("UPDATE kb_publication SET audience=audience || jsonb_build_object('results', %s::jsonb) WHERE publication_id=%s", [
                text_of([*audience['profiles'], *audience['granted_roles']]), operation.ident])
        except StoreFault as error:
            reply['receipt_error'] = f'the publication is complete, and its receipt gives UNDETERMINED for the check of the readers: {error}'
    return reply


def write_release(target, db, release, readers, operation, base, digest, checks):
    """Write the records, the publication and the rights in the transaction of the caller."""
    import marks
    import ontology
    from collection_load import grant
    from postgres_writer import PUBLICATION_TABLES, form, quoted
    from psycopg import sql
    session = db.session
    db.execute('PRAGMA defer_foreign_keys=ON')
    if not published(session):
        session.run(form(PUBLICATION_TABLES, quoted(session.schema), sql.Literal(session.schema)))
    corrections = ontology._literal_correction_index(db)
    for item in release.items.values():
        try:
            if item.kind not in KINDS or item.action in ('reference', 'derived'):
                continue
            for rows in item.evidence:
                write_evidence(db, rows)
            if item.action == 'withdrawal' and item.content is None:
                remove_record(db, item.kind, item.key)
            else:
                write_record(db, item.kind, item.place, item.content, corrections)
            for version in item.reopened:
                from row_write import write
                write(db, 'kb_inference_rule', changes={'valid_until': None}, where='rule_id=? AND version=?', params=(item.key[0], version))
        except (sqlite3.IntegrityError, sqlite3.DataError):
            db.rollback()
            raise fault('server', f'the destination refused the record {item.member}. The command wrote nothing') from None
    if any(item.kind == 'meaning' and item.action in ('addition', 'revision') for item in release.items.values()):
        marks.apply(db)
    try:
        db.execute('PRAGMA foreign_key_check')
    except sqlite3.IntegrityError:
        raise fault('server', 'the destination refused the release: a record names another record that the collection does not hold. The command wrote nothing') from None
    # The digest names the record that the collection now holds, so a later write shows.
    session.run('INSERT INTO kb_publication(publication_id,publisher,audience,base_revision,revision,release_sha256,checks,replaces) '
                'VALUES(%s,%s,%s::jsonb,%s,%s,%s,%s::jsonb,%s)', [operation.ident, session.profile['name'], text_of(dict(
                    profiles=readers.known, granted=len(readers.new), other_readers=readers.present['other_readers'])), base, db.revision, digest, text_of(checks),
                    release.selection['publication']])
    for number, item in enumerate(release.items.values(), 1):
        written = compared(item.kind, record_of(db, item.kind, item.place)) if item.kind in KINDS and item.action != 'derived' else item.content
        session.run('INSERT INTO kb_publication_member(publication_id,position,member,kind,record_key,action,sha256,closed,before,content) '
                    'VALUES(%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb,%s::jsonb,%s)', [
                        operation.ident, number, item.member, item.kind, text_of(list(item.place)), item.action, None if written is None else sha(written),
                        text_of(item.closed), None if item.before is None else text_of(item.before), item.archive])
    if readers.new:
        grant(session, readers.new)


def read_again(target, readers, release):
    """Read the written release with each profile of the audience."""
    readers.hidden = {}
    readers.open = recipients(target, readers.known)
    readers.new = []
    try:
        readers.unseen([(item.kind, item.place) for item in release.items.values() if item.kind in KINDS and item.action != 'derived' and not (
            item.action == 'withdrawal' and item.content is None)])
        return readers.reply()
    finally:
        readers.close()


def settled(target, reply):
    """The reply for a release that the server holds already."""
    return dict(status='published', saved=True, settled=True, kb=target.kb, collection=target.collection, publication_id=reply['operation_id'],
                revision=reply['revision'], changes=reply['changes'])


# Read a publication

def recipient_check(audience):
    """The result of the reading with each reader after the write. A reader without a result gives UNDETERMINED."""
    words = [row['result'] for row in audience.get('results', ())] + ['UNDETERMINED'] * bool(audience.get('other_readers'))
    return dict(check='recipient', result=next((word for word in ('FAIL', 'UNKNOWN', 'UNDETERMINED', 'PASS') if word in words), 'UNDETERMINED'))


def activations_file(project):
    from project_catalog import project_binding
    return project_binding(Path(project)).with_name('activations.json')


def activations(project):
    """The activated members of a project: a list of {identity, collection, publication_id, member, sha256}."""
    path = activations_file(project)
    try:
        text = path.read_text(encoding='utf-8')
    except (FileNotFoundError, NotADirectoryError):
        return []
    data = json.loads(text)
    if path.is_symlink() or not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('active'), list) or not all(
            isinstance(row, dict) for row in data['active']):
        raise ValueError('project activations.json must hold the version 1 and the list active, in a regular file')
    return data['active']


def active_rules(project, collection, identity=None):
    """{member: set of digests} of the rules that a project activated for one collection. Another known server gives no activation.

    An unreadable activations.json activates nothing: the other records of the collection stay readable, and received names the cause."""
    found = {}
    try:
        rows = activations(project)
    except (ValueError, OSError):
        return found
    for row in rows:
        if row.get('collection') == collection and not (identity and row.get('identity') and row['identity'] != identity):
            found.setdefault(row.get('member'), set()).add(row.get('sha256'))
    return found


def unused_rules(rows, active):
    """{(rule ID, version): (closed versions, record)} of the published rules that no activation names, the withdrawn ones too. rows: as for withhold."""
    return {key: (closed, record) for key, closed, record in rows if record is not None and sha(rule_text(record)) not in active.get(member_of('rule', key), ())}


CANDIDATES = "SELECT record_key,closed,publication_id FROM kb_publication_member WHERE kind='rule' AND action='addition' ORDER BY member"


def changed_rules(rows, active, held):
    """The changes that take the rules without an activation out of the data of one reader: (withheld [rule ID, version, kind], keys without a row,
    {key: new end}).

    rows: [(rule ID, version), closed versions, record] of the published rules, record None for an absent rule. held: {rule ID: {version: (valid_from,
    valid_until, status)}} of these rules. An earlier version that an unused one ended gets the start of the first later version that the project uses,
    or no end. An earlier version whose own end date is after this start gets the start too: one version answers at each date, and the collection
    keeps the end date of the source."""
    unused, ends = unused_rules(rows, active), {}
    found = {key: record.get('kind') for key, (_, record) in unused.items() if record.get('status') != 'withdrawn'}
    end_of = lambda rule, version: ends.get((rule, version), held[rule][version][1])
    for (rule, _), (closed, record) in unused.items():
        for other in closed:
            if other in held.get(rule, {}) and record.get('valid_from') is not None and end_of(rule, other) == record['valid_from']:
                ends[rule, other] = min((start for version, (start, *_) in held[rule].items() if version > other and start is not None and (rule, version) not in unused), default=None)
    for rule in sorted({key[0] for key, _, record in rows if record is not None}):
        present = sorted((version, start) for version, (start, _, status) in held.get(rule, {}).items() if status == 'active' and (rule, version) not in found)
        for version, _ in present:
            start, end = min((other for number, other in present if number > version and other is not None), default=None), end_of(rule, version)
            if start is not None and (end is None or end > start):
                ends[rule, version] = start
    return [[*key, kind] for key, kind in sorted(found.items())], sorted(found), {key: end for key, end in ends.items() if key not in found}


def withhold(rows, active, change):
    """changed_rules in the connection of a file. change(sql, values) runs a statement on it. Return the withheld [rule ID, version, kind]."""
    held = {}
    for rule in sorted({key[0] for key, *_ in rows}):
        held[rule] = {version: tuple(row) for version, *row in change('SELECT version,valid_from,valid_until,status FROM kb_inference_rule WHERE rule_id=?', (rule,)).fetchall()}
    found, gone, ends = changed_rules(rows, active, held)
    for key in gone:
        change('DELETE FROM kb_inference_rule WHERE rule_id=? AND version=?', key)
    for (rule, version), end in ends.items():
        change('UPDATE kb_inference_rule SET valid_until=? WHERE rule_id=? AND version=?', (end, rule, version))
    return found


def inactive_in_file(target, path, identity=None):
    """The keys of a reply that name the published rules of an exported file without an activation of the project, or {}."""
    from collection_load import read_receipt
    rows = (read_receipt(path) or {}).get('candidates')
    if not rows:
        return {}
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=store.lock_wait(target.lock_seconds()))) as db:
        unused = unused_rules([(tuple(key), closed, record_of(db, 'rule', tuple(key))) for key, closed in rows], active_rules(target.project, target.collection, identity))
    names = [member_of('rule', key) for key, (_, record) in sorted(unused.items()) if record.get('status') != 'withdrawn']
    return dict(inactive_candidates=names, inactive_candidates_reason='the file holds these published rules, and this project did not activate them. They answer in a '
                'project that uses the file without its receipt, and after switch --to sqlite') if names else {}


def withheld_rules(server):
    """(withheld rules, rows of the changes) for the reader of a server collection (kb/postgres_store.py)."""
    rows = [(tuple(row['record_key']), row['closed'], stored_rule(server, row['record_key'])) for row in server.session.run(CANDIDATES)]
    if not rows:
        return [], []
    held = {}
    for row in server.session.run('SELECT rule_id,version,valid_from,valid_until,status FROM kb_inference_rule WHERE rule_id=ANY(%s)', [sorted({key[0] for key, *_ in rows})]):
        held.setdefault(row['rule_id'], {})[row['version']] = row['valid_from'], row['valid_until'], row['status']
    found, gone, ends = changed_rules(rows, active_rules(server.project, server.collection, server.identity), held)
    return found, [dict(id=rule, number=version, gone=True) for rule, version in gone] + [
        dict(id=rule, number=version, ends=True, valid_until=end) for (rule, version), end in ends.items()]


def withhold_file(db, path, project):
    """Hide the rules without an activation in the connection of an offline copy: a temporary table takes the place of the stored one."""
    receipt = store.receipt_file(Path(path))
    if not receipt.is_file():
        return
    try:
        row, marker = json.loads(receipt.read_text(encoding='utf-8')), store.read_writer(path)
    except (OSError, ValueError):
        return          # the opening of an offline copy names the fault of its receipt
    rows = row.get('candidates') if isinstance(row, dict) else None
    if not rows or marker is None or marker['writer'] != 'postgresql':
        return
    active = active_rules(project, row.get('collection'))
    before = db.execute('PRAGMA query_only').fetchone()[0]
    db.execute('PRAGMA query_only=OFF')
    names = [part[1] for part in db.execute('PRAGMA main.table_info(kb_inference_rule)')]
    db.execute(f"CREATE TEMP TABLE kb_inference_rule AS SELECT {','.join(names)} FROM main.kb_inference_rule")
    found = withhold([(tuple(key), closed, record_of(db, 'rule', tuple(key))) for key, closed in rows], active, db.execute)
    db.execute(f'CREATE TEMP TABLE {INACTIVE}(rule_id TEXT, version INTEGER, kind TEXT)')
    db.executemany(f'INSERT INTO {INACTIVE} VALUES(?,?,?)', found)
    db.commit()
    db.execute(f'PRAGMA query_only={before}')


def withheld(db):
    """[[rule ID, version, kind]] of the published rules that the project did not activate and that this connection leaves out."""
    if hasattr(db, 'open_index'):       # a server collection
        return db.withheld
    if not db.execute("SELECT 1 FROM temp.sqlite_schema WHERE name=?", (INACTIVE,)).fetchone():
        return []
    return [list(row) for row in db.execute(f'SELECT rule_id,version,kind FROM {INACTIVE} ORDER BY 1,2').fetchall()]


@contextmanager
def shared_collection(target):
    with closing(store.connect_collection(target.profile(), target.collection)) as server:
        server.project = target.project
        yield server


def visible_publications(server):
    if not server.published:
        return [], []
    rows = server.session.run('SELECT publication_id,publisher,revision,checks,replaces,published_at::text AS published_at FROM kb_publication')
    rows.sort(key=publication_order)
    # The place of a member in its release is no part of a reply: a gap would show a record that this identity cannot read.
    members = server.session.run('SELECT publication_id,member,kind,record_key,action FROM kb_publication_member')
    members.sort(key=lambda row: (row['publication_id'], list(FIELDS).index(row['kind']) if row['kind'] in FIELDS else len(FIELDS), row['member']))
    return rows, members


def member_state(server, row, active, states):
    if row['kind'] == 'library':
        return 'withdrawn' if row['action'] == 'withdrawal' else 'inactive'
    if row['kind'] != 'rule':
        return 'available'
    key = tuple(row['record_key'])
    if key not in states:
        table = server.session.run('SELECT status FROM kb_inference_rule WHERE rule_id=%s AND version=%s', list(key))
        held = member_of('rule', key) in active and [name for name in server.copy().execute(
            'SELECT 1 FROM kb_inference_rule WHERE rule_id=? AND version=?', key).fetchall()]
        states[key] = 'withdrawn' if table and table[0]['status'] == 'withdrawn' else 'active' if held else 'inactive'
    return states[key]


def received(target, args):
    """The publications that this identity can read. A record without the right to read it changes no list and no count."""
    with shared_collection(target) as server:
        rows, members = visible_publications(server)
        active, states = active_rules(target.project, target.collection, server.identity), {}
        known, publications, receipts = {row['publication_id'] for row in rows}, [], {}
        # The result for each reader names records that another reader cannot see, so only an identity with the right to this column gets it.
        if rows and server.session.run("SELECT has_column_privilege('kb_publication', 'audience', 'SELECT') AS owner")[0]['owner']:
            receipts = {row['publication_id']: row['audience'] for row in server.session.run('SELECT publication_id,audience FROM kb_publication')}
        for row in rows:
            own = [member for member in members if member['publication_id'] == row['publication_id']]
            publications.append(dict(publication_id=row['publication_id'], publisher=row['publisher'], collection=target.collection, revision=row['revision'],
                                     published_at=row['published_at'], replaces=row['replaces'] if row['replaces'] in known else None, members=[
                                         dict(member=member['member'], action=member['action'], state=member_state(server, member, active, states)) for member in own],
                                     checks=row['checks']))
            if row['publication_id'] in receipts:
                audience = receipts[row['publication_id']]
                publications[-1].update(audience=audience, checks=[*row['checks'], recipient_check(audience)])
        archives, libraries = offered_libraries(server.session) if rows else [], []
        if archives:
            from harness import library
            from harness.state import Store
            for publication, member in archives:
                item = dict(member=member, publication_id=publication, state='available')
                if args.save:
                    with published_archive(server.session, publication, member) as path:
                        try:
                            found = library.receive(Store(target.project), str(path), ROOT)
                            item.update(state=found['state'], manifest=found['manifest'], status=found['status'], left_out=found['left_out'], authority=found['authority'])
                        except (ValueError, OSError) as error:
                            item.update(state='refused', reason=str(error))
                libraries.append(item)
        reply = dict(kb=target.kb, collection=target.collection, collection_revision=server.revision, publications=publications, libraries=libraries, saved=args.save)
        try:
            activations(target.project)
        except (ValueError, OSError) as error:
            reply['activations_error'] = str(error)
        return reply


def activate(target, args):
    """Let the rules of one publication answer in this project. The rights of the profile stay as they are."""
    from project_catalog import write_project_file
    with shared_collection(target) as server:
        members = [row for row in visible_publications(server)[1] if row['publication_id'] == args.publication]
        if not members:
            raise fault('absent', f'this identity reads no publication {args.publication} in the collection {target.collection}')
        named = {row['member'] for row in members}
        unknown = [name for name in args.member if name not in named]
        if unknown:
            raise fault('absent', f"the publication {args.publication} shows this identity no member {', '.join(unknown)}")
        rows, refused = [], []
        for row in members:
            if args.member and row['member'] not in args.member:
                continue
            if row['kind'] == 'rule' and row['action'] == 'addition':
                record = stored_rule(server, tuple(row['record_key']))
                if record is None or record.get('status') == 'withdrawn':
                    refused.append(dict(member=row['member'], reason='a later publication withdrew this rule'))
                else:
                    rows.append(dict(identity=server.identity, collection=target.collection, publication_id=args.publication, member=row['member'], sha256=sha(rule_text(record))))
            elif row['kind'] == 'library' and args.member:
                refused.append(dict(member=row['member'], reason='run received --save, then scripts/package.py library stage and eng_sk activate'))
            elif args.member:
                refused.append(dict(member=row['member'], reason='this member needs no activation'))
    new = lambda data: [row for row in rows if row not in data]

    def change():
        data = activations(target.project)
        added = new(data)
        return added, dict(version=1, active=[*data, *added]) if added else None
    added = write_project_file(activations_file(target.project), change)[0] if args.save and rows else new(activations(target.project))
    return dict(status='activated' if args.save else 'planned', saved=args.save, kb=target.kb, collection=target.collection, publication_id=args.publication,
                activated=[row['member'] for row in added], already_active=[row['member'] for row in rows if row not in added], refused=refused)


def stored_rule(server, key):
    """The rule of the server in the form of ontology.load, also when the project did not activate it."""
    import ontology
    if 'kb_rule_exception' not in server.fields:
        raise fault('permission', 'the identity has no right to read the exceptions of the rules')
    import sqlite_forms
    from postgres_store import Rows

    class Stored:
        """The two tables of the server without the changes of a reader."""
        @staticmethod
        def execute(sql, values=()):
            cursor = server.session.send(sqlite_forms.translate(sql)[0], {f'p{place}': value for place, value in enumerate(values, 1)})
            return Rows(cursor.fetchall(), description=[(column.name,) for column in cursor.description])
    return next(iter(ontology.rule_records(Stored, 'WHERE rule_id=? AND version=?', tuple(key))), None)


# Refresh of a local variant

def three_supports(original, shared, local):
    """The joined statements of a fact, or None when both sides changed one statement in different ways."""
    sides = [{support_key(row): row for row in supports_of(record)} if record else {} for record in (original, shared, local)]
    result = []
    for key in dict.fromkeys([*sides[2], *sides[1]]):
        first, there, here = (side.get(key) for side in sides)
        if there == here or there == first:
            chosen = here
        elif here == first:
            chosen = there
        else:
            return None
        if chosen is not None:
            result.append(chosen)
    return with_supports(shared, result) if result else None


def key_rows(db, kind):
    table, keys, _ = KINDS[kind]
    more = " WHERE origin='asserted'" if kind == 'fact' else " WHERE kind<>'owl2rl'" if kind == 'rule' else ''
    return [tuple(row) for row in db.execute(f"SELECT {','.join(keys)} FROM {table}{more} ORDER BY {','.join(keys)}").fetchall()]


def affected_decisions(project, members):
    """The stored decisions of the project whose evidence names one of the members."""
    from harness.state import Store
    try:
        events = Store(project).snapshot().get('decision_events') or {}
    except (ValueError, OSError) as error:
        return [dict(decision=None, reason=f'the state of the project is unreadable: {error}')]
    names = {}
    for member in members:
        kind, key = key_of(member)
        names.setdefault(key[0], []).append(member)
        names.setdefault(member, []).append(member)

    def texts(value):
        if isinstance(value, dict):
            for part in value.values():
                yield from texts(part)
        elif isinstance(value, list):
            for part in value:
                yield from texts(part)
        elif isinstance(value, str):
            yield value
    found = []
    for ident, event in sorted(events.items()):
        used = sorted({member for text in texts(event) for member in names.get(text, ())})
        if used:
            found.append(dict(decision=ident, members=used))
    return found


def refresh(target, args):
    """Compare each shared record with its original and with the local record, and apply the changes that meet no local change."""
    import ontology
    path = target.file()
    store.require_writer(path)
    with shared_collection(target) as server:
        shared, fixed = server.copy(), args.shared_revision
        if fixed is not None and fixed != server.revision:
            return refresh_reply(target, 'changed', server.revision, None, asked=fixed)
        if args.save:
            local = ontology.open_db(path, 'load')
        else:
            local = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=store.lock_wait(target.lock_seconds()))
        with closing(local) as db:
            if args.save:
                ontology.create(db)
                ontology.public_only(db)
                db.commit()
                db.execute('BEGIN IMMEDIATE')
                db.execute(BASE)
                db.execute('PRAGMA defer_foreign_keys=ON')
            elif not ontology.has_layer(db):
                raise fault('schema', f'{path.name} holds no ontology layer: refresh --save makes it')
            else:
                db.execute('BEGIN')
            try:
                reply = compare_sides(target, server, shared, db, args.save)
                if args.save:
                    db.commit()
            except BaseException:
                db.rollback()
                raise
    if args.save:
        ontology.keep_file_check(path)
        reply.update(status='refreshed', saved=True)
    return reply


def refresh_reply(target, status, revision, base, *, asked=None, **more):
    return dict(dict(status=status, saved=False, kb=target.kb, collection=target.collection, base_revision=base, shared_revision=revision, applied=[], kept_local=[],
                     competing=[], contradictions=[], not_visible=[], inactive_candidates=[], held=[], affected_decisions=[]), **({'asked_revision': asked} if asked else {}), **more)


def compare_sides(target, server, shared, db, save):
    import ontology
    from row_write import write
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    rows = {row[0]: (row[1], json.loads(row[2])) for row in db.execute(f'SELECT member,identity,record FROM {BASE_TABLE} WHERE collection_id=?', (target.collection,))
            } if BASE_TABLE in tables else {}
    base = db.execute(f"SELECT revision FROM {BASE_TABLE} WHERE collection_id=? AND member=''", (target.collection,)).fetchone() if BASE_TABLE in tables else None
    known = rows.pop('', (None, None))[0]
    if known and server.identity and known != server.identity:
        raise fault('identity', 'the original records of this file come from another server with this collection: the command wrote nothing')
    inactive = [member_of('rule', row[:2]) for row in withheld(shared)]
    applied, kept, competing, contradictions, held, originals, seen, dropped = [], [], [], [], [], {}, set(), []
    changes = []        # (kind, place, record or None)
    for kind in KINDS:
        for key in key_rows(shared, kind):
            member, there = member_of(kind, key), record_of(shared, kind, key)
            seen.add(member)
            original = rows.get(member, (None, None))[1]
            place = place_of(db, kind, key, there)
            here = record_of(db, kind, place)
            if kind == 'passage' and here is not None:      # a publication can leave these texts out
                there = {**{name: here[name] for name in ('summary', 'statement_id') if name in here}, **there}
            if here is not None and same(kind, here, there):
                if not (original and same(kind, original, there)):
                    originals[member] = there
                continue
            if original is not None and same(kind, original, there):
                kept.append(member)
                continue
            if here is None and original is None or here is not None and original is not None and same(kind, here, original):
                result = there
            else:
                result = three_supports(original, there, here) if kind == 'fact' and here is not None else None
                if result is not None and same(kind, result, here):
                    originals[member] = there
                    kept.append(member)
                    continue
                if result is None:
                    competing.append(dict(member=member, original=original, shared=there, local=here, **({} if original else {'original_state': 'unknown'})))
                    continue
            changes.append((kind, place, result, member, there))
    arriving = {(kind, tuple(place)) for kind, place, *_ in changes}
    held_by = lambda kind, key: (kind, tuple(key)) in arriving or holds(db, kind, key)
    while True:         # a held record can hold another one
        refused = []
        for change in changes:
            kind, place, record = change[:3]
            needs = [('passage', (passage,)) for passage in passages_of(kind, record) if kind != 'passage']
            needs += {'meaning': lambda: [('entity', (record['entity_id'],)), ('domain', (record['domain_id'],))],
                      'entity': lambda: [('entity', (record['replaced_by'],))] if record.get('replaced_by') else [],
                      'domain': lambda: [('domain', (record['parent_domain_id'],))] if record.get('parent_domain_id') else []}.get(kind, lambda: [])()
            absent = [member_of(*need) for need in needs if not held_by(*need)]
            if absent:
                refused.append((change, absent))
        if not refused:
            break
        for change, absent in refused:
            changes.remove(change)
            arriving.discard((change[0], tuple(change[1])))
            held.append(dict(member=change[3], reason='this identity reads no ' + ', '.join(absent) + ' in the collection'))
    for kind, place, record, member, there in changes:
        applied.append(member)
        originals[member] = there
        if kind == 'fact':
            for ident, in db.execute('SELECT fact_id FROM kb_fact WHERE subject=? AND predicate=? AND fact_id<>? ORDER BY fact_id', (*record['triple'][:2], place[0])).fetchall():
                contradictions += [name for name in (member_of('fact', (ident,)), member) if name not in contradictions]
        if save:
            if kind in ('passage', 'statement'):
                rows_of = evidence_of(shared, section=record['section_id'])
                rows_of = {name: value for name, value in rows_of.items() if name != 'src_source_passage'}
                write_evidence(db, rows_of)
            write_record(db, kind, place, record)
    not_visible = sorted(member for member in rows if member not in seen and member not in inactive)
    if save:
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise fault('schema', 'a shared record names a record that the collection does not hold: the command wrote nothing')
        if any(change[0] == 'meaning' for change in changes):
            import marks
            marks.apply(db)
        for member, record in {**originals, '': {}}.items():
            write(db, BASE_TABLE, [target.collection, server.identity, server.revision, member, text_of(record)], columns=['collection_id', 'identity', 'revision', 'member', 'record'],
                  conflict='REPLACE')
    touched = [*applied, *(row['member'] for row in competing), *not_visible]
    note = ontology.reasoning.run_note(db) if save and any(change[0] in ('fact', 'rule') for change in changes) else {}
    return refresh_reply(target, 'planned', server.revision, base[0] if base else None, applied=applied, kept_local=kept, competing=competing, contradictions=contradictions,
                         not_visible=not_visible, inactive_candidates=inactive, held=held, affected_decisions=affected_decisions(target.project, touched) if touched else [], **(note or {}))


# The command

def command_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--kb', required=True, metavar='ALIAS')
    common.add_argument('--profile', help='name of a profile in the user file engineering-skills/postgresql.json; default: the profile of the route')
    common.add_argument('--collection', help='ID of the shared collection; default: the ID of the route, else the alias')
    common.add_argument('--config', type=Path, help='JSON object mapping KB aliases to database files, as for kb/resources.py mcp')
    common.add_argument('--data-root', type=Path, help='checkout with the canonical kb/ databases')
    common.add_argument('--save', action='store_true', help='write; without it the command writes nothing')
    commands = parser.add_subparsers(dest='action', required=True)
    one = commands.add_parser('publish', help='show or write one release', parents=[common])
    one.add_argument('file', type=Path, metavar='SELECTION.json')
    one.add_argument('--audience', action='append', default=[], metavar='PROFILE', help='profile of the user file whose role reads the collection; repeatable')
    one.add_argument('--grant', action='append', default=[], metavar='ROLE', help='role without a profile that reads the collection; repeatable')
    one.add_argument('--release', metavar='TOKEN', help='value of release in the reply of the preview, or a file with this reply')
    one.add_argument('--operation-id', metavar='ID', help='ID of the publication; the same ID repeats a write without an answer')
    commands.add_parser('received', help='list the publications of the collection', parents=[common])
    one = commands.add_parser('activate', help='let the rules of a publication answer in this project', parents=[common])
    one.add_argument('--publication', required=True, metavar='ID')
    one.add_argument('--member', action='append', default=[], metavar='MEMBER', help='one member, for example rule:ID:2; default: each rule of the publication')
    one = commands.add_parser('refresh', help='compare a local variant with the shared collection', parents=[common])
    one.add_argument('--shared-revision', metavar='REVISION', help='compare with this revision only')
    return parser


def run(args):
    """(reply, exit code) of one command."""
    import collection_load
    if args.kb and args.action == 'publish' and args.save and args.release is None:
        raise fault('release', 'publish --save needs --release: run the command without --save, read the release, and give the value of its key release')
    target = collection_load.Target(args)
    if args.action == 'publish':
        if args.save:
            collection_load.WRITES['publish'] = publish
            reply = collection_load.written(target, args)
            reply = settled(target, reply) if reply.get('settled') else reply
        else:
            reply = publish(target, args, None)
        return reply, int(reply['status'] in ('held', 'changed'))
    if args.action == 'refresh':
        reply = refresh(target, args)
        return reply, int(reply['status'] == 'changed' or bool(reply['competing'] or reply['held']))
    reply = {'received': received, 'activate': activate}[args.action](target, args)
    return reply, int(bool(reply.get('refused')) or any(row['state'] == 'refused' for row in reply.get('libraries', ())))


def main(argv=None):
    from collection_load import answer
    return answer(run, command_parser().parse_args(argv))


if __name__ == '__main__':
    sys.exit(main())
