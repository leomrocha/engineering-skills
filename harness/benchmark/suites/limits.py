"""Limits suite: the decisive record stands at a known position, and a client reads each tool to its end.

The suite measures what the client sees at the end. A tool that stops at a limit and says so gives a blocked answer. A tool
that declares a complete result without the decisive record gives a silent truncation.
"""
import ast
import re

from harness.benchmark.model import Comparison, Failure, Observation, Score, Variant
from harness.benchmark.suite import ROOT, Suite
from harness.benchmark.suites import _knowledge as kb

QUERY = 'joint clearance'
RECORD_TOOLS = ('search-pages', 'search-references', 'search-fallback', 'index-pages', 'record-list')
VALID = re.compile(r'status valid value (\S+)\.')
# Values around a limit that this version declares. A value that leaves the code stays in the sweep.
POSITIONS = {'standard': [199, 200, 201, 5000], 'full': [20, 21, 99, 100, 101, 199, 200, 201, 399, 400, 401, 499, 500, 501, 1001, 5000]}


def record(number, status='superseded', value='7', words=''):
    return dict(id=f'JNT-{number:06d}', text=f'Joint clearance record{words}, status {status} value {value}.')


def records_of(spec):
    """Rows of a case. Equal texts give equal scores, so the identifier gives the order."""
    rows, last = [], spec['count']
    for number in range(1, last + 1):
        row = record(number)
        if number == spec['position']:
            row = record(number, 'valid', '42', spec.get('words', ''))
        elif spec.get('other_position') == number:
            row = record(number, 'valid', '58')
        if spec.get('language'):
            row['aliases'] = [(f'jeu {number}', 'fr')]
        rows.append(row)
        if spec.get('language'):
            rows.append(dict(record(number, 'valid', '99'), id=f'JNA-{number:06d}', aliases=[(f'play {number}', 'en')]))
    return rows


def decisive_fact(fact_id, count, position):
    """Facts of one passage. The tool sorts by the digest of a fact, so the name of the decisive fact gives its position."""
    from bisect import bisect_left

    rows = [(f'x:part-{number}', 'x:uses', 'x:method') for number in range(count - 1)]
    order = sorted(fact_id(*row) for row in rows)
    number = 0
    while True:
        row = (f'x:decisive-{number}', 'x:excludes', 'x:method')
        if bisect_left(order, fact_id(*row)) == position - 1:
            return [*rows, row]
        number += 1


def declared_limits():
    """Limits in the code of the product: constants, SQL limits, defaults, bounds of a check and cuts of a list."""
    name = re.compile(r'LIMIT|MAX|CAP$|_ROWS|_PAGE|_SECONDS|_NODES|_EDGES|FEWEST|TIMEOUT|BUDGET|_DEFAULT$')
    argument = re.compile(r'limit|max_|cap$|page_size|timeout|top_k|depth')
    rows = []
    for folder in ('kb', 'harness', 'scripts', 'tools'):
        for path in sorted((ROOT / folder).rglob('*.py')):
            place = path.relative_to(ROOT).as_posix()
            if place.startswith('harness/benchmark/'):
                continue

            def add(kind, node, label, value):
                rows.append(dict(kind=kind, file=place, line=node.lineno, name=label, value=value))
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                number = getattr(getattr(node, 'value', None), 'value', None)
                if isinstance(node, ast.Assign) and type(number) in (int, float) and isinstance(node.targets[0], ast.Name) \
                        and node.targets[0].id.isupper() and name.search(node.targets[0].id):
                    add('constant', node, node.targets[0].id, number)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for match in re.finditer(r'\bLIMIT (\d+)', node.value):
                        add('SQL limit', node, 'LIMIT', int(match[1]))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names = node.args.args[len(node.args.args) - len(node.args.defaults):]
                    for item, default in [*zip(names, node.args.defaults), *zip(node.args.kwonlyargs, node.args.kw_defaults)]:
                        if argument.search(item.arg) and type(getattr(default, 'value', None)) in (int, float):
                            add('default', node, f'{node.name}({item.arg})', default.value)
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and node.func.attr == 'get' and len(node.args) == 2):
                    key, default = (getattr(arg, 'value', None) for arg in node.args)
                    if isinstance(key, str) and argument.search(key) and type(default) in (int, float):
                        add('default', node, key, default)
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                      and node.func.id == 'count_limit' and len(node.args) == 2):
                    lookup, fallback = node.args
                    if (isinstance(lookup, ast.Call) and isinstance(lookup.func, ast.Attribute)
                            and lookup.func.attr == 'get' and len(lookup.args) == 1
                            and isinstance(fallback, ast.Constant) and type(fallback.value) is int):
                        key = getattr(lookup.args[0], 'value', None)
                        if isinstance(key, str) and argument.search(key):
                            add('default', node, key, fallback.value)
                elif isinstance(node, ast.Compare) and len(node.ops) == 2:
                    ends = [getattr(side, 'value', None) for side in (node.left, node.comparators[-1])]
                    if all(type(end) is int for end in ends) and ends[1] >= 5:
                        add('bound of a check', node, ast.unparse(node), ends[1])
                elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and node.slice.lower is None \
                        and type(getattr(node.slice.upper, 'value', None)) is int and node.slice.upper.value >= 5:
                    add('cut', node, ast.unparse(node)[:80], node.slice.upper.value)
    return rows


class Limits(Suite):
    id = 'limits'
    version = 3
    title = 'Limits and completeness'
    question = 'Does a client that reads a tool to its end get the decisive record at every position?'
    variants = (
        Variant('reference', 'Complete read', 'Read every stored row without a limit.', dict(reader='complete read')),
        Variant('search-pages', 'Search, pages of 100', 'Follow next_offset of the product search.', dict(reader='search', page=100)),
        Variant('search-references', 'Search, compact references', 'Follow the compact pages and open each reference.',
                dict(reader='search', detail='references')),
        Variant('search-fallback', 'Search without an index', 'Follow the pages when no index exists.', dict(reader='fallback')),
        Variant('index-pages', 'Word index, pages of 500', 'Follow the pages of the index function.', dict(reader='index', page=500)),
        Variant('record-list', 'Record list, pages of 100', 'Read the statement list with limit and offset.', dict(reader='list')),
        Variant('tool', 'Tool of the case', 'Follow the tool that the case names to its end.', dict(reader='tool')))
    comparisons = tuple(Comparison(
        f'{name}-against-complete-read', f'Does the reader {name} give the answer of a complete read?', 'reference', name,
        ['outcome.correct_answers', 'limits.examined', 'work.pages', 'time.run'], ['reader'])
        for name in (*RECORD_TOOLS, 'tool'))
    metrics = (
        kb.metric('limits.examined', 'Examined records', 'How many records did the client receive?', 'records', 'count', 'higher',
                  'distinct records in the pages'),
        kb.metric('limits.remainder', 'Records that the client never received', 'How large is the unread population?', 'records',
                  'count', 'lower', 'matching records - examined records'),
        kb.metric('limits.silent_truncation', 'Silent truncation', 'Did the tool declare a complete result and leave records out?',
                  'attempts', 'count', 'lower', '1 when the stop is "end" and the remainder is above 0, else 0'),
        kb.metric('limits.false_absence', 'False absence or uniqueness', 'Did the declared complete result lack a decisive record?',
                  'attempts', 'count', 'lower', '1 when the stop is "end" and a decisive record is absent, else 0'),
        kb.metric('limits.blocked_answer', 'Answer that a limit prevented', 'Did a visible limit prevent the answer?', 'attempts',
                  'count', 'lower', '1 when the stop is not "end" and a decisive record is absent, else 0'),
        kb.metric('limits.declared', 'Limits in the code', 'How many numeric limits does the code of the product declare?', 'limits',
                  'count', 'none', 'count of the rows of the inventory',
                  bias='the inventory reads names, SQL texts, defaults, checks and cuts; a limit in another form stays unseen'))
    repetitions = {'standard': 1, 'full': 1}
    warmups = {'standard': 0, 'full': 0}

    def cases(self, profile):
        def add(ident, title, spec, expected, reason, **fields):
            rows.append(kb.case(
                ident, title, 'Find a silent truncation, a false absence and an answer that a limit prevents.',
                f'Read the tool to its end and return each valid value for "{QUERY}".', spec, expected,
                'The set of valid values equals the expected set. A declared complete result with an absent record is a silent '
                'truncation. A visible stop is a blocked answer.', reason, timeout_s=600, **fields))
        rows = []
        if profile == 'quick':
            add('position-20', 'Valid record at position 20', dict(kind='records', count=30, position=20),
                dict(values=['42'], population=30), 'Check of the installation.', profiles=['quick'])
            return rows
        for position in POSITIONS[profile]:
            both = dict(profiles=kb.FIXED if position in POSITIONS['standard'] else kb.FULL)
            add(f'position-{position}', f'One valid record at position {position}',
                dict(kind='records', count=position + 50, position=position), dict(values=['42'], population=position + 50),
                'The only valid evidence can stand after any page limit.', size=dict(records=position + 50),
                task_group='position', **both)
            if position >= 199 and position not in (399, 499):
                add(f'dependents-{position}', f'Decisive dependent at position {position}',
                    dict(kind='dependents', count=position + 50, position=position),
                    dict(values=['x:excludes'], population=position + 50),
                    'An impact list decides about a change. The excluding fact can stand after any limit.',
                    size=dict(facts=position + 50), task_group='dependents', **both)
        add('contradiction-last-page', 'Contradiction on the last page',
            dict(kind='records', count=1000, position=1, other_position=1000), dict(values=['42', '58'], population=1000),
            'The first page gives one value. The last record contradicts it.', size=dict(records=1000))
        add('long-record-last', 'Valid record with the lowest rank',
            dict(kind='records', count=600, position=1, words=' for the ' + 'cooled intake housing ' * 12), dict(values=['42'], population=600),
            'The rank by words puts a long record last, also when its identifier is the first.', size=dict(records=600))
        add('two-filters', 'Two filters at the same time', dict(kind='records', count=550, position=520, language='fr'),
            dict(values=['42'], population=550), 'The language filter and the record type leave 550 of 1100 records.',
            size=dict(records=1100))
        add('typo-query', 'Query with a spelling error', dict(kind='records', count=600, position=550, term='joint clearence', mode='typo'),
            dict(values=['42'], population=600), 'The correction of a word has its own candidate limit.', size=dict(records=600))
        add('suggestions', 'Suggestions for a prefix', dict(kind='suggestions', count=60, position=45), dict(values=['clear45'], population=60),
            'A suggestion list has a length limit. The client must see that more words exist.', size=dict(words=60))
        add('consultation', 'Conclusions and questions of one consultation', dict(kind='consultation', count=250),
            dict(values=['conclusion x:result-249', 'question x:open-249'], population=500),
            'A consultation can trigger more than 200 rules.', size=dict(rules=500))
        add('conflict-list', 'Conflicts of one conclusion', dict(kind='conflicts', count=25), dict(values=['25 conflicts'], population=25),
            'The proof of one conclusion names each conflict of its premises.', size=dict(conflicts=25))
        add('premise-chain', 'Chain with 201 steps', dict(kind='chain', count=201), dict(values=['x:n201'], population=201),
            'The last step of a long chain gives the answer.', size=dict(facts=201))
        add('ninth-goal', 'Nine goals with weights', dict(kind='goals', count=9), dict(values=['x'], population=9),
            'The ninth goal decides between two options. A limit on the count of goals prevents the answer.', size=dict(goals=9))
        add('inventory', 'Inventory of the limits in the code', dict(kind='inventory'), dict(values=['inventory'], population=0),
            'A reader needs the list of limits to judge the sweep.')
        return rows

    def variants_of(self, case):
        kind = case.input['kind']
        names = {'records': ('reference', *RECORD_TOOLS), 'dependents': ('reference', 'tool'), 'suggestions': ('reference', 'tool')
                 }.get(kind, ('tool',))
        if case.input.get('mode') == 'typo':
            names = ('reference', 'search-pages', 'search-references', 'search-fallback', 'index-pages')
        if case.input.get('language'):
            names = ('reference', 'search-pages', 'search-references', 'search-fallback', 'index-pages')
        return [row for row in self.variants if row.id in names]

    def prepare(self, ctx, case):
        spec, kind = case.input, case.input['kind']
        kb.paths()
        if kind == 'records':
            kb.build_statements(ctx.shared / 'records.sqlite3', records_of(spec))
        elif kind == 'suggestions':
            kb.build_statements(ctx.shared / 'records.sqlite3', [
                dict(id=f'WRD-{number:03d}', text=f'clear{number:02d}') for number in range(1, spec['count'] + 1)])
        elif kind == 'dependents':
            from reasoning import fact_id
            kb.build_facts(ctx.shared, decisive_fact(fact_id, spec['count'], spec['position']), reason=False)
        elif kind == 'consultation':
            rules = [dict(rule_id=f'x:rule-{n}', body=[['?x', 'rdf:type', 'x:Pump']], head=['?x', 'x:gives', f'x:result-{n}'])
                     for n in range(spec['count'])]
            rules += [dict(rule_id=f'x:ask-{n}', body=[['?x', 'rdf:type', 'x:Pump'], ['?x', 'x:has', f'x:condition-{n}']],
                           head=['?x', 'x:gives', f'x:open-{n}']) for n in range(spec['count'])]
            kb.build_facts(ctx.shared, [('x:known', 'x:is', 'x:fact')], rules)
        elif kind == 'conflicts':
            facts = [('x:part', 'x:type', 'x:shaft')]
            for number in range(spec['count']):
                facts += [(f'x:q{number}', 'rdf:type', 'owl:FunctionalProperty'), ('x:part', f'x:q{number}', '1', dict(datatype='xsd:decimal')),
                          ('x:part', f'x:q{number}', '2', dict(datatype='xsd:decimal'))]
            body = [['x:part', f'x:q{number}', '1', 'literal'] for number in range(spec['count'])]
            kb.build_facts(ctx.shared, facts, [dict(rule_id='x:all', body=body, head=['x:part', 'x:state', 'x:Checked'])])
        elif kind == 'chain':
            kb.build_facts(ctx.shared, [('x:before', 'rdf:type', 'owl:TransitiveProperty')] + [
                (f'x:n{n}', 'x:before', f'x:n{n + 1}') for n in range(spec['count'])])

    def setup(self, ctx, case, variant):
        kb.paths()
        if case.input['kind'] not in ('records', 'suggestions'):
            from ontology import open_db
            if case.input['kind'] in ('goals', 'inventory'):
                return None
            path = ctx.shared / 'kb.sqlite3'
            return kb.readonly(path) if case.input['kind'] == 'dependents' else open_db(path, 'read')
        path = ctx.shared / 'records.sqlite3'
        if variant.id not in ('reference', 'search-fallback'):
            import search_index
            with ctx.time('index-build'):
                search_index.build_index(path)
        return kb.readonly(path)

    def run(self, ctx, case, variant, state):
        spec = case.input
        kind = spec['kind']
        if kind != 'records':
            result = getattr(self, kind.replace('-', '_'))(ctx, spec, variant, state)
        elif variant.id == 'reference':
            wanted = ' JOIN term_alias a USING(statement_id) WHERE a.language=?' if spec.get('language') else ''
            rows = state.execute('SELECT s.statement_id,s.statement_text FROM source_statement s' + wanted,
                                 [spec['language']] if wanted else []).fetchall()
            result = answer([(row[0], row[1]) for row in rows], 1, 'end', '')
        else:
            result = self.records(ctx, spec, variant.id, state)
        ctx.observe('work.pages', result['pages'], method='counter of the suite')
        return result

    def records(self, ctx, spec, reader, db):
        term, mode = spec.get('term', QUERY), spec.get('mode')
        args = dict(term=term, kinds=['statement'], **({'mode': mode} if mode else {}),
                    **({'language': spec['language']} if spec.get('language') else {}))
        if reader == 'index-pages':
            import search_index

            def call(request):
                rows, state = search_index.search(db, 'records', request)
                after = request.get('offset', 0) + len(rows)
                return dict(matches=rows, page=dict(has_more=state['has_more'], next_offset=after if state['has_more'] else None),
                            outcome='complete' if state['index'] == 'ready' else 'incomplete', diagnostic=state.get('reason'))
            found = kb.read_pages(call, dict(args, page_size=500))
            return answer([(row['id'], row['fields']['body']) for row in found['rows']], *stop_of(found))
        from mcp_catalog import records

        if reader == 'record-list':
            rows, pages = [], 0
            while True:
                page = records(db, 'statements', dict(term='joint clearance', limit=100, offset=len(rows)))
                pages += 1
                rows += page
                if len(page) < 100:
                    return answer([(row['statement_id'], row['statement_text']) for row in rows], pages, 'end', '')
        compact = dict(detail='references', page_size=20, sources=['benchmark']) if reader == 'search-references' else dict(page_size=100)
        found = kb.read_pages(lambda request: kb.product_search(db, request), {**args, **compact})
        if reader != 'search-references':
            return answer([(row['id'], kb.text_of(row)) for row in found['rows']], *stop_of(found))
        opened = [(row['id'], records(db, 'statement_source', dict(id=row['id']))['statement_text']) for row in found['rows']]
        ctx.observe('work.reads', len(opened), method='counter of the suite')
        return answer(opened, *stop_of(found))

    @staticmethod
    def dependents(ctx, spec, variant, db):
        from test_reasoner import PASSAGE

        if variant.id == 'reference':
            rows = db.execute('SELECT fact_id,predicate FROM kb_fact WHERE passage_id=?', (PASSAGE,)).fetchall()
            return dict(answer([], 1, 'end', ''), examined=len(rows), values=sorted({row[1] for row in rows} - {'x:uses'}))
        from catalog_search import impact
        from kb_search_production import api_context

        databases, catalog, dispatch, records = api_context(db)
        found = kb.read_pages(lambda request: impact(databases, catalog, dispatch, records, request),
                              dict(kb='benchmark', kind='passage', id=PASSAGE, limit=200), key='dependents')
        return dict(answer([], *stop_of(found)), examined=len({row['id'] for row in found['rows']}),
                    values=sorted({row['record']['predicate'] for row in found['rows']} - {'x:uses'}))

    @staticmethod
    def suggestions(ctx, spec, variant, db):
        wanted = f'clear{spec["position"]:02d}'
        if variant.id == 'reference':
            words = [row[0] for row in db.execute('SELECT statement_text FROM source_statement')]
            return dict(answer([], 1, 'end', ''), examined=len(words), values=[word for word in words if word == wanted])
        import search_index

        size = 20
        found = search_index.autocomplete(db, 'records', 'clear', size)
        words = [row['term'] for row in found['suggestions']]
        more = found.get('has_more') or found.get('page', {}).get('has_more')
        return dict(answer([], 1, 'open' if more else 'end', 'more words exist' if more else ''), examined=len(words),
                    values=[word for word in words if word == wanted])

    @staticmethod
    def consultation(ctx, spec, variant, db):
        import consult

        result = consult.consult(db, [dict(id='o1', triple=['my:p', 'rdf:type', 'x:Pump'], origin='engineer', evidence_id='e1')])
        given = {row['triple'][2] for row in result['conclusions']}
        asked = {row['would_conclude'][2] for row in result['questions']}
        cut = result['conclusions_total'] > len(result['conclusions']) or result['questions_total'] > len(result['questions'])
        last = spec['count'] - 1
        return dict(answer([], 1, 'open' if cut else 'end', 'the totals exceed the lists' if cut else ''), examined=len(given) + len(asked),
                    values=[f'conclusion x:result-{last}'] * (f'x:result-{last}' in given) + [f'question x:open-{last}'] * (f'x:open-{last}' in asked))

    @staticmethod
    def conflicts(ctx, spec, variant, db):
        import reasoning

        fact = db.execute("SELECT fact_id FROM kb_fact WHERE object='x:Checked'").fetchone()[0]
        proof = reasoning.explain(db, fact)
        listed, total = len(proof['conflicts']), proof['conflict_count']
        return dict(answer([], 1, 'open' if total > listed else 'end', f'the list holds {listed} of {total} conflicts' if total > listed else ''),
                    examined=listed, values=[] if total > listed else [f'{listed} conflicts'])

    @staticmethod
    def chain(ctx, spec, variant, db):
        rows = [row[0] for row in db.execute("SELECT object FROM kb_fact WHERE subject='x:n0' AND predicate='x:before'")]
        return dict(answer([], 1, 'end', ''), examined=len(rows), values=[name for name in rows if name == f'x:n{spec["count"]}'])

    @staticmethod
    def goals(ctx, spec, variant, db):
        from harness.decisions import weigh

        goals = [dict(id=f'g{n}', kind='goal', direction='higher', weight=[0.9, 0.9] if n == spec['count'] - 1 else [0.01, 0.01],
                      set_by='owner') for n in range(spec['count'])]
        claims = [dict(id=f'{option}-{goal["id"]}', option_id=option, criterion_id=goal['id'], side='for', evidence_id='e',
                       text='invented', value=(9 if (option == 'x') == (goal is goals[-1]) else 3)) for option in 'xy' for goal in goals]
        try:
            result = weigh(dict(options=[dict(id=name, statement=f'Use {name}') for name in 'xy'], criteria=goals, claims=claims))
        except ValueError as error:
            return dict(answer([], 1, 'refused', str(error)), examined=0, values=[])
        return dict(answer([], 1, 'end', ''), examined=len(goals), values=[result['recommendation']['option_id']])

    @staticmethod
    def inventory(ctx, spec, variant, db):
        rows = declared_limits()
        ctx.observe('limits.declared', len(rows), method='syntax tree of the product code')
        return dict(answer([], 1, 'end', ''), values=['inventory'] if rows else [], limits=rows)

    def score(self, ctx, case, variant, output):
        expected, stop = case.expected, output['stop']
        wanted, found = set(expected['values']), set(output['values'])
        rest = max(0, expected['population'] - output['examined'])
        absent, wrong = sorted(wanted - found), sorted(found - wanted)
        silent, false = int(stop == 'end' and rest > 0), int(stop == 'end' and bool(absent))
        blocked = int(stop != 'end' and bool(absent))
        failures = []
        if silent or false:
            failures.append(Failure('silent-truncation', f'The reader {variant.id} declares a complete result after {output["examined"]} of '
                                    f'{expected["population"]} records.', 'The reader concludes that no other evidence exists.', 'high',
                                    expected=expected['values'], observed=output['values']))
        elif absent:
            failures.append(Failure('limit', f'The reader {variant.id} stops after {output["examined"]} of {expected["population"]} records: '
                                    f'{output["reason"]}', 'The limit is visible and prevents the answer.', 'medium',
                                    expected=expected['values'], observed=output['values']))
        if wrong:
            failures.append(Failure('wrong-result', 'The result holds a value that is not valid.', severity='high',
                                    expected=expected['values'], observed=output['values']))
        rows = [Observation('limits.examined', output['examined']), Observation('limits.remainder', rest),
                Observation('limits.silent_truncation', silent), Observation('limits.false_absence', false),
                Observation('limits.blocked_answer', blocked), kb.rate('outcome.correct_answers', int(not absent and not wrong), 1)]
        outcome = 'correct' if not failures else 'abstained' if blocked and not wrong else 'wrong'
        return Score(not failures, outcome, rows, failures)


def stop_of(found):
    return found['pages'], found['stop'], found['reason']


def answer(rows, pages, stop, reason):
    """What the client knows at the end: the distinct records and the values of the valid ones."""
    texts = dict(rows)
    values = sorted({match[1] for text in texts.values() for match in [VALID.search(text)] if match})
    position = next((place for place, (_, text) in enumerate(rows, 1) if VALID.search(text)), None)
    return dict(examined=len(texts), pages=pages, stop=stop, reason=reason, values=values, first_valid_position=position)


SUITES = [Limits()]
