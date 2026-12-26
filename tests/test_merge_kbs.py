"""Command merge-kbs of kb/merge_kbs.py: merge of one knowledge base database into another, in one transaction."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import merge_kbs  # noqa: E402
import ontology  # noqa: E402
import row_write  # noqa: E402

MERGE_KBS = str(ROOT / 'kb' / 'merge_kbs.py')
TIME = '2026-06-01T00:00:00.000000Z'
PUMP_EN = {'@value': 'A machine that moves a fluid.', '@language': 'en'}
PUMP_FR = {'@value': 'Machine qui déplace un fluide.', '@language': 'fr'}


def meaning(meaning_id, entity_id, passage_id, definitions):
    return dict(meaning_id=meaning_id, entity_id=entity_id, domain_id='general', authority='domain_passage',
                passage_id=passage_id, definitions=definitions)


def form(meaning_id, written_form, passage_id):
    return dict(meaning_id=meaning_id, written_form=written_form, language='en', form_type='canonical',
                passage_id=passage_id)


def fact(subject, passage_id):
    return dict(triple=[subject, 'rdfs:subClassOf', 'ex:Device'], passage_id=passage_id)


def build(path, passage_id, data):
    """A knowledge base database with one document, one section, the passage passage_id and the records of data."""
    db = ontology.open_db(path, 'init')
    try:
        with db:
            row_write.write(db, 'source_document', ('D1', 'issuer', 'Pump handbook'), times=(TIME, TIME))
            row_write.write(db, 'document_edition', ('E1', 'D1', '1', 'handbook', 'https://example.org/h'),
                            times=(TIME, TIME))
            row_write.write(db, 'document_section', ('S1', 'E1', 'Section 1'), times=(TIME, TIME))
        records = dict(namespaces={'ex': 'http://example.org/'},
                       passages=[dict(passage_id=passage_id, section_id='S1', locator='Section 1')],
                       domains=[dict(domain_id='general', label='General')])
        records.update(data)
        ontology.load(db, records)
    finally:
        db.close()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path, sql, params=()):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql, params).fetchall()


def execute(path, *statements):
    """Run SQL statements on a fixture database. A statement is a text, or a tuple of a text and its parameters."""
    with closing(sqlite3.connect(path)) as db, db:
        for statement in statements:
            sql, params = statement if isinstance(statement, tuple) else (statement, ())
            db.execute(sql, params)


def earlier_layer(path):
    """Give the fixture database the ontology layer of an earlier package: kb_meaning holds definition_status and no
    definition_mark (the state of ontology.marks_upgrade_needed)."""
    script = (ROOT / 'kb' / 'ontology.sql').read_text()
    with closing(sqlite3.connect(path)) as db, db:
        for name in ontology.VIEW_NAME.findall(script):
            db.execute(f'DROP VIEW IF EXISTS {name}')
        db.execute('ALTER TABLE kb_meaning DROP COLUMN definition_mark')
        db.execute("ALTER TABLE kb_meaning ADD COLUMN definition_status TEXT NOT NULL DEFAULT 'defined' "
                   "CHECK(definition_status IN ('defined','pointer'))")


class MergeKbsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.into = self.dir / 'into.sqlite3'
        self.source = self.dir / 'from.sqlite3'
        build(self.into, 'psg:into', dict(
            entities=[dict(entity_id='ex:Pump', iri='http://example.org/Pump', kind='class'),
                      dict(entity_id='ex:Valve', iri='http://example.org/Valve', kind='class'),
                      dict(entity_id='ex:Hose', iri='http://example.org/Hose', kind='class')],
            meanings=[meaning('m:pump', 'ex:Pump', 'psg:into', [PUMP_EN]),
                      meaning('m:valve', 'ex:Valve', 'psg:into',
                              [{'@value': 'A device that controls a flow.', '@language': 'en'}])],
            forms=[form('m:pump', 'pump', 'psg:into'), form('m:valve', 'valve', 'psg:into')],
            facts=[fact('ex:Pump', 'psg:into')]))
        # The passage psg:from has the section, the ordinal and the locator of psg:into: the same record.
        build(self.source, 'psg:from', dict(
            entities=[dict(entity_id='ex:Pump', iri='http://example.org/Pump', kind='class'),
                      dict(entity_id='ex:Valve', iri='http://example.org/Valve', kind='class'),
                      dict(entity_id='ex:Gate', iri='http://example.org/Gate', kind='class'),
                      dict(entity_id='ex:Motor', iri='http://example.org/Motor', kind='class'),
                      # ex:HoseCopy holds the iri of ex:Hose of the into database.
                      dict(entity_id='ex:HoseCopy', iri='http://example.org/Hose', kind='class')],
            meanings=[meaning('m:pump', 'ex:Pump', 'psg:from', [PUMP_FR]),
                      meaning('m:pump-2', 'ex:Pump', 'psg:from',
                              [{'@value': 'A device that raises a liquid.', '@language': 'en'}]),
                      meaning('m:valve', 'ex:Valve', 'psg:from',
                              [{'@value': 'A part that closes a pipe.', '@language': 'en'}]),
                      meaning('m:gate', 'ex:Gate', 'psg:from',
                              [{'@value': 'A valve that opens fully.', '@language': 'en'}]),
                      meaning('m:motor', 'ex:Motor', 'psg:from',
                              [{'@value': 'A machine that gives motion.', '@language': 'en'}]),
                      meaning('m:hosecopy', 'ex:HoseCopy', 'psg:from',
                              [{'@value': 'A tube that carries a fluid.', '@language': 'en'}])],
            forms=[form('m:pump', 'pump', 'psg:from'), form('m:gate', 'valve', 'psg:from'),
                   form('m:motor', 'motor', 'psg:from')],
            facts=[fact('ex:Pump', 'psg:from'), fact('ex:Motor', 'psg:from'), fact('ex:HoseCopy', 'psg:from')]))

    def merge(self):
        return merge_kbs.merge(self.into, self.source)

    def command(self, *more, into=None):
        return subprocess.run([sys.executable, '-B', MERGE_KBS, '--into', str(into or self.into), '--from',
                               str(self.source), *map(str, more)], capture_output=True, text=True)

    def test_the_source_stays_unchanged_and_the_into_file_takes_the_rows(self):
        before = digest(self.source)
        result = self.merge()
        self.assertEqual(digest(self.source), before)
        self.assertEqual((result['output'], result['written']), (str(self.into), True))
        self.assertEqual(result['foreign_key_problems'], [])
        self.assertEqual({path.name for path in self.dir.iterdir()}, {'into.sqlite3', 'from.sqlite3'})

    def test_shared_meaning_takes_the_new_language_and_keeps_its_first_definition(self):
        self.merge()
        (definition, definitions), = rows(self.into,
                                          "SELECT definition,definitions FROM kb_meaning WHERE meaning_id='m:pump'")
        self.assertEqual(definition, PUMP_EN['@value'])
        self.assertEqual(json.loads(definitions), [PUMP_EN, PUMP_FR])

    def test_new_records_enter_and_the_duplicate_passage_maps_to_the_into_key(self):
        result = self.merge()
        self.assertIn(dict(table='src_source_passage', column='passage_id', **{'from': 'psg:from', 'into': 'psg:into'}),
                      result['remapped'])
        self.assertEqual(rows(self.into, "SELECT passage_id FROM src_source_passage"), [('psg:into',)])
        self.assertEqual(rows(self.into, "SELECT passage_id FROM kb_fact WHERE subject='ex:Motor'"),
                         [('psg:into',)])
        self.assertEqual(rows(self.into, "SELECT count(*) FROM kb_fact WHERE subject='ex:Pump'"), [(1,)])
        entities = {r[0] for r in rows(self.into, 'SELECT entity_id FROM kb_entity')}
        self.assertEqual(entities, {'ex:Pump', 'ex:Valve', 'ex:Hose', 'ex:Gate', 'ex:Motor'})
        self.assertEqual(rows(self.into, "SELECT passage_id FROM kb_meaning WHERE meaning_id='m:motor'"),
                         [('psg:into',)])

    def test_conflict_keeps_the_into_value_and_lists_both_values(self):
        result = self.merge()
        conflicts = [c for c in result['conflicts'] if c['table'] == 'kb_meaning']
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]['key'], {'meaning_id': 'm:valve'})
        self.assertEqual(set(conflicts[0]['columns']), {'definitions'})
        self.assertEqual(rows(self.into, "SELECT definition FROM kb_meaning WHERE meaning_id='m:valve'"),
                         [('A device that controls a flow.',)])
        self.assertEqual(result['tables']['kb_meaning']['conflicts'], 1)

    def test_records_that_need_a_link(self):
        links = self.merge()['links']
        self.assertIn(dict(table='kb_entity', record='ex:HoseCopy', reason='same_iri', into='ex:Hose',
                           iri='http://example.org/Hose', facts=1), links)
        self.assertIn(dict(table='kb_entity', record='ex:Gate', reason='same_canonical_form', into=['ex:Valve'],
                           normalized='valve', language='en'), links)
        self.assertIn(dict(table='kb_meaning', record='m:pump-2', reason='entity_has_meaning_in_domain',
                           into=['m:pump'], entity_id='ex:Pump', domain_id='general'), links)
        self.assertEqual(len(links), 3)

    def test_another_output_writes_no_file_and_the_same_input_gives_an_error(self):
        other = self.dir / 'other.sqlite3'
        before = digest(self.into)
        for content in (None, b'', b'text'):
            with self.subTest(content=content):
                if content is not None:
                    other.write_bytes(content)
                result = merge_kbs.merge(self.into, self.source, other)
                self.assertEqual((result['written'], result['output'], digest(self.into)), (False, str(self.into), before))
                self.assertIn(str(self.into), result['written_reason'])
                self.assertEqual(result['tables']['kb_meaning']['conflicts'], 1)
                self.assertEqual(other.read_bytes() if other.exists() else None, content)
        with self.assertRaisesRegex(ValueError, 'the same file'):
            merge_kbs.merge(self.into, self.into)
        self.assertEqual(digest(self.into), before)
        self.assertTrue(merge_kbs.merge(self.into, self.source, self.into)['written'])

    def test_command_line(self):
        done = self.command()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['totals']['remapped'], 1)
        again = self.command('--output', self.dir / 'other.sqlite3')
        self.assertEqual((again.returncode, json.loads(again.stdout)['written']), (0, False), again.stderr)
        self.assertFalse((self.dir / 'other.sqlite3').exists())

    def test_into_file_that_is_no_database_stays_unchanged(self):
        text = self.dir / 'bad.sqlite3'
        text.write_text('no database\n' * 200)
        done = self.command(into=text)
        self.assertEqual(done.returncode, 2)
        self.assertIn('error', json.loads(done.stderr))
        self.assertEqual(text.read_text(), 'no database\n' * 200)
        self.assertEqual(self.command().returncode, 0)

    def test_missing_input_file_gives_an_error(self):
        with self.assertRaisesRegex(ValueError, 'no such file'):
            merge_kbs.merge(self.dir / 'missing.sqlite3', self.source)
        self.assertFalse((self.dir / 'missing.sqlite3').exists())

    def test_meaning_of_a_same_iri_entity_takes_the_into_entity(self):
        result = self.merge()
        self.assertEqual(rows(self.into, "SELECT entity_id FROM kb_meaning WHERE meaning_id='m:hosecopy'"),
                         [('ex:Hose',)])
        self.assertEqual(rows(self.into, "SELECT count(*) FROM kb_entity WHERE entity_id='ex:HoseCopy'"), [(0,)])
        self.assertEqual(rows(self.into, "SELECT count(*) FROM kb_fact WHERE subject='ex:HoseCopy'"), [(1,)])
        self.assertEqual(result['foreign_key_problems'], [])

    def test_null_fillable_column_takes_the_from_value(self):
        execute(self.source, "UPDATE kb_entity SET valid_until='2030-01-01' WHERE entity_id='ex:Valve'")
        result = self.merge()
        self.assertEqual(rows(self.into, "SELECT valid_until FROM kb_entity WHERE entity_id='ex:Valve'"),
                         [('2030-01-01',)])
        self.assertEqual([c for c in result['conflicts'] if c['table'] == 'kb_entity'], [])
        self.assertEqual(result['tables']['kb_entity']['merged'], 1)

    def test_examples_take_each_new_item(self):
        ours = {'@value': 'The pump fills the tank.', '@language': 'en'}
        theirs = {'@value': 'La pompe remplit la cuve.', '@language': 'fr'}
        execute(self.into, ("UPDATE kb_meaning SET examples=? WHERE meaning_id='m:pump'", (json.dumps([ours]),)))
        execute(self.source, ("UPDATE kb_meaning SET examples=? WHERE meaning_id='m:pump'",
                              (json.dumps([ours, theirs]),)))
        self.merge()
        (examples,), = rows(self.into, "SELECT examples FROM kb_meaning WHERE meaning_id='m:pump'")
        self.assertEqual(json.loads(examples), [ours, theirs])

    def test_remapped_record_with_other_content(self):
        execute(self.into, "UPDATE src_source_passage SET summary='Into summary' WHERE passage_id='psg:into'")
        execute(self.source, ("UPDATE src_source_passage SET summary='From summary', span_sha256=? "
                              "WHERE passage_id='psg:from'", ('a' * 64,)))
        result = self.merge()
        conflict, = [c for c in result['conflicts'] if c['table'] == 'src_source_passage']
        self.assertEqual(conflict['key'], {'passage_id': 'psg:into'})
        self.assertEqual(conflict['reason'], 'the record of the from key psg:from has other values')
        self.assertEqual(conflict['columns'], {'summary': {'into': 'Into summary', 'from': 'From summary'}})
        self.assertEqual(rows(self.into, 'SELECT passage_id,summary,span_sha256 FROM src_source_passage'),
                         [('psg:into', 'Into summary', 'a' * 64)])

    def test_unique_failure_outside_the_remap_tables_is_a_conflict(self):
        execute(self.into, "INSERT INTO kb_namespace(prefix,iri) VALUES('part','http://example.org/part/')")
        execute(self.source, "INSERT INTO kb_namespace(prefix,iri) VALUES('exa','http://example.org/part/')")
        result = self.merge()
        conflict, = [c for c in result['conflicts'] if c['table'] == 'kb_namespace']
        self.assertEqual(conflict['key'], {'prefix': 'exa'})
        self.assertIn('UNIQUE', conflict['reason'])
        self.assertEqual(rows(self.into, "SELECT count(*) FROM kb_namespace WHERE prefix='exa'"), [(0,)])

    def test_table_and_column_of_the_from_database_enter_the_into_file(self):
        execute(self.source, 'CREATE TABLE extra_note(note_id TEXT PRIMARY KEY, text TEXT)',
                "INSERT INTO extra_note(note_id,text) VALUES('n1','A note.')",
                'ALTER TABLE kb_entity ADD COLUMN note TEXT',
                "UPDATE kb_entity SET note='new' WHERE entity_id='ex:Motor'")
        result = self.merge()
        self.assertIn('extra_note', result['created'])
        self.assertIn('kb_entity.note', result['columns_added'])
        self.assertEqual(rows(self.into, 'SELECT note_id,text FROM extra_note'), [('n1', 'A note.')])
        self.assertEqual(rows(self.into, "SELECT note FROM kb_entity WHERE entity_id='ex:Motor'"), [('new',)])

    def test_result_gives_the_index_and_mark_steps(self):
        result = self.merge()
        self.assertIsInstance(result['indexes_rebuilt'], list)
        self.assertIsInstance(result['marks'], dict)
        self.assertNotIn('marks_upgrade', result)

    def check_upgrade(self, earlier):
        earlier_layer(earlier)
        before = digest(self.source)
        result = self.merge()
        self.assertEqual(digest(self.source), before)
        self.assertTrue(result['marks_upgrade'])
        with sqlite3.connect(self.into) as db:
            self.assertFalse(ontology.marks_upgrade_needed(db))
            self.assertNotIn('definition_status', [r[1] for r in db.execute('PRAGMA table_info(kb_meaning)')])
        self.assertEqual(result['foreign_key_problems'], [])

    def test_into_database_of_an_earlier_layer_gets_the_current_layer(self):
        self.check_upgrade(self.into)

    def test_from_database_of_an_earlier_layer_gives_the_current_layer(self):
        self.check_upgrade(self.source)


class MergeKbsTextTests(unittest.TestCase):
    def test_skill_and_package_name_the_command(self):
        skill = (ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md').read_text(encoding='utf-8')
        start = skill.index('## Merge two engineering-skills knowledge bases')
        section = skill[start:skill.index('\n## ', start + 1)]
        for text in ('Run a merge only on a user request', 'kb/merge_kbs.py --into DB --from DB',
                     'writes into the file of `--into`', '`same_iri`', '`same_canonical_form`',
                     '`entity_has_meaning_in_domain`'):
            self.assertIn(text, section)
        manifest = json.loads((ROOT / 'engineering-package.json').read_text())
        self.assertIn('kb/merge_kbs.py', manifest['files'])


if __name__ == '__main__':
    unittest.main()
