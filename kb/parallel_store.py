"""Write one change into the SQLite file and into the PostgreSQL collection of a knowledge base.

A collection has this mode with the route `parallel` in storage.json. kb/collection_load.py calls this module.

A command runs on the file, in one transaction. Temporary triggers name the changed rows. Before the end of the transaction, the
journal of kb/storage_state.py gets the operation ID, the input, the changed rows, the rows that they need and the state of both
stores. Then the file ends its transaction, and one transaction on the server writes the rows with the receipt kb_operation.
A store without an answer leaves the entry open. The next write and the command settle send the open part with the same ID.
"""
import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import uuid

import collection_store as store
from collection_store import StoreFault
import storage_state

FILE, SERVER = 'file', 'server'
# A comparison of two records leaves these columns out: each store writes its own values.
OWN_COLUMNS = ('run_id', '_created_at', '_last_updated_at')
# The tables of a file that never go to the server: the replaced rows, the original shared records and the private notes.
LOCAL_TABLES = ('hist_replaced_row', 'kb_shared_base', 'private_record', 'private_reference')
SENT = 1_000        # rows of one statement
# The column of a source that can name a place on this computer, and the value that the server gets in its place (kb/publication.py does the same).
EMPTIED = {'document_edition': ('url', ''), 'src_edition_evidence': ('acquisition_json', '{}')}


def content(row):
    """The values of a record that the comparison of two stores reads, or None."""
    return None if row is None else {name: value for name, value in row.items() if name not in OWN_COLUMNS}


def key_of(table):
    """The columns that name a row of a table on both stores. A rowid belongs to one store."""
    return table['key'] or [column['name'] for column in table['columns'] if column['name'] not in OWN_COLUMNS]


def file_tables(db):
    import sqlite_forms
    return {name: table for name, table in sqlite_forms.layout(db)[0].items() if name not in LOCAL_TABLES and not table.get('copied_index')}


def coded(value):
    from postgres_writer import plain
    return plain(value) if isinstance(value, bytes) else value


def decoded(value):
    from postgres_writer import Undecoded
    if isinstance(value, dict):
        return bytes.fromhex(value['bytes']) if 'bytes' in value else Undecoded(bytes.fromhex(value['text_bytes']))
    return value


class Capture:
    """The changed rows of one transaction on a file. seen_TABLE holds the first state of each touched row."""

    def __init__(self, db):
        from sqlite_forms import lite as name_of
        self.db, self.tables, self.name_of = db, file_tables(db), name_of
        db.execute('PRAGMA recursive_triggers=ON')       # INSERT OR REPLACE then runs the trigger of the removed row
        for name, table in self.tables.items():
            columns, key = [name_of(column['name']) for column in table['columns']], [name_of(column) for column in key_of(table)]
            seen, listed = name_of('seen_' + name), ','.join(columns)
            db.execute(f'CREATE TEMP TABLE {seen}({listed},_held)')
            db.execute(f'CREATE INDEX temp.{name_of("seen_key_" + name)} ON {seen}({",".join(key)})')
            absent = lambda side: f"NOT EXISTS(SELECT 1 FROM {seen} s WHERE {' AND '.join(f's.{column} IS {side}.{column}' for column in key)})"
            held = f"INSERT INTO {seen}({listed},_held) SELECT {','.join('old.' + column for column in columns)},1 WHERE {absent('old')};"
            new = f"INSERT INTO {seen}({','.join(key)},_held) SELECT {','.join('new.' + column for column in key)},0 WHERE {absent('new')};"
            for event, body in (('INSERT', new), ('UPDATE', held + ' ' + new), ('DELETE', held)):
                db.execute(f'CREATE TEMP TRIGGER {name_of(f"seen_{event.lower()}_{name}")} AFTER {event} ON main.{name_of(name)} BEGIN {body} END')

    def clear(self):
        """Start the next transaction: no row changed in it."""
        for name in self.tables:
            self.db.execute(f'DELETE FROM temp.{self.name_of("seen_" + name)}')

    def row(self, name, key):
        """The present row of a table with the values of its key, or None."""
        return row_of(self.db, self.tables[name], key)

    def changes(self):
        """[(table, key, row before or None, row after or None)] of each row whose content changed."""
        found = []
        for name, table in self.tables.items():
            columns, key = [column['name'] for column in table['columns']], key_of(table)
            listed = ','.join(map(self.name_of, columns))
            for *values, held in rows_of(self.db, f'SELECT {listed},_held FROM temp.{self.name_of("seen_" + name)}'):
                seen = dict(zip(columns, values))
                ident = [seen[column] for column in key]
                before, after = seen if held else None, self.row(name, ident)
                if content(before) != content(after):
                    found.append((name, ident, before, after))
        return found


def rows_of(db, sql, values=()):
    """The rows of a file without a row factory. A text that is no UTF-8 comes as Undecoded."""
    from postgres_writer import read_rows
    factory, db.row_factory = db.row_factory, None
    try:
        return read_rows(db, sql, values)
    finally:
        db.row_factory = factory


def row_of(db, table, key, columns=None):
    """The row of a table of a file with the values of key in the columns (default: the key of the table), or None."""
    from sqlite_forms import lite as name_of
    names = [column['name'] for column in table['columns']]
    found = rows_of(db, f"SELECT {','.join(map(name_of, names))} FROM main.{name_of(table['name'])} WHERE "
                        + ' AND '.join(f'{name_of(column)} IS ?' for column in columns or key_of(table)) + ' LIMIT 1', tuple(key))
    return dict(zip(names, found[0])) if found else None


def needed_rows(db, tables, rows):
    """[(table, key, row)] of the records of the file that rows need: the target of each reference, the entities of a fact, and the rule, the
    trace and the premises of a derived fact. rows: (table, row)."""
    import sqlite_forms
    sqlite_forms.resolve(tables)
    found, waiting = {}, list(rows)

    def need(name, columns, values):
        table = tables.get(name)
        if table is None or any(value is None for value in values):
            return
        row = row_of(db, table, values, columns)
        if row is not None:
            ident = name, json.dumps([coded(row[column]) for column in key_of(table)])
            if ident not in found:
                found[ident] = row
                waiting.append((name, row))
    while waiting:
        name, row = waiting.pop()
        for columns, parent, targets in tables[name]['references']:
            need(parent, targets, [row[column] for column in columns])
        if name != 'kb_fact':
            continue
        for term in (row['subject'], row['predicate'], *([row['object']] if row['object_kind'] == 'entity' else [])):
            need('kb_entity', ['entity_id'], [term])
        for child in ('kb_fact_trace', 'kb_fact_premise') if row['origin'] == 'derived' else ():
            table = tables.get(child)
            for key in rows_of(db, f"SELECT {','.join(key_of(table))} FROM main.{child} WHERE fact_id=?", (row['fact_id'],)) if table else ():
                need(child, key_of(table), list(key))
    return [(name, json.loads(ident), row) for (name, ident), row in found.items()]


# The journal: one entry of kb/storage_state.py for each write that a store did not confirm

def is_entry(row):
    return isinstance(row.get('stores'), dict)


def entries(target):
    return [row for row in storage_state.open_writes(target.project, target.collection) if is_entry(row)]


def packed(rows):
    """The JSON form of changed or needed rows."""
    return [[name, *([None if part is None else {column: coded(value) for column, value in part.items()} if isinstance(part, dict) else list(map(coded, part))
                      for part in parts])] for name, *parts in rows]


def unpacked(rows):
    return [(name, *([None if part is None else {column: decoded(value) for column, value in part.items()} if isinstance(part, dict) else list(map(decoded, part))
                      for part in parts])) for name, *parts in rows]


def given_input(args):
    """What the command reads, so that a later call can run it again."""
    if args.action == 'sources':
        return dict(out=str(args.out.absolute()), source_list=str(args.source_list.absolute()), domain=args.domain, domain_label=args.domain_label)
    if args.action == 'ingest':
        return {}
    return dict(data=json.loads(Path(args.file).read_text(encoding='utf-8')), update=getattr(args, 'update', False), source_id=getattr(args, 'source_id', None))


def entry_of(target, operation, given, stores, **more):
    return dict(operation_id=operation.ident, command=operation.command, kb=target.kb, collection=target.collection, input_sha256=operation.input,
                input=given, started_at=(operation.record or {}).get('started_at') or storage_state.text_of(storage_state.now()), stores=stores, **more)


# The part of the server

class Part:
    """The receipt of one entry in kb_operation (collection_load.Operation gives the receipt of a write to the server only)."""

    def __init__(self, session, ident, command, digest):
        self.session, self.values, self.base = session, [ident, command, digest], None

    def begin(self):
        pass        # the journal holds the entry already

    def require_new(self):
        from collection_load import Settled
        rows = self.session.run('SELECT command,input_sha256,revision,ended FROM kb_operation WHERE operation_id=%s ORDER BY committed_at', self.values[:1])
        if any(row['ended'] for row in rows):
            if [rows[0]['command'], rows[0]['input_sha256']] != self.values[1:]:
                raise StoreFault('operation', f'the operation ID {self.values[0]} belongs to another write (command {rows[0]["command"]}) with another input')
            raise Settled(rows)
        self.base = self.session.one('SELECT revision FROM kb_state')

    def receipt(self, revision, ended=True):
        self.session.run('INSERT INTO kb_operation(operation_id,command,input_sha256,base_revision,revision,ended) VALUES(%s,%s,%s,%s,%s,%s) '
                         'ON CONFLICT (operation_id,revision) DO UPDATE SET ended=EXCLUDED.ended', [*self.values, self.base, revision, ended])

    def committed(self, revision):
        pass


class Delivery:
    """The rows of one entry in one transaction of the server."""

    def __init__(self, db, project, update=False):
        from harness.library import own_places
        self.db, self.update, self.own_paths = db, update, own_places(project)
        self.written, self.needed, self.equal, self.different, self.absent, self.held, self.refused, self.withheld = {}, {}, 0, [], [], [], [], []

    def reply(self):
        row = dict(written=self.written, needed=self.needed, equal=self.equal)
        row.update({name: value for name in ('different', 'absent', 'held', 'refused', 'withheld') if (value := getattr(self, name))})
        return row

    def stored(self, name, keys):
        """{key text: row} of the present rows of a table of the server."""
        from postgres_writer import column_list, form, quoted
        table, found = self.db.tables[name], {}
        key, names = key_of(table), [column['name'] for column in table['columns']]
        kinds = {column['name']: column['kind'] for column in table['columns']}
        from psycopg import sql
        for start in range(0, len(keys), SENT):
            part = keys[start:start + SENT]
            arrays = sql.SQL(',').join(sql.SQL('%s::' + kinds[column] + '[]') for column in key)
            where = sql.SQL(' AND ').join(form('t.{0} IS NOT DISTINCT FROM k.{0}', quoted(column)) for column in key)
            query = form('SELECT {} FROM {} t JOIN unnest({}) AS k({}) ON {}', sql.SQL(',').join(form('t.{}', quoted(column)) for column in names), quoted(name), arrays,
                         column_list(key), where)
            for row in self.db.send(query, [list(values) for values in zip(*part)]).rows:
                row = dict(zip(names, row))
                found[text_of(row[column] for column in key)] = row
        return found

    def check(self, name, key, row):
        """False for a row that the server cannot hold and for a row with a private text. The reply names it."""
        from harness.library import private_findings
        from postgres_writer import REASONS, value_cause
        kinds = {column['name']: column['kind'] for column in self.db.tables[name]['columns']}
        for column, value in row.items():
            cause = value_cause(kinds[column], value) if column in kinds else None
            if cause:
                self.refused.append(dict(table=name, key=[coded(part) for part in key], column=column, cause=cause, reason=REASONS[cause]))
                return False
            if isinstance(value, str) and (rows := private_findings('text', value.encode(), self.own_paths)):
                self.held.append(dict(table=name, key=key, column=column, rule=rows[0]['rule'], reason='a private text stays in the file'))
                return False
        return True

    def without_place(self, name, key, row):
        """The row for the server: the column of EMPTIED gives no place on this computer."""
        from harness.library import private_findings
        column, other = EMPTIED.get(name, (None, None))
        value = row.get(column) if row else None
        if not isinstance(value, str) or not value.startswith('file:') and not private_findings('text', value.encode(), self.own_paths):
            return row
        self.withheld.append(dict(table=name, key=key, column=column, reason='it names a place on this computer'))
        return {**row, column: other}

    def insert(self, rows, count):
        """Insert rows [(table, key, row)]. The references of the rows of one part can stand in any order."""
        import sqlite3 as errors
        from postgres_writer import column_list, form, quoted
        from psycopg import sql
        groups = {}
        for name, key, row in rows:
            columns = tuple(column for column in self.db.names[name] if column in row)
            groups.setdefault((name, columns), []).append((key, row))
        if not groups:
            return

        def write(name, columns, parts):
            query = form('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING', quoted(name), column_list(columns), sql.SQL(','.join(['%s'] * len(columns))))
            self.db.send(query, [[row[column] for column in columns] for _, row in parts], many=True)

        def tried(run):
            self.db.send('SAVEPOINT delivery')
            try:
                self.db.send('SET CONSTRAINTS ALL DEFERRED')
                run()
                self.db.send('SET CONSTRAINTS ALL IMMEDIATE')
            except errors.Error as error:
                self.db.send('ROLLBACK TO SAVEPOINT delivery')
                return error
            self.db.send('RELEASE SAVEPOINT delivery')

        def all_of():
            for (name, columns), parts in groups.items():
                write(name, columns, parts)
        done = [(name, columns, part) for (name, columns), parts in groups.items() for part in parts]
        if tried(all_of) is not None:
            # One row has a fault: each row gets its own statement, and a row that waits for another one comes again while one of them enters.
            waiting, done = done, []
            while waiting:
                left = []
                for name, columns, part in waiting:
                    error = tried(lambda: write(name, columns, [part]))
                    if error is None:
                        done.append((name, columns, part))
                    else:
                        left.append((name, columns, part, error))
                if len(left) == len(waiting):
                    self.refused += [dict(table=name, key=part[0], column=None, cause='server', reason=str(error)) for name, _, part, error in left]
                    break
                waiting = [row[:3] for row in left]
        for name, _, _ in done:
            count[name] = count.get(name, 0) + 1

    def change(self, name, key, columns, row):
        """Set columns of a stored row, or delete it with row None."""
        from postgres_writer import form, quoted
        from psycopg import sql
        where = sql.SQL(' AND ').join(form('{} IS NOT DISTINCT FROM %s', quoted(column)) for column in key_of(self.db.tables[name]))
        self.db.send('SAVEPOINT delivery')
        try:
            if row is None:
                self.db.send(form('DELETE FROM {} WHERE {}', quoted(name), where), key)
            else:
                self.db.send(form('UPDATE {} SET {} WHERE {}', quoted(name), sql.SQL(',').join(form('{}=%s', quoted(column)) for column in columns), where),
                             [*(row[column] for column in columns), *key])
        except sqlite3.Error as error:
            self.db.send('ROLLBACK TO SAVEPOINT delivery')
            self.refused.append(dict(table=name, key=key, column=None, cause='server', reason=str(error)))
            return
        self.db.send('RELEASE SAVEPOINT delivery')
        self.written[name] = self.written.get(name, 0) + 1

    def apply(self, changes, needs):
        """Write the changes [(table, key, before, after)] and the absent needed rows [(table, key, row)]."""
        changes = [(name, key, self.without_place(name, key, before), self.without_place(name, key, after)) for name, key, before, after in changes]
        needs, by_table = [(name, key, self.without_place(name, key, row)) for name, key, row in needs], {}
        for name, key, *_ in (*changes, *needs):
            by_table.setdefault(name, []).append(key)
        stored = {(name, ident): row for name, keys in by_table.items() if name in self.db.tables for ident, row in self.stored(name, keys).items()}
        present = lambda name, key: stored.get((name, text_of(key)))
        own = {(name, text_of(key)) for name, key, *_ in changes}
        self.insert([(name, key, row) for name, key, row in needs if present(name, key) is None and (name, text_of(key)) not in own and self.check(name, key, row)], self.needed)
        new, removed = [], []
        for name, key, before, after in changes:
            row = present(name, key)
            if after is None:
                if row is None:
                    self.absent.append(dict(table=name, key=key))
                else:
                    removed.append((name, key))
            elif row is None:
                if self.check(name, key, after):
                    new.append((name, key, after))
            else:
                self.correct(name, key, before, after, row)
        # A row leaves after the rows that name it. A row that another row still names stays, and the reply names it.
        order = list(self.db.tables)
        for name, key in sorted(removed, key=lambda item: -order.index(item[0])):
            self.change(name, key, (), None)
        self.insert(new, self.written)

    def correct(self, name, key, before, after, row):
        """Bring a changed record to a row that the server holds already."""
        shared = [column for column in after if column in row]
        plain = lambda record: {column: record[column] for column in shared if column not in OWN_COLUMNS} if record is not None else None
        if plain(row) == plain(after):
            self.equal += 1
            return
        if not self.check(name, key, after):
            return
        if name == 'kb_fact' and (before is None or plain(row) != plain(before)) and self.support(after, row):
            self.written[name] = self.written.get(name, 0) + 1
            return
        if self.update or before is not None and plain(row) == plain(before):
            self.change(name, key, [column for column in shared if row[column] != after[column] and column not in ('_created_at', 'run_id')], after)
        else:
            self.different.append(dict(table=name, key=key, result='CONFLICT', columns=[column for column in plain(row) if row[column] != after[column]]))

    def support(self, after, row):
        """Give the equal fact of the server the passage of the file as a further source. False when the records differ in more than their source."""
        import ontology
        triple = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language')
        if after['origin'] != 'asserted' or any(row[column] != after[column] for column in triple) or after['passage_id'] == row['passage_id'] and row['origin'] == 'asserted':
            return False
        values = after['fact_id'], after['passage_id'], after['valid_from'], after['valid_until'], after['annotations']
        ontology.state_fact(self.db, *values) if row['origin'] == 'derived' else ontology.add_support(self.db, *values)
        return True


def text_of(values):
    from postgres_writer import row_text
    return row_text(list(values))


def send(target, entry):
    """Write an entry on the server in one transaction. Return its part of the reply. A second call with the same entry writes nothing."""
    import collection_load
    import ontology
    changes, needs = unpacked(entry['changes']), unpacked(entry['needs'])
    with collection_load.server_writer(target) as found:
        if found is None:
            raise StoreFault('writer', f'the server holds no active collection {target.collection}: kb/collection_load.py switch --to parallel makes an empty one')
        db, session = found[0], found[0].session
        reply = dict(state='committed')
        if changes or needs:
            ontology.create(db)         # the present form of the tables, in a transaction of its own
            absent = {name for name, *_ in (*changes, *needs)} - db.tables.keys()
            if absent:
                db.update_layer(';\n'.join(entry['forms'][name] for name in entry['forms'] if name in absent) + ';')
                db.commit()
            db.operation = Part(session, entry['operation_id'], entry['command'], entry['input_sha256'])
            delivery = Delivery(db, target.project, entry['input'].get('update', False))
            try:
                db.start()
                delivery.apply(changes, needs)
                db.commit()
                reply.update(delivery.reply())
            except collection_load.Settled as known:
                reply.update(settled=True, revisions=[row['revision'] for row in known.rows])
            finally:
                db.rollback() if db.in_transaction and session.broken is None else None
                db.operation = None
        if entry.get('server_data'):
            held, other = split(db, entry['server_data'])
            ontology.create(db)
            db.operation = Part(session, entry['operation_id'] + ':server', entry['command'], entry['input_sha256'])
            try:
                if any(name in held for name in WITHDRAWALS):
                    reply['removed'] = ontology.withdraw(db, held)['removed']
            except collection_load.Settled:
                reply['settled'] = True
            finally:
                db.rollback() if db.in_transaction and session.broken is None else None
                db.operation = None
            reply['in_no_store'] = [dict(list=name, item=item) for name in WITHDRAWALS for item in other.get(name, ())]
        reply['revision'] = session.one('SELECT revision FROM kb_state')
    return reply


# The part of the file

def withdrawal_rows(field, item):
    """(table, conditions, values) of the rows that one item of a withdrawal names, as ontology.withdraw selects them."""
    import ontology
    if field == 'forms':
        found = [('meaning_id', item['meaning_id']), ('form_id', ontology.form_id(item['written_form'], item['language'])),
                 *([('form_type', item['form_type'])] if item.get('form_type') else [])]
        table = 'kb_meaning_form'
    elif field == 'occurrences':
        table = 'src_entity_occurrence'
        found = [('occurrence_id', item['occurrence_id'])] if item.get('occurrence_id') else [
            ('passage_id', item['passage_id']), ('form_id', ontology.form_id(item['written_form'], item['language'])), ('start_offset', item.get('start_offset'))]
    elif field == 'decisions':
        table, found = 'tmp_build_form_decision', list(zip(ontology.DECISION_KEY, ontology.decision_key(item)))
    else:
        table = 'tmp_build_term_candidate'
        found = [('normalized', ontology.normalize(item['term'])), *([('document_id', item['document_id'])] if item.get('document_id') else [])]
    return table, ' AND '.join(f'{name} IS ?' for name, _ in found), tuple(value for _, value in found)


WITHDRAWALS = ('forms', 'occurrences', 'decisions', 'candidates')


def split(db, data):
    """(the part of a withdrawal whose records the store holds, the other items). The first one keeps each further key of data."""
    held, other = {key: value for key, value in data.items() if key not in WITHDRAWALS}, {}
    for field in WITHDRAWALS:
        for item in data.get(field) or ():
            table, where, values = withdrawal_rows(field, item)
            found = db.execute(f'SELECT 1 FROM {table} WHERE {where} LIMIT 1', values).fetchone()
            (held if found else other).setdefault(field, []).append(item)
    return held, other


def withdraw(db, data):
    """Withdraw the records that the file holds. The write to the server withdraws the others there, and it names an item that no store holds."""
    import ontology
    if not isinstance(data.get('reason'), str) or not data['reason'].strip():
        raise ValueError('withdraw needs a reason')
    held, other = split(db, data)
    db.both.other = {**{key: value for key, value in data.items() if key not in WITHDRAWALS}, **other} if other else None
    return ontology.withdraw(db, held)


def asked_rows(db, tables, data):
    """(table, key) of the records that a load names with their own ID. The server gets each of them, also one that the file held before."""
    import ontology
    from rule_evaluation import fact_id
    found = []
    if not isinstance(data, dict):
        return found
    for field, name in ontology.OWN_KEYS.items():
        for record in data.get(field) or ():
            if isinstance(record, dict) and isinstance(record.get(name), str):
                key = [record[name]] + ([record.get('version')] if field == 'rules' else [])
                if len(key) == len(key_of(tables[ontology.RECORD_LISTS[field]])):
                    found.append((ontology.RECORD_LISTS[field], key))
    for record in data.get('facts') or ():
        if isinstance(record, dict) and isinstance(record.get('triple'), list) and len(record['triple']) == 3:
            kind = record.get('object_kind', 'entity')
            try:
                found.append(('kb_fact', [fact_id(*record['triple'], kind, record.get('datatype'), record.get('language'))]))
            except (TypeError, ValueError):
                continue        # the loader names the fault of this record
    return found


class Both:
    """The state of one command that writes both stores."""

    def __init__(self, capture):
        self.capture, self.other = capture, None


@contextmanager
def file_of(target, update=False):
    """The file of the collection in one open transaction, with the capture of its changes. An exception gives the earlier content back."""
    import ontology
    import passages
    path = target.file()
    with store.both_stores(path):
        passages.use_checks(passages.kb_checks(path))
        with closing(ontology.open_db(path, 'update' if update else 'load', lock_seconds=target.lock_seconds())) as db:
            ontology.use_as_of(db, ontology.stated_as_of())
            ontology.public_only(db)
            ontology.create(db)         # the present form of the tables, before the capture
            db.both = Both(Capture(db))
            db.begin_whole()
            yield db, path


def in_file(target, entry):
    """True when the file holds the changes of an entry, False when it holds none of them. The call waits for a running transaction."""
    path = target.file()
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=store.lock_wait(target.lock_seconds()))) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            tables, held = file_tables(db), False
            for name, key, before, after in unpacked(entry['changes']):
                if name in tables:
                    present = content(row_of(db, tables[name], key))
                    if present == content(before) and before != after:
                        return False
                    held = True
            return held or not entry['changes']
        finally:
            db.rollback()


def update_entry(target, entry, **stores):
    entry['stores'] = {**entry['stores'], **stores}
    return storage_state.begin_write(target.project, {name: value for name, value in entry.items() if name not in ('version', 'state')})


# One write

@contextmanager
def writer(target, args, operation, update=False):
    """(connection, path for the side files, reply parts) of a command that writes both stores: collection_load.writer_of gives it."""
    if args.generation is not None:
        raise StoreFault('writer', 'the route parallel has two stores, and --generation names the generation of one writer: the command wrote nothing')
    target.profile()
    cause, earlier = None, {}
    if operation.replayed is None:
        operation.look_for_open()
        left, present = open_files(target), {row['operation_id']: row for row in entries(target)}
        operation.record = known = present.get(operation.ident)
        waits = next((reason for ident, reason in left.items() if ident in present), None)
        if known is not None and known['stores'][FILE] == 'committed':
            raise operation.settled(reply_of(target, operation, deliver(target, known)))
        if known is not None and known['stores'][SERVER] == 'committed':
            raise operation.settled(reply_of(target, operation, file_waits(known, waits, True)))
        if operation.asked and known is None:
            confirmed(target, operation)
        # The file takes the writes in their order, so this write also waits for it.
        cause = StoreFault('lock', waits) if waits else None
        if refused := {ident: reason for ident, reason in left.items() if reason and ident not in present}:
            earlier['file_refused'] = refused
    try:
        if cause is None:
            opened = file_of(target, update)
            db, path = opened.__enter__()
    except (StoreFault, sqlite3.OperationalError) as fault:
        if operation.replayed is not None or not silent(fault):
            raise
        cause = fault
    if cause is not None:
        with on_server(target, args, operation, cause, update) as found:
            yield found
            found[2].update(earlier)
        return
    try:
        import ontology
        reply = dict(copy='parallel', operation_id=operation.ident, **earlier)
        yield db, path, reply
        reply.update(ontology.reasoning.run_note(db))
        entry = finish(target, args, operation, db)
    except BaseException as error:
        if not opened.__exit__(type(error), error, error.__traceback__):
            raise
    else:
        opened.__exit__(None, None, None)
    ontology.keep_file_check(path)
    reply.update(deliver(target, entry))


def silent(fault):
    """True for a file that gives no answer: another program holds it, or the computer does not open or write it."""
    if isinstance(fault, StoreFault):
        return fault.cause in ('absent', 'lock')
    return getattr(fault, 'sqlite_errorcode', 0) & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_IOERR,
                                                            sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_FULL)


def file_waits(entry, reason, kept, **more):
    """The keys of the reply for a write that only the server holds."""
    note = 'The next write, or settle, runs the command on the file with the same ID' if kept else 'The state folder of the user refused its record: repeat the command'
    return dict(revision=entry.get('revision'), open_store='sqlite', stores={
        FILE: dict(state='open', cause='lock', reason=f'{reason}. The server holds the write. {note}'), SERVER: dict(state='committed', revision=entry.get('revision'), **more)})


def finish(target, args, operation, db):
    """Write the journal entry, then end the transaction of the file. Return the entry, or None without a change."""
    # The server withdrew its own records before a replay.
    capture, other, given = db.both.capture, None if operation.replayed else db.both.other, given_input(args)
    changes = capture.changes()
    known = {(name, json.dumps([coded(part) for part in key])) for name, key, *_ in changes}
    if args.action == 'load':
        for name, key in asked_rows(db, capture.tables, given['data']):
            row = capture.row(name, key) if (name, json.dumps(key)) not in known else None
            if row is not None:
                changes.append((name, key, None, row))      # the file holds it already
    needs = needed_rows(db, capture.tables, [(name, row) for name, _, _, row in changes if row is not None])
    if not changes and not other:
        db.end_whole()
        return None
    names = {name for name, *_ in (*changes, *needs)}
    entry = entry_of(target, operation, given, {FILE: 'prepared', SERVER: 'open'}, changes=packed(changes), needs=packed(needs), server_data=other,
                     forms={name: capture.tables[name]['sql'] for name in capture.tables if name in names})
    entry['kept'] = storage_state.begin_write(target.project, entry)
    try:
        db.end_whole()
    except BaseException:
        storage_state.end_write(target.project, operation.ident)
        raise
    return entry


def deliver(target, entry):
    """Send each earlier open entry and then this one, in their order. Return the keys of the reply. A server without an answer leaves the entry open."""
    if entry is None:
        return dict(stores={FILE: dict(state='unchanged'), SERVER: dict(state='unchanged')})
    fault, own, sent = None, None, []
    with storage_state.locked(storage_state.writes_folder(target.project)):
        place = lambda row: (row.get('started_at') or '', row['operation_id'])
        waiting = [row for row in entries(target) if place(row) < place(entry) and row['stores'].get(FILE) == 'committed']
        for row in sorted(waiting, key=place) + [entry]:
            try:
                found = send(target, row)
            except StoreFault as error:
                fault = error
                break
            storage_state.end_write(target.project, row['operation_id'])
            own = found
            if row is not entry:
                sent.append(dict(operation_id=row['operation_id'], **found))
        else:
            storage_state.ProfileState(target.profile()).test_now()
            return dict(revision=own['revision'], stores={FILE: dict(state='committed'), SERVER: own}, **({'sent_now': sent} if sent else {}))
        kept = update_entry(target, entry, **{FILE: 'committed'})
    text = f'{fault}. The file holds the write {entry["operation_id"]}. The next write, or settle --kb {target.kb}, sends it to the server with the same ID'
    if not kept:
        text = f'{fault}. The file holds the write, and the state folder of the user refused its record: repeat the command to send it'
    return dict(revision=None, open_store='postgresql', stores={FILE: dict(state='committed'), SERVER: dict(state='open', cause=fault.cause, reason=text)})


def reply_of(target, operation, found):
    """The reply of a repeated command. settled: 'open' while one store waits for the write."""
    return dict(kb=target.kb, copy='parallel', operation_id=operation.ident, **found, settled='open' if found.get('open_store') else 'committed')


def confirmed(target, operation):
    """Stop when the server holds the receipt of the ID that the user gave: an earlier call wrote both stores."""
    from collection_load import operation_rows, session_of
    try:
        with session_of(target) as session:
            rows = operation_rows(session, operation.ident)
    except StoreFault:
        return
    if any(row['ended'] for row in rows):
        operation.require_same(rows[0]['command'], rows[0]['input_sha256'])
        raise operation.settled(reply_of(target, operation, dict(revision=rows[-1]['revision'], stores={FILE: dict(state='committed'), SERVER: dict(state='committed', settled=True)})))


class Feed:
    """The writes of kb/ingest_loop.py: each block under the lock of the loop is one write into both stores. A locked file makes the loop wait."""

    def __init__(self, target):
        self.target, self.last, self.writes = target, None, 0
        target.profile()
        open_files(target)

    def start(self, db):
        """Call it once, after the tables have their present form."""
        db.both = Both(Capture(db))

    @contextmanager
    def unit(self, db):
        db.begin_whole()
        try:
            db.both.capture.clear()
            yield
            args = argparse.Namespace(action='ingest')
            operation = argparse.Namespace(ident=uuid.uuid4().hex, command='ingest', input='', record=None, replayed=None)
            entry = finish(self.target, args, operation, db)
        except BaseException:
            db.depth = None
            db.rollback()
            raise
        if entry is not None:
            self.last, self.writes = deliver(self.target, entry), self.writes + 1

    def reply(self):
        """The keys of the result of the loop."""
        opened = len(entries(self.target))
        return dict(copy='parallel', writes=self.writes, open_writes=opened, **(self.last or {}))


# A file that gives no answer

def named_rows(path, tables_of, data, seconds):
    """The records of the file whose ID stands in the input of a command, with the records that they need."""
    texts = set()

    def look(value):
        if isinstance(value, str):
            texts.add(value)
        for part in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
            look(part)
    look(data)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=seconds)) as db:
        tables, found = file_tables(db), []
        for name, table in tables.items():
            if len(table['key']) == 1 and name in tables_of:
                for key in sorted(texts):
                    row = row_of(db, table, [key])
                    if row is not None:
                        found.append((name, [key], row))
        return [*found, *needed_rows(db, tables, [(name, row) for name, _, row in found])]


@contextmanager
def on_server(target, args, operation, cause, update):
    """The write on the server alone, while the file gives no answer. The journal keeps the input for the file."""
    import collection_load
    import ontology
    import passages
    text = str(cause) if isinstance(cause, StoreFault) else f'the file gives no answer ({cause})'
    with collection_load.server_writer(target, None, update) as found:
        if found is None:
            raise StoreFault('writer', f'{text}, and the server holds no active collection {target.collection}: the command wrote nothing')
        db, place = found
        passages.use_checks(passages.kb_checks(place))
        ontology.use_as_of(db, ontology.stated_as_of())
        operation.prepare(db)
        ontology.create(db)
        db.both = Both(None)
        entry = entry_of(target, operation, given_input(args), {FILE: 'open', SERVER: 'open'}, changes=[], needs=[], forms={}, server_data=None,
                         identity=operation.identity, generation=db.session.generation)
        kept = storage_state.begin_write(target.project, entry)
        operation.begun, operation.kept, operation.stored = True, True, kept
        reply = dict(copy='parallel', operation_id=operation.ident)
        try:
            try:
                rows = named_rows(target.file(), ('src_source_passage', 'kb_entity', 'kb_meaning', 'kb_domain', 'document_section', 'document_edition', 'source_document', 'kb_fact'),
                                  entry['input'], target.profile()['connect_seconds'])
            except (StoreFault, sqlite3.Error):
                rows = []           # no program can read the file now, so the server names each absent record
            if rows:
                delivery = Delivery(db, target.project)
                with db:
                    db.start()
                    delivery.apply([], [row for row in rows if row[0] in db.tables])
                reply['needed'] = delivery.needed
            yield db, place, reply
        except StoreFault as fault:
            if fault.cause == 'operation' and getattr(fault, 'rows', None):        # an earlier call wrote the server
                entry['revision'] = fault.rows[-1]['revision']
                update_entry(target, entry, **{SERVER: 'committed'})
                raise operation.settled(reply_of(target, operation, file_waits(entry, text, kept))) from None
            if fault.cause != 'outage':
                storage_state.end_write(target.project, operation.ident)
            raise
        except Exception:
            storage_state.end_write(target.project, operation.ident)
            raise
        revision = db.session.one('SELECT revision FROM kb_state')
        entry['revision'] = revision
        update_entry(target, entry, **{SERVER: 'committed'})
        more = {'needed': reply.pop('needed')} if 'needed' in reply else {}
        if db.both.other:
            more['absent'] = [dict(list=name, item=item) for name in WITHDRAWALS for item in db.both.other.get(name, ())]
        reply.update(file_waits(entry, text, kept, **more))


def replay(target, entry):
    """Run the command of an entry on the file. The rows then go to the server, whose receipt says that it holds them already."""
    import tempfile
    from collection_load import WRITES, Operation, input_digest
    given = entry['input']
    args = argparse.Namespace(action=entry['command'], kb=target.kb, operation_id=entry['operation_id'], generation=None, error_log=None, profile=None, collection=None)
    with tempfile.TemporaryDirectory() as folder:
        if entry['command'] == 'sources':
            args.__dict__.update({name: given[name] for name in ('domain', 'domain_label')}, out=Path(given['out']), source_list=Path(given['source_list']))
            if input_digest(args) != entry['input_sha256']:
                raise StoreFault('operation', f"the files of the write {entry['operation_id']} changed, so the file did not get it: repeat the command sources")
        else:
            args.file = Path(folder) / 'input.json'
            args.file.write_text(json.dumps(given['data']), encoding='utf-8')
            args.update, args.source_id = given['update'], given['source_id']
        operation = Operation(target, args)
        operation.ident, operation.input, operation.record, operation.replayed = entry['operation_id'], entry['input_sha256'], entry, entry
        return WRITES[entry['command']](target, args, operation)


def open_files(target):
    """Bring the file to the state of each open entry. Return {operation ID: reason} of the entries that the file did not get."""
    left = {}
    for entry in sorted(entries(target), key=lambda row: (row.get('started_at') or '', row['operation_id'])):
        ident = entry['operation_id']
        try:
            if entry['stores'].get(FILE) == 'prepared':
                if in_file(target, entry):
                    update_entry(target, entry, **{FILE: 'committed'})
                else:
                    storage_state.end_write(target.project, ident)      # the command ended before its first store
                    left[ident] = None
            elif entry['stores'].get(FILE) == 'open':
                replay(target, entry)
        except (StoreFault, sqlite3.OperationalError) as fault:
            left[ident] = str(fault)
            break           # the later entries wait for this one
        except (ValueError, KeyError, sqlite3.Error) as fault:
            storage_state.end_write(target.project, ident)
            left[ident] = f'the file refuses the write: {fault}'
    return left


def settle(target, ident=None):
    """Bring both stores to the state of each open entry, in their order. Return the rows of the command settle."""
    chosen = [row for row in entries(target) if ident in (None, row['operation_id'])]
    if not chosen:
        return []
    left, result = open_files(target), []
    present = {row['operation_id']: row for row in entries(target)}
    for entry in chosen:
        name = entry['operation_id']
        row = dict(operation_id=name, command=entry['command'], started_at=entry['started_at'], revisions=[], changes={})
        if name in left:
            reason = left[name]
            row.update(state='not_committed' if name not in present else 'open', **({'reason': reason} if reason else {}))
        elif name not in present:
            row.update(state='committed', stores={FILE: 'committed', SERVER: 'committed'})
        elif present[name]['stores'].get(FILE) != 'committed':
            row.update(state='open', reason='an earlier open write goes first')
        else:
            found = deliver(target, present[name])
            stores = found['stores']
            row.update(state='open' if found.get('open_store') else 'committed', stores={store_name: part['state'] for store_name, part in stores.items()})
            row.update({'reason': stores[SERVER]['reason']} if found.get('open_store') else dict(revisions=[found['revision']], changes=stores[SERVER].get('written', {})))
            row.update({key: stores[SERVER][key] for key in ('different', 'absent', 'held', 'refused') if key in stores[SERVER]})
        result.append(row)
    return result
