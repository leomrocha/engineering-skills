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

import checks  # noqa: E402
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



SOURCE_PASSAGE = 'psg:SRC-FR-1'
UND = 'und'


def source_db():
    """A database with the source edition ed:SRC-FR (passage SOURCE_PASSAGE) and the entities ex:Valve, ex:Pump,
    ex:Pipe, ex:Gate and ex:Code. Every meaning has a definition text only, and its item gets the tag und by a
    direct update after the load (load gives the item the tag of steps b and c): the state of a knowledge base of
    before the language order."""
    db = new_db()
    with db:
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc:SRC-FR','test','Source fr')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                   "VALUES('ed:SRC-FR','doc:SRC-FR','1','file','file:fr')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec:SRC-FR','ed:SRC-FR','all')")
    ontology.load(db, dict(
        passages=[dict(passage_id=SOURCE_PASSAGE, section_id='sec:SRC-FR', locator='fr.txt:1')],
        entities=[ENTITY] + [dict(entity_id=f'ex:{n}', kind='class') for n in ('Pump', 'Pipe', 'Gate', 'Code')],
        meanings=[meaning(definition='Organe qui règle un débit.', passage_id=SOURCE_PASSAGE),
                  meaning(meaning_id='m-pump', entity_id='ex:Pump', definition='A machine that moves fluid.'),
                  meaning(meaning_id='m-pipe', entity_id='ex:Pipe', definition='A tube.'),
                  meaning(meaning_id='m-gate', entity_id='ex:Gate', definition='A barrier.'),
                  meaning(meaning_id='m-code', entity_id='ex:Code', definition='A sign.')],
        forms=[dict(meaning_id='m-valve', written_form='valve', language='en', form_type='canonical'),
               dict(meaning_id='m-pump', written_form='pump', language='en', form_type='canonical'),
               dict(meaning_id='m-pump', written_form='ex:Pump', language='zxx', form_type='variant'),
               dict(meaning_id='m-pump', written_form='Pump', language='en', form_type='variant'),
               dict(meaning_id='m-pipe', written_form='pipe', language='en', form_type='canonical'),
               dict(meaning_id='m-pipe', written_form='tuyau', language='fr', form_type='synonym')]))
    db.execute("UPDATE kb_meaning SET definitions=json_array(json_object('@value',definition,'@language','und'))")
    db.commit()
    return db


def tags(db):
    return {m: [v['@language'] for v in json.loads(d)] for m, d in db.execute('SELECT meaning_id,definitions FROM kb_meaning')}


class DefinitionLanguageOrderTests(unittest.TestCase):
    """Requirement Language tags: (a) the tag of the triple, (b) the language of the source, (c) the one language of
    the lexical forms of the entity, else und. No step gives en by default."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.source_list = Path(self.folder.name) / 'sources.jsonl'
        self.source_list.write_text(json.dumps(dict(id='SRC-FR', path='fr.txt', language='fr')) + '\n'
                                    + json.dumps(dict(id='SRC-X', path='x.txt')) + '\n', encoding='utf-8')
        self.sources = ontology.source_list_languages(self.source_list)

    def test_source_list_languages_gives_the_edition_of_each_entry_with_a_language(self):
        self.assertEqual(self.sources, {'ed:SRC-FR': 'fr'})
        self.assertEqual(ontology.source_list_languages(None), {})
        self.source_list.write_text(json.dumps(dict(id='SRC-FR', path='fr.txt', language='fr_FR')) + '\n')
        with checks.collected_warnings() as warnings:
            self.assertEqual(ontology.source_list_languages(self.source_list), {})
        self.assertIn('SRC-FR: key language', warnings[0])

    def test_each_step_of_the_order(self):
        db = source_db()
        order = ontology.DefinitionLanguages(db, self.sources)
        self.assertEqual(order.tag('m-valve', 'ex:Valve'), ('fr', ontology.SOURCE_STEP))
        self.assertEqual(order.tag('m-pump', 'ex:Pump'), ('en', ontology.FORMS_STEP))
        self.assertEqual(order.tag('m-pipe', 'ex:Pipe'), (UND, None))
        self.assertEqual(order.tag('m-gate', 'ex:Gate'), (UND, None))
        self.assertEqual(ontology.DefinitionLanguages(db).tag('m-valve', 'ex:Valve'), ('en', ontology.FORMS_STEP))

    def test_a_form_of_unknown_language_gives_no_tag_in_step_c(self):
        db = source_db()
        ontology.load(db, dict(forms=[dict(meaning_id='m-pump', written_form='Pompe', language='und',
                                           form_type='variant')]))
        db.commit()
        self.assertEqual(ontology.DefinitionLanguages(db).tag('m-pump', 'ex:Pump'), (UND, None))

    def test_retag_definitions_gives_und_items_the_tag_of_steps_b_and_c_and_keeps_the_row_times(self):
        db = source_db()
        self.assertEqual(set(sum(tags(db).values(), [])), {UND})
        times = dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning'))
        texts = dict(db.execute('SELECT meaning_id,definition FROM kb_meaning'))
        with db:
            counts = ontology.retag_definitions(db, self.sources)
        self.assertEqual(counts, dict(source=1, forms=1, held=0, undetermined=3, meanings=2,
                                      examples=dict(source=0, forms=0, held=0, undetermined=0)))
        self.assertEqual(tags(db), {'m-valve': ['fr'], 'm-pump': ['en'], 'm-pipe': [UND], 'm-gate': [UND],
                                    'm-code': [UND]})
        self.assertEqual(dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning')), times)
        self.assertEqual(dict(db.execute('SELECT meaning_id,definition FROM kb_meaning')), texts)
        with db:
            self.assertEqual(ontology.retag_definitions(db, self.sources)['meanings'], 0)

    def test_retag_keeps_und_when_another_item_holds_the_tag(self):
        db = source_db()
        db.execute("UPDATE kb_meaning SET definitions=? WHERE meaning_id='m-pump'",
                   (ontology.json_values([{'@value': 'A pump.', '@language': 'en'},
                                          {'@value': 'A machine that moves fluid.', '@language': UND}]),))
        with db:
            counts = ontology.retag_definitions(db)
        self.assertEqual((counts['held'], tags(db)['m-pump']), (1, ['en', UND]))

    def test_fill_definitions_follows_the_order(self):
        db = source_db()
        ontology.load(db, dict(facts=[dict(triple=['ex:Gate', 'skos:definition', 'A barrier.'], object_kind='literal',
                                           language='de', passage_id=P3)]))
        db.execute("UPDATE kb_meaning SET definitions='[]'")
        self.assertEqual(ontology.fill_definitions(db, self.sources), 5)
        self.assertEqual(tags(db), {'m-valve': ['fr'], 'm-pump': ['en'], 'm-pipe': [UND], 'm-gate': ['de'],
                                    'm-code': [UND]})

    def test_fill_definition_languages_tags_an_untagged_fact_by_steps_b_and_c(self):
        db = source_db()
        db.execute("UPDATE kb_meaning SET definitions=? WHERE meaning_id='m-pump'",
                   (ontology.json_values([{'@value': 'A machine that moves fluid.', '@language': 'de'}]),))
        literal = dict(object_kind='literal', passage_id=P3)
        ontology.load(db, dict(facts=[
            dict(triple=['ex:Pump', 'skos:definition', 'A machine that moves fluid.'], language='de', **literal),
            dict(triple=['ex:Pump', 'skos:definition', 'Moves fluid.'], **literal),
            dict(triple=['ex:Code', 'skos:definition', 'A sign.'], **literal)]))
        self.assertEqual(ontology.fill_definition_languages(db, self.sources), 1)
        stored = json.loads(db.execute("SELECT definitions FROM kb_meaning WHERE meaning_id='m-pump'").fetchone()[0])
        self.assertEqual(stored[1], {'@value': 'Moves fluid.', '@language': 'en'})
        self.assertEqual(tags(db)['m-code'], [UND])
        self.assertEqual(ontology.fill_definition_languages(db, self.sources), 0)


class DefinitionLanguageCommandTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.folder))
        self.path = self.folder / 'kb.sqlite3'
        db = source_db()
        db.execute(f"VACUUM INTO '{self.path}'")
        db.close()
        (self.folder / 'checks.json').write_text(json.dumps(dict(as_of=AS_OF)))

    def run_command(self, *arguments):
        import subprocess
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(self.path),
                               *arguments], capture_output=True, text=True, cwd=ROOT)

    def read(self):
        db = sqlite3.connect(self.path)
        try:
            return tags(db), dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning'))
        finally:
            db.close()

    def test_retag_definitions_reads_the_source_list_of_the_kb_folder(self):
        (self.folder / 'sources.jsonl').write_text(json.dumps(dict(id='SRC-FR', path='fr.txt', language='fr')) + '\n')
        done = self.run_command('retag-definitions')
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result['source'], result['forms'], result['undetermined']), (1, 1, 3))
        self.assertEqual(self.read()[0]['m-valve'], ['fr'])

    def test_list_and_set_definition_languages(self):
        done = self.run_command('list-undetermined-definitions')
        self.assertEqual(done.returncode, 0, done.stderr)
        items = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([i['meaning_id'] for i in items], ['m-code', 'm-gate', 'm-pipe', 'm-pump', 'm-valve'])
        pipe = next(i for i in items if i['meaning_id'] == 'm-pipe')
        self.assertEqual((pipe['entity_id'], pipe['value']), ('ex:Pipe', 'A tube.'))
        self.assertEqual({(l['written_form'], l['language']) for l in pipe['labels']}, {('pipe', 'en'), ('tuyau', 'fr')})
        _, times = self.read()
        lines = [dict(meaning_id='m-pipe', value='A tube.', language='en'),
                 dict(meaning_id='m-gate', value='A barrier.', language='und'),
                 dict(meaning_id='m-code', value='Another text.', language='en'),
                 dict(meaning_id='m-none', value='A tube.', language='en'),
                 dict(meaning_id='m-pump', value='A machine that moves fluid.', language='en_GB'),
                 dict(meaning_id='m-pump', value='A machine that moves fluid.')]
        given = self.folder / 'languages.jsonl'
        given.write_text('\n'.join(json.dumps(line) for line in lines) + '\nnot json\n', encoding='utf-8')
        done = self.run_command('set-definition-languages', '--input', str(given))
        self.assertEqual(done.returncode, 1, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result['written'], result['unchanged']), (1, 1))
        self.assertEqual([r['line'] for r in result['refused']], [3, 4, 5, 6, 7])
        self.assertEqual(len(done.stderr.splitlines()), 5)
        stored, after = self.read()
        self.assertEqual(stored['m-pipe'], ['en'])
        self.assertEqual(stored['m-gate'], [UND])
        self.assertEqual(after, times)
        again = self.run_command('set-definition-languages', '--input', str(given))
        result = json.loads(again.stdout)
        self.assertEqual(result['written'], 0)
        self.assertEqual(result['refused'][0], dict(line=1, reason='the tag of the item is en, not und',
                                                    record=lines[0]))
        self.assertEqual(self.read(), (stored, times))


class RdfImportLanguageTests(unittest.TestCase):
    def test_untagged_literal_without_source_language_gets_und_never_en(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = schema_db(folder, [('ex', 'https://example.org/x#')])
            path = Path(folder) / 'plain.ttl'
            path.write_text(TURTLE.replace('"valve"@en', '"valve"').replace(
                ' "A device that controls a flow."@en , "Organe qui règle un débit."@fr',
                ' "A device that controls a flow."').replace('"A gate valve."@en', '"A gate valve."'), encoding='utf-8')
            rdfimport.write(db_path, path, 'S1')
            db = sqlite3.connect(db_path)
            definitions, examples = db.execute("SELECT definitions,examples FROM kb_meaning "
                                               "WHERE entity_id='ex:Valve'").fetchone()
            forms = {r for r, in db.execute('SELECT language FROM kb_lexical_form')}
            db.close()
        self.assertEqual(json.loads(definitions), [{'@value': EN['@value'], '@language': UND}])
        self.assertEqual(json.loads(examples), [{'@value': 'A gate valve.', '@language': UND}])
        self.assertEqual(forms, {UND})



def definitions_of(db, meaning_id, column='definitions'):
    return json.loads(db.execute(f'SELECT {column} FROM kb_meaning WHERE meaning_id=?', (meaning_id,)).fetchone()[0])


def folder_db(folder, source_list=None):
    """A copy of source_db in the file kb.sqlite3 of folder, with the source list sources.jsonl when source_list
    gives its lines. Return the path."""
    path = Path(folder) / 'kb.sqlite3'
    if source_list is not None:
        (Path(folder) / 'sources.jsonl').write_text(
            ''.join(json.dumps(line) + '\n' for line in source_list), encoding='utf-8')
    db = source_db()
    db.execute(f"VACUUM INTO '{path}'")
    db.close()
    return path


PUMP = 'A machine that moves fluid.'


class OneItemPerTextTests(unittest.TestCase):
    """One item for each definition text across tags; tags compare without regard to case; the language order runs
    in load, create and init; the examples follow the same order."""

    def test_untagged_fact_adds_no_second_item_after_a_tag_change(self):
        # Finding 1: a stored item of a tag other than und holds the text of an untagged fact.
        db = source_db()
        literal = dict(object_kind='literal', passage_id=P3)
        ontology.load(db, dict(facts=[dict(triple=['ex:Pump', 'skos:definition', PUMP], **literal)]))
        self.assertEqual(definitions_of(db, 'm-pump'), [{'@value': PUMP, '@language': 'en'}])
        ontology.load(db, dict(forms=[dict(meaning_id='m-pump', written_form='pompe', language='fr',
                                           form_type='synonym')]))
        self.assertEqual(ontology.fill_definition_languages(db), 0)
        self.assertEqual(definitions_of(db, 'm-pump'), [{'@value': PUMP, '@language': 'en'}])

    def test_merge_drops_a_new_und_item_whose_text_a_stored_item_holds(self):
        # Finding 2: a re-import of an untagged definition after the retag.
        db = source_db()
        with db:
            ontology.retag_definitions(db)
        self.assertEqual(definitions_of(db, 'm-pump'), [{'@value': PUMP, '@language': 'en'}])
        record = meaning(meaning_id='m-pump', entity_id='ex:Pump', definitions=[{'@value': PUMP, '@language': UND}])
        with db:
            self.assertFalse(ontology.merge_meaning_values(db, record))
        self.assertEqual(definitions_of(db, 'm-pump'), [{'@value': PUMP, '@language': 'en'}])
        stored = ontology.json_values([{'@value': PUMP, '@language': 'en'}])
        self.assertEqual(ontology.merge_language_values(stored, ontology.json_values(
            [{'@value': PUMP, '@language': UND}]), True), (None, False))
        added = ontology.json_values([{'@value': 'Other text.', '@language': UND}])
        self.assertEqual(json.loads(ontology.merge_language_values(stored, added, True)[0]),
                         [{'@value': PUMP, '@language': 'en'}, {'@value': 'Other text.', '@language': UND}])

    def test_held_tag_checks_ignore_the_case_and_keep_the_stored_case(self):
        # Finding 3.
        with tempfile.TemporaryDirectory() as folder:
            source_list = Path(folder) / 'sources.jsonl'
            source_list.write_text(json.dumps(dict(id='SRC-FR', path='fr.txt', language='pt-BR')) + '\n')
            sources = ontology.source_list_languages(source_list)
        self.assertEqual(sources, {'ed:SRC-FR': 'pt-br'})
        db = source_db()
        db.execute("UPDATE kb_meaning SET definitions=? WHERE meaning_id='m-valve'",
                   (ontology.json_values([{'@value': 'Um órgão.', '@language': 'pt-BR'},
                                          {'@value': 'Organe qui règle un débit.', '@language': UND}]),))
        with db:
            counts = ontology.retag_definitions(db, sources, ['m-valve'])
        self.assertEqual((counts['held'], tags(db)['m-valve']), (1, ['pt-BR', UND]))
        db.execute("UPDATE kb_meaning SET definitions=? WHERE meaning_id='m-pump'",
                   (ontology.json_values([{'@value': PUMP, '@language': 'en'},
                                          {'@value': 'Moves fluid.', '@language': UND}]),))
        result = ontology.set_definition_languages(db, [(1, dict(meaning_id='m-pump', value='Moves fluid.',
                                                                language='EN'), None)])
        self.assertEqual((result['written'], result['refused'][0]['reason']),
                         (0, 'another item of the meaning holds the language EN'))
        stored = ontology.json_values([{'@value': PUMP, '@language': 'en-GB'}])
        self.assertEqual(ontology.merge_language_values(stored, ontology.json_values(
            [{'@value': 'Other.', '@language': 'en-gb'}]), True), (None, True))
        literal = dict(object_kind='literal', passage_id=P3)
        ontology.load(db, dict(facts=[dict(triple=['ex:Pump', 'skos:definition', PUMP], language='en', **literal),
                                      dict(triple=['ex:Pump', 'skos:definition', 'Pumps.'], language='EN',
                                           **literal)]))
        self.assertEqual(ontology.fill_definition_languages(db), 0)
        self.assertEqual(tags(db)['m-pump'], ['en', UND])

    def test_step_c_reads_the_forms_of_current_meanings_only(self):
        # Finding 4: the fr form of a withdrawn meaning of ex:Gate does not count.
        db = source_db()
        ontology.load(db, dict(
            meanings=[meaning(meaning_id='m-gate-old', entity_id='ex:Gate', definition='Une porte.',
                              valid_until='2020-01-01')],
            forms=[dict(meaning_id='m-gate', written_form='gate', language='en', form_type='canonical'),
                   dict(meaning_id='m-gate-old', written_form='porte', language='fr', form_type='canonical')]))
        self.assertEqual(ontology.DefinitionLanguages(db).tag('m-gate', 'ex:Gate'), ('en', ontology.FORMS_STEP))
        db.execute("UPDATE kb_meaning SET valid_until=NULL WHERE meaning_id='m-gate-old'")
        self.assertEqual(ontology.DefinitionLanguages(db).tag('m-gate', 'ex:Gate'), (UND, None))

    def test_definition_values_and_the_view_entity_definition(self):
        # Finding 7: the view gives the column definitions unchanged; definition_values gives one und item.
        db = source_db()
        db.execute("UPDATE kb_meaning SET definitions='[]' WHERE meaning_id='m-gate'")
        self.assertEqual(db.execute("SELECT definition,definitions FROM entity_definition WHERE meaning_id='m-gate'")
                         .fetchone(), ('A barrier.', '[]'))
        self.assertEqual(ontology.definition_values('A barrier.', '[]'), [{'@value': 'A barrier.', '@language': UND}])
        self.assertNotIn('uses the same rule', ontology.definition_values.__doc__)

    def test_load_gives_its_meanings_the_tag_of_the_language_order(self):
        # Gap load: steps b and c after the records, only for the meanings of the records.
        db = new_db()
        ontology.load(db, dict(entities=[ENTITY, dict(entity_id='ex:Pump', kind='class')],
                               meanings=[meaning(definition='A device.')]))
        self.assertEqual(tags(db), {'m-valve': [UND]})
        ontology.load(db, dict(meanings=[meaning(meaning_id='m-pump', entity_id='ex:Pump', definition=PUMP,
                                                 examples=[{'@value': 'A gear pump.', '@language': UND}])],
                               forms=[dict(meaning_id='m-pump', written_form='pump', language='en',
                                           form_type='canonical')]))
        self.assertEqual(tags(db), {'m-valve': [UND], 'm-pump': ['en']})
        self.assertEqual(definitions_of(db, 'm-pump', 'examples'), [{'@value': 'A gear pump.', '@language': 'en'}])
        other = source_db()
        ontology.load(other, dict(meanings=[meaning(meaning_id='m-new', definition='Un organe.',
                                                    passage_id=SOURCE_PASSAGE)]), sources={'ed:SRC-FR': 'fr'})
        self.assertEqual(tags(other)['m-new'], ['fr'])
        self.assertEqual(tags(other)['m-pipe'], [UND])
        with tempfile.TemporaryDirectory() as folder:
            path = folder_db(folder, [dict(id='SRC-FR', path='fr.txt', language='fr')])
            db = sqlite3.connect(path)
            db.execute('PRAGMA foreign_keys=ON')
            ontology.use_as_of(db, AS_OF)
            ontology.load(db, dict(meanings=[meaning(meaning_id='m-new', definition='Un organe.',
                                                     passage_id=SOURCE_PASSAGE)]))
            found = tags(db)
            db.close()
        self.assertEqual(found['m-new'], ['fr'])

    def test_create_runs_the_language_order_with_the_source_list_of_the_folder(self):
        # Gap create: steps b and c on every item of the tag und, with sources.jsonl of the folder.
        with tempfile.TemporaryDirectory() as folder:
            path = folder_db(folder, [dict(id='SRC-FR', path='fr.txt', language='fr')])
            db = sqlite3.connect(path)
            times = dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning'))
            ontology.create(db)
            found = tags(db)
            after = dict(db.execute('SELECT meaning_id,_last_updated_at FROM kb_meaning'))
            db.close()
        self.assertEqual(found, {'m-valve': ['fr'], 'm-pump': ['en'], 'm-pipe': [UND], 'm-gate': [UND],
                                 'm-code': [UND]})
        self.assertEqual(after, times)
        db = source_db()
        ontology.create(db, {})
        self.assertEqual(tags(db)['m-valve'], ['en'])

    def test_examples_follow_the_language_order(self):
        # Gap examples: steps b and c, and held when the same item exists.
        db = source_db()
        db.execute("UPDATE kb_meaning SET examples=? WHERE meaning_id='m-pump'",
                   (ontology.json_values([{'@value': 'A gear pump.', '@language': UND},
                                          {'@value': 'A piston pump.', '@language': 'en'},
                                          {'@value': 'A piston pump.', '@language': UND}]),))
        db.execute("UPDATE kb_meaning SET examples=? WHERE meaning_id='m-pipe'",
                   (ontology.json_values([{'@value': 'A steel pipe.', '@language': UND}]),))
        with db:
            counts = ontology.retag_definitions(db)
        self.assertEqual(counts['examples'], dict(source=0, forms=1, held=1, undetermined=1))
        self.assertEqual([v['@language'] for v in definitions_of(db, 'm-pump', 'examples')], ['en', 'en', UND])
        self.assertEqual(definitions_of(db, 'm-pipe', 'examples'), [{'@value': 'A steel pipe.', '@language': UND}])
        stored = ontology.json_values(definitions_of(db, 'm-pump', 'examples'))
        self.assertEqual(ontology.merge_language_values(stored, ontology.json_values(
            [{'@value': 'A gear pump.', '@language': UND}]), False), (None, False))
        with db:
            self.assertEqual(ontology.retag_definitions(db)['meanings'], 0)

    def test_migrate_gives_a_term_alias_meaning_the_tag_of_the_language_order(self):
        # Gap load, path of the term aliases of init.
        import owl2rl
        import relational
        seed = owl2rl.source_seed()
        seed['evidence'].append(dict(
            id='TEST-ALIAS-S1', issuer='Org', title='Guide', revision='1', type='method guide',
            url='https://org.example/guide', scope='test', limits='test fixture', status='active',
            acquisition='local reading', statement_kind='recommendation', locator='Section 1',
            claim='A term alias with a definition.'))
        db = sqlite3.connect(':memory:')
        db.execute('PRAGMA foreign_keys=ON')
        relational.build(db, seed)
        section = db.execute("SELECT section_id FROM source_statement WHERE statement_id='TEST-ALIAS-S1'").fetchone()[0]
        with db:
            db.execute('INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES (?,?,?,?)',
                       ('alias', 'en', 'TEST-ALIAS-S1', section))
        ontology.migrate(db)
        self.assertEqual(definitions_of(db, 'mng:TEST-ALIAS-S1'),
                         [{'@value': 'A term alias with a definition.', '@language': 'en'}])


class DefinitionLanguageTransactionTests(unittest.TestCase):
    setUp = DefinitionLanguageCommandTests.setUp
    run_command = DefinitionLanguageCommandTests.run_command
    read = DefinitionLanguageCommandTests.read

    def test_write_commands_start_with_begin_immediate(self):
        # Finding 5: another writer holds the reserved lock. A deferred transaction with nothing to write passes;
        # BEGIN IMMEDIATE fails at the start.
        given = self.folder / 'languages.jsonl'
        given.write_text('', encoding='utf-8')
        self.assertEqual(self.run_command('retag-definitions').returncode, 0)
        holder = sqlite3.connect(self.path, timeout=0)
        holder.execute('BEGIN IMMEDIATE')
        try:
            for arguments in (('retag-definitions',), ('set-definition-languages', '--input', str(given))):
                with self.subTest(command=arguments[0]):
                    done = self.run_command('--lock-seconds', '0.2', *arguments)
                    self.assertEqual(done.returncode, 2, done.stdout)
                    self.assertIn('locked', done.stderr)
        finally:
            holder.rollback()
            holder.close()
        self.assertEqual(self.run_command('retag-definitions').returncode, 0)

    def test_set_definition_languages_exit_code(self):
        # Finding 6: code 0 when every line passes; code 1 with a refused line, and the accepted lines stay written.
        given = self.folder / 'languages.jsonl'
        given.write_text(json.dumps(dict(meaning_id='m-pipe', value='A tube.', language='en')) + '\n')
        done = self.run_command('set-definition-languages', '--input', str(given))
        self.assertEqual((done.returncode, json.loads(done.stdout)['written']), (0, 1), done.stderr)
        given.write_text(json.dumps(dict(meaning_id='m-gate', value='A barrier.', language='en')) + '\n'
                         + json.dumps(dict(meaning_id='m-none', value='A tube.', language='en')) + '\n')
        done = self.run_command('set-definition-languages', '--input', str(given))
        self.assertEqual(done.returncode, 1, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result['written'], [r['line'] for r in result['refused']]), (1, [2]))
        self.assertEqual(self.read()[0]['m-gate'], ['en'])


if __name__ == '__main__':
    unittest.main()
