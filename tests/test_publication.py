"""Publication of selected records to a shared collection, activation in a receiving project, and refresh of a local variant.

tests/postgres_fixture.py names the variables of the server. Each test makes one database and its own roles, and removes them. Each
command runs in a fresh process. A preview, a held release and a refused command leave the server, the files and the settings equal.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
import test_library as library_cases  # noqa: E402
import test_postgres_loading as loading  # noqa: E402

import ontology  # noqa: E402
import publication  # noqa: E402

KB, DRIVER, REASON = loading.KB, loading.DRIVER, loading.REASON
# {subject: rows of fixture.knowledge_base}
SUBJECTS = {
    'software': fixture.SOFTWARE,
    'mechanical': [('bolt', 'A bolt of the class 8.8 takes a preload.', '60 kN'), ('weld', 'A fillet weld needs a throat size.', '5 mm'),
                   ('trial', 'A trial of a supplier part.', '3 parts')],
    'electrical': fixture.ELECTRICAL}


def rule(name, version, action, passage, **more):
    return dict(rule_id=f'rule:{name}', version=version, kind='case', condition=f'A task concerns the {name}.', action=action, passage_id=f'psg-{passage}', **more)


def pattern(name, version, passage):
    return dict(rule_id=f'rule:{name}', version=version, kind='kb', condition='A part has a limit.', action='The part has a checked limit.', passage_id=f'psg-{passage}',
                body=[['?x', 'ex:limit', '?y']], head=['?x', 'ex:checked', '?y'], filters=[], negated=[])


def add(path, **records):
    with closing(ontology.open_db(path, 'load')) as db:
        found = ontology.RecordLoader(db).load(records)
    assert not found['refused'] and not found['waiting'], found


@unittest.skipIf(REASON, REASON)
class PublicationCase(loading.LoadCase):
    prefix = 'pg_06'

    def setUp(self):
        super().setUp()
        self.other = self.new_project('receiver')
        self.other.collection = 'team'
        self.project.collection = 'team'
        self.other.profiles(readers=self.server.profile(self.other.home, self.reader))
        self.other.storage(collections={KB: dict(route='postgresql', profile='readers', collection='team')})

    def run_command(self, action, *args, code=0, project=None, collection='team', profile='team', **environment):
        project = project or self.project
        done = project.run('kb/publication.py', action, *args, '--kb', KB, '--profile', profile, '--collection', collection, *project.places(), **DRIVER, **environment)
        self.assertEqual(done.returncode, code, (action, args, done.stdout[-3000:], done.stderr[-3000:]))
        return json.loads(done.stderr if code == 2 else done.stdout)

    def select(self, name='selection.json', withdraw=None, valid_until=None, library=None, **publish):
        data = {name: value for name, value in dict(publish=publish, withdraw=withdraw, valid_until=valid_until, library=library).items() if value}
        return self.give(data, name)

    def preview(self, path, *args, **more):
        return self.run_command('publish', path, *args, **more)

    def publish(self, path, *args, release=None, code=0, **more):
        """The reply of the write of the release that a preview shows."""
        release = release or self.preview(path, *args, **{name: value for name, value in more.items() if name != 'code'})['release']
        return self.run_command('publish', path, *args, '--release', release, '--save', code=code, **more)

    def server_change(self, sql):
        """Change a row of the server beside each command."""
        schema, table = self.schema(), re.search(r'\{\}\.(\w+)', sql)[1]
        self.sql(f'ALTER TABLE {schema}.{table} DISABLE TRIGGER USER; {sql.format(schema)}; ALTER TABLE {schema}.{table} ENABLE TRIGGER USER')

    def state(self):
        """Each row of the schemas of the server, and each file of both projects outside the user state."""
        rows = {}
        for schema, name in self.sql("SELECT schemaname,tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')"):
            rows[schema, name] = sorted(map(repr, self.sql(f'SELECT t.*, t.xmin::text FROM {schema}.{name} t')))
        for project in (self.project, self.other):
            for file in sorted(path for path in project.home.rglob('*') if path.is_file() and not {'state', 'cache'} & set(path.relative_to(project.home).parts)):
                rows[str(file)] = hashlib.sha256(file.read_bytes()).hexdigest()
        return rows

    def ask(self, tool, project=None, **args):
        return (project or self.other).call(tool, dict(kb=KB, **args), **DRIVER)

    def rules(self, task, project=None):
        """[action] of find_rules, and the reply."""
        found = self.ask('find_rules', project, task=task)['result']
        return [row['action'] for entry in found['entries'] for row in entry['rules']], found


class Tokens(unittest.TestCase):
    def test_a_token_longer_than_a_file_name_and_a_file_with_the_reply(self):
        token = f"1.1.{'a' * 64}.{'A' * 300}"
        self.assertEqual(publication.read_token(token), token)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'preview.json'
            path.write_text(json.dumps(dict(release=token)))
            self.assertEqual(publication.read_token(str(path)), token)
        with self.assertRaises(publication.StoreFault) as raised:
            publication.read_token('absent.json')
        self.assertEqual(raised.exception.cause, 'release')


class RuleVersions(unittest.TestCase):
    """The versions of a rule that a project reads, without a server."""

    def answers(self, stored, published, active=()):
        """{version: end date} after withhold. stored: {version: (start, end, status)}. published: {version: closed versions}."""
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE kb_inference_rule(rule_id,version,status,valid_from,valid_until)')
            db.executemany("INSERT INTO kb_inference_rule VALUES('r',?,?,?,?)", [(version, status, start, end) for version, (start, end, status) in stored.items()])
            record = lambda version: dict(kind='case', action=f'Do {version}.', status=stored[version][2], **({'valid_from': stored[version][0]} if stored[version][0] else {}))
            names = {f'rule:r:{version}': {publication.sha(publication.rule_text(record(version)))} for version in active}
            withheld = publication.withhold([(('r', version), closed, record(version)) for version, closed in published.items()], names, db.execute)
            self.assertEqual([row[1] for row in withheld], [version for version in published if version not in active and stored[version][2] == 'active'])
            return dict(db.execute("SELECT version,valid_until FROM kb_inference_rule WHERE status='active' ORDER BY version").fetchall())

    def test_an_earlier_version_ends_with_the_first_later_version_that_the_project_uses(self):
        one, two, three = (None, '2026-01-01', 'active'), ('2026-01-01', '2026-02-01', 'active'), ('2026-02-01', None, 'active')
        chain, published = {1: one, 2: two, 3: three}, {1: [], 2: [1], 3: [2]}
        for active, wanted in (((1,), {1: None}), ((1, 2), {1: '2026-01-01', 2: None}), ((1, 3), {1: '2026-02-01', 3: None}),
                               ((1, 2, 3), {1: '2026-01-01', 2: '2026-02-01', 3: None}), ((), {})):
            with self.subTest(active=active):
                self.assertEqual(self.answers(chain, published, active), wanted)
        with self.subTest('version 3 came by load, so each project uses it'):
            self.assertEqual(self.answers(chain, {1: [], 2: [1]}, (1,)), {1: '2026-02-01', 3: None})
        with self.subTest('version 3 came before version 2'):
            self.assertEqual(self.answers({1: (None, '2026-02-01', 'active'), 2: ('2026-01-01', None, 'active'), 3: three}, {1: [], 3: [1], 2: []}, (1, 2)),
                             {1: '2026-01-01', 2: None})
        with self.subTest('an end date of the source stays'):
            self.assertEqual(self.answers({1: (None, '2025-06-01', 'active'), 2: ('2026-01-01', None, 'active')}, {1: [], 2: []}, (1,)), {1: '2025-06-01'})

    def test_an_earlier_version_with_its_own_later_end_date_ends_with_the_first_later_version_that_the_project_uses(self):
        stored = {1: (None, '2026-12-31', 'active'), 2: ('2026-06-01', None, 'active'), 3: ('2026-09-01', None, 'active')}
        published = {1: [], 2: [], 3: [2]}
        for active, wanted in (((1,), {1: '2026-12-31'}), ((1, 2), {1: '2026-06-01', 2: None}), ((1, 3), {1: '2026-09-01', 3: None}),
                               ((1, 2, 3), {1: '2026-06-01', 2: '2026-09-01', 3: None})):
            with self.subTest(active=active):
                self.assertEqual(self.answers(stored, published, active), wanted)
        with self.subTest('version 2 was published before version 1'):
            self.assertEqual(self.answers({1: (None, None, 'active'), 2: ('2026-06-01', None, 'active')}, {1: [], 2: []}, (1, 2)), {1: '2026-06-01', 2: None})
        with self.subTest('a withdrawn version answers at no date, so the own end date of the source holds'):
            self.assertEqual(self.answers({1: (None, '2026-12-31', 'active'), 2: ('2026-06-01', None, 'withdrawn')}, {1: [], 2: []}, (1, 2)), {1: '2026-12-31'})

    def test_a_withdrawn_version_ends_an_earlier_one_only_in_a_project_that_used_it(self):
        stored, published = {1: (None, '2026-01-01', 'active'), 2: ('2026-01-01', None, 'withdrawn')}, {1: [], 2: [1]}
        self.assertEqual(self.answers(stored, published, (1,)), {1: None})
        self.assertEqual(self.answers(stored, published, (1, 2)), {1: '2026-01-01'})


class Rights(unittest.TestCase):
    def test_a_stated_restriction_and_other_terms(self):
        rows = lambda *rights: dict(src_edition_evidence=[dict(rights_json=json.dumps(value)) for value in rights])
        for rights in (dict(redistribution=False), dict(status='restricted'), dict(redistribution='not permitted'), dict(redistribution='none'), dict(licence='Internal use only.'),
                       dict(rights_notice='This file must not be redistributed.'), dict(rights=dict(terms=['No redistribution without a contract']))):
            with self.subTest(rights):
                self.assertTrue(publication.restricted(rows(dict(licence='CC0-1.0'), rights)))
        for rights in (dict(status='unknown'), dict(licence='CC-BY-4.0'), dict(redistribution=True), dict(licence='CC0-1.0', note='There is no redistribution restriction.'), dict(licence='Redistribution and use are permitted.'), {},
                       dict(rights='All rights reserved.'), dict(redistribution=None), dict(rights=dict(distribution=None, redistributable=[None]), status=None)):
            with self.subTest(rights):
                self.assertFalse(publication.restricted(rows(rights)))
        self.assertFalse(publication.restricted(rows()))


class PublishTests(PublicationCase):
    def test_a_new_collection_a_team_rule_and_one_method_of_a_mixed_project_reach_a_second_identity(self):
        for number, (subject, rows) in enumerate(SUBJECTS.items()):
            if number:
                fixture.knowledge_base(self.folder / f'{subject}.sqlite3', subject, rows)
                self.project.complete.unlink()
                (self.folder / f'{subject}.sqlite3').rename(self.project.complete)
            key = rows[0][0]
            add(self.file, rules=[rule(key, 1, f'Record the {key}.', key), rule('private', 1, 'A private method.', rows[1][0])])
            path, settings = self.select(rules=[f'rule:{key}'], facts=[f'fact-{key}']), self.project.settings.exists()
            name = f'shared-{subject}'
            before = self.state()
            seen = self.preview(path, '--audience', 'readers', collection=name)
            self.assertEqual(self.state(), before)
            self.assertEqual((seen['status'], seen['collection_state'], seen['base_revision']), ('planned', 'new', None))
            self.assertEqual([(row['member'], row['action'], row['state']) for row in seen['members']],
                             [(f'rule:rule:{key}:1', 'addition', 'ready'), (f'fact:fact-{key}', 'addition', 'ready')])
            self.assertEqual(seen['members'][0]['evidence'][0]['locator'], 'Page 1')
            self.assertIn('rights', [row['field'] for row in seen['flags']['missing']])
            self.assertEqual((seen['flags']['result'], seen['flags']['information']), ('PASS', 'INCOMPLETE'))
            self.assertNotIn(rows[0][1], json.dumps(seen['members'], ensure_ascii=False))       # the text of the passage stays private
            self.assertEqual(seen['not_selected']['facts'], len(rows) - 1 + (3 if subject == 'software' else 0))
            done = self.publish(path, '--audience', 'readers', release=seen['release'], collection=name)
            self.assertEqual((done['status'], done['revision'], done['audience']['profiles'][0]['result']), ('published', '1.1', 'PASS'))
            self.assertEqual(self.project.settings.exists(), settings)
            self.other.storage(collections={KB: dict(route='postgresql', profile='readers', collection=name)})
            facts = self.ask('facts')
            self.assertEqual(([row['fact_id'] for row in facts['result']], facts['page']['total']), ([f'fact-{key}'], 1))
            self.assertEqual(self.ask('passages')['page']['total'], 1)
            found = self.run_command('received', project=self.other, profile='readers', collection=name)
            row = found['publications'][0]
            self.assertEqual((row['publication_id'], row['publisher'], row['revision'], row['replaces']), (done['publication_id'], 'team', '1.1', None))
            self.assertEqual([(member['member'], member['state']) for member in row['members']], [(f'fact:fact-{key}', 'available'), (f'rule:rule:{key}:1', 'inactive')])
            actions, reply = self.rules(key)
            self.assertEqual((actions, reply['inactive_candidates']), ([], 1))
            self.run_command('activate', '--publication', done['publication_id'], '--save', project=self.other, profile='readers', collection=name)
            actions, reply = self.rules(key)
            self.assertEqual((actions, 'inactive_candidates' in reply), ([f'Record the {key}.'], False))


class ReleaseTests(PublicationCase):
    """One collection `team` with a first publication, and further releases."""

    def setUp(self):
        super().setUp()
        add(self.file, rules=[rule('retry', 1, 'Wait 1 s.', 'retry'), pattern('limit', 1, 'pool')])
        self.first = self.publish(self.select('first.json', rules=['rule:retry'], facts=['fact-retry']), '--audience', 'readers')

    def row(self, reply, member):
        return next(row for row in reply['members'] if row['member'] == member)

    def fact(self, triple, passage='psg-pool', **more):
        """The ID of a new stated fact of the project."""
        import reasoning
        add(self.file, facts=[dict(triple=triple, object_kind='literal', passage_id=passage, **more)])
        return reasoning.fact_id(*triple, 'literal')

    def test_a_new_version_of_a_team_rule_waits_for_each_project_and_ends_the_earlier_one(self):
        self.run_command('activate', '--publication', self.first['publication_id'], '--save', project=self.other, profile='readers')
        add(self.file, rules=[rule('retry', 2, 'Wait 9 s.', 'retry', valid_from='2026-01-01')])
        seen = self.preview(self.select(rules=[dict(rule_id='rule:retry', version=2)]))
        self.assertIn('rule:rule:retry:1 ends on 2026-01-01', self.row(seen, 'rule:rule:retry:2')['effects'])
        self.assertEqual([row['profile'] for row in seen['audience']['profiles']], ['readers'])
        done = self.publish(self.select(rules=[dict(rule_id='rule:retry', version=2)]), release=seen['release'])
        actions, reply = self.rules('retry')
        self.assertEqual((actions, reply['inactive_candidates']), (['Wait 1 s.'], 1))
        self.assertNotIn('valid_until', json.dumps(reply['entries']))
        planned = self.run_command('activate', '--publication', done['publication_id'], project=self.other, profile='readers')
        self.assertEqual((planned['status'], planned['activated']), ('planned', ['rule:rule:retry:2']))
        self.assertEqual(self.rules('retry')[0], ['Wait 1 s.'])
        self.run_command('activate', '--publication', done['publication_id'], '--save', project=self.other, profile='readers')
        found = self.ask('find_rules', task='retry', as_of='2026-06-01')['result']
        self.assertEqual([row['action'] for entry in found['entries'] for row in entry['rules']], ['Wait 9 s.'])
        # An unreadable file of the activations affects the published rules alone.
        path = publication.activations_file(self.other.root)
        text = path.read_text()
        path.write_text('{')
        self.assertEqual((self.rules('retry')[0], self.ask('facts')['page']['total']), ([], 1))
        self.assertIn('activations_error', self.run_command('received', project=self.other, profile='readers'))
        path.write_text(text)
        self.assertEqual(self.ask('find_rules', task='retry', as_of='2026-06-01')['result'], found)
        # A changed text of the rule on the server needs a new activation.
        self.server_change("UPDATE {}.kb_inference_rule SET action='Wait 99 s.' WHERE version=2")
        self.assertNotIn('Wait 99 s.', self.rules('retry')[0])

    def dated(self, day, project=None, task='retry'):
        found = self.ask('find_rules', project, task=task, as_of=day)['result']
        return [row['action'] for entry in found['entries'] for row in entry['rules']]

    def version(self, number, start):
        """The publication of a further version of the rule."""
        add(self.file, rules=[rule('retry', number, f'Wait {number}0 s.', 'retry', valid_from=start)])
        return self.publish(self.select(rules=[dict(rule_id='rule:retry', version=number)]))['publication_id']

    def use(self, publication_id):
        self.run_command('activate', '--publication', publication_id, '--save', project=self.other, profile='readers')

    def test_a_project_with_version_3_and_without_version_2_gets_one_version_at_each_date(self):
        self.use(self.first['publication_id'])
        second, third = self.version(2, '2026-01-01'), self.version(3, '2026-02-01')
        self.assertEqual([self.dated(day) for day in ('2026-01-15', '2026-06-01')], [['Wait 1 s.'], ['Wait 1 s.']])
        self.use(third)
        self.assertEqual([self.dated(day) for day in ('2026-01-15', '2026-06-01')], [['Wait 1 s.'], ['Wait 30 s.']])
        self.use(second)
        self.assertEqual([self.dated(day) for day in ('2025-06-01', '2026-01-15', '2026-06-01')], [['Wait 1 s.'], ['Wait 20 s.'], ['Wait 30 s.']])

    def test_a_version_with_its_own_later_end_date_gives_one_version_at_each_date(self):
        add(self.file, rules=[rule('pool', 1, 'Wait 1 s.', 'pool', valid_until='2026-12-31')])
        first = self.publish(self.select(rules=[dict(rule_id='rule:pool', version=1)]))['publication_id']
        add(self.file, rules=[rule('pool', 2, 'Wait 2 s.', 'pool', valid_from='2026-06-01')])
        seen = self.preview(self.select(rules=[dict(rule_id='rule:pool', version=2)]))
        self.assertIn('rule:rule:pool:1 ends on 2026-06-01 in each project that uses this version. Its own end date 2026-12-31 stays in the collection',
                      self.row(seen, 'rule:rule:pool:2')['effects'])
        second = self.publish(self.select(rules=[dict(rule_id='rule:pool', version=2)]), release=seen['release'])['publication_id']
        days = ('2026-05-01', '2026-08-01', '2027-02-01')
        self.use(first)
        self.assertEqual([self.dated(day, task='pool') for day in days], [['Wait 1 s.'], ['Wait 1 s.'], []])
        self.use(second)
        self.assertEqual([self.dated(day, task='pool') for day in days], [['Wait 1 s.'], ['Wait 2 s.'], ['Wait 2 s.']])
        self.publish(self.select(withdraw=dict(publication=second)))
        self.assertEqual([self.dated(day, task='pool') for day in days], [['Wait 1 s.'], ['Wait 1 s.'], []])
        self.assertEqual(self.sql(f"SELECT valid_until FROM {self.schema()}.kb_inference_rule WHERE rule_id='rule:pool' AND version=1"), [('2026-12-31',)])

    def test_a_withdrawal_of_a_version_that_a_project_never_used_keeps_its_earlier_version(self):
        self.use(self.first['publication_id'])
        second = self.version(2, '2026-01-01')
        seen = self.publish(self.select(withdraw=dict(rules=[dict(rule_id='rule:retry', version=2)])))
        self.assertEqual(self.row(seen, 'rule:rule:retry:2')['effects'], ['rule:rule:retry:1 keeps the end date 2026-01-01 in each project where this version answered'])
        self.assertEqual(self.dated('2026-06-01'), ['Wait 1 s.'])
        self.assertEqual(self.sql(f'SELECT version,status,valid_until FROM {self.schema()}.kb_inference_rule ORDER BY 1'), [(1, 'active', '2026-01-01'), (2, 'withdrawn', None)])
        refused = self.run_command('activate', '--publication', second, '--save', project=self.other, profile='readers', code=1)
        self.assertEqual([row['member'] for row in refused['refused']], ['rule:rule:retry:2'])

    def test_a_restricted_source_text_is_held_and_its_fact_names_the_restriction(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("INSERT INTO src_edition_evidence(edition_id,source_sha256,registration_sha256,language,rights_json,acquisition_json) VALUES('ed-software',?,?,'en',?,'{}')",
                       ('a' * 64, 'b' * 64, json.dumps(dict(status='restricted', redistribution=False))))
        path, before = self.select(passages=['psg-pool'], statements=['st-pool'], facts=['fact-pool']), self.state()
        seen = self.preview(path, code=1)
        self.assertEqual([(row['member'], row['state']) for row in seen['members']], [('passage:psg-pool', 'held'), ('statement:st-pool', 'held'), ('fact:fact-pool', 'ready')])
        self.assertIn(publication.RESTRICTED, self.row(seen, 'passage:psg-pool')['held_by'][0])
        self.assertEqual((self.row(seen, 'fact:fact-pool')['effects'], seen['sets'], seen['flags']['result']), ([publication.RESTRICTED], [['fact:fact-pool']], 'FAIL'))
        self.assertEqual(self.publish(path, release=seen['release'], code=1)['saved'], False)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.publish(self.select(facts=['fact-pool']))['status'], 'published')
        text = self.sql(f"SELECT summary FROM {self.schema()}.src_source_passage WHERE passage_id='psg-pool'")
        self.assertEqual(text, [(None,)])

    def test_an_exported_file_names_each_published_rule_without_an_activation(self):
        out = self.folder / 'export' / 'team.sqlite3'
        found = self.command('export', '--to', str(out))
        self.assertEqual(found['inactive_candidates'], ['rule:rule:retry:1'])
        self.assertIn('without its receipt', found['inactive_candidates_reason'])
        planned = self.command('switch', '--to', 'sqlite', '--file', str(out))
        self.assertEqual(planned['inactive_candidates'], ['rule:rule:retry:1'])
        self.run_command('activate', '--publication', self.first['publication_id'], '--save')
        self.assertNotIn('inactive_candidates', self.command('export', '--to', str(out)))
        self.assertNotIn('inactive_candidates', self.command('switch', '--to', 'sqlite', '--file', str(out)))
        publication.activations_file(self.project.root).unlink()
        self.assertEqual(self.command('switch', '--to', 'sqlite', '--file', str(out), '--save')['inactive_candidates'], ['rule:rule:retry:1'])
        self.assertEqual(self.rules('retry', self.project)[0], ['Wait 1 s.'])

    def test_a_second_text_for_one_rule_version_is_held_and_an_independent_record_has_its_own_set(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE kb_inference_rule SET action='Wait 2 s.' WHERE rule_id='rule:retry'")
        path, before = self.select(rules=['rule:retry'], facts=['fact-pool']), self.state()
        seen = self.preview(path, code=1)
        self.assertEqual((seen['status'], seen['sets']), ('held', [['fact:fact-pool']]))
        self.assertIn('The next free version is 2', self.row(seen, 'rule:rule:retry:1')['held_by'][0])
        self.assertEqual(seen['flags']['result'], 'FAIL')
        done = self.publish(path, release=seen['release'], code=1)
        self.assertEqual((done['status'], done['saved']), ('held', False))
        self.assertEqual(self.state(), before)
        self.assertEqual(self.publish(self.select(facts=['fact-pool']))['status'], 'published')

    def test_an_equal_record_is_a_reference_and_a_contradiction_stays_beside_the_first_fact(self):
        one, two = self.fact(['ex:Pump', 'ex:pressure', '5 bar']), self.fact(['ex:Pump', 'ex:pressure', '7 bar'], 'psg-b')
        self.publish(self.select(facts=[one]))
        seen = self.preview(self.select(facts=[one, two]))
        self.assertEqual([row['action'] for row in seen['members']], ['reference', 'addition'])
        self.assertIn(f'fact:{one} gives another object', self.row(seen, f'fact:{two}')['effects'][0])
        self.publish(self.select(facts=[one, two]), release=seen['release'])
        self.assertEqual({row['object'] for row in self.ask('facts')['result']}, {'5 bar', '7 bar', 'delay before each retry'})

    def test_a_further_source_of_a_fact_joins_the_present_one(self):
        one = self.fact(['ex:Pump', 'ex:pressure', '5 bar'])
        self.publish(self.select(facts=[one]))
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE kb_fact SET passage_id='psg-b' WHERE fact_id=?", (one,))
        seen = self.preview(self.select(facts=[one]))
        row = self.row(seen, f'fact:{one}')
        self.assertEqual((row['action'], row['before']['passage_id']), ('revision', 'psg-pool'))
        self.publish(self.select(facts=[one]), release=seen['release'])
        schema = self.schema()
        self.assertEqual(self.sql(f"SELECT passage_id FROM {schema}.src_fact_passage WHERE fact_id='{one}' ORDER BY 1"), [('psg-b',), ('psg-pool',)])

    def test_a_meaning_names_its_absent_entity_and_domain_and_goes_out_with_them(self):
        seen = self.preview(self.select(meanings=['m-retry']), code=1)
        self.assertEqual([(row['member'], row['state'], row['holds']) for row in seen['prerequisites']],
                         [('domain:d', 'not_selected', True), ('entity:ex:Retry', 'not_selected', True)])
        self.assertEqual(self.row(seen, 'meaning:m-retry')['held_by'], ['domain:d', 'entity:ex:Retry'])
        path = self.select(meanings=['m-retry'], entities=['ex:Retry'], domains=['d'])
        done = self.publish(path)
        self.assertEqual(done['sets'], [['meaning:m-retry', 'entity:ex:Retry', 'domain:d']])
        found = self.ask('meanings', term='second attempt')
        self.assertIn('A repeated request.', json.dumps(found))
        self.assertEqual({row['action'] for row in self.preview(path)['members']}, {'reference'})

    def derived(self, circle=False):
        """fact:top needs fact:mid and the rule; fact:mid needs the stated fact:ground."""
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES('run','','x')")
            for name in ('mid', 'top'):
                db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,run_id) VALUES(?,?,'ex:checked','1','literal','derived','run')", (name, f'ex:{name}'))
                db.execute("INSERT INTO kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES(?,'rule:limit',1,'run',1)", (name,))
            db.execute("INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('top',0,'mid')")
            db.execute("INSERT INTO kb_fact_premise(fact_id,position,premise_fact_id) VALUES('mid',0,?)", ('top' if circle else 'fact-pool',))

    def test_a_private_premise_below_a_selected_dependency_is_named_and_never_included(self):
        self.derived()
        seen = self.preview(self.select(facts=['top', 'mid'], rules=['rule:limit']), code=1)
        self.assertEqual([row for row in seen['prerequisites'] if row['holds']],
                         [dict(member='fact:fact-pool', needed_by=['fact:top', 'fact:mid'], state='not_selected', holds=True)])
        self.assertEqual((seen['sets'], [row['state'] for row in seen['members']]), ([['rule:rule:limit:1']], ['held', 'held', 'ready']))
        self.assertNotIn('20 connections', json.dumps(seen))        # the object of the private premise
        path = self.select(facts=['top', 'fact-pool'], rules=['rule:limit'])
        done = self.publish(path)
        self.assertEqual([row['action'] for row in done['members']], ['derived', 'addition', 'addition'])
        self.assertEqual(self.sql(f'SELECT count(*) FROM {self.schema()}.kb_fact WHERE fact_id IN (%s,%s)', 'top', 'mid'), [(0,)])

    def test_a_circle_of_premises_without_a_stated_fact_is_held(self):
        self.derived(circle=True)
        seen = self.preview(self.select(facts=['top'], rules=['rule:limit']), code=1)
        self.assertEqual((self.row(seen, 'fact:top')['held_by'], seen['sets']), (['fact:mid'], [['rule:rule:limit:1']]))

    def test_a_private_text_and_a_private_place_stay_out(self):
        marked = self.fact(['ex:Pump', 'ex:log', 'see /Users/someone/plant/run.log'])
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE document_edition SET url='file:///Users/someone/handbook.pdf'")
        seen = self.preview(self.select(facts=[marked, 'fact-pool']), code=1)
        self.assertEqual([(row['member'], row['field']) for row in seen['private_text']], [(f'fact:{marked}', 'triple[2]')])
        self.assertEqual(seen['sets'], [['fact:fact-pool']])
        row = self.row(seen, 'fact:fact-pool')
        self.assertIn('url: it names a private place', row['withheld'])
        self.assertIsNone(row['evidence'][0]['url'])
        self.assertNotIn('handbook.pdf', json.dumps(seen))

    def test_a_change_of_the_same_record_stops_the_release_and_a_change_elsewhere_does_not(self):
        path = self.select(rules=[dict(rule_id='rule:limit', version=1)], facts=['fact-pool'])
        approved = self.preview(path)['release']
        self.command('load', self.give(dict(facts=[dict(triple=['ex:Other', 'ex:note', 'x'], object_kind='literal', passage_id='psg-retry')])))
        self.assertEqual(self.publish(path, release=approved)['status'], 'published')       # another record changed
        add(self.file, rules=[rule('pool', 1, 'Close it.', 'pool')])
        path = self.select(rules=['rule:pool'], facts=['fact-b'])
        approved = self.preview(path)['release']
        self.command('load', self.give(dict(rules=[rule('pool', 1, 'Open it.', 'retry')])))
        before = self.state()
        done = self.publish(path, release=approved, code=1)
        self.assertEqual((done['status'], done['saved']), ('changed', False))
        self.assertEqual([(row['member'], row['approved'], row['present']['action']) for row in done['target_changes']],
                         [('rule:rule:pool:1', dict(action='addition', changed=['collection']), 'Open it.')])
        self.assertEqual(done['sets'], [['fact:fact-b']])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.publish(self.select(facts=['fact-b']))['status'], 'published')

    def test_a_change_in_the_project_after_the_preview_stops_the_release(self):
        one = self.fact(['ex:Pump', 'ex:pressure', '5 bar'])
        path = self.select(facts=[one, 'fact-pool'])
        approved = self.preview(path)['release']
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE kb_fact SET valid_until='2026-02-01' WHERE fact_id=?", (one,))
        done = self.publish(path, release=approved, code=1)
        self.assertEqual([(row['member'], row['approved']['changed']) for row in done['target_changes']], [(f'fact:{one}', ['project'])])

    def test_a_repeated_submission_and_a_lost_answer_give_one_publication(self):
        path = self.select(facts=['fact-pool'])
        seen = self.preview(path)
        door = fixture.Door((self.server.host, self.server.port))
        self.addCleanup(door.close)
        self.team(host='127.0.0.1', port=door.port)
        door.lose(b'COMMIT', times=1, after=b'INSERT INTO kb_publication_member')
        done = self.publish(path, release=seen['release'])
        self.assertTrue(done['settled'] and done['saved'])
        ident, count = done['publication_id'], f'SELECT count(*) FROM {self.schema()}.kb_publication'
        self.team()
        for more in ((), ('--operation-id', ident)):
            again = self.publish(path, *more, release=seen['release'])
            self.assertEqual((again['settled'], again['publication_id'], again['revision']), (True, ident, done['revision']))
        self.assertEqual(self.sql(count), [(2,)])
        # The command ended before the reading with each reader, so the receipt states no result for it.
        self.assertEqual(self.run_command('received')['publications'][-1]['checks'][-1], dict(check='recipient', result='UNDETERMINED'))

    def test_a_lost_line_before_the_end_writes_nothing_and_the_same_call_ends_it(self):
        path = self.select(facts=['fact-pool'])
        seen, before = self.preview(path), self.sql(f'SELECT revision FROM {self.schema()}.kb_state')
        door = fixture.Door((self.server.host, self.server.port))
        self.addCleanup(door.close)
        self.team(host='127.0.0.1', port=door.port)
        door.lose(b'COMMIT', when='before', times=1, after=b'INSERT INTO kb_publication_member')
        refused = self.publish(path, release=seen['release'], code=2)
        self.assertEqual((refused['cause'], refused['state']), ('outage', 'open'))
        self.assertEqual(self.sql(f'SELECT revision FROM {self.schema()}.kb_state'), before)
        self.team()
        done = self.publish(path, release=seen['release'])
        self.assertEqual((done['status'], done['publication_id']), ('published', refused['operation_id']))

    def test_an_error_in_the_last_statement_leaves_the_server_equal(self):
        schema = self.schema()
        self.sql(f"CREATE FUNCTION {schema}.stop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.member='fact:fact-b' THEN RAISE EXCEPTION 'no'; END IF; "
                 f'RETURN NEW; END $$; CREATE TRIGGER stop BEFORE INSERT ON {schema}.kb_publication_member FOR EACH ROW EXECUTE FUNCTION {schema}.stop()')
        path, count = self.select(facts=['fact-pool', 'fact-b']), f'SELECT count(*), max(revision) FROM {schema}.kb_change'
        before = self.sql(count), self.sql(f'SELECT revision FROM {schema}.kb_state')
        self.publish(path, code=2)
        self.assertEqual((self.sql(count), self.sql(f'SELECT revision FROM {schema}.kb_state')), before)
        self.sql(f'DROP TRIGGER stop ON {schema}.kb_publication_member')
        self.assertEqual(self.publish(path)['status'], 'published')

    def test_two_publishers_at_one_time_give_each_release_once(self):
        """Two independent releases enter. Two releases for one absent collection: one enters, and the other one sees the difference."""
        paths = [self.select(f'part-{number}.json', facts=[name]) for number, name in enumerate(('fact-pool', 'fact-b'))]
        for collection, wanted in (('team', ['published', 'published']), ('fresh', ['changed', 'published'])):
            tokens = [self.preview(path, collection=collection)['release'] for path in paths]
            with ThreadPoolExecutor(2) as pool:
                found = list(pool.map(lambda pair: self.project.run('kb/publication.py', 'publish', pair[0], '--release', pair[1], '--save', '--kb', KB, '--profile', 'team',
                                                                    '--collection', collection, *self.project.places(), **DRIVER), zip(paths, tokens)))
            replies = [json.loads(done.stdout or done.stderr) for done in found]
            self.assertEqual(sorted(reply.get('status', str(reply)) for reply in replies), wanted)
            for path in paths:
                self.publish(path, collection=collection)
            self.assertEqual({row['action'] for path in paths for row in self.preview(path, collection=collection)['members']}, {'reference'})

    def test_a_right_that_ended_after_the_preview_stops_the_write(self):
        path, schema = self.select(facts=['fact-pool']), self.schema()
        approved = self.preview(path)['release']
        self.sql(f'ALTER TABLE {schema}.kb_fact OWNER TO postgres; GRANT SELECT ON {schema}.kb_fact TO {self.writer}')
        refused = self.publish(path, release=approved, code=2)
        self.assertEqual(refused['cause'], 'permission')
        self.assertNotIn(self.writer, json.dumps(refused))
        self.assertEqual(len(self.ask('facts')['result']), 1)           # the reader keeps the first publication
        self.sql(f'ALTER TABLE {schema}.kb_fact OWNER TO {self.writer}')
        self.assertEqual(self.publish(path, release=approved)['status'], 'published')

    def test_a_narrower_audience_and_an_absent_release_are_refused(self):
        further = self.server.role('further')
        self.project.profiles(team=self.server.profile(self.project.home, self.writer), readers=self.server.profile(self.project.home, self.reader),
                              further=self.server.profile(self.project.home, further))
        path = self.select(facts=['fact-pool'])
        seen = self.preview(path, '--audience', 'further', code=1)
        self.assertEqual((seen['status'], len(seen['held_by'])), ('held', 1))
        self.assertIn('readers', seen['held_by'][0])
        self.assertEqual(self.run_command('publish', path, '--save', code=2)['cause'], 'release')
        done = self.publish(path, '--audience', 'further', '--audience', 'readers')
        self.assertEqual([(row['profile'], row['result']) for row in done['audience']['profiles']], [('further', 'PASS'), ('readers', 'PASS')])
        self.assertEqual(self.run_command('publish', self.give(dict(publish=dict(notes=['x']))), code=2)['error'].partition(':')[0], 'publish')

    def test_a_withdrawal_a_dated_end_and_the_return_of_a_publication(self):
        path = self.select(facts=['fact-pool'], rules=['rule:limit'])
        second = self.publish(path)
        gone = self.publish(self.select(withdraw=dict(facts=['fact-retry'])))
        self.assertIsNone(self.row(gone, 'fact:fact-retry')['content'])
        self.assertEqual([row['fact_id'] for row in self.ask('facts')['result']], ['fact-pool'])
        back = self.publish(self.select(withdraw=dict(publication=gone['publication_id'])))
        self.assertEqual(self.row(back, 'fact:fact-retry')['action'], 'addition')
        ended = self.publish(self.select(withdraw=dict(facts=['fact-retry'], rules=['rule:retry']), valid_until='2026-03-01'))
        self.assertEqual(self.row(ended, 'fact:fact-retry')['valid_until'], '2026-03-01')
        self.assertEqual(self.sql(f'SELECT rule_id,status,valid_until FROM {self.schema()}.kb_inference_rule ORDER BY 1'),
                         [('rule:limit', 'active', None), ('rule:retry', 'withdrawn', '2026-03-01')])
        seen = self.run_command('received', project=self.other, profile='readers')
        self.assertIn(dict(member='rule:rule:retry:1', action='withdrawal', state='withdrawn'), seen['publications'][-1]['members'])
        self.server_change("UPDATE {}.kb_fact SET valid_until='2027-01-01' WHERE fact_id='fact-pool'")
        taken = self.preview(self.select(withdraw=dict(publication=second['publication_id'])), code=1)
        self.assertEqual({row['member']: row['held_by'] for row in taken['members']},
                         {'fact:fact-pool': ['a later write changed this record'], 'rule:rule:limit:1': []})
        self.assertEqual(self.publish(self.select(withdraw=dict(rules=['rule:limit'])))['status'], 'published')
        listed = self.run_command('received', project=self.other, profile='readers')['publications']
        self.assertEqual([row['replaces'] for row in listed if row['publication_id'] == back['publication_id']], [gone['publication_id']] if any(
            row['publication_id'] == gone['publication_id'] for row in listed) else [None])

    def test_a_record_with_a_user_stays_when_its_publication_ends(self):
        entity = self.publish(self.select(entities=['ex:Retry'], domains=['d']))
        self.publish(self.select(meanings=['m-retry']))
        seen = self.preview(self.select(withdraw=dict(publication=entity['publication_id'])), code=1)
        self.assertEqual({row['member']: row['held_by'] for row in seen['members']},
                         {'entity:ex:Retry': ['meaning:m-retry needs this record'], 'domain:d': ['meaning:m-retry needs this record']})


class RightsTests(PublicationCase):
    def test_a_hidden_record_changes_no_reply_of_a_restricted_role(self):
        add(self.file, rules=[rule('retry', 1, 'Wait 1 s.', 'retry'), rule('secret', 1, 'Retry a hidden way.', 'pool')])
        self.publish(self.select(rules=['rule:retry'], facts=['fact-retry'], passages=['psg-retry']), '--audience', 'readers')
        asked = [('find_rules', dict(task='retry')), ('facts', {}), ('search_kbs', dict(term='retry', sources=[KB])), ('search_autocomplete', dict(term='hid', sources=[KB]))]

        def replies():
            found = json.dumps([self.other.call(tool, args if 'sources' in args else dict(args, kb=KB), **DRIVER) for tool, args in asked], sort_keys=True)
            listed = self.run_command('received', project=self.other, profile='readers')
            return found, [row['members'] for row in listed['publications']]
        # The same rows without a hidden record: the base of the comparison.
        schema = self.schema()
        hide = {'kb_inference_rule': "rule_id<>'rule:secret'", 'kb_fact': "fact_id<>'fact-pool'", 'src_source_passage': "passage_id<>'psg-pool'",
                'kb_search_text': "position('pool' in id)=0", 'document_section': "section_id<>'sec-pool'"}
        for table, visible in hide.items():
            self.sql(f'ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {schema}.{table} FOR SELECT TO {self.reader} USING ({visible})')
        text, members = replies()
        done = self.publish(self.select(rules=['rule:secret'], facts=['fact-pool']))
        self.assertEqual((done['status'], done['audience']['profiles'][0]['not_visible'], done['flags']['result']), ('published', ['fact:fact-pool', 'rule:rule:secret:1'], 'FAIL'))
        self.assertEqual(self.sql("SELECT has_column_privilege(%s::name, %s::text, 'position', 'SELECT'), has_column_privilege(%s::name, %s::text, 'member', 'SELECT')",
                                  self.reader, f'{schema}.kb_publication_member', self.reader, f'{schema}.kb_publication_member'), [(False, True)])
        after, listed = replies()
        self.assertEqual(listed, members)
        for word in ('secret', 'hidden', 'pool', 'Pool'):
            self.assertNotIn(word, after)
        plain = lambda value: re.sub(r'"(revision|snapshot|source|record_sha256|cache_identity)": "[^"]*"', '', re.sub(r'1\.\d+', '', value))
        self.assertEqual(plain(after), plain(text))
        self.run_command('activate', '--publication', done['publication_id'], project=self.other, profile='readers', code=2)
        # The records that this role cannot read hold a release that takes them as given.
        held = self.preview(self.select(facts=['fact-pool']), code=1)
        self.assertEqual(held['prerequisites'][0]['state'], 'not_visible_to_audience')

    def test_the_receipt_gives_the_reading_after_the_write_to_the_publisher_alone(self):
        self.publish(self.select(facts=['fact-retry']), '--audience', 'readers')
        schema = self.schema()
        self.assertEqual(self.run_command('received')['publications'][-1]['checks'][-1], dict(check='recipient', result='PASS'))
        self.sql(f"ALTER TABLE {schema}.kb_fact ENABLE ROW LEVEL SECURITY; CREATE POLICY seen ON {schema}.kb_fact FOR SELECT TO {self.reader} USING (fact_id<>'fact-pool')")
        path = self.select(facts=['fact-pool', 'fact-b'])
        done = self.publish(path)
        self.assertEqual((done['status'], done['audience']['profiles'][0]['not_visible'], done['flags']['result']), ('published', ['fact:fact-pool'], 'FAIL'))
        receipt = self.run_command('received')['publications'][-1]
        self.assertEqual((receipt['checks'][-1], receipt['audience']['results'][0]['not_visible']), (dict(check='recipient', result='FAIL'), ['fact:fact-pool']))
        # A result FAIL would tell the reader that a hidden record exists.
        shown = self.run_command('received', project=self.other, profile='readers')
        self.assertEqual([[row['check'] for row in publication['checks']] for publication in shown['publications']], [['prerequisites', 'private texts']] * 2)
        self.assertEqual([row['member'] for row in shown['publications'][-1]['members']], ['fact:fact-b'])
        for text in ('fact-pool', 'FAIL', 'audience'):
            self.assertNotIn(text, json.dumps(shown))
        # A reader without a profile gives no PASS, and the publication is complete.
        self.project.profiles(team=self.server.profile(self.project.home, self.writer))
        self.publish(self.select(facts=['fact-a1']))
        self.assertEqual(self.run_command('received')['publications'][-1]['checks'][-1], dict(check='recipient', result='UNDETERMINED'))

    def test_an_offline_copy_and_a_loaded_rule_follow_the_same_activation(self):
        add(self.file, rules=[rule('retry', 1, 'Wait 1 s.', 'retry'), rule('pool', 1, 'Close it.', 'pool')])
        first = self.publish(self.select(rules=['rule:retry']), '--audience', 'readers')
        self.command('load', self.give(dict(rules=[rule('own', 1, 'Load it.', 'retry')])))
        self.assertEqual(self.rules('retry')[0], ['Load it.'])
        copy = self.other.home / 'copy' / 'team.sqlite3'
        schema = self.schema()
        self.sql(f'GRANT SELECT ON {schema}.kb_origin, {schema}.kb_refused, engineering_skills.kb_copy TO {self.reader}')
        self.command('refresh', '--profile', 'readers', '--to', str(copy), '--save', project=self.other)
        self.other.storage(collections={KB: dict(route='postgresql-or-offline-copy', profile='readers', collection='team', offline_copy=str(copy))})
        closed = self.server.profile(self.other.home, self.reader, port=1)
        self.other.profiles(readers=closed)
        actions, reply = self.rules('retry')
        self.assertEqual((actions, reply['inactive_candidates']), (['Load it.'], 1))
        self.other.profiles(readers=self.server.profile(self.other.home, self.reader))
        self.run_command('activate', '--publication', first['publication_id'], '--save', project=self.other, profile='readers')
        self.other.profiles(readers=closed)
        self.assertEqual(sorted(self.rules('retry')[0]), ['Load it.', 'Wait 1 s.'])


class LibraryTests(PublicationCase):
    def given(self, spec):
        """A subject library in the project of the publisher, with the digests of its files."""
        for name, content in library_cases.FILES.items():
            path = self.project.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        path = self.project.root / 'engineering-libraries' / f"{spec['id']}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(spec))
        done = self.project.run('scripts/package.py', 'library', 'complete', path, '--write')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_library_members_reach_the_receiver_as_inactive_candidates(self):
        self.given(library_cases.IMPORTS)
        path = self.select(library=dict(name='imports', members=['retry']), facts=['fact-retry'])
        before = self.state()
        seen = self.preview(path, '--audience', 'readers')
        self.assertEqual(self.state(), before)
        self.assertEqual([row['member'] for row in seen['members']], ['fact:fact-retry', 'library:imports', 'library:imports:retry'])
        self.assertNotIn('Repeat an import', json.dumps(seen))
        done = self.publish(path, '--audience', 'readers', release=seen['release'])
        listed = self.run_command('received', project=self.other, profile='readers')
        self.assertEqual((listed['saved'], listed['libraries'][0]['state']), (False, 'available'))
        self.assertFalse((self.other.root / 'engineering-libraries').exists())
        row, = self.run_command('received', '--save', project=self.other, profile='readers')['libraries']
        self.assertEqual((row['state'], row['status'], row['left_out']), ('imported', 'COMPLETE', []))
        self.assertEqual([path.name for path in (self.other.root / 'engineering-libraries').rglob('*') if path.is_file() and path.suffix == '.md'], ['retry.md'])
        self.assertEqual(self.run_command('received', '--save', project=self.other, profile='readers')['libraries'][0]['state'], 'unchanged')
        # The right to read ends for this identity alone, and the publisher keeps the collection.
        schema = self.schema()
        self.sql(f'REVOKE USAGE ON SCHEMA {schema} FROM {self.reader}')
        refused = self.run_command('received', '--save', project=self.other, profile='readers', code=2)
        self.assertIn(refused['cause'], ('permission', 'absent'))
        self.assertEqual(len(self.run_command('received')['publications']), 1)
        self.sql(f'GRANT USAGE ON SCHEMA {schema} TO {self.reader}')
        self.publish(self.select(withdraw=dict(publication=done['publication_id'])))
        listed = self.run_command('received', project=self.other, profile='readers')
        self.assertEqual((listed['libraries'], [row['member'] for row in listed['publications'][-1]['members']]), (
            [], ['library:imports', 'library:imports:retry']))       # the server cannot check the right to a fact that left

    def test_a_library_returns_after_a_withdrawal_and_one_withdrawal_ends_one_publication(self):
        self.given(library_cases.IMPORTS)
        path = self.select(library=dict(name='imports', members=['retry']))
        offered = lambda *args: [(row['publication_id'], row['state']) for row in self.run_command('received', *args, project=self.other, profile='readers')['libraries']]
        first = self.publish(path, '--audience', 'readers')['publication_id']
        end = lambda ident: self.publish(self.select('end.json', withdraw=dict(publication=ident)))
        end(first)
        self.assertEqual(offered(), [])
        (self.project.root / 'rules/retry.md').write_text('Repeat an import five times.\n')
        self.project.run('scripts/package.py', 'library', 'complete', self.project.root / 'engineering-libraries/imports.json', '--write')
        second = self.publish(path)['publication_id']
        self.assertEqual(offered('--save'), [(second, 'imported')])
        (self.project.root / 'rules/retry.md').write_text('Repeat an import six times.\n')
        self.project.run('scripts/package.py', 'library', 'complete', self.project.root / 'engineering-libraries/imports.json', '--write')
        third = self.publish(path)['publication_id']
        end(second)
        self.assertEqual(offered(), [(third, 'available')])

    def test_a_required_library_of_the_author_alone_is_named_until_the_collection_holds_it(self):
        units = dict(format_version=1, id='units', version='1', subjects=['mechanical engineering'], members=[dict(id='row', kind='grammar', path='rules/row.gbnf')])
        self.given(units)
        self.given(library_cases.JOINTS)
        path = self.select(library=dict(name='joints', members=['terms']))
        row = dict(member='library:units', needed_by=['library:joints'], state='not_selected', holds=False)
        seen = self.preview(path, '--audience', 'readers')
        self.assertEqual((seen['status'], seen['prerequisites']), ('planned', [row]))
        self.assertIn('library:units', [item.get('id') for item in seen['flags']['missing']])
        end = self.publish(self.select('units.json', library=dict(name='units', members=['row'])), '--audience', 'readers')['publication_id']
        self.assertEqual(self.preview(path)['prerequisites'], [])
        self.publish(self.select('end.json', withdraw=dict(publication=end)))
        self.assertEqual(self.preview(path)['prerequisites'], [row])
        # Another version in the collection does not meet the requirement.
        self.given(dict(units, version='2'))
        self.publish(self.select('units.json', library=dict(name='units', members=['row'])))
        self.given(units)
        self.assertEqual(self.preview(path)['prerequisites'], [row])

    def test_an_absent_required_library_holds_the_library_and_leaves_the_other_records(self):
        self.given(library_cases.JOINTS)
        path = self.select(library=dict(name='joints', members=['shim']), facts=['fact-retry'])
        seen = self.preview(path, '--audience', 'readers', code=1)
        self.assertEqual([(row['member'], row['state']) for row in seen['prerequisites'] if row['holds']], [('library:units', 'missing')])
        self.assertEqual(seen['sets'], [['fact:fact-retry']])
        # The library that the manifest names arrives, and the same selection is complete.
        self.given(dict(format_version=1, id='units', version='1', subjects=['mechanical engineering'], members=[dict(id='row', kind='grammar', path='rules/row.gbnf')]))
        self.assertEqual(self.publish(path, '--audience', 'readers')['status'], 'published')


class RefreshTests(PublicationCase):
    def setUp(self):
        super().setUp()
        self.publish(self.select('base.json', meanings=['m-retry'], entities=['ex:Retry'], domains=['d'], facts=['fact-pool', 'fact-b', 'fact-a1']), '--audience', 'readers')
        self.variant = self.other.complete
        self.variant.unlink()
        fixture.knowledge_base(self.variant, 'software', fixture.SOFTWARE[:1])
        self.other.settings.unlink()

    def refresh(self, *args, code=0):
        return self.run_command('refresh', *args, project=self.other, profile='readers', code=code)

    def sqlite(self, sql, path=None, *values):
        with closing(sqlite3.connect(path or self.variant)) as db, db:
            return db.execute(sql, values).fetchall()

    def define(self, text, server=False, path=None):
        value = json.dumps([{'@value': text, '@language': 'en'}])
        self.sqlite('UPDATE kb_meaning SET definition=?,definitions=? WHERE meaning_id=?', path, text, value, 'm-retry')
        if server:
            self.publish(self.select(meanings=['m-retry']))

    def test_each_case_of_the_comparison_and_a_repeated_refresh(self):
        before = hashlib.sha256(self.variant.read_bytes()).hexdigest()
        planned = self.refresh()
        self.assertEqual((planned['status'], planned['base_revision'], planned['shared_revision']), ('planned', None, '1.1'))
        self.assertEqual(hashlib.sha256(self.variant.read_bytes()).hexdigest(), before)
        first = self.refresh('--save')
        self.assertEqual((first['status'], sorted(first['applied'])), ('refreshed', sorted(planned['applied'])))
        self.assertTrue({'meaning:m-retry', 'fact:fact-pool', 'entity:ex:Retry', 'domain:d'} <= set(first['applied']))
        self.assertEqual(self.refresh('--save')['applied'], [])
        # Only the shared side changed.
        self.define('A shared text.', server=True, path=self.file)
        found = self.refresh('--save')
        self.assertEqual((found['applied'], found['base_revision'], found['shared_revision']), (['meaning:m-retry'], '1.1', '1.2'))
        self.assertEqual(self.sqlite('SELECT definition FROM kb_meaning WHERE meaning_id=?', None, 'm-retry'), [('A shared text.',)])
        # Only the local side changed.
        self.define('A local text.')
        self.assertEqual(self.refresh('--save')['kept_local'], ['meaning:m-retry'])
        # Both sides changed: three values, the local one stays, also after a second call.
        self.define('A later shared text.', server=True, path=self.file)
        for _ in range(2):
            found = self.refresh('--save', code=1)
            row, = found['competing']
            self.assertEqual([row[name]['definition'] for name in ('original', 'shared', 'local')], ['A shared text.', 'A later shared text.', 'A local text.'])
        self.assertEqual(self.sqlite('SELECT definition FROM kb_meaning WHERE meaning_id=?', None, 'm-retry'), [('A local text.',)])
        # Both sides reach equal content.
        self.define('A later shared text.')
        found = self.refresh('--save')
        self.assertEqual((found['competing'], found['kept_local']), ([], []))

    def test_a_local_removal_a_hidden_record_and_a_contradiction(self):
        self.refresh('--save')
        add(self.variant, facts=[dict(triple=['software pool', 'states', '35 connections'], object_kind='literal', passage_id='psg-pool'),
                                 dict(triple=['ex:Own', 'ex:note', 'local work'], object_kind='literal', passage_id='psg-retry')])
        self.sqlite("DELETE FROM kb_fact WHERE fact_id='fact-b'")
        self.publish(self.select(withdraw=dict(facts=['fact-a1'])))
        add(self.file, facts=[dict(triple=['software pool', 'states', '50 connections'], object_kind='literal', passage_id='psg-pool')])
        ident = self.sqlite("SELECT fact_id FROM kb_fact WHERE object='50 connections'", self.file)[0][0]
        self.publish(self.select(facts=[ident]))
        found = self.refresh('--save')
        self.assertEqual((found['applied'], found['kept_local'], found['not_visible']), ([f'fact:{ident}'], ['fact:fact-b'], ['fact:fact-a1']))
        self.assertEqual(len(found['contradictions']), 3)
        self.assertEqual({row[0] for row in self.sqlite('SELECT object FROM kb_fact')},
                         {'delay before each retry', '20 connections', 'audit', '35 connections', '50 connections', 'local work'})

    def test_a_record_without_an_original_competes_and_a_fixed_revision_stops_a_later_state(self):
        add(self.variant, domains=[dict(domain_id='d', label='Own name')])
        found = self.refresh('--save', code=1)
        row, = found['competing']
        self.assertEqual((row['member'], row['original'], row['original_state'], row['local']['label']), ('domain:d', None, 'unknown', 'Own name'))
        self.assertIn('meaning:m-retry', found['applied'])
        before = hashlib.sha256(self.variant.read_bytes()).hexdigest()
        self.publish(self.select(facts=['fact-retry']))
        late = self.refresh('--shared-revision', '1.1', '--save', code=1)
        self.assertEqual((late['status'], late['shared_revision'], late['saved']), ('changed', '1.2', False))
        self.assertEqual(hashlib.sha256(self.variant.read_bytes()).hexdigest(), before)
        self.assertEqual(self.refresh('--shared-revision', '1.2', '--save', code=1)['status'], 'refreshed')

    def test_a_published_rule_enters_the_variant_after_its_activation(self):
        self.refresh('--save')
        add(self.file, rules=[rule('pool', 1, 'Close it.', 'pool')])
        done = self.publish(self.select(rules=['rule:pool']))
        found = self.refresh('--save')
        self.assertEqual((found['applied'], found['inactive_candidates']), ([], ['rule:rule:pool:1']))
        self.run_command('activate', '--publication', done['publication_id'], '--save', project=self.other, profile='readers')
        found = self.refresh('--save')
        self.assertEqual((found['applied'], found['inactive_candidates']), (['rule:rule:pool:1'], []))
        self.assertEqual(self.sqlite('SELECT action FROM kb_inference_rule'), [('Close it.',)])

    def test_a_stopped_refresh_leaves_the_variant_equal_and_a_decision_names_its_evidence(self):
        self.refresh('--save')
        self.define('A shared text.', server=True, path=self.file)
        self.sqlite("CREATE TRIGGER stop BEFORE UPDATE ON kb_meaning BEGIN SELECT RAISE(ABORT,'disk full'); END")
        before = self.sqlite('SELECT * FROM kb_shared_base ORDER BY member')
        self.refresh('--save', code=2)
        self.assertEqual(self.sqlite('SELECT * FROM kb_shared_base ORDER BY member'), before)
        self.sqlite('DROP TRIGGER stop')
        from harness.state import Store
        event = dict(record=dict(question=dict(claims=[dict(id='c', evidence_id='m-retry')])))
        with mock.patch.object(Store, 'snapshot', return_value=dict(decision_events={'choice-1': event, 'choice-2': {}})):
            self.assertEqual(publication.affected_decisions(self.other.root, ['meaning:m-retry', 'fact:x']), [dict(decision='choice-1', members=['meaning:m-retry'])])
        self.assertEqual(self.refresh('--save')['applied'], ['meaning:m-retry'])

    def test_the_file_with_the_original_records_moves_to_a_server(self):
        self.refresh('--save')
        self.other.profiles(team=self.server.profile(self.other.home, self.writer))
        self.command('switch', '--to', 'postgresql', '--save', '--collection', 'moved', project=self.other)
        self.assertEqual(self.sql("SELECT count(*) FROM pg_tables WHERE tablename='kb_shared_base'"), [(0,)])


if __name__ == '__main__':
    unittest.main()
