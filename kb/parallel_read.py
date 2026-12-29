"""Read the SQLite file and the PostgreSQL collection of a knowledge base with the route parallel as one source.

mcp_catalog.open_catalog gives the description of such an alias the key _server_part: the description of its server collection.
joined wraps the calls of the tools:
  search_kbs, search_autocomplete    each store orders its own records, and catalog_search joins the two lists by place
  answer_goal, consult_case, find_rules, meanings, impact
                                     PostgreSQL computes over its records and the records of the file only (FileRows)
  each other tool                    both stores answer, and this module joins the two replies
Each record names its store in the key store: file, server or both. Two contents of one ID give result CONFLICT with both of them.
"""
import json
import re
import sqlite3

from collection_store import StoreFault

FILE, SERVER, BOTH = 'file', 'server', 'both'
END = '@server'         # the alias of the server part inside one call; ALIAS of collection_store.py permits no @
COMPUTED = ('answer_goal', 'consult_case', 'find_rules', 'meanings', 'impact')
FILE_ONLY = ('private_records', 'private_candidates', 'private_record_exact', 'graph_neighbors', 'random_graph_start', 'browse', 'open_record')
# The key of a record in a reply -> the kind of catalog_search.record_digest.
KINDS = {'fact_id': 'fact', 'statement_id': 'statement', 'passage_id': 'passage', 'rule_id': 'rule', 'media_reference_id': 'media', 'discovery_id': 'discovery', 'meaning_id': 'meaning'}
TOOL_KINDS = {'facts': 'fact_id', 'fact_record': 'fact_id', 'statements': 'statement_id', 'statement_source': 'statement_id', 'passages': 'passage_id',
              'passage_source': 'passage_id', 'media_record': 'media_reference_id'}
# The first row number of the records of a file in a table of the server.
FILE_ROWS = 1 << 40
WRITTEN = '_last_updated_at'


# The rows of a file in the temporary tables of the connection

class FileRows:
    """The rows that only the file holds, for the tables that a statement reads. A kept connection holds them for the next calls.

    Of a row that both stores hold, the statement reads the one with the later write time, and the one of the server without a later one."""

    def __init__(self, reader, db, stamp):
        from parallel_store import file_tables
        self.db, self.session = db, reader.collection.session
        self.tables = file_tables(db)
        if self.session.file_rows is None or self.session.file_rows['stamp'] != stamp:
            if self.session.file_rows is not None and self.session.file_rows['held']:
                self.session.make('DROP TABLE ' + ', '.join(f'pg_temp.file_{name}' for name in self.session.file_rows['held']), reader.collection)
            self.session.file_rows = dict(stamp=stamp, held=set(), keys={})
        self.held, self.keys, self.known = self.session.file_rows['held'], self.session.file_rows['keys'], {}

    def names(self, reader, sql):
        """The tables that a statement reads, also through a view."""
        found = self.known.get(sql)
        if found is None:
            texts, found = [sql], set()
            views = {**reader.held, **reader.views}
            while texts:
                for name in set(re.findall(r'[A-Za-z_]\w*', texts.pop())) - found:
                    found.add(name)
                    if name in views:
                        texts.append(views[name])
            self.known[sql] = found = {name for name in found if name in self.tables and name in reader.names}
        return found

    def load(self, reader, sql):
        for name in sorted(self.names(reader, sql) - self.keys.keys()):
            self.add(reader, name)

    def add(self, reader, name):
        """Copy the rows of a table whose key the server does not hold, and those that the file wrote later."""
        from parallel_store import key_of, rows_of
        from postgres_store import named
        import postgres_store
        table = self.tables[name]
        columns, key = [column for column in reader.names[name]], key_of(table)
        held = {column['name'] for column in table['columns']}
        whole = set(key) <= set(reader.fields.get(name, {}))
        reader.file, before = None, reader.file         # the server alone
        try:
            time = WRITTEN if WRITTEN in reader.fields.get(name, {}) and WRITTEN in held else 'NULL'
            stored = {tuple(row)[:-1]: row[-1] or '' for row in reader.fetch(
                f"SELECT {', '.join(map(named, key))}, {time} FROM {reader.stored(name, False) or named(name)} AS t")} if whole else {}
        finally:
            reader.file = before
        listed = ','.join(named(column) if column in held else 'NULL' for column in columns)
        place = columns.index(WRITTEN) + len(key) + 1 if time != 'NULL' else None
        rows, only, both = [], set(), set()
        for row in rows_of(self.db, f"SELECT {','.join(map(named, key))},{'rowid' if table['rowid'] else 'NULL'},{listed} FROM main.{named(name)}"):
            ident = tuple(row[:len(key)])
            if ident in stored:
                both.add(ident)
            else:
                only.add(ident)
            if ident not in stored or place and (row[place] or '') > stored[ident]:
                rows.append([FILE_ROWS + (row[len(key)] or len(rows)), *map(sendable, row[len(key) + 1:])])
        self.keys[name] = dict(only=only, both=both, key=key, newer=len(rows) > len(only))
        if not rows:
            return
        kinds = {**reader.fields.get(name, {}), **postgres_store.layout().columns.get(name, {})}
        form = lambda column: f'{named(column)} ' + ('text COLLATE "C"' if kinds[column] in ('text', 'character varying') else kinds[column])
        indexed = [columns_of for columns_of in (key, *(own for own, _, _ in table['references'])) if set(columns_of) <= set(columns)]
        text = (f"CREATE TEMP TABLE file_{name}(_file_row bigint, {', '.join(map(form, columns))});"
                + ''.join(f"CREATE INDEX ON pg_temp.file_{name}({', '.join(map(named, columns_of))});" for columns_of in indexed))

        def fill():
            with self.session.db.cursor() as cursor, cursor.copy(f"COPY pg_temp.file_{name}(_file_row, {', '.join(map(named, columns))}) FROM STDIN") as line:
                for row in rows:
                    line.write_row(row)
            self.session.run(f'ANALYZE pg_temp.file_{name}')
        self.session.make(text, reader.collection, fill)
        self.session.run('SAVEPOINT reader')
        self.held.add(name)
        reader.known.clear()

    def joined(self, reader, name, rowid, text):
        """The query for a table with the rows of both stores, or text for a table without a row of the file."""
        from postgres_store import named
        if name not in self.held:
            return text
        columns = [named(column) for column in reader.names[name]]
        listed = ', '.join(columns)
        rows = lambda column: f', {column} AS rowid' if rowid else ''
        whole = 'rowid' in reader.fields.get(name, {}) or text is not None and rowid
        key = [column for column in self.keys[name]['key']]
        same = ' AND '.join(f'f.{named(column)} = s.{named(column)}' for column in key)
        return (f"(SELECT {listed}{rows('rowid' if whole else 'NULL::bigint')} FROM {text or named(name)} AS s "
                f"{f'WHERE NOT EXISTS (SELECT 1 FROM pg_temp.file_{name} AS f WHERE {same}) ' if self.keys[name]['newer'] else ''}"
                f"UNION ALL SELECT {listed}{rows('_file_row')} FROM pg_temp.file_{name} AS f)")

    def store_of(self, name, key):
        found = self.keys.get(name)
        return None if found is None else FILE if key in found['only'] else BOTH if key in found['both'] else SERVER


def sendable(value):
    """A value of a file for COPY. A text that the server cannot hold gets the mark of an unknown character."""
    from postgres_store import UNSENDABLE
    from postgres_writer import Undecoded
    if isinstance(value, Undecoded):
        value = bytes(value).decode('utf-8', 'replace')
    return UNSENDABLE.sub('�', value) if isinstance(value, str) else value


# The server part of an alias

def server_parts(storage, catalog, aliases, stack):
    """Give each opened alias with the route parallel the description of its server collection. An outage of the server leaves the file."""
    for alias, route in list(storage.routes.items()):
        if route.route != 'parallel' or route.fault is not None or alias not in catalog or aliases is not None and alias not in aliases:
            continue
        info = dict(kb=alias + END, tools=[], _remote=True)
        copy = info['_copy'] = storage.server_of(route)
        if copy.server is not None:
            stack.callback(copy.server.close)
            info.update(layers=list(copy.server.layers), tools=copy.server.tools, _server=copy.server, _opened=True, _db=copy.server.copy(None))
        else:
            info['error'] = str(copy.fault)
        catalog[alias] = dict(catalog[alias], _server_part=info)


def renamed(value):
    """The value with the alias of the user in the place of the alias of a server part."""
    if isinstance(value, str):
        return value.replace(END, '') if END in value else value
    if isinstance(value, dict):
        return type(value)((renamed(key), renamed(item)) for key, item in value.items()) if type(value) is dict else {key: renamed(item) for key, item in value.items()}
    if type(value) not in (list, tuple):
        return value
    found = [renamed(item) for item in value]
    return type(value)(dict.fromkeys(found) if any(isinstance(item, str) and item.endswith(END) for item in value) else found)


def named_stores(found):
    """The store of a record that both dictionaries of {store: value} can hold."""
    return BOTH if len(found) == 2 else next(iter(found))


# Two contents of one record

MEANING = ('kb_meaning', 'meaning_id', 'entity_id domain_id definition definition_kind authority passage_id valid_from valid_until definitions')


def stored_content(db, kind, ident, revision=None):
    """The stored columns of a record that catalog_search.record_digest reads, or None for an absent record."""
    from catalog_search import DIGEST_FIELDS, record_digest, stored_rows
    if kind == 'resource':
        digest = record_digest(db, kind, ident, revision)
        return digest and dict(content_sha256=digest)
    table, key, columns = MEANING if kind == 'meaning' else DIGEST_FIELDS[kind]
    found = stored_rows(db, table, key, columns, ident, ('version', revision) if kind == 'rule' and revision is not None else None)
    return found[0] if found else None


def compared(file, server, kind, ident, revision=None):
    """(store, names of the different columns) of a record. An equal fact with another first passage is one record with two sources."""
    first, second = (stored_content(db, kind, ident, revision) if db is not None else None for db in (file, server))
    if first is None or second is None:
        return (FILE if first is not None else SERVER if second is not None else None), []
    different = [name for name in first if first[name] != second.get(name)]
    if kind == 'fact' and different == ['passage_id']:
        different = []
    return BOTH, different


def with_store(row, file, server, kind, ident, revision=None):
    """(store, conflict) for a row of a reply. The conflict holds the stored content of each store."""
    store, different = compared(file, server, kind, ident, revision)
    if not different:
        return store, None
    return store, dict(result='CONFLICT', columns=different, versions={FILE: stored_content(file, kind, ident, revision), SERVER: stored_content(server, kind, ident, revision)})


def match_store(item, key, pair, databases, resolve, short):
    """Give a match of the joined search its store, the sources of both stores and both contents of a conflict. short: the digests only."""
    from catalog_search import record_digest
    alias, kind, ident, revision = key
    if kind == 'private':
        item['store'] = FILE
        return
    store, conflict = with_store(item, databases[pair[0]], databases[pair[1]], kind, ident, revision)
    item['store'] = store or (FILE if alias == pair[0] else SERVER)
    if store == BOTH and kind == 'fact':
        join_passages(item, databases[pair[0]], databases[pair[1]], ident)
    if store != BOTH or not conflict and (kind != 'fact' or short):
        return
    if conflict and short:
        versions = {name: dict(record_sha256=record_digest(databases[kb], kind, ident, revision)) for name, kb in zip((FILE, SERVER), pair)}
    else:
        found = {name: item['record'] if kb == alias else resolve((kb, kind, ident, revision)) for name, kb in zip((FILE, SERVER), pair)}
        versions = {name: dict(record) for name, record in found.items()}
        if kind == 'fact':
            join_sources(item['record'], versions)
    if conflict:
        item.update(result='CONFLICT', columns=conflict['columns'], versions=versions)


def further_rules(part, earlier):
    """The related rules of the server without the rules that the file gave."""
    known = {(row.get('rule_id'), row.get('version')) for other in earlier if not isinstance(other, str) for _, _, row in other[0]}
    rows, relations = [], dict(part[1]['relations'])
    for rank, points, row in part[0]:
        if (row.get('rule_id'), row.get('version')) in known:
            if relations.get(row.get('relation')):
                relations[row['relation']] -= 1
        else:
            rows.append((rank, points, row))
    return (rows, dict(part[1], relations=relations), *part[2:])


# The calls

PASSED = (ValueError, OSError, sqlite3.Error)
STATE_KEYS = ('outcome', 'match_count', 'index', 'indexes', 'revision', 'reason', 'cause', 'availability', 'copy')


class Joined:
    """The dispatch of a catalogue whose aliases can have two stores."""

    def __init__(self, run, catalog, revision):
        self.run, self.catalog, self.revision = run, catalog, revision
        self.parts = {name[:-len(END)]: name for name in catalog if name.endswith(END)}

    def __call__(self, databases, name, args):
        databases = {**databases, **{part: self.catalog[part]['_db'] for part in self.parts.values() if '_db' in self.catalog[part]}}
        try:
            return renamed(self.answer(databases, name, args))
        except ValueError as error:
            if END in str(error):
                raise type(error)(renamed(str(error))) from None
            raise

    def answer(self, databases, name, args):
        if name == 'list_kbs':
            return self.listed(self.run(databases, name, args))
        if name in ('search_kbs', 'search_autocomplete'):
            names = args.get('sources') or ([alias for alias in self.catalog if not alias.endswith(END)] if name == 'search_autocomplete' or 'page_size' in args else None)
            if names is None:
                return self.run(databases, name, args)
            both = [each for alias in names for each in (alias, *([self.parts[alias]] if alias in self.parts else []))]
            return self.searched(self.run(databases, name, dict(args, sources=both, _pairs=self.parts, _owners={part: alias for alias, part in self.parts.items()})))
        alias = args.get('kb')
        if alias not in self.parts or name in FILE_ONLY:
            return self.run(databases, name, args)
        part = self.parts[alias]
        server = self.catalog[part].get('_server')
        if name in COMPUTED and alias in databases and part in databases and (name in server.supported or name in self.catalog[alias].get('tools', ()) and server.ontology):
            return self.computed(databases, name, args, alias, part)
        return self.two(databases, name, args, alias, part)

    def listed(self, rows):
        """One row for each alias, with the tools of both stores."""
        if not isinstance(rows, list):
            return rows
        found = {row['kb']: row for row in rows}
        for alias, part in self.parts.items():
            own, server = found.get(alias), found.pop(part, None)
            if own is not None and server is not None and 'error' not in server:
                own['tools'] = list(dict.fromkeys([*own.get('tools', ()), *server.get('tools', ())]))
        return list(found.values())

    def searched(self, reply):
        """One state for each alias. Its key stores holds the state of each store, and the worse outcome counts for both."""
        rows = {state['kb']: state for state in reply['sources']}
        for alias, part in self.parts.items():
            own, server = rows.get(alias), rows.get(part)
            if own is None or server is None:
                continue
            stores = {store: {name: state[name] for name in STATE_KEYS if name in state} for store, state in ((FILE, own), (SERVER, server))}
            if not own['outcome'].startswith('complete') or not server['outcome'].startswith('complete'):
                own['outcome'] = 'incomplete'
            elif 'complete_with_results' in (own['outcome'], server['outcome']):
                own['outcome'] = 'complete_with_results'
            own.pop('server_copy', None)
            if 'joint_count' in own:
                own['match_count'] = own.pop('joint_count')
            own['stores'], own['has_more'] = stores, bool(own.get('has_more') or server.get('has_more'))
        reply['sources'] = [state for state in reply['sources'] if not state['kb'].endswith(END)]
        for match in reply.get('matches', ()):
            if match['kb'] in self.parts or match['kb'].endswith(END):      # with one store, no other record stands beside it
                match.setdefault('store', SERVER if match['kb'].endswith(END) else FILE)
        for name in ('linked', 'links'):
            if reply.get(name):
                reply[name] = list({json.dumps(renamed([row.get(key) for key in (('kb', 'kind', 'id', 'revision') if name == 'linked' else ('source', 'relation', 'target'))]), default=str)
                                    if name == 'linked' or 'target' in row else number: row for number, row in reversed(list(enumerate(reply[name])))}.values())[::-1]
        return reply

    # PostgreSQL computes

    def computed(self, databases, name, args, alias, part):
        """A tool of facts and rules over the records of both stores. The reply names the store of each record that it uses."""
        file, reader = databases[alias], databases[part]
        own = self.revision(file, self.catalog[alias])
        pin = args.get('source_revision')
        if pin is not None and pin not in (own, reader.collection.token):
            raise ValueError('source revision changed, repeat the exact lookup under current access')
        from catalog_search import _token
        joint, token = _token([own, reader.collection.token]), reader.token
        info, tools = self.catalog[part], self.catalog[part]['tools']
        info['tools'] = list(dict.fromkeys([*tools, *(tool for tool in self.catalog[alias]['tools'] if tool in COMPUTED)]))
        server_tools, reader.collection.tools = reader.collection.tools, info['tools']
        reader.file = FileRows(reader, file, joint)
        reader.token, reader.held_values = joint, None
        reader.known.clear()
        try:
            reply = self.run(databases, name, {**{key: value for key, value in args.items() if key != 'source_revision'}, 'kb': part})
            if isinstance(reply, dict):
                reply['stores'] = dict(self.sources(databases, alias, part), records=self.records(reply, reader.file, file, reader))
            if self.revision(file, self.catalog[alias]) != own:
                raise ValueError('catalog changed during query, retry the same operation')
            return reply
        finally:
            reader.file, reader.token, reader.collection.tools, info['tools'] = None, token, server_tools, tools
            reader.known.clear()

    def records(self, reply, rows, file, reader):
        """{store: [IDs]} of the facts, rules, meanings, passages and statements that a reply names, and the records with two contents."""
        tables = {'fact_id': 'kb_fact', 'rule_id': 'kb_inference_rule', 'meaning_id': 'kb_meaning', 'passage_id': 'src_source_passage', 'statement_id': 'source_statement'}
        named_ids = {}

        def look(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in tables and isinstance(item, str):
                        named_ids[key, item, value.get('version') if key == 'rule_id' else None] = None
                    elif key in ('premises', 'fact_ids') or key == 'facts' and isinstance(item, dict):
                        named_ids.update({('fact_id', ident, None): None for ident in item if isinstance(ident, str)})
                    look(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    look(item)
        look(reply)
        found, conflicts = {}, []
        rows, reader.file = reader.file, None          # the comparison reads each store alone
        reader.known.clear()
        try:
            for key, ident, version in named_ids:
                held = rows.keys.get(tables[key])
                store = None if held is None else next((store for store, part in ((FILE, 'only'), (BOTH, 'both')) if any(
                    row[0] == ident and (version is None or len(row) < 2 or row[1] == version) for row in ([(ident,), (ident, version)] if version is not None or key != 'rule_id' else held[part])
                    if row in held[part])), None)
                if key in KINDS and store in (None, BOTH):
                    store, conflict = with_store(None, file, reader, KINDS[key], ident, version)
                    if conflict:
                        conflicts.append(dict(kind=KINDS[key], id=ident, **({'revision': version} if version is not None else {}), **conflict))
                elif store is None and held is not None:
                    store = SERVER
                if store:
                    found.setdefault(store, []).append(ident)
        finally:
            reader.file = rows
            reader.known.clear()
        return dict({store: list(dict.fromkeys(ids)) for store, ids in found.items()}, **({'conflicts': conflicts} if conflicts else {}))

    # Two replies

    def sources(self, databases, alias, part):
        """The state of each store in the reply about one alias."""
        found = {}
        for store, name in ((FILE, alias), (SERVER, part)):
            info = self.catalog[name]
            found[store] = dict(outcome='complete', revision=self.revision(databases[name], info)) if name in databases else dict(
                outcome='unavailable', reason=info.get('error', 'the store is not open'))
        return found

    def two(self, databases, name, args, alias, part):
        """The replies of both stores as one. A store without an answer leaves the records of the other one, with the outcome incomplete."""
        pin, replies, faults = args.get('source_revision'), {}, {}
        states = self.sources(databases, alias, part)
        if pin is not None and pin not in [state.get('revision') for state in states.values()]:
            raise ValueError('source revision changed, repeat the exact lookup under current access')
        given = {key: value for key, value in args.items() if key != 'source_revision'}
        limit, offset = given.get('limit'), given.get('offset', 0)
        paged = name in ('facts', 'statements', 'passages') and type(offset) is int and offset >= 0
        if paged:           # each store gives its first records, and the joined list then has one place for each
            from mcp_catalog import CASE_LIMIT, list_range
            count, _ = list_range(given, CASE_LIMIT if name == 'facts' else None)
            given.update(offset=0, limit=0 if count < 0 else count + offset)
        for store, kb in ((FILE, alias), (SERVER, part)):
            if kb not in databases:
                faults[store] = ValueError(self.catalog[kb].get('error', 'the store is not open'))
                continue
            try:
                replies[store] = self.run(databases, name, {**given, 'kb': kb, **({'source_revision': pin} if pin is not None and states[store].get('revision') == pin else {})})
            except PASSED as error:
                faults[store] = error
                if self.silent(error):
                    states[store] = dict(outcome='unavailable', reason=str(error))
                elif kb not in self.catalog or name not in self.supported(kb):
                    states[store] = dict(outcome='not_supported', reason=str(error))
        if not replies:
            away = next((store for store in (SERVER, FILE) if states[store]['outcome'] == 'unavailable'), None)
            other = FILE if away == SERVER else SERVER
            if away and states[other]['outcome'] != 'unavailable':
                raise ValueError(f'{faults[other]}. This is the answer of the store {other} only. The store {away} gave no answer: {states[away]["reason"]}')
            raise faults[FILE] if SERVER not in faults or not away else faults[SERVER]
        reply = self.lists(replies, given, limit, offset, databases, alias, part, name) if paged else self.exact(replies, databases, alias, part, name, args)
        reply['stores'] = states
        if any(state['outcome'] == 'unavailable' for state in states.values()):
            reply['outcome'] = 'incomplete'
        return reply

    def supported(self, name):
        info = self.catalog[name]
        return info['_server'].supported if '_server' in info else [*info.get('tools', ()), *(['fact_record'] if 'facts' in info.get('tools', ()) else [])]

    def silent(self, error):
        """True for a store that gave no answer, and False for a store that answered that it holds no such record."""
        if isinstance(error, StoreFault) or isinstance(error, (OSError, sqlite3.OperationalError)):
            return True
        return isinstance(error, ValueError) and any('_server' in self.catalog[part] and self.catalog[part]['_server'].session.lost is not None for part in self.parts.values())

    def kind_of(self, name, row):
        """(kind, ID, revision) of a row of a reply, or None."""
        if not isinstance(row, dict):
            return None
        key = TOOL_KINDS.get(name) or next((key for key in KINDS if key in row), None)
        if key in row:
            return KINDS[key], row[key], None
        if isinstance(row.get('id'), str) and 'revision' in row:
            return 'resource', row['id'], row['revision']
        return None

    def row(self, found, databases, alias, part, name):
        """One row from the rows {store: row} of one record."""
        ident = self.kind_of(name, next(iter(found.values())))
        row = dict(found.get(FILE) or found[SERVER])
        if len(found) == 1 and ident is not None and alias in databases and part in databases:
            store, conflict = with_store(row, databases[alias], databases[part], *ident)
        elif len(found) == 2 and ident is not None:
            store, conflict = with_store(row, databases[alias], databases[part], *ident)
        else:
            store, conflict = named_stores(found), None
            if len(found) == 2 and plain(found[FILE]) != plain(found[SERVER]):
                conflict = dict(result='CONFLICT', versions=found)
        row['store'] = store or named_stores(found)
        if len(found) == 2 and ident is not None and ident[0] == 'fact':
            join_sources(row, found)
            join_passages(row, databases[alias], databases[part], ident[1])
        if conflict:
            row.update(conflict)
            if len(found) == 2:
                row['versions'] = found
        return row

    def lists(self, replies, given, limit, offset, databases, alias, part, name):
        """The rows of a list tool: the two lists by place, each record one time."""
        from catalog_ranking import joined_lists
        key = TOOL_KINDS[name]
        rows = {store: {row[key]: row for row in reply['result']} for store, reply in replies.items()}
        order = joined_lists([list(rows[store]) for store in (FILE, SERVER) if store in rows])
        count = given['limit'] - offset if given['limit'] else len(order)
        shown = order[offset:offset + count]
        result = [self.row({store: found[ident] for store, found in rows.items() if ident in found}, databases, alias, part, name) for ident in shown]
        totals = {store: reply.get('page', {}).get('total') for store, reply in replies.items()}
        whole = all(totals[store] == len(rows[store]) for store in rows)
        shared = sum(map(len, rows.values())) - len(order)
        total = len(order) if whole else None if None in totals.values() else sum(totals.values()) - shared
        reply = {name: value for name, value in (replies.get(FILE) or replies[SERVER]).items() if name not in ('revision', 'recovery') or len(replies) == 1}
        more = len(order) > offset + count or not whole
        page = dict(replies.get(FILE, replies.get(SERVER)).get('page', {}), offset=offset, limit=count if given['limit'] else 0, total=total, has_more=more,
                    next_offset=offset + len(shown) if more and shown else None, totals=totals)
        if not whole and len(rows) == 2:
            # A record that both stores hold after these places counts two times.
            page.update(total_is_maximum=True, total_minimum=max(len(order), *(value for value in totals.values() if value is not None)))
        reply.update(kb=alias, result=result, page=page)
        if not result and 'recovery' in (replies.get(FILE) or {}):
            reply['recovery'] = replies[FILE]['recovery']
        if 'query' in reply:
            reply['query'] = {**reply['query'], 'kb': alias, 'offset': offset, 'limit': limit}
            if limit is None:
                reply['query'].pop('limit')
        return reply

    def exact(self, replies, databases, alias, part, name, args):
        """The reply of an exact read, or of a method of the resources."""
        reply = dict(replies.get(FILE) or replies[SERVER], kb=alias)
        found = {store: other.get('result') if isinstance(other, dict) else other for store, other in replies.items()}
        if any(isinstance(value, list) for value in found.values()):
            rows, order = {}, []
            for store, value in found.items():
                for row in value:
                    ident = self.kind_of(name, row) or json.dumps(plain(row), sort_keys=True, default=str)
                    if ident not in rows:
                        order.append(ident)
                    rows.setdefault(ident, {})[store] = row
            reply['result'] = type(reply['result'])(self.row(rows[ident], databases, alias, part, name) if isinstance(next(iter(rows[ident].values())), dict)
                                                    else next(iter(rows[ident].values())) for ident in order) if type(reply['result']) is list else [
                self.row(rows[ident], databases, alias, part, name) for ident in order]
        elif all(isinstance(value, dict) for value in found.values()):
            reply['result'] = self.row(found, databases, alias, part, name)
        return reply


def plain(value):
    """A record without the values that each store writes itself."""
    from parallel_store import OWN_COLUMNS
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items() if key not in (*OWN_COLUMNS, 'kb', 'copy', 'revision_token')}
    return list(map(plain, value)) if isinstance(value, (list, tuple)) else value


def join_passages(row, file, server, ident):
    """Name each passage of a fact and its store, when the fact has more than one."""
    from catalog_search import stored_rows
    held = [{found['passage_id'] for table in ('kb_fact', 'src_fact_passage') for found in stored_rows(db, table, 'fact_id', 'passage_id', ident)} - {None}
            for db in (file, server)]
    if len(held[0] | held[1]) > 1:
        row['source_passages'] = [dict(passage_id=passage, store=BOTH if passage in held[0] & held[1] else FILE if passage in held[0] else SERVER)
                                  for passage in sorted(held[0] | held[1])]


def join_sources(row, found):
    """Give a fact the reviewed sources of both stores."""
    known = {}
    for store in (FILE, SERVER):
        for source in found[store].get('direct_attestations') or ():
            text = json.dumps(plain(source), sort_keys=True, default=str)
            known[text] = dict(source, store=BOTH if text in known else store)
    if known:
        row['direct_attestations'] = list(known.values())
