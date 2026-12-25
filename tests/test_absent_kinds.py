"""An absent kind of a statement, an entity or a definition stays empty, also in a database of an earlier version."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(1, str(ROOT / 'tools' / 'kb-identity'))
import ontology  # noqa: E402
import merge_labels  # noqa: E402
import relational  # noqa: E402
import update_kbs  # noqa: E402

# The kind columns in the present form and in the form of an earlier version.
EARLIER = {
    'schema.sql': [('statement_kind TEXT CHECK(', 'statement_kind TEXT NOT NULL CHECK(')],
    'ontology.sql': [('  kind TEXT CHECK(', '  kind TEXT NOT NULL CHECK('),
                     ('definition_kind TEXT CHECK(', "definition_kind TEXT NOT NULL DEFAULT 'textual' CHECK(")]}
DOCUMENT = dict(title='Guide', issuer='Test', revision='1', type='guide', url='https://example.org/doc', locator='S1', claim='A pump moves '
                'a fluid.', scope='test', limits='', status='active', acquisition='read', authority='publisher')
MEANING = dict(domain_id='general', authority='general_reference', reference_title='Guide', reference_edition='1',
               reference_uri='https://example.org/doc', reference_locator='S1')


def earlier_database(path):
    """An invented database in the form of an earlier version, with one entity, one meaning and one statement."""
    with closing(sqlite3.connect(path)) as db:
        for name, changes in EARLIER.items():
            text = (ROOT / 'kb' / name).read_text(encoding='utf-8')
            for present, before in changes:
                if text.count(present) != 1:
                    raise AssertionError(f'{name}: {present}')
                text = text.replace(present, before)
            db.executescript(text)
        db.executescript("""INSERT INTO kb_domain(domain_id,label) VALUES ('general','general');
            INSERT INTO kb_entity(entity_id,kind) VALUES ('x:old','class');
            INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,definitions,authority,reference_title,
              reference_uri,reference_edition,reference_locator) VALUES ('m:old','x:old','general','A pump.',
              '[{"@value":"A pump.","@language":"en"}]','general_reference','Guide','https://example.org/doc','1','S1');
            INSERT INTO source_document(document_id,issuer,title) VALUES ('d','Test','Guide');
            INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url)
              VALUES ('e','d','1','guide','https://example.org/doc');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES ('s','e','S1');
            INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,
              acquisition) VALUES ('st','s','definition','A pump.','test','','active','read');""")
        db.commit()


def kinds(db):
    return {table: dict(db.execute(f'SELECT {key},{column} FROM {table}')) for table, key, column in (
        ('kb_entity', 'entity_id', 'kind'), ('kb_meaning', 'meaning_id', 'definition_kind'),
        ('source_statement', 'statement_id', 'statement_kind'))}


class AbsentKindTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'kb.sqlite3'

    def run_ontology(self, *args):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(self.path), *map(str, args)],
                              capture_output=True, text=True)

    def load(self, data):
        path = self.path.with_suffix('.json')
        path.write_text(json.dumps(data), encoding='utf-8')
        done = self.run_ontology('load', path)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_load_stores_no_kind_that_a_record_does_not_state_and_names_the_records(self):
        ontology.open_db(self.path, 'init').close()
        data = dict(domains=[dict(domain_id='general', label='general')],
                    entities=[dict(entity_id='x:a', kind=None), dict(entity_id='x:b', kind='class'),
                              dict(entity_id='obo:IAO_0000123', kind='class')],
                    meanings=[dict(MEANING, meaning_id='m:a', entity_id='x:a', definition=''),
                              dict(MEANING, meaning_id='m:b', entity_id='x:b', definition='', definition_kind='logical')])
        reply = self.load(data)
        self.assertEqual((reply['absent_kinds']['kb_entity.kind'], reply['absent_kinds']['kb_meaning.definition_kind']),
                         (['x:a'], ['m:a']))
        self.assertIn('No record states the kind of these records, so the column stays empty', reply['absent_kinds']['note'])
        with closing(ontology.open_db(self.path, 'read')) as db:
            stored = kinds(db)
            self.assertEqual((stored['kb_entity'], stored['kb_meaning']),
                             ({'x:a': None, 'x:b': 'class', 'obo:IAO_0000123': 'class'}, {'m:a': None, 'm:b': 'logical'}))
            # The meaning without a definition keeps its mark; the logical one gets none.
            self.assertEqual(dict(db.execute('SELECT meaning_id,definition_mark IS NOT NULL FROM kb_meaning')),
                             {'m:a': 1, 'm:b': 0})
        out = self.path.with_suffix('.ttl')
        done = self.run_ontology('export-owl', out)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['absent_kinds']['kb_entity.kind'], ['x:a'])
        types = [line for line in out.read_text(encoding='utf-8').splitlines() if 'owl:' in line]
        self.assertEqual(len([line for line in types if 'x%3Ab' in line]), 1)
        self.assertEqual([line for line in types if 'x%3Aa' in line], [])
        # A later record that states the kind fills it, and the reply then names nothing.
        data['entities'][0]['kind'] = 'concept'
        data['meanings'][0]['definition_kind'] = 'textual'
        self.assertNotIn('absent_kinds', self.load(data))
        with closing(ontology.open_db(self.path, 'read')) as db:
            self.assertEqual((kinds(db)['kb_entity']['x:a'], kinds(db)['kb_meaning']['m:a']), ('concept', 'textual'))

    def test_a_database_of_an_earlier_version_changes_at_its_next_write_only_and_keeps_each_row(self):
        earlier_database(self.path)
        content = self.path.read_bytes()
        with closing(ontology.open_db(self.path, 'read')) as db:
            before = kinds(db)
        self.assertEqual(self.run_ontology('counts').returncode, 0)
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(before, dict(kb_entity={'x:old': 'class'}, kb_meaning={'m:old': 'textual'},
                                      source_statement={'st': 'definition'}))
        self.load(dict(entities=[dict(entity_id='x:new', kind=None)],
                       meanings=[dict(MEANING, meaning_id='m:new', entity_id='x:new', definition='A valve.')]))
        with closing(ontology.open_db(self.path, 'read')) as db:
            after = kinds(db)
            self.assertEqual(after, dict(kb_entity={'x:old': 'class', 'x:new': None},
                                         kb_meaning={'m:old': 'textual', 'm:new': None},
                                         source_statement={'st': 'definition'}))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute('SELECT statement_kind FROM citation_path').fetchall()[0][0], 'definition')

    def test_an_update_of_an_earlier_database_takes_each_package_row_without_a_kind(self):
        earlier_database(self.path)
        package = self.path.with_name('package.sqlite3')
        with closing(ontology.open_db(package, 'init')) as db:
            ontology.load(db, dict(
                domains=[dict(domain_id='general', label='general')],
                entities=[dict(entity_id='x:new', kind=None), dict(entity_id='x:k', kind='class')],
                meanings=[dict(MEANING, meaning_id=f'm:{name}', entity_id=f'x:{name}', definition='A valve.',
                               definitions=[{'@value': 'A valve.', '@language': 'en'}]) for name in ('new', 'k')]))
        result = update_kbs.update(self.path, package, '2030-01-01T00:00:00Z', package_time='2000-01-01T00:00:00Z')
        self.assertEqual((result['conflicts'], result['foreign_key_problems']), ([], []))
        with closing(sqlite3.connect(self.path)) as db:
            stored = kinds(db)
        self.assertEqual(stored['kb_entity'], {'x:old': 'class', 'x:new': None, 'x:k': 'class'})
        self.assertEqual(stored['kb_meaning'], {'m:old': 'textual', 'm:new': None, 'm:k': None})

    def test_a_stated_kind_enters_an_entity_without_a_kind(self):
        index = merge_labels.EntityIndex([dict(entity_id='x:a', kind=None, iri='https://example.org/a')])
        same, _, unclear = merge_labels.merge(dict(entities=[dict(entity_id='x:a', kind='class')]), index)
        self.assertEqual((same['entities'], unclear), ([dict(entity_id='x:a', kind='class')], []))
        other, mapping, unclear = merge_labels.merge(
            dict(entities=[dict(entity_id='x:b', kind='class', iri='https://example.org/a')]), index)
        self.assertEqual((other['entities'], mapping, unclear), ([dict(entity_id='x:a', kind='class')], {'x:b': 'x:a'}, []))

    def test_the_change_keeps_a_wrong_kind_out_and_stays_inside_an_open_transaction(self):
        earlier_database(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('BEGIN IMMEDIATE')
            self.assertEqual(relational.allow_empty_kinds(db),
                             ['source_statement.statement_kind', 'kb_entity.kind', 'kb_meaning.definition_kind'])
            self.assertTrue(db.in_transaction)
            db.rollback()
        with closing(sqlite3.connect(self.path)) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO kb_entity(entity_id) VALUES ('x:n')")
            db.rollback()
            self.assertEqual(len(relational.allow_empty_kinds(db)), 3)
            self.assertEqual(relational.allow_empty_kinds(db), [])
            db.execute("INSERT INTO kb_entity(entity_id) VALUES ('x:n')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES ('x:w','wrong')")
            db.rollback()

    def test_a_seed_statement_without_a_kind_in_a_database_of_an_earlier_version(self):
        earlier_database(self.path)
        seed = dict(evidence=[dict(DOCUMENT, id='X1')], rules=[])
        with closing(sqlite3.connect(self.path)) as db:
            reply = relational.build(db, seed)
            self.assertEqual((reply['statement_kind_not_stated'], kinds(db)['source_statement']),
                             (['X1'], {'st': 'definition', 'X1': None}))
            self.assertNotIn('earlier version', reply['note'])
        # An earlier version stored a kind that the seed does not state: the row stays and the reply names it.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE source_statement SET statement_kind='scope_description' WHERE statement_id='X1'")
            db.commit()
            reply = relational.build(db, seed)
            self.assertEqual(kinds(db)['source_statement']['X1'], 'scope_description')
            self.assertIn('holds a kind of an earlier version for X1 (scope_description)', reply['note'])

    def test_a_staged_vocabulary_statement_without_a_kind_or_limits_is_named_in_the_result(self):
        import stage_rdf_source_definitions as stage
        earlier_database(self.path)
        source = dict(term='x:old', iri='https://example.org/old', edition='e', raw_digest='0' * 64,
                      labels=[], legacy_forms=[])
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            for name in ('p1', 'p2'):
                db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES (?,'s',0,?)",
                           (name, 'doc.ttl:' + name))
            db.execute("INSERT INTO kb_reasoning_run(run_id,as_of,rule_digest) VALUES ('r','2020-01-01','x')")
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            result = stage.apply(db, [
                dict(source, id='V1', passage_id='p1', locator='doc.ttl:p1', text='A pump.'),
                dict(source, id='V2', passage_id='p2', locator='doc.ttl:p2', text='A valve.',
                     statement_kind='definition', limits='Label only.')],
                None)
            self.assertEqual((result['statement_kind_not_stated'], result['limits_not_stated']), (['V1'], ['V1']))
            self.assertEqual([tuple(row) for row in db.execute(
                "SELECT statement_id,statement_kind,limits FROM source_statement WHERE statement_id LIKE 'V%' ORDER BY 1")],
                [('V1', None, ''), ('V2', 'definition', 'Label only.')])
            db.rollback()


if __name__ == '__main__':
    unittest.main()
