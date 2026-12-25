"""Marks of the known unknowns of the knowledge base.

Terms:
  known unknown: a part of a record that the knowledge base knows to be missing. Example: the definition of a meaning
    whose term a source names and no source defines.
  case: one kind of known unknown (CASES). A case names its records (table, key column and SQL condition), the column
    of its mark, its default terms and its labels.
  mark: the term of the case of a record. The mark column holds the entity ID of the term: a foreign key to kb_entity.
  vocabulary gap: a case for which the knowledge base holds no term. Table kb_vocabulary_gap holds one row per record
    of the case.

Term of a case (term_of). A term is usable from the moment its entity is in kb_entity.
  1. Default term: the first default term of the case whose entity is in kb_entity. The default terms are IAO and
     OOPS! terms. The writer of the case picked the term whose definition fits the case most precisely.
  2. Term of another vocabulary: when no default term is in kb_entity, the entity with a lexical form whose normalized
     text is the normalized text of a label of the case. Of several entities, the first entity ID in sort order.
  3. More specific term: an entity S with an asserted fact (S rdfs:subClassOf T), (S skos:broader T) or
     (T skos:narrower S) that is open (valid_until null), for the term T of step 1 or 2. The step repeats while
     exactly one such entity S exists. With several entities S, the term T stays.
  4. No term: term_of returns None.

apply(db) writes the marks of each case: with a term, the mark column of each record of the case gets the term, and
the gap rows of the case go away. Without a term, the mark column of each record of the case gets null, and each
record of the case gets a gap row. A record outside the condition of the case gets a null mark and no gap row. No step
deletes a record of the case. kb/ontology.py runs apply at each create, load and migrate, so a load that adds a term
replaces the gap row or the less specific mark.
"""
from row_write import write

# Predicates of a more specific term: (predicate, the side of the more specific term).
NARROWER = (('rdfs:subClassOf', 'subject'), ('skos:broader', 'subject'), ('skos:narrower', 'object'))

# Case definition_missing. Default term obo:IAO_0000123 "metadata incomplete" (IAO, Information Artifact Ontology):
# "Class is being worked on; however, the metadata (including definition) are not complete or sufficiently clear to
# the branch editors." OOPS! P08 "Missing annotations" covers an element without human readable annotations; a meaning
# of this case has its label, so IAO_0000123 fits the case more precisely.
CASES = {
    'definition_missing': dict(
        text='A source names the term of the meaning, and no source gives its definition: the definition is empty.',
        table='kb_meaning', key='meaning_id', column='definition_mark',
        condition="definition='' AND definition_kind IS NOT 'logical'",
        default_terms=('obo:IAO_0000123',),
        labels=('metadata incomplete',),
    ),
}


def _normalize(text):
    return ' '.join(text.casefold().split())


def _present(db, entity_id):
    return db.execute('SELECT 1 FROM kb_entity WHERE entity_id=?', (entity_id,)).fetchone() is not None


def _narrower(db, term):
    """The entities S of NARROWER for term (step 3), sorted."""
    found = set()
    for predicate, side in NARROWER:
        given, wanted = ('object', 'subject') if side == 'subject' else ('subject', 'object')
        found.update(r[0] for r in db.execute(
            f"SELECT f.{wanted} FROM kb_fact f JOIN kb_entity e ON e.entity_id=f.{wanted} WHERE f.predicate=? "
            f"AND f.{given}=? AND f.object_kind='entity' AND f.origin='asserted' AND f.valid_until IS NULL "
            f"AND f.{wanted}<>?",
            (predicate, term, term)))
    return sorted(found)


def term_of(db, case):
    """The term of a case of CASES (steps 1 to 4 of the module text), or None."""
    spec = CASES[case]
    term = next((t for t in spec['default_terms'] if _present(db, t)), None)
    if term is None:
        labels = sorted({_normalize(label) for label in spec['labels']})
        rows = db.execute('SELECT DISTINCT m.entity_id FROM kb_meaning m JOIN kb_meaning_form mf USING(meaning_id) '
                          'JOIN kb_lexical_form f USING(form_id) WHERE f.normalized IN '
                          f'({",".join("?" for _ in labels)}) ORDER BY 1', labels).fetchall()
        term = rows[0][0] if rows else None
    seen = set()
    while term is not None and term not in seen:
        seen.add(term)
        more = _narrower(db, term)
        if len(more) != 1 or more[0] in seen:
            break
        term = more[0]
    return term


def has_tables(db):
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if 'kb_vocabulary_gap' not in names:
        return False
    return all(spec['table'] in names and spec['column'] in
               [r[1] for r in db.execute(f"PRAGMA table_info({spec['table']})")] for spec in CASES.values())


def apply(db):
    """Write the mark or the gap rows of each case (module text). Return case -> dict(term, records, changed).
    The caller holds the transaction. A database without kb_vocabulary_gap or without a mark column: no change."""
    result = {}
    if not has_tables(db):
        return result
    for case, spec in CASES.items():
        table, key, column, condition = spec['table'], spec['key'], spec['column'], spec['condition']
        term = term_of(db, case)
        records = [r[0] for r in db.execute(f'SELECT {key} FROM {table} WHERE {condition} ORDER BY 1')]
        changed = write(db, table, changes={column: None}, where=f'{column} IS NOT NULL AND NOT ({condition})').rowcount
        changed += write(db, table, changes={column: term}, where=f'({condition}) AND {column} IS NOT ?',
                         params=(term,)).rowcount
        if term is None:
            held = {r[0] for r in db.execute('SELECT record_id FROM kb_vocabulary_gap WHERE case_id=? AND record_table=?',
                                             (case, table))}
            write(db, 'kb_vocabulary_gap', rows=[(case, table, r, spec['text']) for r in records if r not in held])
            changed += len([r for r in records if r not in held])
            stale = held - set(records)
        else:
            stale = {r[0] for r in db.execute('SELECT record_id FROM kb_vocabulary_gap WHERE case_id=? AND record_table=?',
                                              (case, table))}
        for record_id in sorted(stale):
            write(db, 'kb_vocabulary_gap', delete=True, where='case_id=? AND record_table=? AND record_id=?',
                  params=(case, table, record_id))
        result[case] = dict(term=term, records=len(records), changed=changed + len(stale))
    return result
