"""Command merge-kbs: merge the rows of one engineering-skills knowledge base database into another one.

Terms:
  into database: the database file of --into before the merge.
  from database: the database file of --from. The command adds its rows to the file of --into.
  output database: the file of --into after the merge.

The command runs only on a user request. No build step runs it. The build imports and merges no engineering-skills
knowledge base of the source list (sources.jsonl). kb/update_kbs.py adds the new package rows to the user copy of the
same knowledge base; this command merges two different knowledge bases. The command opens the from database
read-only.

One file: the command writes into the file of --into, in one transaction. An error, a full disk or a stopped process
leaves the content of before the command. The command writes no second database file: with an --output that names
another file, it computes the result, writes nothing, and the reply holds "written": false.

Schema: each table, column, index and view of the from database that the into database does not hold enters the
output database first (update_kbs._sync_schema). A table without the row time columns gets them
(row_write.add_time_columns).

Rows: the command reads the tables of the from database with parent tables first (order of the foreign keys). The
command reads the rows of each table through one SQLite cursor: no table loads whole into memory. For each from row:
  1. No output row with the same primary key: the command adds the from row with its row times.
  2. An output row with the same primary key and the same content: no change.
  3. An output row with the same primary key and another content: the output row keeps its values, with three
     exceptions. A null fillable column of the output row (ontology.FILLABLE) takes the from value. A JSON column of
     ontology.MERGEABLE (kb_meaning.definitions, kb_meaning.examples) takes the new language values of the from row
     (ontology.merge_language_values); kb_meaning.definition then holds the first value of definitions. The column
     kb_meaning.definition_mark is a code column (kb/marks.py): the command compares no value of it. Each other
     difference is a conflict, also a definition of a language with another stored definition. The result lists
     each conflict with the table, the key and the two values of each column.
  4. The insert breaks a UNIQUE constraint of the output table: the output row with the same unique values stands
     for the same record. A table with a primary key of one column that a foreign key of the from database
     references (except kb_entity) maps the from key to the output key: the child rows of the from database take
     the output key. The result lists each mapped key (remapped). Rule 3 holds for the output row of the mapped
     key: a null fillable column takes the from value, and each other content difference is a conflict.
     kb_entity: a from entity with the iri of an output entity and another entity_id is a record that needs a link
     (reason same_iri), and the from entity row stays out. The foreign key columns of the from rows that reference
     this entity (for example kb_meaning.entity_id and kb_entity.replaced_by) take the output entity_id, so each
     such row enters the output with a valid foreign key. The text columns of kb_fact name the entities without a
     foreign key: they keep the from entity_id, and the link gives the count of the output kb_fact rows that name
     it (facts). Each other constraint failure is a conflict, and the from row stays out.
The rules of the rows delete no row.

A fact that both databases assert keeps every passage that states it (src_fact_passage): the passage of the from
database enters as a further support with its dates, its annotations and its row times, and a difference of the passage
is no conflict. For a passage that both databases name, rule 3 compares its dates and its annotations. A fact
that the into database derived and the from database asserts becomes an assertion. After the rows, ontology.settle_fact writes the passage, the
dates and the annotations of kb_fact from the supports. A passage can hold several statements of one fact with other
dates or another applicability (support_key), and each one enters.

Records that need a link (result list links). The command writes no link: the user or a link agent reads the list
and writes each link or each change.
  - kb_entity, reason same_iri: rule 4.
  - kb_entity, reason same_canonical_form: an added from entity with a canonical form (normalized form and language)
    of an entity of the into database.
  - kb_meaning, reason entity_has_meaning_in_domain: an added from meaning of an entity that holds a meaning of the
    into database in the same domain. A concept keeps one meaning record for each domain.
Before the first change, the command puts the canonical forms and the meaning keys of the into database into temporary
tables, and it keeps the keys of the added entities and meanings in a third one: the link rules hold no table in memory.

After the rows: the command rebuilds the FTS5 search indexes when it added or changed a row
(update_kbs._rebuild_indexes). An output database with an ontology layer of an earlier package
(ontology.marks_upgrade_needed) then gets the current layer (update_kbs._upgrade_marks runs ontology.create), and the
result key marks_upgrade is true. Either input can give this state: the into database itself, the from
database through a column of an earlier layer (kb_meaning.definition_status). ontology.create runs every step of
ontology.upgrade. Two of these steps can delete rows of an earlier layer: drop_removed_tables drops the tables that
left the layer, and upgrade_decisions deletes each lexical form of a form decision that no meaning uses.
hist_record_withdrawal keeps each row of a dropped table and each deleted occurrence. Then the command runs
marks.apply (the marks and the vocabulary gap rows of the known unknowns), and lists the rows with a broken foreign
key (PRAGMA foreign_key_check) under foreign_key_problems. The key reasoning states that the last reasoning run of the
output is earlier than a changed assertion or rule.

Command:
  merge_kbs.py --into DB --from DB [--output DB]
The result is one JSON object on stdout. An error gives {"error": TEXT} on stderr and the exit code 2; the file of
--into is then unchanged.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import name_unread  # noqa: E402
import marks  # noqa: E402
import one_database  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402
from row_write import TIME_COLUMNS, add_time_columns, content_columns, has_times, time_tables, write  # noqa: E402
from update_kbs import _rebuild_indexes, _sync_schema, _upgrade_marks  # noqa: E402

SOURCE = 'merge_from'
# Tables that the remap rule of rule 4 (module text) leaves out. A same_iri link of kb_entity maps only the foreign
# key columns that reference kb_entity; the result lists it under links, not under remapped.
NO_REMAP = frozenset({'kb_entity'})
# Tables of the link rules: the command keeps the keys of their added rows in the temporary table merge_added.
LINK_TABLES = ('kb_entity', 'kb_meaning')
# Columns that code sets after each write (kb/marks.py). The command compares no value of them.
CODE_COLUMNS = {'kb_meaning': frozenset({'definition_mark'})}


def _primary_key(db, schema, table):
    """The primary key columns of a table, in key order; all content columns for a table without a primary key."""
    info = sorted((r for r in db.execute(f'PRAGMA {schema}.table_info({table})') if r[5]), key=lambda r: r[5])
    return [r[1] for r in info] or content_columns(db, f'{schema}.{table}')


def _foreign_keys(db, schema, table):
    """The foreign keys of one column of a table: list of (column, parent table, parent column or None)."""
    groups = {}
    for row in db.execute(f'PRAGMA {schema}.foreign_key_list({table})'):
        groups.setdefault(row[0], []).append(row)
    return [(rows[0][3], rows[0][2], rows[0][4]) for rows in groups.values() if len(rows) == 1]


def _table_order(db, tables):
    """The tables with each parent table (foreign key) before its child tables. A cycle keeps the name order."""
    parents = {t: {p for _, p, _ in _foreign_keys(db, SOURCE, t) if p in tables and p != t} for t in tables}
    order, done, open_ = [], set(), set()

    def visit(table):
        if table in done or table in open_:
            return
        open_.add(table)
        for parent in sorted(parents[table]):
            visit(parent)
        open_.discard(table)
        done.add(table)
        order.append(table)
    for table in sorted(tables):
        visit(table)
    return order


def _remap_tables(db, tables):
    """The tables of rule 4: a primary key of one column, a foreign key of a from table that references it, and no
    entry in NO_REMAP."""
    referenced = set()
    for table in tables:
        for _, parent, column in _foreign_keys(db, SOURCE, table):
            key = _primary_key(db, SOURCE, parent) if parent in tables else []
            if len(key) == 1 and column in (None, key[0]):
                referenced.add(parent)
    return {t for t in referenced if t not in NO_REMAP and
            sum(1 for r in db.execute(f'PRAGMA {SOURCE}.table_info({t})') if r[5]) == 1}


def _unique_match(db, table, row):
    """The output row (dict) that holds the values of a UNIQUE constraint of row (dict), or None."""
    for index in db.execute(f'PRAGMA main.index_list({table})').fetchall():
        if not index[2] or index[3] not in ('u', 'c'):
            continue
        columns = [r[2] for r in db.execute(f'PRAGMA main.index_info("{index[1]}")')]
        if None in columns or any(c not in row for c in columns):
            continue
        names = content_columns(db, f'main.{table}')
        found = db.execute(f'SELECT {",".join(names)} FROM main.{table} WHERE ' +
                           ' AND '.join(f'{c} IS ?' for c in columns), [row[c] for c in columns]).fetchone()
        if found is not None:
            return dict(zip(names, found))
    return None


def _language_columns(table, mine, theirs):
    """Rule 3 for the JSON columns of ontology.MERGEABLE. Return (changes, conflict columns, handled columns)."""
    changes, conflicts, handled = {}, [], set()
    for column, one_per_language in ontology.MERGEABLE.get(table, {}).items():
        if column not in mine or column not in theirs:
            continue
        handled.add(column)
        old, new = mine[column], theirs[column]
        if table == 'kb_meaning' and column == 'definitions':
            handled.add('definition')
            old = json.dumps(ontology.definition_values(mine.get('definition'), old), ensure_ascii=False)
            new = json.dumps(ontology.definition_values(theirs.get('definition'), new), ensure_ascii=False)
        merged, conflict = ontology.merge_language_values(old, new, one_per_language)
        if conflict:
            conflicts.append(column)
        if merged is not None:
            changes[column] = merged
            if table == 'kb_meaning' and column == 'definitions':
                first = json.loads(merged)[0]['@value']
                if first != mine.get('definition'):
                    changes['definition'] = first
    return changes, conflicts, handled


def _combine(table, mine, theirs):
    """Rule 3: the changes of the output row (mine) from the from row (theirs), and the columns in conflict."""
    if all(mine.get(c) == v for c, v in theirs.items() if c in mine):
        return {}, []
    if table == ontology.SUPPORT_TABLE and mine['status'] != theirs['status']:
        # The end of a withdrawn support is no value for an active one.
        return {}, [c for c, v in theirs.items() if mine[c] != v]
    changes, conflicts, handled = _language_columns(table, mine, theirs)
    fillable = ontology.FILLABLE.get(table, ((), ()))[1]
    for column, value in theirs.items():
        if column in handled or column in CODE_COLUMNS.get(table, ()) or column not in mine:
            continue
        if mine[column] == value:
            continue
        if mine[column] is None and column in fillable:
            changes[column] = value
            continue
        conflicts.append(column)
    return changes, conflicts


def _share_fact(db, source_fact, passage, mine, theirs, times):
    """Store the from passage of a fact that both databases hold. source_fact, passage: the IDs in the from database.
    mine, theirs: the kb_fact rows. Return (mine, theirs, stored) for rule 3: the values of the passage that both name,
    or equal values for a passage that is stored now. stored: True when the step wrote a support."""
    if theirs['origin'] != 'asserted' or not {'passage_id', 'annotations'} <= mine.keys():
        return mine, theirs, False
    fact, place = mine['fact_id'], theirs['passage_id']
    dates = [theirs.get(c) for c in ('valid_from', 'valid_until', 'annotations')]
    listed, table = set(), f'{SOURCE}.{ontology.SUPPORT_TABLE}'
    if content_columns(db, table):
        listed = {row[0] for row in db.execute(f'SELECT passage_id FROM {table} WHERE fact_id=?', (source_fact,))}
    if mine['origin'] == 'derived':
        ontology.state_fact(db, fact, place, *dates)
        return theirs, theirs, True
    if listed or place != mine['passage_id']:
        ontology.keep_first_support(db, fact)
    if passage in listed:
        # The merge of src_fact_passage compares this row.
        same = {c: mine[c] for c in ('passage_id', 'valid_from', 'valid_until', 'annotations')}
        return mine, {**theirs, **same}, False
    held = next((s for s in reasoning.fact_supports(db, fact) if s['passage_id'] == place), None)
    if held is None:
        ontology.add_support(db, fact, place, *dates, times=times)
        return mine, mine, True
    return {**mine, **{c: v for c, v in held.items() if c not in ('status', 'support_key')}}, theirs, False


def _write_changes(db, table, mine, changes, where, params):
    if table == 'kb_fact' and mine.get('origin') == 'asserted':
        ontology.change_support(db, mine['fact_id'], mine['passage_id'], changes)
    else:
        write(db, table, changes=changes, where=where, params=params)


def _conflict(result, table, key, mine, theirs, columns, reason):
    result['conflicts'].append(dict(table=table, key=key, reason=reason,
                                    columns={c: {'into': mine.get(c), 'from': theirs.get(c)} for c in columns}))


def _merge_table(db, table, remap, result):
    columns = content_columns(db, f'{SOURCE}.{table}')
    key = _primary_key(db, SOURCE, table)
    timed = has_times(db, f'{SOURCE}.{table}')
    references = [(c, p) for c, p, pc in _foreign_keys(db, SOURCE, table)
                  if p in remap and pc in (None, _primary_key(db, SOURCE, p)[0])]
    names = content_columns(db, f'main.{table}')
    counts = dict(added=0, unchanged=0, merged=0, remapped=0, conflicts=0, links=0)
    times = ',' + ','.join(TIME_COLUMNS) if timed else ''
    where = ' AND '.join(f'{k} IS ?' for k in key)

    def source_ids(row):
        return row[columns.index('fact_id')], row[columns.index('passage_id')]
    # The reads come from the attached from database and the writes go to main: the cursor streams the rows while
    # the loop writes.
    for row in db.cursor().execute(f'SELECT {",".join(columns)}{times} FROM {SOURCE}.{table}'):
        theirs = dict(zip(columns, row))
        for column, parent in references:
            theirs[column] = remap[parent].get(theirs[column], theirs[column])
        key_values = tuple(theirs[k] for k in key)
        key_record = dict(zip(key, key_values))
        found = db.execute(f'SELECT {",".join(names)} FROM main.{table} WHERE {where}', key_values).fetchone()
        if found is None:
            try:
                write(db, table, [theirs[c] for c in columns], columns=columns,
                      times=tuple(row[len(columns):]) if timed else (None, None))
            except sqlite3.IntegrityError as error:
                match = _unique_match(db, table, theirs) if 'UNIQUE' in str(error) else None
                if match is None:
                    counts['conflicts'] += 1
                    _conflict(result, table, key_record, {}, theirs, [], str(error))
                elif table == 'kb_entity':
                    counts['links'] += 1
                    remap.setdefault(table, {})[key_values[0]] = match['entity_id']
                    result['links'].append(dict(table=table, record=key_values[0], reason='same_iri',
                                                into=match['entity_id'], iri=theirs.get('iri')))
                elif table in remap:
                    target = match[key[0]]
                    remap[table][key_values[0]] = target
                    counts['remapped'] += 1
                    result['remapped'].append(dict(table=table, column=key[0], **{'from': key_values[0],
                                                                                  'into': target}))
                    # Rule 3 holds for the output record of the mapped key.
                    given = theirs
                    if table == 'kb_fact':
                        match, given, stored = _share_fact(db, *source_ids(row), match, theirs,
                                                           tuple(row[len(columns):]) or None)
                        counts['merged'] += stored
                    changes, differences = _combine(table, match, {c: v for c, v in given.items() if c != key[0]})
                    if changes:
                        try:
                            _write_changes(db, table, match, changes, f'{key[0]} IS ?', (target,))
                            counts['merged'] += 1
                        except sqlite3.IntegrityError:
                            differences = sorted(set(differences) | set(changes))
                    if differences:
                        counts['conflicts'] += 1
                        _conflict(result, table, {key[0]: target}, match, theirs, differences,
                                  f'the record of the from key {key_values[0]} has other values')
                else:
                    counts['conflicts'] += 1
                    _conflict(result, table, key_record, match, theirs,
                              [c for c in columns if c in match and match[c] != theirs[c]], str(error))
                continue
            counts['added'] += 1
            if table in LINK_TABLES:
                db.execute('INSERT INTO temp.merge_added(table_name,record) VALUES(?,?)', (table, key_values[0]))
            continue
        mine, stored = dict(zip(names, found)), False
        if table == 'kb_fact':
            mine, theirs, stored = _share_fact(db, *source_ids(row), mine, theirs, tuple(row[len(columns):]) or None)
            counts['merged'] += stored
        changes, differences = _combine(table, mine, theirs)
        if changes:
            try:
                _write_changes(db, table, mine, changes, where, key_values)
                counts['merged'] += 1
            except sqlite3.IntegrityError as error:
                differences = sorted(set(differences) | set(changes))
                _conflict(result, table, key_record, mine, theirs, differences, str(error))
                counts['conflicts'] += 1
                continue
        if differences:
            counts['conflicts'] += 1
            _conflict(result, table, key_record, mine, theirs, differences,
                      'the output row keeps the value of the into database')
        elif not changes and not stored:
            counts['unchanged'] += 1
    if any(counts[k] for k in counts if k != 'unchanged'):
        result['tables'][table] = counts
    for name in counts:
        result['totals'][name] = result['totals'].get(name, 0) + counts[name]


def _has_columns(db, schema, table, columns):
    names = {r[1] for r in db.execute(f'PRAGMA {schema}.table_info({table})')}
    return set(columns) <= names


def _has_forms(db, schema):
    """True when the schema holds the tables and columns of the canonical form query (CANONICAL)."""
    return (_has_columns(db, schema, 'kb_meaning', ['meaning_id', 'entity_id']) and
            _has_columns(db, schema, 'kb_meaning_form', ['meaning_id', 'form_id', 'form_type']) and
            _has_columns(db, schema, 'kb_lexical_form', ['form_id', 'normalized', 'language']))


CANONICAL = ("SELECT DISTINCT m.entity_id,f.normalized,f.language FROM {s}.kb_meaning m JOIN {s}.kb_meaning_form mf "
             "ON mf.meaning_id=m.meaning_id AND mf.form_type='canonical' JOIN {s}.kb_lexical_form f "
             "ON f.form_id=mf.form_id")


def _before_the_merge(db):
    """Put the keys of the into database that the link rules read into temporary tables. Return (forms, meanings): True for
    each table that the function wrote."""
    db.execute('CREATE TEMP TABLE merge_added(table_name TEXT NOT NULL, record)')
    forms, meanings = _has_forms(db, 'main'), _has_columns(db, 'main', 'kb_meaning', ['meaning_id', 'entity_id', 'domain_id'])
    if forms:
        db.execute('CREATE TEMP TABLE into_form AS ' + CANONICAL.format(s='main'))
        db.execute('CREATE INDEX temp.into_form_key ON into_form(normalized,language)')
    if meanings:
        db.execute('CREATE TEMP TABLE into_meaning AS SELECT meaning_id,entity_id,domain_id FROM main.kb_meaning')
        db.execute('CREATE INDEX temp.into_meaning_key ON into_meaning(entity_id,domain_id)')
    return forms, meanings


def _links(db, result, forms, meanings):
    """The link rules same_canonical_form and entity_has_meaning_in_domain (module text), and the count of the
    kb_fact rows of each same_iri link. forms, meanings: the result of _before_the_merge."""
    added = 'SELECT record FROM temp.merge_added WHERE table_name=? ORDER BY rowid'
    if forms:
        mine = CANONICAL.format(s='main') + ' WHERE m.entity_id=?'
        theirs = 'SELECT entity_id FROM temp.into_form WHERE normalized IS ? AND language IS ?'
        for (entity,) in db.cursor().execute(added, ('kb_entity',)):
            seen = set()
            for _, normalized, language in db.execute(mine, (entity,)).fetchall():
                found = {r[0] for r in db.execute(theirs, (normalized, language))}
                others = sorted(found - {entity} - seen)
                if others:
                    seen.update(others)
                    result['links'].append(dict(table='kb_entity', record=entity, reason='same_canonical_form',
                                                into=others, normalized=normalized, language=language))
    if meanings:
        for (meaning,) in db.cursor().execute(added, ('kb_meaning',)):
            entity, domain = db.execute('SELECT entity_id,domain_id FROM main.kb_meaning WHERE meaning_id=?',
                                        (meaning,)).fetchone()
            others = [r[0] for r in db.execute('SELECT meaning_id FROM temp.into_meaning WHERE entity_id IS ? '
                                               'AND domain_id IS ? ORDER BY meaning_id', (entity, domain))]
            if others:
                result['links'].append(dict(table='kb_meaning', record=meaning, reason='entity_has_meaning_in_domain',
                                            into=others, entity_id=entity, domain_id=domain))
    if _has_columns(db, 'main', 'kb_fact', ['subject', 'predicate', 'object']):
        for link in result['links']:
            if link['reason'] == 'same_iri':
                link['facts'] = db.execute('SELECT count(*) FROM main.kb_fact WHERE subject=? OR predicate=? OR '
                                           'object=?', (link['record'],) * 3).fetchone()[0]


def merge(into_db, from_db, output=None):
    """Merge the from database into the into database in one transaction (module text). Return the result record.

    output: the into database or None. With another file, the function computes the result and writes nothing."""
    into_db, from_db = Path(into_db), Path(from_db)
    for path in (into_db, from_db):
        if not path.is_file():
            raise ValueError(f'{path}: no such file')
    if into_db.resolve() == from_db.resolve():
        raise ValueError(f'{into_db}: --into and --from name the same file')
    result = dict(into=str(into_db), output=str(into_db), tables={}, totals={}, conflicts=[], remapped=[], links=[])
    result['from'] = str(from_db)
    db = one_database.open_whole(into_db, (SOURCE, from_db))
    try:
        known = _before_the_merge(db)
        result['time_columns_added'] = add_time_columns(db)
        result['created'], result['columns_added'] = _sync_schema(db, SOURCE)
        add_time_columns(db)
        if ontology.has_support_table(db):
            ontology.add_support_table(db)
        tables = set(time_tables(db, SOURCE))
        remap = {t: {} for t in _remap_tables(db, tables)}
        if 'kb_entity' in tables:
            remap['kb_entity'] = {}
        for table in _table_order(db, tables):
            _merge_table(db, table, remap, result)
        if ontology.has_support_table(db):
            for fact, in db.execute(f"SELECT DISTINCT fact_id FROM main.{ontology.SUPPORT_TABLE} JOIN main.kb_fact "
                                    "USING(fact_id) WHERE origin='asserted'").fetchall():
                ontology.settle_fact(db, fact)
        _links(db, result, *known)
        if result['totals'].get('added') or result['totals'].get('merged'):
            result['indexes_rebuilt'] = _rebuild_indexes(db)
        if _upgrade_marks(db):
            result['marks_upgrade'] = True
        result['marks'] = marks.apply(db)
        result['foreign_key_problems'] = [dict(table=r[0], rowid=r[1], parent=r[2])
                                          for r in db.execute('PRAGMA main.foreign_key_check')]
        result.update(reasoning.run_note(db))
        one_database.finish(db, into_db, output, result, f'kb/merge_kbs.py --into {into_db} --from {from_db}')
    finally:
        db.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--into', type=Path, required=True, help='database file that takes the rows')
    parser.add_argument('--from', dest='source', type=Path, required=True, help='database file that gives the rows')
    parser.add_argument('--output', type=Path,
                        help='the file of --into; with another file the command writes no database and reports the result only')
    args = parser.parse_args(argv)
    name_unread(args.source)
    result = merge(args.into, args.source, args.output)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:  # Each error gives the exit code 2 of the module text.
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}' if not isinstance(
            error, (OSError, ValueError, sqlite3.Error)) else str(error)}), file=sys.stderr)
        sys.exit(2)
