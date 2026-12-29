"""Merge stored entities that name one concept.

  merge_entities.py DB MERGES [--dry] [--log FILE]

MERGES holds a JSON list of {"from": ENTITY_ID, "to": ENTITY_ID, "reason": TEXT, "despite": TEXT (optional)}. For each item
the command does this:
  1. Each meaning of the entity "from" becomes a meaning of the entity "to". The meaning keeps its ID, its source and its
     forms.
  2. Each fact with "from" as subject or object takes "to". The fact ID follows from the new triple. When the new triple
     already exists, the fact leaves kb_fact, and the remaining fact takes each statement of it that has another passage,
     other dates or another applicability (src_fact_passage). withdrawn counts the facts that leave, and joined counts
     those that gave a statement. A fact that linked "from" with "to" would link the entity with itself: it leaves
     kb_fact, and self_facts of the reply names it.
  3. Each rule that names "from" in its pattern or its query names "to".
  4. The entity "from" stays with the status deprecated, replaced_by = "to" and valid_until = today.
     The views of the current entities then leave it out.
hist_record_withdrawal holds the earlier row of each changed or removed fact and of each changed rule, with the reason.

The command skips an item and logs the cause when one entity is unknown or already replaced, when a fact or a rule
uses "from" as a predicate, or when a derived fact needs a fact that would leave. It also skips an item when a source
states that the two entities differ (owl:differentFrom, owl:disjointWith, a list of owl:AllDifferent): the cause names
the statement and its passage. The key despite holds the reason of the curator for a merge against such a statement; a
list stays a cause. The other items go on. reasoning of the reply states that the last run is earlier than the merge. All items form one transaction.
The command holds the lock file DB.source-batch.lock. --dry counts the changes and stores none. --log appends one JSON
line per skipped item.
"""
import argparse
from contextlib import closing
from datetime import date
import fcntl
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import StoreFault, lock_option, require_writer  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402
from row_write import has_times, write  # noqa: E402

FACT_COLUMNS = 'fact_id,subject,predicate,object,object_kind,datatype,language'


def _stated(db, fact):
    """The passages with an active statement of an asserted fact."""
    return [s['passage_id'] for s in reasoning.fact_supports(db, fact) if s['status'] == 'active']


def check_different(db, old, new, despite):
    """Raise ValueError when a source states that the two entities differ."""
    if not despite:
        for fact, subject, predicate, obj in db.execute("""SELECT fact_id,subject,predicate,object FROM kb_fact
                WHERE origin='asserted' AND predicate IN ('owl:differentFrom','owl:disjointWith')
                AND (subject=?1 AND object=?2 OR subject=?2 AND object=?1) ORDER BY fact_id""", (old, new)).fetchall():
            for passage in _stated(db, fact)[:1]:
                raise ValueError(f'{old}: the passage {passage} states {subject} {predicate} {obj} (fact {fact}). The merge '
                                 'needs the withdrawal of this statement or the key despite with a reason')
    above = """WITH RECURSIVE up(node) AS (SELECT ? UNION SELECT f.subject FROM up CROSS JOIN kb_fact f ON f.object=up.node
        AND f.object_kind='entity' AND (f.predicate IN ('rdf:first','rdf:rest','owl:members','owl:distinctMembers')
          OR f.predicate GLOB 'rdf:_[0-9]*'))
        SELECT t.fact_id,t.subject FROM up CROSS JOIN kb_fact t ON t.subject=up.node AND t.predicate='rdf:type'
        AND t.object='owl:AllDifferent' AND t.origin='asserted'"""
    both = set(db.execute(above, (old,))) & set(db.execute(above, (new,)))
    for fact, node in sorted(both):
        for passage in _stated(db, fact)[:1]:
            raise ValueError(f'{old}: the passage {passage} states that the members of the list {node} differ '
                             f'(owl:AllDifferent, fact {fact}), and the list holds both entities')


def check_item(db, old, new, despite=None):
    for entity in (old, new):
        row = db.execute('SELECT status,replaced_by FROM kb_entity WHERE entity_id=?', (entity,)).fetchone()
        if row is None:
            raise ValueError(f'{entity}: unknown entity')
        if row[0] != 'active' or row[1]:
            raise ValueError(f'{entity}: the entity is {row[0]}, replaced by {row[1]}')
    if old == new:
        raise ValueError(f'{old}: from and to are equal')
    if db.execute('SELECT 1 FROM kb_fact WHERE predicate=? LIMIT 1', (old,)).fetchone():
        raise ValueError(f'{old}: facts use the entity as a predicate')
    rule = db.execute("""SELECT rule_id FROM kb_inference_rule WHERE head_predicate=?1
        UNION SELECT rule_id FROM kb_rule_exception WHERE negated_predicate=?1 LIMIT 1""", (old,)).fetchone()
    if rule:
        raise ValueError(f'{old}: rule {rule[0]} uses the entity as a predicate')
    check_different(db, old, new, despite)


def keep_earlier(db, table, where, params, reason, today):
    """Store the row as it is now in hist_record_withdrawal."""
    columns = ontology._columns(db, table)
    row = db.execute(f'SELECT {",".join(columns)} FROM {table} WHERE {where}', params).fetchone()
    text = json.dumps(dict(zip(columns, row)), sort_keys=True, ensure_ascii=False)
    ontology.insert(db, 'hist_record_withdrawal', (ontology.identity('wd', table, text, today), table, text, reason, today))


def rename_in_rules(db, old, new, reason, today):
    """Write the new ID into the patterns and the queries of the rules. Return the count of rules."""
    rules = db.execute("""SELECT rule_id,version,body_pattern,body_sql FROM kb_inference_rule
        WHERE instr(coalesce(body_pattern,''),'"'||?1||'"') OR instr(coalesce(body_sql,''),''''||?1||'''')""",
                       (old,)).fetchall()
    count = 0
    for rule_id, version, pattern, query in rules:
        if not pattern:
            raise ValueError(f'{old}: review the SQL-only rule {rule_id} before merging')
        import merge_labels
        parsed = json.loads(pattern)
        triples = [parsed['head'], *parsed['body'], *(t for group in parsed.get('negated', []) for t in group)]
        if any(t[1] == old for t in triples):
            raise ValueError(f'{old}: rule {rule_id} uses the entity as a predicate')
        updated = merge_labels.rewrite('rules', parsed, {old: new})
        if updated == parsed:
            continue
        key = 'rule_id=? AND version=?', (rule_id, version)
        keep_earlier(db, 'kb_inference_rule', *key, reason, today)
        write(db, 'kb_inference_rule', changes=dict(
            body_pattern=json.dumps(updated, sort_keys=True, ensure_ascii=False),
            body_sql=reasoning.compile_pattern(**updated)), where=key[0], params=key[1])
        count += 1
    return count


def give_supports(db, fact, stored):
    """Give the statements of the assertion fact to the fact stored, with their dates, status and row times. Return True
    when the fact stored took one."""
    taken = False
    for support in reasoning.fact_supports(db, fact):
        table, where = ('kb_fact', 'fact_id=?1') if ontology._support_row(db, fact, support['passage_id']) is None else (
            ontology.SUPPORT_TABLE, 'fact_id=?1 AND passage_id=?2 AND support_key=?3')
        times = db.execute(f'SELECT _created_at,_last_updated_at FROM {table} WHERE {where}', (
            fact, support['passage_id'], support['support_key'])[:where.count('?')]).fetchone() if has_times(db, table) else None
        values = support['passage_id'], support['valid_from'], support['valid_until'], support['annotations']
        if reasoning.fact_supports(db, stored):
            taken |= ontology.add_support(db, stored, *values, status=support['status'], times=times, exact=True)
        elif support['status'] == 'active':
            ontology.state_fact(db, stored, *values)
            taken = True
    return taken


def move_fact(db, row, old, new, reason, today):
    """Give one fact its new triple. Return moved, withdrawn, joined (withdrawn, and the stored fact took a statement) or
    self_facts (withdrawn, because it linked the two entities)."""
    fact, before, predicate, obj, kind, datatype, language = row
    subject = new if before == old else before
    target = new if kind == 'entity' and obj == old else obj
    terms = subject, predicate, target, kind, datatype, language
    linked = kind == 'entity' and subject == target and before != obj
    stored = None if linked else reasoning.stored_fact_id(db, terms)
    if stored or linked:
        used = db.execute('SELECT 1 FROM kb_fact_trace WHERE fact_id=?1 UNION '
                          'SELECT 1 FROM kb_fact_premise WHERE premise_fact_id=?1', (fact,)).fetchone()
        if used:
            raise ValueError(f'{old}: a derivation uses the fact {fact}')
        taken = stored and give_supports(db, fact, stored)
        if ontology.has_support_table(db):
            ontology._withdraw_row(db, ontology.SUPPORT_TABLE, 'fact_id=?', [fact], reason, today)
        ontology._withdraw_row(db, 'kb_fact', 'fact_id=?', [fact], reason, today)
        return 'self_facts' if linked else 'joined' if taken else 'withdrawn'
    ident = reasoning.fact_id(*terms)
    keep_earlier(db, 'kb_fact', 'fact_id=?', (fact,), reason, today)
    write(db, 'kb_fact', changes=dict(fact_id=ident, subject=subject, object=target), where='fact_id=?', params=(fact,))
    for table, column in (('kb_fact_trace', 'fact_id'), ('kb_fact_premise', 'fact_id'),
                          ('kb_fact_premise', 'premise_fact_id'),
                          *([(ontology.SUPPORT_TABLE, 'fact_id')] if ontology.has_support_table(db) else [])):
        write(db, table, changes={column: ident}, where=f'{column}=?', params=(fact,))
    return 'moved'


def merge_item(db, item, today):
    old, new = item['from'], item['to']
    if not str(item.get('reason') or '').strip():
        raise ValueError(f'{old}: the item gives no reason')
    despite = str(item.get('despite') or '').strip()
    check_item(db, old, new, despite)
    reason = f"merge of {old} into {new}: {item['reason']}" + (f' (despite: {despite})' if despite else '')
    counts = dict(meanings=db.execute('SELECT count(*) FROM kb_meaning WHERE entity_id=?', (old,)).fetchone()[0],
                  moved=0, withdrawn=0, joined=0, self_facts=[], rules=rename_in_rules(db, old, new, reason, today))
    write(db, 'kb_meaning', changes=dict(entity_id=new), where='entity_id=?', params=(old,))
    for row in db.execute(f"""SELECT {FACT_COLUMNS} FROM kb_fact WHERE subject=?1
            OR (object=?1 AND object_kind='entity') ORDER BY fact_id""", (old,)).fetchall():
        result = move_fact(db, row, old, new, reason, today)
        if result == 'self_facts':
            counts[result].append(list(row[1:4]))
        else:
            counts['withdrawn'] += result == 'joined'
            counts[result] += 1
    write(db, 'kb_entity', changes=dict(status='deprecated', replaced_by=new, valid_until=today), where='entity_id=?',
          params=(old,))
    # An entity that "from" replaced earlier now points to the active entity.
    write(db, 'kb_entity', changes=dict(replaced_by=new), where='replaced_by=?', params=(old,))
    return counts


def merge_entities(db, items, *, dry=False, today=None):
    """Merge each item in one transaction. Return (counts, skipped items with their cause)."""
    today = today or date.today().isoformat()
    total, skipped = dict(merged=0, meanings=0, moved=0, withdrawn=0, joined=0, self_facts=[], rules=0), []
    db.execute('BEGIN IMMEDIATE')
    try:
        db.execute('PRAGMA defer_foreign_keys=ON')
        for item in items:
            db.execute('SAVEPOINT item')
            try:
                counts = merge_item(db, item, today)
            except (ValueError, KeyError) as error:
                db.execute('ROLLBACK TO item')
                skipped.append(dict(item, error=str(error)))
            else:
                total['merged'] += 1
                for name, count in counts.items():
                    total[name] += count
            db.execute('RELEASE item')
        if db.execute('PRAGMA foreign_key_check(kb_fact_premise)').fetchone():
            raise ValueError('a fact premise names no stored fact')
        db.execute('ROLLBACK' if dry else 'COMMIT')
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
    return total, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('db', type=Path)
    parser.add_argument('merges', type=Path)
    parser.add_argument('--dry', action='store_true')
    parser.add_argument('--log', type=Path)
    lock_option(parser)
    args = parser.parse_args(argv)
    require_writer(args.db)     # before the lock file
    items = json.loads(args.merges.read_text(encoding='utf-8'))
    with Path(str(args.db.resolve(strict=True)) + '.source-batch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with closing(ontology.open_db(args.db, 'load', lock_seconds=args.lock_seconds)) as db:
            total, skipped = merge_entities(db, items, dry=args.dry)
            note = {} if args.dry else reasoning.run_note(db)
    if args.log and skipped:
        with args.log.open('a', encoding='utf-8') as log:
            log.writelines(json.dumps(item, ensure_ascii=False) + '\n' for item in skipped)
    print(json.dumps(dict(total, skipped=len(skipped), dry=args.dry, **note), ensure_ascii=False))
    for item in skipped:
        print(item['error'], file=sys.stderr)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except StoreFault as error:     # the writer of the collection, before or under the lock
        record_stop(error)
        raise SystemExit(str(error)) from None
