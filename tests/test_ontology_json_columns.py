"""JSON columns of the ontology layer: kb_meaning.definitions and kb_meaning.examples (JSON-LD language-tagged
values, one definition for each language, SKOS Primer section 2.4) and kb_fact.annotations (a JSON object). The
upgrade adds the columns to an earlier layer and fill_definitions moves each definition text into definitions."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import passages  # noqa: E402
import rdfimport  # noqa: E402
from test_ontology import P3, new_db  # noqa: E402
from test_passages import AS_OF, GLOSSARY  # noqa: E402
from test_rdfimport import TURTLE_DEFINED, TURTLE_LABEL, schema_db  # noqa: E402

ENTITY = dict(entity_id='ex:Valve', kind='class')
EN = {'@value': 'A device that controls a flow.', '@language': 'en'}
FR = {'@value': 'Organe qui règle un débit.', '@language': 'fr'}


def meaning(**keys):
    return dict(dict(meaning_id='m-valve', entity_id='ex:Valve', domain_id='general', authority='domain_passage',
                     passage_id=P3), **keys)


def earlier_json_layer(db):
    """Turn a current layer into a layer before the JSON columns: no view, no column definitions, examples or
    annotations."""
    for name in ontology.VIEW_NAME.findall((ROOT / 'kb' / 'ontology.sql').read_text()):
        db.execute(f'DROP VIEW IF EXISTS {name}')
    for table, columns in ontology.LANGUAGE_VALUE_COLUMNS.items():
        for column in columns:
            db.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
    db.commit()


class JsonColumnTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        ontology.load(self.db, dict(entities=[ENTITY]))

    def stored(self, meaning_id='m-valve'):
        definition, definitions, examples = self.db.execute(
            'SELECT definition,definitions,examples FROM kb_meaning WHERE meaning_id=?', (meaning_id,)).fetchone()
        return definition, json.loads(definitions), json.loads(examples)

    def test_meaning_keeps_an_en_and_a_fr_definition(self):
        ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, FR],
                                                      examples=[{'@value': 'A gate valve.', '@language': 'en'}])]))
        definition, definitions, examples = self.stored()
        self.assertEqual(definitions, [EN, FR])
        self.assertEqual(definition, EN['@value'])
        self.assertEqual(examples, [{'@value': 'A gate valve.', '@language': 'en'}])
        self.assertEqual(self.db.execute('SELECT count(*) FROM kb_meaning WHERE entity_id=?', ('ex:Valve',)).fetchone()[0], 1)
        row = self.db.execute("SELECT definition,definitions FROM entity_definition WHERE meaning_id='m-valve'").fetchone()
        self.assertEqual(row[0], EN['@value'])
        tags = [t for t, in self.db.execute("SELECT json_extract(v.value,'$.\"@language\"') FROM entity_definition d,"
                                            "json_each(d.definitions) v WHERE d.meaning_id='m-valve'")]
        self.assertEqual(tags, ['en', 'fr'])

    def test_definition_key_puts_its_item_first(self):
        ontology.load(self.db, dict(meanings=[meaning(definition=FR['@value'], definitions=[EN, FR])]))
        definition, definitions, _ = self.stored()
        self.assertEqual(definition, FR['@value'])
        self.assertEqual(definitions, [FR, EN])

    def test_definition_only_gets_the_tag_und(self):
        ontology.load(self.db, dict(meanings=[meaning(definition='A device.')]))
        self.assertEqual(self.stored()[1], [{'@value': 'A device.', '@language': 'und'}])

    def test_empty_definition_gets_no_item_and_the_mark(self):
        ontology.load(self.db, dict(meanings=[meaning(definition='')]))
        self.assertEqual(self.stored()[:2], ('', []))
        self.assertIsNotNone(self.db.execute(
            "SELECT 1 FROM marked_meaning WHERE meaning_id='m-valve'").fetchone())

    def test_two_definitions_of_one_language_fail(self):
        with self.assertRaisesRegex(ValueError, "two values with the language 'en'"):
            ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, dict(EN, **{'@value': 'Other.'})])]))

    def test_wrong_value_form_fails(self):
        for values in ('text', [{'@value': 'x'}], [{'@value': '', '@language': 'en'}]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                ontology.load(self.db, dict(meanings=[meaning(definitions=values)]))
        with self.assertRaisesRegex(ValueError, 'no value of definitions'):
            ontology.load(self.db, dict(meanings=[meaning(definition='Other.', definitions=[EN])]))

    def test_sql_check_refuses_text_that_is_no_json_list(self):
        ontology.load(self.db, dict(meanings=[meaning(definition='x')]))
        for text in ('{}', 'not json'):
            with self.subTest(text=text), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("UPDATE kb_meaning SET definitions=? WHERE meaning_id='m-valve'", (text,))

    def test_create_fills_definitions_of_a_direct_insert(self):
        ontology.write(self.db, 'kb_meaning', ('m-direct', 'ex:Valve', 'general', 'Direct text.', 'textual',
                                               'domain_passage', P3),
                       columns=('meaning_id', 'entity_id', 'domain_id', 'definition', 'definition_kind', 'authority',
                                'passage_id'))
        self.assertEqual(self.stored('m-direct')[1], [])
        self.assertEqual(self.db.execute("SELECT definition FROM entity_definition WHERE meaning_id='m-direct'")
                         .fetchone()[0], 'Direct text.')
        ontology.create(self.db)
        self.assertEqual(self.stored('m-direct')[1], [{'@value': 'Direct text.', '@language': 'und'}])

    def direct_insert(self):
        """A meaning of a writer other than load: a definition text and no item in definitions."""
        ontology.write(self.db, 'kb_meaning', ('m-direct', 'ex:Valve', 'general', 'Direct text.', 'textual',
                                               'domain_passage', P3),
                       columns=('meaning_id', 'entity_id', 'domain_id', 'definition', 'definition_kind', 'authority',
                                'passage_id'))
        self.assertEqual(self.stored('m-direct')[1], [])

    def test_export_records_of_a_direct_insert_gives_the_definition_and_loads_again(self):
        self.direct_insert()
        records, _ = ontology.export_records(self.db)
        exported = next(m for m in records['meanings'] if m['meaning_id'] == 'm-direct')
        self.assertEqual(exported['definitions'], [{'@value': 'Direct text.', '@language': 'und'}])
        other = new_db()
        ontology.load(other, records)
        self.assertEqual(other.execute("SELECT definition,definitions FROM kb_meaning WHERE meaning_id='m-direct'")
                         .fetchone(), ('Direct text.', '[{"@value":"Direct text.","@language":"und"}]'))

    def test_load_takes_an_empty_definitions_list_with_a_definition_text(self):
        ontology.load(self.db, dict(meanings=[meaning(definition='A device.', definitions=[])]))
        self.assertEqual(self.stored()[:2], ('A device.', [{'@value': 'A device.', '@language': 'und'}]))

    def test_export_owl_of_a_direct_insert_gives_the_definition(self):
        self.direct_insert()
        text = ontology.export_turtle(self.db)
        self.assertIn('skos:definition "Direct text." .', text)
        self.assertNotIn('skos:definition "" .', text)

    def test_quote_check_reads_the_definition_of_a_direct_insert(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'g.html'
            path.write_text(GLOSSARY)
            db = sqlite3.connect(':memory:')
            db.execute("CREATE TABLE kb_meaning(meaning_id TEXT, definition TEXT, passage_id TEXT, valid_until TEXT, "
                       "definitions TEXT NOT NULL DEFAULT '[]')")
            db.execute("INSERT INTO kb_meaning(meaning_id,definition,passage_id) "
                       "VALUES('m','First-order logic is used. A named graph exists.','psg:t')")
            out = passages.quote_check(path, db, {'t': 'psg:t'}, as_of=AS_OF)
        self.assertEqual((out['checked'], out['findings']),
                         (1, [dict(meaning_id='m', passage_id='psg:t', key='t', spans=1)]))

    def test_load_adds_a_new_language_and_keeps_the_stored_values(self):
        ontology.load(self.db, dict(meanings=[meaning(definitions=[EN])]))
        example = {'@value': 'A gate valve.', '@language': 'en'}
        ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, FR], examples=[example])]))
        self.assertEqual(self.stored(), (EN['@value'], [EN, FR], [example]))
        other = dict(FR, **{'@value': 'Autre texte.'})
        with self.assertRaisesRegex(ValueError, 'another value for a language'):
            ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, other])]))
        self.assertEqual(self.stored()[1], [EN, FR])

    def test_load_mode_adds_a_new_language_and_keeps_a_stored_value(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'kb.sqlite3'
            ontology.load(self.db, dict(meanings=[meaning(definitions=[EN])]))
            self.db.commit()
            self.db.execute(f"VACUUM INTO '{path}'")
            db = ontology.open_db(path, 'load')
            other = dict(FR, **{'@value': 'Autre texte.'})
            ontology.load(db, dict(meanings=[meaning(definitions=[EN, FR])]))
            ontology.load(db, dict(meanings=[meaning(definitions=[EN, other])]))
            self.assertEqual(db.skipped, {'kb_meaning': 1})
            self.assertEqual(json.loads(db.execute("SELECT definitions FROM kb_meaning WHERE meaning_id='m-valve'")
                                        .fetchone()[0]), [EN, FR])
            db.close()

    def test_definition_texts_read_a_view_of_the_earlier_layer(self):
        ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, FR])]))
        self.assertEqual(ontology._definition_texts(self.db, 'ex:Valve'), [EN['@value'], FR['@value']])
        self.db.execute('DROP VIEW entity_definition')
        self.db.execute('CREATE TEMP VIEW entity_definition AS SELECT entity_id,definition FROM kb_meaning')
        self.assertEqual(ontology._definition_texts(self.db, 'ex:Valve'), [EN['@value']])

    def test_exports_refuse_a_layer_without_the_json_columns(self):
        earlier_json_layer(self.db)
        for export in (ontology.export_records, ontology.export_turtle):
            with self.subTest(export=export.__name__), self.assertRaisesRegex(ValueError, 'kb_meaning has no column'):
                export(self.db)

    def test_fact_annotations_are_a_json_object(self):
        annotations = {'mapping_justification': 'semapv:ManualMappingCuration', 'confidence': 0.9,
                       'author_id': 'orcid:0000-0000-0000-0001', 'mapping_date': '2026-12-14'}
        ontology.load(self.db, dict(facts=[dict(triple=['ex:Valve', 'skos:exactMatch', 'ex:Valve2'], passage_id=P3,
                                                annotations=annotations)]))
        row = self.db.execute("SELECT json_extract(annotations,'$.mapping_justification'),"
                              "json_extract(annotations,'$.confidence'),json_extract(annotations,'$.author_id'),"
                              "json_extract(annotations,'$.mapping_date') FROM kb_fact "
                              "WHERE subject='ex:Valve' AND predicate='skos:exactMatch'").fetchone()
        self.assertEqual(row, ('semapv:ManualMappingCuration', 0.9, 'orcid:0000-0000-0000-0001', '2026-12-14'))
        with self.assertRaisesRegex(ValueError, 'annotations is a JSON object'):
            ontology.load(self.db, dict(facts=[dict(triple=['ex:Valve', 'skos:closeMatch', 'ex:Valve3'],
                                                    passage_id=P3, annotations=['x'])]))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE kb_fact SET annotations='[1]' WHERE subject='ex:Valve'")

    def test_null_annotations_can_be_filled(self):
        fact = dict(triple=['ex:Valve', 'skos:exactMatch', 'ex:Valve2'], passage_id=P3)
        ontology.load(self.db, dict(facts=[fact]))
        ontology.load(self.db, dict(facts=[dict(fact, annotations={'confidence': 0.5})]))
        self.assertEqual(self.db.execute("SELECT json_extract(annotations,'$.confidence') FROM kb_fact "
                                         "WHERE predicate='skos:exactMatch'").fetchone()[0], 0.5)

    def test_export_records_gives_the_same_rows_after_a_load(self):
        ontology.load(self.db, dict(
            meanings=[meaning(definitions=[EN, FR], examples=[{'@value': 'A gate valve.', '@language': 'en'}])],
            facts=[dict(triple=['ex:Valve', 'skos:exactMatch', 'ex:Valve2'], passage_id=P3,
                        annotations={'confidence': 0.9})]))
        records, _ = ontology.export_records(self.db)
        exported = next(m for m in records['meanings'] if m['meaning_id'] == 'm-valve')
        self.assertEqual(exported['definitions'], [EN, FR])
        self.assertEqual(exported['examples'], [{'@value': 'A gate valve.', '@language': 'en'}])
        fact = next(f for f in records['facts'] if f['triple'][1] == 'skos:exactMatch')
        self.assertEqual(fact['annotations'], {'confidence': 0.9})
        other = new_db()
        ontology.load(other, records)
        query = 'SELECT definition,definitions,examples FROM kb_meaning WHERE meaning_id=?'
        self.assertEqual(other.execute(query, ('m-valve',)).fetchone(), self.db.execute(query, ('m-valve',)).fetchone())

    def test_export_owl_gives_each_definition_with_its_tag(self):
        ontology.load(self.db, dict(meanings=[meaning(definitions=[EN, {'@value': 'Sans langue.', '@language': 'und'}],
                                                      examples=[{'@value': 'Robinet.', '@language': 'fr'}])]))
        text = ontology.export_turtle(self.db)
        self.assertIn(f'skos:definition "{EN["@value"]}"@en .', text)
        self.assertIn('skos:definition "Sans langue." .', text)
        self.assertIn('skos:example "Robinet."@fr .', text)


class MigrationTests(unittest.TestCase):
    def test_upgrade_adds_the_columns_and_fills_definitions(self):
        """Fixture database of the layer before the JSON columns. A definition with an asserted literal definition
        fact of the same text takes the tag of the fact; another definition gets 'und'; an empty definition gets no
        item. The row times stay."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'kb.sqlite3'
            db = new_db()
            ontology.load(db, dict(
                entities=[ENTITY, dict(entity_id='ex:Pump', kind='class'), dict(entity_id='ex:Pipe', kind='class')],
                meanings=[meaning(definition='Organe qui règle un débit.'),
                          meaning(meaning_id='m-pump', entity_id='ex:Pump', definition='A machine that moves fluid.'),
                          meaning(meaning_id='m-pipe', entity_id='ex:Pipe', definition='')],
                facts=[dict(triple=['ex:Valve', 'skos:definition', 'Organe qui règle un débit.'],
                            object_kind='literal', language='fr', passage_id=P3)]))
            db.commit()
            earlier_json_layer(db)
            db.execute(f"VACUUM INTO '{path}'")
            db.close()
            old = sqlite3.connect(path)
            self.assertNotIn('definitions', ontology._columns(old, 'kb_meaning'))
            self.assertNotIn('annotations', ontology._columns(old, 'kb_fact'))
            times = dict(old.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning'))
            old.close()
            db = ontology.open_db(path, 'load')
            ontology.create(db)
            db.commit()
            rows = {m: json.loads(d) for m, d in db.execute('SELECT meaning_id,definitions FROM kb_meaning')}
            self.assertEqual(rows['m-valve'], [{'@value': 'Organe qui règle un débit.', '@language': 'fr'}])
            self.assertEqual(rows['m-pump'], [{'@value': 'A machine that moves fluid.', '@language': 'und'}])
            self.assertEqual(rows['m-pipe'], [])
            self.assertEqual(dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning')), times)
            self.assertEqual({r[0] for r in db.execute('SELECT DISTINCT examples FROM kb_meaning')}, {'[]'})
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact WHERE annotations IS NOT NULL').fetchone()[0], 0)
            self.assertEqual(ontology.fill_definitions(db), 0)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            db.close()

    def test_migrate_json_columns_changes_only_the_json_columns_and_the_view(self):
        db = new_db()
        ontology.load(db, dict(entities=[ENTITY], meanings=[meaning(definition='A device.')]))
        db.commit()
        earlier_json_layer(db)
        db.execute('CREATE VIEW entity_definition AS SELECT meaning_id,definition FROM kb_meaning')
        db.execute('CREATE VIEW kept_view AS SELECT 1 AS one')
        result = ontology.migrate_json_columns(db)
        self.assertEqual(result, dict(added=['kb_meaning.definitions', 'kb_meaning.examples', 'kb_fact.annotations'],
                                      filled=1, languages=0))
        views = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='view'")}
        self.assertIn('kept_view', views)
        self.assertFalse(views & (set(ontology.VIEW_NAME.findall((ROOT / 'kb' / 'ontology.sql').read_text()))
                                  - {'entity_definition'}))
        self.assertIn('m.definitions,m.examples', db.execute(
            "SELECT sql FROM sqlite_schema WHERE name='entity_definition'").fetchone()[0])
        self.assertEqual(db.execute('SELECT definitions FROM kb_meaning').fetchone()[0],
                         '[{"@value":"A device.","@language":"und"}]')
        self.assertEqual(ontology.migrate_json_columns(db), dict(added=[], filled=0, languages=0))

    def test_migration_adds_the_definitions_in_the_other_languages_of_the_source_triples(self):
        """The fact with the definition text gives the source predicate. Each other tag of that predicate gives one
        item: the first object in code-point order. A tag of another predicate and a tag with a stored item add
        nothing. A second run writes nothing."""
        db = new_db()
        literal = dict(object_kind='literal', passage_id=P3)
        ontology.load(db, dict(
            entities=[ENTITY, dict(entity_id='ex:Pump', kind='class')],
            meanings=[meaning(definition=EN['@value']),
                      meaning(meaning_id='m-pump', entity_id='ex:Pump', definition='A machine.')],
            facts=[dict(triple=['ex:Valve', 'skos:definition', EN['@value']], language='en', **literal),
                   dict(triple=['ex:Valve', 'skos:definition', FR['@value']], language='fr', **literal),
                   dict(triple=['ex:Valve', 'skos:definition', 'Zweite.'], language='de', **literal),
                   dict(triple=['ex:Valve', 'skos:definition', 'Erste.'], language='de', **literal),
                   dict(triple=['ex:Valve', 'skos:definition', 'Other English.'], language='en', **literal),
                   dict(triple=['ex:Valve', 'rdfs:comment', 'Commento.'], language='it', **literal),
                   dict(triple=['ex:Pump', 'skos:definition', 'Pompe.'], language='fr', **literal)]))
        db.commit()
        earlier_json_layer(db)
        result = ontology.migrate_json_columns(db)
        self.assertEqual((result['filled'], result['languages']), (2, 1))
        rows = {m: json.loads(d) for m, d in db.execute('SELECT meaning_id,definitions FROM kb_meaning')}
        self.assertEqual(rows['m-valve'], [EN, {'@value': 'Erste.', '@language': 'de'}, FR])
        self.assertEqual(rows['m-pump'], [{'@value': 'A machine.', '@language': 'und'}])
        self.assertEqual(ontology.migrate_json_columns(db), dict(added=[], filled=0, languages=0))

    def test_package_databases_hold_the_definitions_of_each_language_of_the_source_triples(self):
        for path in ('kb/controlled-language/ontology.sqlite3', 'kb/engineering/engineering.sqlite3',
                     'kb/ontology-engineering/ontology.sqlite3'):
            with self.subTest(path=path):
                db = sqlite3.connect((ROOT / path).as_uri() + '?mode=ro', uri=True)
                try:
                    db.execute('BEGIN')
                    self.assertEqual(ontology.fill_definition_languages(db), 0)
                finally:
                    db.rollback()
                    db.close()

    def test_package_databases_hold_the_json_columns(self):
        for path in ('kb/controlled-language/ontology.sqlite3', 'kb/engineering/engineering.sqlite3',
                     'kb/ontology-engineering/ontology.sqlite3'):
            with self.subTest(path=path):
                db = sqlite3.connect((ROOT / path).as_uri() + '?mode=ro', uri=True)
                try:
                    ontology.require_json_columns(db)
                    self.assertEqual(db.execute(
                        "SELECT count(*) FROM kb_meaning WHERE definition<>'' AND (definitions='[]' OR "
                        "json_extract(definitions,'$[0].\"@value\"')<>definition)").fetchone()[0], 0)
                finally:
                    db.close()


TURTLE = """@prefix ex: <https://example.org/x#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
ex:Valve a owl:Class ;
  rdfs:label "valve"@en ;
  skos:definition "A device that controls a flow."@en , "Organe qui règle un débit."@fr ;
  skos:example "A gate valve."@en .
"""


TURTLE_FR = TURTLE.replace('  skos:example "A gate valve."@en .', '  skos:example "Un robinet-vanne."@fr .')
TURTLE_EN = TURTLE.replace(' , "Organe qui règle un débit."@fr', '')


class RdfImportTests(unittest.TestCase):
    def test_a_second_import_adds_the_new_languages_to_the_stored_meaning(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = schema_db(folder, [('ex', 'https://example.org/x#')])
            first, second = Path(folder) / 'one.ttl', Path(folder) / 'two.ttl'
            first.write_text(TURTLE_EN, encoding='utf-8')
            second.write_text(TURTLE_FR, encoding='utf-8')
            self.assertEqual(rdfimport.write(db_path, first, 'S1')['meanings_with_new_values'], 0)
            self.assertEqual(rdfimport.write(db_path, second, 'S2')['meanings_with_new_values'], 1)
            self.assertEqual(rdfimport.write(db_path, second, 'S2')['meanings_with_new_values'], 0)
            db = sqlite3.connect(db_path)
            rows = db.execute("SELECT definition,definitions,examples FROM kb_meaning WHERE entity_id='ex:Valve'").fetchall()
            db.close()
        (definition, definitions, examples), = rows
        self.assertEqual(definition, EN['@value'])
        self.assertEqual(json.loads(definitions), [EN, FR])
        self.assertEqual(json.loads(examples), [{'@value': 'A gate valve.', '@language': 'en'},
                                                {'@value': 'Un robinet-vanne.', '@language': 'fr'}])

    def test_a_meaning_of_the_earlier_form_counts_as_defined(self):
        """A stored meaning with a definition text and no item in definitions takes the labels of a label-only
        file; the import adds no meaning without definition."""
        with tempfile.TemporaryDirectory() as folder:
            db_path = schema_db(folder)
            defined, labels = Path(folder) / 'a.ttl', Path(folder) / 'b.ttl'
            defined.write_text(TURTLE_DEFINED)
            labels.write_text(TURTLE_LABEL)
            rdfimport.write(db_path, defined, 'S1')
            db = sqlite3.connect(db_path)
            db.execute("UPDATE kb_meaning SET definitions='[]'")
            db.commit()
            db.close()
            rdfimport.write(db_path, labels, 'S2')
            db = sqlite3.connect(db_path)
            ontology.use_as_of(db, rdfimport._as_of(db_path))
            current = db.execute("SELECT definition FROM current_meaning "
                                 "WHERE entity_id='http://example.org/Part'").fetchall()
            forms = db.execute("SELECT label FROM entity_label WHERE entity_id='http://example.org/Part' "
                               "ORDER BY label").fetchall()
            db.close()
        self.assertEqual(current, [('A piece of a system.',)])
        self.assertEqual(forms, [('Component',), ('Part',)])

    def test_records_keep_one_definition_for_each_language_and_the_examples(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'valve.ttl'
            path.write_text(TURTLE, encoding='utf-8')
            data = rdfimport.records(rdfimport.Parsed(path), 'section-1')
        record, = data['meanings']
        self.assertEqual(record['definition'], EN['@value'])
        self.assertEqual(record['definitions'], [EN, FR])
        self.assertEqual(record['examples'], [{'@value': 'A gate valve.', '@language': 'en'}])


if __name__ == '__main__':
    unittest.main()
