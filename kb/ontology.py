"""Ontology layer: passages, entities, meanings, lexical forms, facts, rules, reasoning and export.

Commands (JSON output):
  init                       create the ontology tables and migrate the statement layer
  load FILE                  import ontology records from a JSON file
  load-owl2rl [--valid-from DATE]  import the OWL 2 RL rules (needs the passages of kb/owl2rl.py)
  reason [--as-of DATE]      recompute the derived facts to a fixed point
  explain FACT_ID            derivation trace of one fact
  query SQL                  run one read-only SELECT
  cq FILE                    run the competency-question queries of a SQL file
  withdraw FILE              remove form attachments, occurrences, decisions or candidates, with a reason
  term-digest TEXT           SHA-256 of the normalized text, for an excluded form
  closure                    closure check: open occurrences, untriaged candidates, entities, pointer entries, terms
  coverage                   documents without recognition or term run, cited passages without summary
  structure [--declaration P] classes without superclass, entities without relation, properties without domain or
                             range, canonical forms shared in one domain, open superseded rules, rule filter
                             warnings, stale OWL 2 RL rules, violations
  compare-editions OLD NEW   passage and record changes between two editions
  export-owl FILE            write the entities and facts as Turtle
  check-owl FILE             OWL 2 RL consistency check of a Turtle file (needs owlrl)
  seal RELEASE REVIEW        record the digest of the ontology tables under a review receipt
  verify                     compare the ontology tables with the last sealed release
  owl2rl-seed                print the statement-layer seed records that load-owl2rl needs
"""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

from relational import identity, insert
import reasoning
from resource_store import ONTOLOGY_TABLES, canonical, public_only

ROOT = Path(__file__).resolve().parent
NAMESPACES = {
    'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
    'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
    'owl': 'http://www.w3.org/2002/07/owl#',
    'xsd': 'http://www.w3.org/2001/XMLSchema#',
    'skos': 'http://www.w3.org/2004/02/skos/core#',
    'kb': 'urn:engineering-skills:kb:',
}
BUILTIN = ('rdf', 'rdfs', 'owl', 'xsd')
GENERAL = 'general'
KIND_CLASS = {'class': 'owl:Class', 'individual': 'owl:NamedIndividual', 'object_property': 'owl:ObjectProperty',
              'datatype_property': 'owl:DatatypeProperty', 'annotation_property': 'owl:AnnotationProperty',
              'datatype': 'rdfs:Datatype', 'concept': 'skos:Concept'}


def normalize(text):
    return ' '.join(text.casefold().split())


def form_id(written, language):
    return identity('form', written, language)


def has_layer(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name='inference_rule'").fetchone() is not None


VIEW_NAME = re.compile(r'CREATE VIEW IF NOT EXISTS (\w+)')
OLD_FACT_KEY = 'UNIQUE(subject,predicate,object,object_kind),'


def _columns(db, table):
    return [r[1] for r in db.execute(f'PRAGMA table_info({table})')]


def upgrade(db):
    """Bring an existing ontology layer to the current schema. Each step runs once.

    1. meaning.definition_status (default 'defined').
    2. fact identity with datatype and language: the table is rebuilt with the new unique key, and the ID of
       each fact with a datatype or a language is recomputed in fact, fact_trace and fact_premise.
    3. Every view of ontology.sql is created again.
    """
    script = (ROOT / 'ontology.sql').read_text()
    if not has_layer(db):
        return
    for name in VIEW_NAME.findall(script):
        db.execute(f'DROP VIEW IF EXISTS {name}')
    if 'definition_status' not in _columns(db, 'meaning'):
        db.execute("ALTER TABLE meaning ADD COLUMN definition_status TEXT NOT NULL DEFAULT 'defined' "
                   "CHECK(definition_status IN ('defined','pointer'))")
    sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='fact'").fetchone()[0]
    if OLD_FACT_KEY in sql.replace(' ', ''):
        table = script[script.index('CREATE TABLE IF NOT EXISTS fact('):]
        table = table[:table.index(';')].replace('CREATE TABLE IF NOT EXISTS fact(', 'CREATE TABLE fact_upgrade(')
        db.commit()
        db.execute('PRAGMA foreign_keys=OFF')
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute(table)
                db.execute('INSERT INTO fact_upgrade SELECT * FROM fact')
                db.execute('DROP TABLE fact')
                db.execute('ALTER TABLE fact_upgrade RENAME TO fact')
                reasoning.register(db)
                changed = db.execute('SELECT fact_id,subject,predicate,object,object_kind,datatype,language FROM fact '
                                     'WHERE datatype IS NOT NULL OR language IS NOT NULL').fetchall()
                for old, s, p, o, kind, datatype, language in changed:
                    new = reasoning.fact_id(s, p, o, kind, datatype, language)
                    for table_name, column in (('fact', 'fact_id'), ('fact_trace', 'fact_id'), ('fact_premise', 'fact_id'),
                                               ('fact_premise', 'premise_fact_id')):
                        db.execute(f'UPDATE {table_name} SET {column}=? WHERE {column}=?', (new, old))
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('fact upgrade breaks a foreign key')
        finally:
            db.execute('PRAGMA foreign_keys=ON')


def create(db):
    upgrade(db)
    db.executescript((ROOT / 'ontology.sql').read_text())
    with db:
        for prefix, iri in NAMESPACES.items():
            insert(db, 'namespace', (prefix, iri))
        insert(db, 'domain', (GENERAL, 'General', None, None))


def _form_type(label, used_canonical):
    if re.fullmatch(r'[A-Z0-9][A-Z0-9&/-]{0,9}', label) and any(c.isalpha() for c in label):
        return 'abbreviation'
    return 'synonym' if used_canonical else 'canonical'


def migrate(db):
    """Copy the statement layer into the ontology layer. Repeated runs insert nothing."""
    create(db)
    before = counts(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        sections = {}
        for statement_id, section_id, locator, text in db.execute(
                'SELECT t.statement_id,t.section_id,s.locator,t.statement_text FROM source_statement t '
                'JOIN document_section s USING(section_id) ORDER BY t.section_id,t.statement_id').fetchall():
            ordinal = sections.setdefault(section_id, [])
            insert(db, 'source_passage', ('psg:' + statement_id, section_id, statement_id, len(ordinal), locator, text, None))
            ordinal.append(statement_id)
        for subject_id, name, parent in db.execute('SELECT subject_id,name,parent_subject_id FROM subject ORDER BY subject_id').fetchall():
            insert(db, 'domain', (subject_id, name, parent, subject_id))
        defined = db.execute("""SELECT DISTINCT t.statement_id,t.statement_text,
              (SELECT min(subject_id) FROM statement_subject x WHERE x.statement_id=t.statement_id)
            FROM term_alias a JOIN source_statement t USING(statement_id) ORDER BY t.statement_id""").fetchall()
        for statement_id, text, subject_id in defined:
            entity = 'kb:' + statement_id
            insert(db, 'entity', (entity, None, 'concept', 'active', None, None, None))
            insert(db, 'meaning', ('mng:' + statement_id, entity, subject_id or GENERAL, text, 'textual', 'domain_passage',
                                   'psg:' + statement_id, None, None, None, None, None, None, 'defined'))
            canonical_languages = set()
            for label, language in db.execute('SELECT label,language FROM term_alias WHERE statement_id=? ORDER BY language,rowid',
                                              (statement_id,)).fetchall():
                fid = form_id(label, language)
                insert(db, 'lexical_form', (fid, label, language, normalize(label)))
                kind = _form_type(label, language in canonical_languages)
                if kind == 'canonical':
                    canonical_languages.add(language)
                insert(db, 'meaning_form', ('mng:' + statement_id, fid, kind, 'psg:' + statement_id))
        for rule_id, version, conclusion, cited in db.execute(
                'SELECT rule_id,version,conclusion_predicate,cited_statement_id FROM rule_version ORDER BY rule_id,version').fetchall():
            premises = [p for p, in db.execute('SELECT predicate FROM rule_premise WHERE rule_id=? AND version=? ORDER BY position',
                                               (rule_id, version))]
            insert(db, 'inference_rule', (rule_id, version, 'case', 0, 0, 'All premises pass: ' + ', '.join(premises) + '.',
                                          'Conclude ' + conclusion + '.', conclusion, None, None, 'psg:' + cited, 'active', None, None))
    after = counts(db)
    return dict(inserted={k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)}, counts=after)


# Table: (key columns, columns that load can set when they are null).
FILLABLE = {'source_passage': (('passage_id',), ('summary', 'span_sha256')),
            'entity_occurrence': (('occurrence_id',), ('meaning_id',)),
            'meaning': (('meaning_id',), ('valid_until',)),
            'entity': (('entity_id',), ('replaced_by', 'valid_until')),
            'fact': (('fact_id',), ('valid_until',)),
            'inference_rule': (('rule_id', 'version'), ('valid_until',))}


def insert_or_fill(db, table, values):
    """Insert a row. For an existing key, set the fillable columns that are null; refuse any other change.

    Fillable columns: source_passage.summary and span_sha256, entity_occurrence.meaning_id, meaning.valid_until,
    entity.replaced_by and valid_until, fact.valid_until, inference_rule.valid_until. An entity status can change
    from 'active' to 'deprecated' only.
    """
    keys, fillable = FILLABLE[table]
    columns = _columns(db, table)
    key_values = [values[columns.index(k)] for k in keys]
    where = ' AND '.join(f'{k}=?' for k in keys)
    stored = db.execute(f'SELECT * FROM {table} WHERE {where}', key_values).fetchone()
    if stored is None:
        insert(db, table, values)
        return
    for column, old, new in zip(columns, stored, values):
        if old == new or new is None:
            continue
        if (column in fillable and old is None) or (table == 'entity' and column == 'status'
                                                    and (old, new) == ('active', 'deprecated')):
            db.execute(f'UPDATE {table} SET {column}=? WHERE {where}', [new] + key_values)
        else:
            raise ValueError(f'{table} {"/".join(map(str, key_values))}: column {column} holds a different value; '
                             'add a new record')


def term_digest(text):
    """SHA-256 of the normalized text (case folded, white space collapsed). Key of an excluded form."""
    return hashlib.sha256(normalize(text).encode()).hexdigest()


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ONTOLOGY_TABLES
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (t,)).fetchone()}


def load_rules(db, rules):
    """Insert rule records. A version with valid_from closes each earlier open version of the same rule
    (valid_until = that date). Without valid_from, `structure` lists the earlier open versions."""
    for rule in rules:
        r = reasoning.rule_record(rule)
        if r.get('body_sql') is not None:
            reasoning.validate(db, r['body_sql'])
            reasoning.check_negation(r['body_sql'], [e['negated_predicate'] for e in r.get('exceptions', [])])
        insert_or_fill(db, 'inference_rule', (r['rule_id'], r['version'], r['kind'], r.get('stratum', 0),
                                              r.get('priority', 0), r['condition'], r['action'], r.get('head_predicate'),
                                              r.get('body_pattern'), r.get('body_sql'), r['passage_id'],
                                              r.get('status', 'active'), r.get('valid_from'), r.get('valid_until')))
        if r.get('valid_from'):
            db.execute('UPDATE inference_rule SET valid_until=? WHERE rule_id=? AND version<? AND valid_until IS NULL',
                       (r['valid_from'], r['rule_id'], r['version']))
        for i, e in enumerate(r.get('exceptions', [])):
            insert(db, 'rule_exception', (r['rule_id'], r['version'], i, e['negated_predicate'], e['description'],
                                          e.get('passage_id')))


def load(db, data):
    """Import ontology records. Identical rows are skipped; a changed row with an existing key fails."""
    create(db)
    before = counts(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        for prefix, iri in data.get('namespaces', {}).items():
            insert(db, 'namespace', (prefix, iri))
        for p in data.get('passages', []):
            insert_or_fill(db, 'source_passage', (p['passage_id'], p['section_id'], p.get('statement_id'), p.get('ordinal', 0),
                                          p['locator'], p.get('summary'), p.get('span_sha256')))
        for d in data.get('domains', []):
            insert(db, 'domain', (d['domain_id'], d['label'], d.get('parent_domain_id'), d.get('subject_id')))
        for e in data.get('entities', []):
            insert_or_fill(db, 'entity', (e['entity_id'], e.get('iri'), e['kind'], e.get('status', 'active'), e.get('replaced_by'),
                                  e.get('valid_from'), e.get('valid_until')))
        for m in data.get('meanings', []):
            insert_or_fill(db, 'meaning', (m['meaning_id'], m['entity_id'], m['domain_id'], m['definition'],
                                   m.get('definition_kind', 'textual'), m['authority'], m.get('passage_id'),
                                   m.get('reference_title'), m.get('reference_uri'), m.get('reference_edition'),
                                   m.get('reference_locator'), m.get('valid_from'), m.get('valid_until'),
                                   m.get('definition_status', 'defined')))
        for f in data.get('forms', []):
            fid = form_id(f['written_form'], f['language'])
            insert(db, 'lexical_form', (fid, f['written_form'], f['language'], normalize(f['written_form'])))
            insert(db, 'meaning_form', (f['meaning_id'], fid, f['form_type'], f.get('passage_id')))
        for o in data.get('occurrences', []):
            fid = form_id(o['written_form'], o['language'])
            insert(db, 'lexical_form', (fid, o['written_form'], o['language'], normalize(o['written_form'])))
            oid = o.get('occurrence_id') or identity('occ', o['passage_id'], fid, o.get('start_offset'))
            insert_or_fill(db, 'entity_occurrence', (oid, o['passage_id'], fid, o.get('meaning_id'), o.get('start_offset'),
                                             o.get('end_offset'), o['method']))
        for f in data.get('facts', []):
            s, p, o = f['triple']
            kind = f.get('object_kind', 'entity')
            insert_or_fill(db, 'fact', (reasoning.fact_id(s, p, o, kind, f.get('datatype'), f.get('language')), s, p, o, kind,
                                f.get('datatype'), f.get('language'),
                                'asserted', f['passage_id'], None, f.get('valid_from'), f.get('valid_until')))
        load_rules(db, data.get('rules', []))
        for d in data.get('decisions', []):
            fid = form_id(d['written_form'], d['language'])
            insert(db, 'lexical_form', (fid, d['written_form'], d['language'], normalize(d['written_form'])))
            insert(db, 'form_decision', (fid, d['decision'], d['reason']))
        for w in data.get('edition_watch', []):
            insert(db, 'edition_watch', (w['document_id'], w['announcement_uri'], w['method'], w.get('last_checked'),
                                         w.get('last_seen_edition_id')))
        load_exclusions(db, data.get('exclusions', []))
        excluded = {r[0] for r in db.execute('SELECT term_sha256 FROM excluded_form')}
        for c in data.get('candidates', []):
            text = normalize(c.get('term') or c['normalized'])
            if hashlib.sha256(text.encode()).hexdigest() in excluded:
                continue
            db.execute('INSERT OR REPLACE INTO term_candidate VALUES (?,?,?,?,?,?,?)',
                       (c['document_id'], text, c.get('language', 'en'), c.get('method', 'statistical'),
                        c.get('count', c.get('occurrences', 1)), c.get('passage_id'), c.get('noise')))
    after = counts(db)
    return dict(inserted={k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)})


def load_exclusions(db, items):
    """Record excluded forms by digest and remove the candidates with that digest.

    An item gives term_sha256 (see term-digest) or written_form; only the digest is stored. A lexical form with
    the same normalized text must be withdrawn first (`withdraw` with "protected": true).
    """
    for x in items:
        digest = x.get('term_sha256') or term_digest(x['written_form'])
        for norm, in db.execute('SELECT DISTINCT normalized FROM lexical_form').fetchall():
            if hashlib.sha256(norm.encode()).hexdigest() == digest:
                raise ValueError(f'excluded form {digest[:12]} is a lexical form; withdraw it first')
        insert(db, 'excluded_form', (digest, x['decision'], x['reason']))
        for norm, in db.execute('SELECT DISTINCT normalized FROM term_candidate').fetchall():
            if hashlib.sha256(norm.encode()).hexdigest() == digest:
                db.execute('DELETE FROM term_candidate WHERE normalized=?', (norm,))


def _withdraw_row(db, table, where, params, reason, today, mask):
    columns = _columns(db, table)
    rows = db.execute(f'SELECT * FROM {table} WHERE {where}', params).fetchall()
    for row in rows:
        record = dict(zip(columns, row))
        for column in ('written_form', 'normalized'):
            if mask and column in record:
                record[column] = 'sha256:' + term_digest(record[column])
        text = json.dumps(record, sort_keys=True, ensure_ascii=False)
        insert(db, 'record_withdrawal', (identity('wd', table, text, today), table, text, reason, today))
    db.execute(f'DELETE FROM {table} WHERE {where}', params)
    return len(rows)


def withdraw(db, data):
    """Remove rows of curated tables before a release, and keep each removed row in record_withdrawal.

    data: reason (required), optional date (default today), and the lists
      forms: meaning_id, written_form, language, optional form_type; removes the attachment and the occurrences
             resolved through it; "all_occurrences": true removes every occurrence of the form;
             "protected": true stores only the digest of the string in record_withdrawal;
      occurrences: occurrence_id, or passage_id, written_form, language, start_offset;
      decisions: written_form, language;
      candidates: document_id (optional), term.
    A lexical form without attachment, occurrence or decision is removed. Meanings, entities, facts and rules
    are not removed: set their valid_until with `load`.
    """
    reason = data.get('reason')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('withdraw needs a reason')
    today = data.get('date') or date.today().isoformat()
    date.fromisoformat(today)
    create(db)
    removed, touched, masked = {}, set(), set()

    def count(table, n):
        removed[table] = removed.get(table, 0) + n
    with db:
        db.execute('BEGIN IMMEDIATE')
        for f in data.get('forms', []):
            fid = form_id(f['written_form'], f['language'])
            touched.add(fid)
            mask = bool(f.get('protected'))
            if mask:
                masked.add(fid)
            where, params = 'meaning_id=? AND form_id=?', [f['meaning_id'], fid]
            if f.get('form_type'):
                where, params = where + ' AND form_type=?', params + [f['form_type']]
            n = _withdraw_row(db, 'meaning_form', where, params, reason, today, mask)
            if not n:
                raise ValueError(f"no form attachment {f['meaning_id']} / {f['language']}")
            count('meaning_form', n)
            if f.get('all_occurrences'):
                count('entity_occurrence', _withdraw_row(db, 'entity_occurrence', 'form_id=?', [fid], reason, today, mask))
            elif not db.execute('SELECT 1 FROM meaning_form WHERE meaning_id=? AND form_id=?', (f['meaning_id'], fid)).fetchone():
                count('entity_occurrence', _withdraw_row(db, 'entity_occurrence', 'form_id=? AND meaning_id=?',
                                                         [fid, f['meaning_id']], reason, today, mask))
        for o in data.get('occurrences', []):
            if o.get('occurrence_id'):
                where, params = 'occurrence_id=?', [o['occurrence_id']]
            else:
                fid = form_id(o['written_form'], o['language'])
                touched.add(fid)
                where, params = 'passage_id=? AND form_id=? AND start_offset IS ?', [o['passage_id'], fid, o.get('start_offset')]
            count('entity_occurrence', _withdraw_row(db, 'entity_occurrence', where, params, reason, today, False))
        for d in data.get('decisions', []):
            fid = form_id(d['written_form'], d['language'])
            touched.add(fid)
            count('form_decision', _withdraw_row(db, 'form_decision', 'form_id=?', [fid], reason, today, False))
        for c in data.get('candidates', []):
            where, params = 'normalized=?', [normalize(c['term'])]
            if c.get('document_id'):
                where, params = where + ' AND document_id=?', params + [c['document_id']]
            count('term_candidate', _withdraw_row(db, 'term_candidate', where, params, reason, today, False))
        for fid in sorted(touched):
            if not any(db.execute(f'SELECT 1 FROM {t} WHERE form_id=?', (fid,)).fetchone()
                       for t in ('meaning_form', 'entity_occurrence', 'form_decision')):
                count('lexical_form', _withdraw_row(db, 'lexical_form', 'form_id=?', [fid], reason, today, fid in masked))
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('withdrawal breaks a foreign key')
    return dict(removed=removed, date=today)


def owl2rl_passages(db):
    """Passage IDs of the OWL 2 RL rule tables, created from the statement-layer records of owl2rl.source_seed()."""
    import owl2rl
    out = {}
    with db:
        for number in owl2rl.TABLES:
            row = db.execute('SELECT section_id,locator FROM source_statement JOIN document_section USING(section_id) '
                             'WHERE statement_id=?', (f'W3C-OWL2-RL-T{number}',)).fetchone()
            if row is None:
                raise ValueError(f'statement W3C-OWL2-RL-T{number} is missing; import owl2rl.source_seed() first')
            existing = db.execute('SELECT passage_id FROM source_passage WHERE statement_id=? ORDER BY passage_id',
                                  (f'W3C-OWL2-RL-T{number}',)).fetchone()
            if existing is None:
                existing = (f'psg:W3C-OWL2-RL-T{number}',)
                insert(db, 'source_passage', (existing[0], row[0], f'W3C-OWL2-RL-T{number}', 0, row[1], None, None))
            out[number] = existing[0]
    return out


def _owl2rl_changes(db, passages):
    """OWL 2 RL rule records of the code whose latest stored version differs or is missing."""
    import owl2rl
    out = []
    for record in owl2rl.records(passages):
        new = reasoning.rule_record(record)
        last = db.execute('SELECT version,condition,action,head_predicate,body_sql FROM inference_rule WHERE rule_id=? '
                          'ORDER BY version DESC LIMIT 1', (new['rule_id'],)).fetchone()
        if last and list(last[1:]) == [new['condition'], new['action'], new.get('head_predicate'), new['body_sql']]:
            continue
        if last:
            record['version'] = last[0] + 1
        out.append(record)
    return out


def load_owl2rl(db, valid_from=None):
    """Load the OWL 2 RL rules of the code. A changed rule gets the next version. With valid_from, the new
    version starts at that date and the earlier version ends at that date."""
    create(db)
    passages = owl2rl_passages(db)
    added = []
    with db:
        for record in _owl2rl_changes(db, passages):
            if valid_from and record['version'] > 1:
                record['valid_from'] = valid_from
            load_rules(db, [record])
            added.append(f"{record['rule_id']} v{record['version']}")
    import owl2rl
    return dict(rules=len(owl2rl.RULES), added=added)


def owl2rl_stale(db):
    """IDs of the OWL 2 RL rules of the code that the database lacks or holds in an earlier form.

    Empty when the database holds no OWL 2 RL rule. A non-empty list means: run load-owl2rl, then reason."""
    if not db.execute("SELECT 1 FROM inference_rule WHERE kind='owl2rl'").fetchone():
        return []
    import owl2rl
    passages = {number: 'psg:unused' for number in owl2rl.TABLES}
    return sorted(r['rule_id'] for r in _owl2rl_changes(db, passages))


REFLEXIVE = ('rdfs:subClassOf', 'owl:equivalentClass', 'rdfs:subPropertyOf', 'owl:equivalentProperty', 'owl:sameAs')


def lint_pattern(pattern):
    """Warnings for a KB pattern rule that matches the reflexive and bottom facts of OWL 2 RL.

    1. A triple (?a P ?b) with P in REFLEXIVE, ?a and ?b different variables, the inverse triple (?b P ?a) in the
       body (a cycle check), and no filter ?a <> ?b: rules scm-cls, scm-op, scm-dp and eq-sym make P reflexive,
       so ?a = ?b matches.
    2. A body with owl:disjointWith and a variable ?c as subject of rdfs:subClassOf with no filter ?c <> owl:Nothing:
       rule scm-cls makes owl:Nothing a subclass of every class.
    """
    body = pattern.get('body', [])
    differ = set()
    for left, op, right in pattern.get('filters', []):
        if op == '<>':
            differ |= {(left, right), (right, left)}
    var = reasoning._is_var
    out = []
    for t in body:
        s, p, o = t[:3]
        if p in REFLEXIVE and var(s) and var(o) and s != o and (s, o) not in differ:
            if any(tuple(u[:3]) == (o, p, s) for u in body):
                a, b = sorted((s, o))
                out.append(f'{a} {p} {b} and its inverse: add the filter {a} <> {b}')
    if any(t[1] == 'owl:disjointWith' for t in body):
        for t in body:
            s, p = t[0], t[1]
            if p == 'rdfs:subClassOf' and var(s) and (s, 'owl:Nothing') not in differ:
                out.append(f'{s} rdfs:subClassOf: add the filter {s} <> owl:Nothing')
    return sorted(set(out))


def rule_warnings(db, as_of=None):
    """Lint the latest active version of each KB pattern rule (see lint_pattern)."""
    as_of = as_of or date.today().isoformat()
    rows = db.execute("""SELECT rule_id,version,body_pattern FROM inference_rule r WHERE kind='kb' AND status='active'
        AND body_pattern IS NOT NULL AND (valid_until IS NULL OR valid_until>?)
        AND version=(SELECT max(version) FROM inference_rule v WHERE v.rule_id=r.rule_id AND v.status='active')
        ORDER BY rule_id""", (as_of,)).fetchall()
    out = []
    for rule_id, version, pattern in rows:
        for warning in lint_pattern(json.loads(pattern)):
            out.append([rule_id, version, warning])
    return out


def query(db, sql, params=()):
    reasoning.register(db)
    cursor_rows = reasoning.run_select(db, sql, params)
    return [list(r) for r in cursor_rows]


ID = re.compile(r'[A-Za-z][\w.-]*:[^\s\'"]+')


def _like(pattern):
    """Regular expression of an SQL LIKE pattern (case-insensitive, no escape character)."""
    return re.compile(''.join('.*' if c == '%' else '.' if c == '_' else re.escape(c) for c in pattern), re.I | re.S)


def named_answers(db, sql, expect, terms=()):
    """Expected identifiers that the SQL text names: the identifier itself as a quoted literal, a lexical form of
    the identifier as a quoted literal (case folded), or a LIKE pattern that matches the identifier or one of its
    forms. Identifiers and forms listed in terms (the terms of the question) are allowed."""
    quoted = [q.replace("''", "'") for q in re.findall(r"'((?:[^']|'')*)'", sql)]
    allowed = {str(t).casefold() for t in terms}
    plain = {q.casefold() for q in quoted} - allowed
    patterns = [_like(q) for q in quoted if ('%' in q or '_' in q) and q.casefold() not in allowed]
    out = set()
    for value in {v for row in expect for v in row if isinstance(v, str) and ID.fullmatch(v)}:
        if value.casefold() in allowed:
            continue
        names = [value] + [r[0] for r in db.execute('SELECT DISTINCT label FROM entity_label WHERE entity_id=?', (value,))]
        names = [n for n in names if n.casefold() not in allowed]
        if any(n.casefold() in plain for n in names) or any(p.fullmatch(n) for p in patterns for n in names):
            out.add(value)
    return sorted(out)


def competency(db, path):
    """Run the blocks of a competency-question SQL file.

    A block starts with '-- CQ: ID'. An optional '-- expect: JSON' line gives the expected rows. An optional
    '-- terms: JSON' line lists the terms of the question (labels or IDs) that the SQL may quote.
    Status: PASS (rows equal the expectation), FAIL, or LOOKUP (rows equal the expectation, but the SQL text
    quotes an expected identifier or an expected string value that is no declared question term, so the query
    proves that the record exists, not that the KB finds it). See named_answers.
    """
    blocks, current = [], None
    for line in Path(path).read_text().splitlines():
        head = re.match(r'--\s*CQ:\s*(\S+)', line)
        expect = re.match(r'--\s*expect:\s*(.+)', line)
        terms = re.match(r'--\s*terms:\s*(.+)', line)
        if head:
            current = dict(id=head.group(1), sql=[], expect=None, terms=[])
            blocks.append(current)
        elif expect and current is not None:
            current['expect'] = json.loads(expect.group(1))
        elif terms and current is not None:
            current['terms'] = json.loads(terms.group(1))
        elif current is not None:
            current['sql'].append(line)
    results = []
    for block in blocks:
        sql = '\n'.join(block['sql']).strip().rstrip(';')
        rows = query(db, sql)
        result = dict(id=block['id'], rows=rows)
        if block['expect'] is not None:
            named = named_answers(db, sql, block['expect'], block['terms'])
            if rows != block['expect']:
                result['status'] = 'FAIL'
            elif named:
                result['status'] = 'LOOKUP'
                result['named_answers'] = named
            else:
                result['status'] = 'PASS'
        results.append(result)
    return results


def _temp_view(db, name):
    """Create a view of ontology.sql as a temporary view on a layer that predates it, with the views it reads.
    False if it does not apply (a table or column of the view is missing)."""
    if db.execute('SELECT 1 FROM temp.sqlite_schema WHERE name=?', (name,)).fetchone():
        return True
    script = (ROOT / 'ontology.sql').read_text()
    start = script.find(f'CREATE VIEW IF NOT EXISTS {name} AS')
    if start < 0:
        return False
    sql = script[start:script.index(';', start)].replace('CREATE VIEW IF NOT EXISTS', 'CREATE TEMP VIEW', 1)
    for _ in range(5):
        try:
            db.execute(sql)
            db.execute(f'SELECT 1 FROM temp.{name} LIMIT 0')
            return True
        except sqlite3.OperationalError as error:
            db.execute(f'DROP VIEW IF EXISTS temp.{name}')
            missing = re.match(r'no such table: (?:main\.)?(\w+)', str(error))
            if not missing or missing.group(1) == name or not _temp_view(db, missing.group(1)):
                return False
    return False


def _report(db, checks, done, open_):
    out = {}
    for name, sql in checks.items():
        source = re.search(r'FROM (\w+)', sql).group(1)
        if db.execute('SELECT 1 FROM sqlite_schema WHERE name=?', (source,)).fetchone() is None and not _temp_view(db, source):
            out[name] = dict(count=0, items=[], note='not applicable to the schema before the upgrade')
            continue
        rows = db.execute(sql, (reasoning.VIOLATION,) if '?' in sql else ()).fetchall()
        out[name] = dict(count=len(rows), items=[list(r) for r in rows[:50]])
    out['status'] = done if all(v['count'] == 0 for v in out.values()) else open_
    return out


def closure(db):
    """Closure check. Every list must be empty for a closed ontology.

    The check sees only recognized occurrences. `coverage` reports the sources and passages that recognition
    and summaries do not cover yet.
    """
    return _report(db, {
        'unresolved_occurrence': 'SELECT occurrence_id,passage_id,form_id FROM unresolved_occurrence ORDER BY 1',
        'untriaged_candidate': 'SELECT document_id,normalized,method,occurrences,noise FROM untriaged_candidate '
                               'ORDER BY noise IS NOT NULL,occurrences DESC,1,2',
        'ambiguous_occurrence': 'SELECT occurrence_id,passage_id,form_id,meanings FROM ambiguous_occurrence ORDER BY 1',
        'entity_without_definition': 'SELECT entity_id FROM entity_without_definition ORDER BY 1',
        'pointer_meaning': 'SELECT meaning_id,entity_id FROM pointer_meaning ORDER BY 1',
        'meaning_without_label': 'SELECT meaning_id FROM meaning_without_label ORDER BY 1',
        'fact_unknown_term': 'SELECT fact_id,term FROM fact_unknown_term WHERE term<>? ORDER BY 1,2',
    }, 'CLOSED', 'OPEN')


def coverage(db):
    """Coverage check: documents with passages and no occurrence, cited passages without own-word summary."""
    return _report(db, {
        'document_without_recognition': 'SELECT document_id,passages FROM document_without_recognition ORDER BY 1',
        'document_without_term_run': 'SELECT document_id,passages FROM document_without_term_run ORDER BY 1',
        'cited_passage_without_summary': 'SELECT passage_id FROM cited_passage_without_summary ORDER BY 1',
    }, 'COVERED', 'PARTIAL')


def structure(db, declarations=()):
    """Structure check: hierarchy, relations, domains and ranges, rule versions and filters, OWL 2 RL rules of
    the code, and active inconsistencies (kb:violates).

    declarations: further predicates that declare an entity and give no domain relation (view
    declaration_predicate lists the built-in ones). An entity with facts of these predicates only is unconnected.
    """
    checks = {
        'class_without_superclass': 'SELECT entity_id FROM class_without_superclass ORDER BY 1',
        'entity_without_relation': 'SELECT entity_id,kind FROM entity_without_relation ORDER BY 1',
        'property_without_domain': 'SELECT entity_id FROM property_without_domain ORDER BY 1',
        'property_without_range': 'SELECT entity_id FROM property_without_range ORDER BY 1',
        'shared_canonical_label': 'SELECT domain_id,normalized,language,entity_ids FROM shared_canonical_label ORDER BY 1,2',
        'superseded_rule_open': 'SELECT rule_id,version FROM superseded_rule_open ORDER BY 1,2',
        'violation': 'SELECT subject,object FROM fact WHERE predicate=? ORDER BY 1,2',
    }
    out = _report(db, checks, 'COMPLETE', 'INCOMPLETE')
    if declarations:
        marks = ','.join('?' for _ in declarations)
        rows = db.execute(f"""SELECT e.entity_id,e.kind FROM entity e WHERE NOT EXISTS(SELECT 1 FROM fact f
            WHERE f.origin='asserted' AND f.predicate NOT IN (SELECT predicate FROM declaration_predicate)
            AND f.predicate NOT IN ({marks})
            AND (f.subject=e.entity_id OR (f.object=e.entity_id AND f.object_kind='entity'))) ORDER BY 1""",
                          list(declarations)).fetchall()
        out['entity_without_relation'] = dict(count=len(rows), items=[list(r) for r in rows[:50]],
                                              declarations=sorted(declarations))
    warnings = rule_warnings(db)
    out['rule_filter_warning'] = dict(count=len(warnings), items=warnings[:50])
    stale = owl2rl_stale(db)
    out['owl2rl_stale'] = dict(count=len(stale), items=[[r] for r in stale[:50]])
    checks_only = {k: v for k, v in out.items() if k != 'status'}
    out['status'] = 'COMPLETE' if all(v['count'] == 0 for v in checks_only.values()) else 'INCOMPLETE'
    return out


def compare_editions(db, old, new):
    """Compare the passages of two editions and list the records that cite a removed or changed passage.

    Key of a passage: its locator; the n-th passage (n > 1, by ordinal) with the same locator gets the key
    'locator #n'. A passage pair with a digest on one side only or on no side is listed in 'no_digest'.
    """
    def passages(edition):
        out, seen = {}, {}
        for pid, loc, digest in db.execute(
                'SELECT p.passage_id,p.locator,p.span_sha256 FROM source_passage p JOIN document_section s USING(section_id) '
                'WHERE s.edition_id=? ORDER BY p.locator,p.ordinal,p.passage_id', (edition,)):
            seen[loc] = seen.get(loc, 0) + 1
            out[loc if seen[loc] == 1 else f'{loc} #{seen[loc]}'] = (pid, digest)
        return out
    a, b = passages(old), passages(new)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    common = set(a) & set(b)
    no_digest = sorted(loc for loc in common if a[loc][1] is None or b[loc][1] is None)
    changed = sorted(loc for loc in common if loc not in no_digest and a[loc][1] != b[loc][1])
    affected_ids = [a[loc][0] for loc in removed + changed]
    affected = {}
    for table, column in (('meaning', 'meaning_id'), ('meaning_form', 'meaning_id'), ('fact', 'fact_id'),
                          ('inference_rule', 'rule_id'), ('entity_occurrence', 'occurrence_id')):
        rows = []
        for pid in affected_ids:
            rows += [r[0] for r in db.execute(f'SELECT {column} FROM {table} WHERE passage_id=?', (pid,))]
        affected[table] = sorted(set(rows))
    return dict(old=old, new=new, added=added, removed=removed, changed=changed, no_digest=no_digest,
                unchanged=len(common) - len(changed) - len(no_digest), affected=affected)


# Turtle export
def _iri(term, prefixes):
    if term.startswith('http://') or term.startswith('https://') or term.startswith('urn:'):
        return '<' + term + '>'
    prefix, _, local = term.partition(':')
    if prefix in prefixes and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', local or '_') and not local.endswith('.'):
        return term
    if prefix in prefixes:
        return '<' + prefixes[prefix] + re.sub(r'[^A-Za-z0-9_.~:/#-]', lambda m: '%%%02X' % ord(m.group()), local) + '>'
    return '<' + NAMESPACES['kb'] + re.sub(r'[^A-Za-z0-9_.~-]', lambda m: '%%%02X' % ord(m.group()), term) + '>'


def _lit(text, datatype=None, language=None, prefixes=None):
    escaped = text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r')
    if language:
        return f'"{escaped}"@{language}'
    if datatype:
        return f'"{escaped}"^^{_iri(datatype, prefixes)}'
    return f'"{escaped}"'


def export_turtle(db, include_derived=False):
    """Turtle text of the entities, labels, definitions and facts.

    An entity with an IRI is exported under that IRI in every triple. Labels follow SKOS: per entity and
    language, one skos:prefLabel (the canonical form of the first meaning by meaning ID), the other forms as
    skos:altLabel (misspellings as skos:hiddenLabel), and no form in two label properties. An entity with one
    meaning gets skos:definition. An entity with several meanings gets one kb:hasMeaning node per meaning,
    with skos:definition and kb:inDomain.
    """
    prefixes = dict(db.execute('SELECT prefix,iri FROM namespace'))
    lines = [f'@prefix {p}: <{i}> .' for p, i in sorted(prefixes.items())]
    iris = dict(db.execute('SELECT entity_id,iri FROM entity WHERE iri IS NOT NULL'))

    def node(term):
        return _iri(iris.get(term, term), prefixes)
    triples = []
    for entity, kind in db.execute('SELECT entity_id,kind FROM entity ORDER BY entity_id'):
        triples.append((node(entity), 'rdf:type', _iri(KIND_CLASS[kind], prefixes)))
    labels = {}
    for entity, meaning, label, language, form_type in db.execute(
            'SELECT entity_id,meaning_id,label,language,form_type FROM entity_label ORDER BY entity_id,meaning_id,form_type,label'):
        slot = labels.setdefault((entity, language), dict(pref=None, alt=[], hidden=[]))
        if form_type == 'canonical' and slot['pref'] is None:
            slot['pref'] = label
        elif form_type == 'misspelling':
            slot['hidden'].append(label)
        else:
            slot['alt'].append(label)
    for (entity, language), slot in labels.items():
        used = set()
        for predicate, values in (('skos:prefLabel', [slot['pref']] if slot['pref'] else []), ('skos:altLabel', slot['alt']),
                                  ('skos:hiddenLabel', slot['hidden'])):
            for label in values:
                if label not in used:
                    used.add(label)
                    triples.append((node(entity), predicate, _lit(label, language=language)))
    meanings = {}
    for entity, meaning, domain, definition in db.execute(
            'SELECT entity_id,meaning_id,domain_id,definition FROM meaning ORDER BY meaning_id'):
        meanings.setdefault(entity, []).append((meaning, domain, definition))
    for entity, items in meanings.items():
        if len(items) == 1:
            triples.append((node(entity), 'skos:definition', _lit(items[0][2])))
            continue
        for meaning, domain, definition in items:
            triples.append((node(entity), _iri('kb:hasMeaning', prefixes), _iri(meaning, prefixes)))
            triples.append((_iri(meaning, prefixes), 'skos:definition', _lit(definition)))
            triples.append((_iri(meaning, prefixes), _iri('kb:inDomain', prefixes), _iri('kb:domain-' + domain, prefixes)))
    origins = "('asserted','derived')" if include_derived else "('asserted')"
    for s, p, o, kind, datatype, language in db.execute(
            f'SELECT subject,predicate,object,object_kind,datatype,language FROM fact WHERE origin IN {origins} '
            'AND predicate<>? ORDER BY subject,predicate,object', (reasoning.VIOLATION,)):
        obj = node(o) if kind == 'entity' else _lit(o, datatype, language, prefixes)
        triples.append((node(s), node(p), obj))
    lines += [f'{s} {p} {o} .' for s, p, o in sorted(set(triples))]
    return '\n'.join(lines) + '\n'


def check_owl(path):
    """OWL 2 RL closure of a Turtle file with owlrl. Returns the inconsistency messages."""
    try:
        import owlrl
        import rdflib
    except ImportError as error:
        raise ValueError('owlrl is not installed; see kb/requirements-reasoning.txt') from error
    graph = rdflib.Graph()
    graph.parse(str(path), format='turtle')
    asserted = len(graph)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(graph)
    errors = sorted(str(m) for m in graph.objects(None, rdflib.URIRef('http://www.daml.org/2002/03/agents/agent-ont#error')))
    return dict(asserted=asserted, closure=len(graph), consistent=not errors, errors=errors)


# Tables added after the first release. They enter the digest only when they hold rows,
# so the digest of an earlier release stays valid.
LATER_TABLES = ('form_decision', 'term_candidate', 'excluded_form', 'record_withdrawal')


def rows_digest(db):
    state = hashlib.sha256()
    for table in ONTOLOGY_TABLES:
        if table == 'ontology_release':
            continue
        if table in LATER_TABLES and not (db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone()
                                          and db.execute(f'SELECT 1 FROM {table}').fetchone()):
            continue
        cols = [r[1] for r in db.execute(f'PRAGMA table_info({table})')]
        state.update(canonical(table) + b'\n')
        for row in db.execute(f'SELECT * FROM {table} ORDER BY ' + ','.join(cols)):
            state.update(canonical(list(row)) + b'\n')
    return state.hexdigest()


def seal(db, release_id, review):
    for key in ('author', 'reviewer', 'reviewed_at'):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError('review needs ' + key)
    if review['author'] == review['reviewer']:
        raise ValueError('independent reviewer required')
    date.fromisoformat(review['reviewed_at'][:10])
    with db:
        db.execute('INSERT INTO ontology_release VALUES (?,?,?,?,?)',
                   (release_id, rows_digest(db), review['author'], review['reviewer'], review['reviewed_at']))
    return dict(release=release_id, rows_sha256=rows_digest(db))


def verify(db):
    row = db.execute('SELECT release_id,rows_sha256 FROM ontology_release ORDER BY reviewed_at DESC,release_id DESC LIMIT 1').fetchone()
    if row is None:
        return dict(status='UNSEALED', rows_sha256=rows_digest(db))
    current = rows_digest(db)
    return dict(status='MATCH' if current == row[1] else 'CHANGED', release=row[0], rows_sha256=current)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, default=ROOT / 'engineering.sqlite3')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('init')
    sub.add_parser('load').add_argument('file', type=Path)
    sub.add_parser('load-owl2rl').add_argument('--valid-from', help='start date of a changed rule version')
    sub.add_parser('withdraw').add_argument('file', type=Path)
    sub.add_parser('term-digest').add_argument('text')
    r = sub.add_parser('reason')
    r.add_argument('--as-of', default=date.today().isoformat())
    sub.add_parser('explain').add_argument('fact_id')
    sub.add_parser('query').add_argument('sql')
    sub.add_parser('cq').add_argument('file', type=Path)
    sub.add_parser('closure')
    sub.add_parser('coverage')
    sub.add_parser('structure').add_argument('--declaration', action='append', default=[],
                                             help='predicate that declares an entity and gives no domain relation')
    sub.add_parser('owl2rl-seed')
    c = sub.add_parser('compare-editions')
    c.add_argument('old')
    c.add_argument('new')
    e = sub.add_parser('export-owl')
    e.add_argument('file', type=Path)
    e.add_argument('--derived', action='store_true')
    sub.add_parser('check-owl').add_argument('file', type=Path)
    s = sub.add_parser('seal')
    s.add_argument('release')
    s.add_argument('review', type=Path)
    sub.add_parser('verify')
    a = parser.parse_args()
    if a.action == 'owl2rl-seed':
        import owl2rl
        print(json.dumps(owl2rl.source_seed(), indent=2, sort_keys=True, ensure_ascii=False))
        return
    if a.action == 'term-digest':
        print(json.dumps(dict(term_sha256=term_digest(a.text))))
        return
    if a.action == 'check-owl':
        print(json.dumps(check_owl(a.file), indent=2, sort_keys=True))
        return
    writes = a.action in ('init', 'load', 'load-owl2rl', 'reason', 'seal', 'withdraw')
    uri = a.db.resolve().as_uri() + ('?mode=rw' if writes else '?mode=ro')
    with sqlite3.connect(uri, uri=True) as db:
        db.execute('PRAGMA foreign_keys=ON')
        public_only(db)
        if not writes and not has_layer(db):
            raise ValueError('no ontology layer; run init first')
        if a.action == 'init':
            result = migrate(db)
        elif a.action == 'load':
            result = load(db, json.loads(a.file.read_text()))
        elif a.action == 'load-owl2rl':
            result = load_owl2rl(db, a.valid_from)
        elif a.action == 'withdraw':
            result = withdraw(db, json.loads(a.file.read_text()))
        elif a.action == 'reason':
            result = reasoning.reason(db, a.as_of)
        elif a.action == 'explain':
            result = reasoning.explain(db, a.fact_id)
        elif a.action == 'query':
            result = query(db, a.sql)
        elif a.action == 'cq':
            result = competency(db, a.file)
        elif a.action == 'closure':
            result = closure(db)
        elif a.action == 'coverage':
            result = coverage(db)
        elif a.action == 'structure':
            result = structure(db, a.declaration)
        elif a.action == 'compare-editions':
            result = compare_editions(db, a.old, a.new)
        elif a.action == 'export-owl':
            with a.file.open('x') as out:
                out.write(export_turtle(db, a.derived))
            result = dict(written=str(a.file))
        elif a.action == 'seal':
            result = seal(db, a.release, json.loads(a.review.read_text()))
        else:
            result = verify(db)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
