"""Merge stored entities that name one concept.

  merge_entities.py DB MERGES [--dry] [--log FILE]

MERGES holds a JSON list of {"from": ENTITY_ID, "to": ENTITY_ID, "reason": TEXT}. For each item the command does this:
  1. Each meaning of the entity "from" becomes a meaning of the entity "to". The meaning keeps its ID, its source and its
     forms.
  2. Each fact with "from" as subject or object takes "to". The fact ID follows from the new triple. When the new triple
     already exists, the fact leaves kb_fact, and the remaining fact takes each passage that states it (src_fact_passage).
  3. Each rule that names "from" in its pattern or its query names "to".
  4. The entity "from" stays with the status deprecated, replaced_by = "to" and valid_until = today.
     The views of the current entities then leave it out.
hist_record_withdrawal holds the earlier row of each changed or removed fact and of each changed rule, with the reason.

The command skips an item and logs the cause when one entity is unknown or already replaced, when a fact or a rule
uses "from" as a predicate, or when a derived fact needs a fact that would leave. The other items go on. All items form one transaction.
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
import ontology  # noqa: E402
import reasoning  # noqa: E402
from row_write import has_times, write  # noqa: E402

FACT_COLUMNS = 'fact_id,subject,predicate,object,object_kind,datatype,language'


def check_item(db, old, new):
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
    """Give the passages that state the assertion fact to the fact stored, with their dates, status and row times."""
    for support in reasoning.fact_supports(db, fact):
        table, where = ('kb_fact', 'fact_id=?1') if ontology._support_row(db, fact, support['passage_id']) is None else (
            ontology.SUPPORT_TABLE, 'fact_id=?1 AND passage_id=?2')
        times = db.execute(f'SELECT _created_at,_last_updated_at FROM {table} WHERE {where}',
                           (fact, support['passage_id'])[:where.count('?')]).fetchone() if has_times(db, table) else None
        values = support['passage_id'], support['valid_from'], support['valid_until'], support['annotations']
        if reasoning.fact_supports(db, stored):
            ontology.add_support(db, stored, *values, status=support['status'], times=times)
        elif support['status'] == 'active':
            ontology.state_fact(db, stored, *values)


def move_fact(db, row, old, new, reason, today):
    """Give one fact its new triple. Return 'moved' or 'withdrawn'."""
    fact, subject, predicate, obj, kind, datatype, language = row
    subject = new if subject == old else subject
    obj = new if kind == 'entity' and obj == old else obj
    terms = subject, predicate, obj, kind, datatype, language
    stored = reasoning.stored_fact_id(db, terms)
    if stored:
        used = db.execute('SELECT 1 FROM kb_fact_trace WHERE fact_id=?1 UNION '
                          'SELECT 1 FROM kb_fact_premise WHERE premise_fact_id=?1', (fact,)).fetchone()
        if used:
            raise ValueError(f'{old}: a derivation uses the fact {fact}')
        give_supports(db, fact, stored)
        if ontology.has_support_table(db):
            ontology._withdraw_row(db, ontology.SUPPORT_TABLE, 'fact_id=?', [fact], reason, today)
        ontology._withdraw_row(db, 'kb_fact', 'fact_id=?', [fact], reason, today)
        return 'withdrawn'
    ident = reasoning.fact_id(*terms)
    keep_earlier(db, 'kb_fact', 'fact_id=?', (fact,), reason, today)
    write(db, 'kb_fact', changes=dict(fact_id=ident, subject=subject, object=obj), where='fact_id=?', params=(fact,))
    for table, column in (('kb_fact_trace', 'fact_id'), ('kb_fact_premise', 'fact_id'),
                          ('kb_fact_premise', 'premise_fact_id'),
                          *([(ontology.SUPPORT_TABLE, 'fact_id')] if ontology.has_support_table(db) else [])):
        write(db, table, changes={column: ident}, where=f'{column}=?', params=(fact,))
    return 'moved'


def merge_item(db, item, today):
    old, new = item['from'], item['to']
    if not str(item.get('reason') or '').strip():
        raise ValueError(f'{old}: the item gives no reason')
    check_item(db, old, new)
    reason = f"merge of {old} into {new}: {item['reason']}"
    counts = dict(meanings=db.execute('SELECT count(*) FROM kb_meaning WHERE entity_id=?', (old,)).fetchone()[0],
                  moved=0, withdrawn=0, rules=rename_in_rules(db, old, new, reason, today))
    write(db, 'kb_meaning', changes=dict(entity_id=new), where='entity_id=?', params=(old,))
    for row in db.execute(f"""SELECT {FACT_COLUMNS} FROM kb_fact WHERE subject=?1
            OR (object=?1 AND object_kind='entity') ORDER BY fact_id""", (old,)).fetchall():
        counts[move_fact(db, row, old, new, reason, today)] += 1
    write(db, 'kb_entity', changes=dict(status='deprecated', replaced_by=new, valid_until=today), where='entity_id=?',
          params=(old,))
    # An entity that "from" replaced earlier now points to the active entity.
    write(db, 'kb_entity', changes=dict(replaced_by=new), where='replaced_by=?', params=(old,))
    return counts


def merge_entities(db, items, *, dry=False, today=None):
    """Merge each item in one transaction. Return (counts, skipped items with their cause)."""
    today = today or date.today().isoformat()
    total, skipped = dict(merged=0, meanings=0, moved=0, withdrawn=0, rules=0), []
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
    args = parser.parse_args(argv)
    items = json.loads(args.merges.read_text(encoding='utf-8'))
    with Path(str(args.db.resolve(strict=True)) + '.source-batch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with closing(ontology.open_db(args.db, 'load')) as db:
            db.execute('PRAGMA busy_timeout=120000')
            total, skipped = merge_entities(db, items, dry=args.dry)
    if args.log and skipped:
        with args.log.open('a', encoding='utf-8') as log:
            log.writelines(json.dumps(item, ensure_ascii=False) + '\n' for item in skipped)
    print(json.dumps(dict(total, skipped=len(skipped), dry=args.dry)))
    for item in skipped:
        print(item['error'], file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
