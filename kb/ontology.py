"""Ontology layer: passages, entities, meanings, lexical forms, facts, rules, reasoning and export.

Commands (JSON output):
  init                       create the ontology tables and migrate the statement layer
  load FILE                  import ontology records from a JSON file
  load-owl2rl                import the OWL 2 RL rules (needs the passages of kb/owl2rl.py)
  reason [--as-of DATE]      recompute the derived facts to a fixed point
  explain FACT_ID            derivation trace of one fact
  query SQL                  run one read-only SELECT
  cq FILE                    run the competency-question queries of a SQL file
  closure                    closure check: open occurrences, entities and terms
  compare-editions OLD NEW   passage and record changes between two editions
  export-owl FILE            write the entities and facts as Turtle
  check-owl FILE             OWL 2 RL consistency check of a Turtle file (needs owlrl)
  seal RELEASE REVIEW        record the digest of the ontology tables under a review receipt
  verify                     compare the ontology tables with the last sealed release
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


def create(db):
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
                                   'psg:' + statement_id, None, None, None, None, None, None))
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


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ONTOLOGY_TABLES
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (t,)).fetchone()}


def load_rules(db, rules):
    for rule in rules:
        r = reasoning.rule_record(rule)
        if r.get('body_sql') is not None:
            reasoning.validate(db, r['body_sql'])
        insert(db, 'inference_rule', (r['rule_id'], r['version'], r['kind'], r.get('stratum', 0), r.get('priority', 0),
                                      r['condition'], r['action'], r.get('head_predicate'), r.get('body_pattern'),
                                      r.get('body_sql'), r['passage_id'], r.get('status', 'active'), r.get('valid_from'),
                                      r.get('valid_until')))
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
            insert(db, 'source_passage', (p['passage_id'], p['section_id'], p.get('statement_id'), p.get('ordinal', 0),
                                          p['locator'], p.get('summary'), p.get('span_sha256')))
        for d in data.get('domains', []):
            insert(db, 'domain', (d['domain_id'], d['label'], d.get('parent_domain_id'), d.get('subject_id')))
        for e in data.get('entities', []):
            insert(db, 'entity', (e['entity_id'], e.get('iri'), e['kind'], e.get('status', 'active'), e.get('replaced_by'),
                                  e.get('valid_from'), e.get('valid_until')))
        for m in data.get('meanings', []):
            insert(db, 'meaning', (m['meaning_id'], m['entity_id'], m['domain_id'], m['definition'],
                                   m.get('definition_kind', 'textual'), m['authority'], m.get('passage_id'),
                                   m.get('reference_title'), m.get('reference_uri'), m.get('reference_edition'),
                                   m.get('reference_locator'), m.get('valid_from'), m.get('valid_until')))
        for f in data.get('forms', []):
            fid = form_id(f['written_form'], f['language'])
            insert(db, 'lexical_form', (fid, f['written_form'], f['language'], normalize(f['written_form'])))
            insert(db, 'meaning_form', (f['meaning_id'], fid, f['form_type'], f.get('passage_id')))
        for o in data.get('occurrences', []):
            fid = form_id(o['written_form'], o['language'])
            insert(db, 'lexical_form', (fid, o['written_form'], o['language'], normalize(o['written_form'])))
            oid = o.get('occurrence_id') or identity('occ', o['passage_id'], fid, o.get('start_offset'))
            insert(db, 'entity_occurrence', (oid, o['passage_id'], fid, o.get('meaning_id'), o.get('start_offset'),
                                             o.get('end_offset'), o['method']))
        for f in data.get('facts', []):
            s, p, o = f['triple']
            kind = f.get('object_kind', 'entity')
            insert(db, 'fact', (reasoning.fact_id(s, p, o, kind), s, p, o, kind, f.get('datatype'), f.get('language'),
                                'asserted', f['passage_id'], None, f.get('valid_from'), f.get('valid_until')))
        load_rules(db, data.get('rules', []))
        for w in data.get('edition_watch', []):
            insert(db, 'edition_watch', (w['document_id'], w['announcement_uri'], w['method'], w.get('last_checked'),
                                         w.get('last_seen_edition_id')))
    after = counts(db)
    return dict(inserted={k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)})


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


def load_owl2rl(db):
    import owl2rl
    create(db)
    passages = owl2rl_passages(db)
    with db:
        load_rules(db, owl2rl.records(passages))
    return dict(rules=len(owl2rl.RULES))


def query(db, sql, params=()):
    reasoning.register(db)
    cursor_rows = reasoning.run_select(db, sql, params)
    return [list(r) for r in cursor_rows]


def competency(db, path):
    """Run the blocks of a competency-question SQL file.

    A block starts with '-- CQ: ID'. An optional '-- expect: JSON' line gives the expected rows.
    """
    blocks, current = [], None
    for line in Path(path).read_text().splitlines():
        head = re.match(r'--\s*CQ:\s*(\S+)', line)
        expect = re.match(r'--\s*expect:\s*(.+)', line)
        if head:
            current = dict(id=head.group(1), sql=[], expect=None)
            blocks.append(current)
        elif expect and current is not None:
            current['expect'] = json.loads(expect.group(1))
        elif current is not None:
            current['sql'].append(line)
    results = []
    for block in blocks:
        sql = '\n'.join(block['sql']).strip().rstrip(';')
        rows = query(db, sql)
        result = dict(id=block['id'], rows=rows)
        if block['expect'] is not None:
            result['status'] = 'PASS' if rows == block['expect'] else 'FAIL'
        results.append(result)
    return results


def closure(db):
    """Closure check. Every list must be empty for a closed ontology."""
    checks = {
        'unresolved_occurrence': 'SELECT occurrence_id,passage_id,form_id FROM unresolved_occurrence ORDER BY 1',
        'ambiguous_occurrence': 'SELECT occurrence_id,passage_id,form_id,meanings FROM ambiguous_occurrence ORDER BY 1',
        'entity_without_definition': 'SELECT entity_id FROM entity_without_definition ORDER BY 1',
        'meaning_without_label': 'SELECT meaning_id FROM meaning_without_label ORDER BY 1',
        'fact_unknown_term': 'SELECT fact_id,term FROM fact_unknown_term WHERE term<>? ORDER BY 1,2',
    }
    out = {}
    for name, sql in checks.items():
        rows = db.execute(sql, (reasoning.VIOLATION,) if '?' in sql else ()).fetchall()
        out[name] = dict(count=len(rows), items=[list(r) for r in rows[:50]])
    out['status'] = 'CLOSED' if all(v['count'] == 0 for v in out.values()) else 'OPEN'
    return out


def compare_editions(db, old, new):
    """Compare the passages of two editions by locator, and list the records that cite a changed passage."""
    def passages(edition):
        return {loc: (pid, digest) for pid, loc, digest in db.execute(
            'SELECT p.passage_id,p.locator,p.span_sha256 FROM source_passage p JOIN document_section s USING(section_id) '
            'WHERE s.edition_id=?', (edition,))}
    a, b = passages(old), passages(new)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = sorted(loc for loc in set(a) & set(b) if a[loc][1] is None or b[loc][1] is None or a[loc][1] != b[loc][1])
    affected_ids = [a[loc][0] for loc in removed + changed]
    affected = {}
    for table, column in (('meaning', 'meaning_id'), ('meaning_form', 'meaning_id'), ('fact', 'fact_id'),
                          ('inference_rule', 'rule_id'), ('entity_occurrence', 'occurrence_id')):
        rows = []
        for pid in affected_ids:
            rows += [r[0] for r in db.execute(f'SELECT {column} FROM {table} WHERE passage_id=?', (pid,))]
        affected[table] = sorted(set(rows))
    return dict(old=old, new=new, added=added, removed=removed, changed=changed, unchanged=len(set(a) & set(b)) - len(changed),
                affected=affected)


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
    prefixes = dict(db.execute('SELECT prefix,iri FROM namespace'))
    lines = [f'@prefix {p}: <{i}> .' for p, i in sorted(prefixes.items())]
    triples = []
    for entity, iri, kind in db.execute('SELECT entity_id,iri,kind FROM entity ORDER BY entity_id'):
        triples.append((_iri(iri or entity, prefixes), 'rdf:type', _iri(KIND_CLASS[kind], prefixes)))
    for entity, label, language, form_type in db.execute(
            "SELECT entity_id,label,language,form_type FROM entity_label ORDER BY entity_id,form_type,label"):
        predicate = 'skos:prefLabel' if form_type == 'canonical' else 'skos:altLabel'
        triples.append((_iri(entity, prefixes), predicate, _lit(label, language=language)))
    for entity, definition in db.execute('SELECT entity_id,definition FROM meaning ORDER BY meaning_id'):
        triples.append((_iri(entity, prefixes), 'skos:definition', _lit(definition)))
    origins = "('asserted','derived')" if include_derived else "('asserted')"
    for s, p, o, kind, datatype, language in db.execute(
            f'SELECT subject,predicate,object,object_kind,datatype,language FROM fact WHERE origin IN {origins} '
            'AND predicate<>? ORDER BY subject,predicate,object', (reasoning.VIOLATION,)):
        obj = _iri(o, prefixes) if kind == 'entity' else _lit(o, datatype, language, prefixes)
        triples.append((_iri(s, prefixes), _iri(p, prefixes), obj))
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


def rows_digest(db):
    state = hashlib.sha256()
    for table in ONTOLOGY_TABLES:
        if table == 'ontology_release':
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
    sub.add_parser('load-owl2rl')
    r = sub.add_parser('reason')
    r.add_argument('--as-of', default=date.today().isoformat())
    sub.add_parser('explain').add_argument('fact_id')
    sub.add_parser('query').add_argument('sql')
    sub.add_parser('cq').add_argument('file', type=Path)
    sub.add_parser('closure')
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
    if a.action == 'check-owl':
        print(json.dumps(check_owl(a.file), indent=2, sort_keys=True))
        return
    writes = a.action in ('init', 'load', 'load-owl2rl', 'reason', 'seal')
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
            result = load_owl2rl(db)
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
