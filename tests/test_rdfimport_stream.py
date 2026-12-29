"""Streaming RDF import of kb/rdfimport.py: N-Triples and RDF/XML stream into a TripleStore, Turtle loads whole.

The fixture folder tests/fixtures/rdf-stream holds one graph in three formats: stream.ttl (Turtle), stream.nt
(N-Triples) and stream.rdf (RDF/XML). The test authors wrote stream.ttl; rdflib wrote the two other files from it.
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDFS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import ontology  # noqa: E402
import rdfimport  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'rdf-stream'
FILES = ('stream.ttl', 'stream.nt', 'stream.rdf')


def records_without_passages(path):
    """Records of one file without the passage of each record: the locators of the three files differ."""
    parsed = rdfimport.Parsed(path)
    try:
        data = rdfimport.records(parsed, 'S1')
    finally:
        parsed.close()
    out = {}
    for key in ('entities', 'meanings', 'forms', 'facts'):
        rows = [{k: v for k, v in row.items() if k != 'passage_id'} for row in data[key]]
        out[key] = sorted(rows, key=repr)
    return out


def make_db(folder):
    db_path = Path(folder) / 'kb.sqlite3'
    db = sqlite3.connect(db_path)
    db.executescript((ROOT / 'kb' / 'schema.sql').read_text())
    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D1','test','Stream')")
    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
               "VALUES('E1','D1','1','file','file:stream.nt')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S1','E1','file')")
    ontology.create(db)
    db.execute("INSERT INTO kb_domain(domain_id,label,parent_domain_id,subject_id) "
               "VALUES('general','General',NULL,NULL)")
    db.commit()
    db.close()
    return db_path


class EqualRecords(unittest.TestCase):
    def test_three_formats_give_equal_records(self):
        turtle = records_without_passages(FIXTURES / 'stream.ttl')
        self.assertTrue(turtle['facts'])
        self.assertTrue(turtle['meanings'])
        for name in FILES[1:]:
            with self.subTest(name):
                self.assertEqual(records_without_passages(FIXTURES / name), turtle)

    def test_definitions_examples_and_lists_survive_the_stream(self):
        data = records_without_passages(FIXTURES / 'stream.nt')
        part = next(m for m in data['meanings'] if m['entity_id'] == 'http://example.org/stream/Part')
        self.assertEqual({d['@language'] for d in part['definitions']}, {'en', 'fr'})
        self.assertEqual(part['examples'], [{'@value': 'A bolt.', '@language': 'en'}])
        predicates = {f['triple'][1] for f in data['facts']}
        for name in ('rdf:_1', 'rdf:_2', 'owl:someValuesFrom', 'owl:qualifiedCardinality', 'owl:unionOf',
                     'owl:members', 'rdfs:subClassOf', 'owl:disjointWith'):
            self.assertIn(name, predicates)

    def test_counts_name_the_format(self):
        self.assertEqual([rdfimport.count(FIXTURES / name)['format'] for name in FILES], ['turtle', 'nt', 'xml'])
        counts = [rdfimport.count(FIXTURES / name) for name in FILES]
        for key in ('triples', 'restrictions', 'class_expressions', 'entities', 'facts', 'unused_predicates'):
            self.assertEqual({repr(c[key]) for c in counts}, {repr(counts[0][key])}, key)


class Streaming(unittest.TestCase):
    def test_ntriples_and_rdfxml_do_not_load_a_whole_graph(self):
        with mock.patch.object(Graph, 'parse', side_effect=AssertionError('whole load')):
            for name in ('stream.nt', 'stream.rdf'):
                with self.subTest(name):
                    parsed = rdfimport.Parsed(FIXTURES / name)
                    self.assertIsInstance(parsed.graph, rdfimport.TripleStore)
                    self.assertTrue(parsed.facts)
                    parsed.close()
            with self.assertRaises(ValueError):
                rdfimport.Parsed(FIXTURES / 'stream.ttl')

    def test_turtle_loads_whole(self):
        parsed = rdfimport.Parsed(FIXTURES / 'stream.ttl')
        self.assertIsInstance(parsed.graph, Graph)

    def test_close_ends_the_store(self):
        parsed = rdfimport.Parsed(FIXTURES / 'stream.nt')
        parsed.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            len(parsed.graph)

    def test_store_groups_by_subject_and_removes_duplicate_triples(self):
        line = FIXTURES.joinpath('stream.nt').read_text(encoding='utf-8').splitlines()[0]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'twice.nt'
            path.write_text(line + '\n' + line + '\n', encoding='utf-8')
            store = rdfimport.parse_format(path, 'nt')
            try:
                self.assertEqual(len(store), 1)
                plan = ' '.join(row[3] for row in store.db.execute(
                    'EXPLAIN QUERY PLAN SELECT p FROM triple WHERE s_kind=0 AND s=?', ('x',)))
                self.assertIn('PRIMARY KEY', plan)
            finally:
                store.close()


class Lines(unittest.TestCase):
    def test_ntriples_line_is_the_first_triple_of_the_subject(self):
        path = FIXTURES / 'stream.nt'
        text = path.read_text(encoding='utf-8').splitlines()
        first = next(n for n, line in enumerate(text, 1) if line.startswith('<http://example.org/stream/Part> '))
        parsed = rdfimport.Parsed(path)
        try:
            self.assertEqual(parsed.lines['http://example.org/stream/Part'], first)
            # The owl:AllDisjointClasses blank node has no named owner: its facts stay unlocated in each format.
            self.assertEqual({rdfimport.count(FIXTURES / name)['unlocated'] for name in FILES}, {4})
        finally:
            parsed.close()

    def test_crlf_line_ends_give_the_same_lines(self):
        source = FIXTURES / 'stream.nt'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'stream.nt'
            path.write_bytes(source.read_bytes().replace(b'\n', b'\r\n'))
            first, second = rdfimport.Parsed(source), rdfimport.Parsed(path)
            try:
                for iri in ('http://example.org/stream/Part', 'http://example.org/stream/bolt1'):
                    self.assertEqual(first.lines[iri], second.lines[iri])
            finally:
                first.close()
                second.close()

    def test_rdfxml_top_element_wins_over_nested_element(self):
        path = FIXTURES / 'stream.rdf'
        expected = rdfimport.xml_lines(path)
        parsed = rdfimport.Parsed(path)
        try:
            for iri in ('http://example.org/stream/Bolt', 'http://example.org/stream/Part'):
                self.assertEqual(parsed.lines[iri], expected[iri])
            text = path.read_text(encoding='utf-8').splitlines()
            bolt = parsed.lines['http://example.org/stream/Bolt']
            self.assertIn('rdf:about="http://example.org/stream/Bolt"', text[bolt - 1])
            self.assertTrue(text[bolt - 1].startswith('  <'))
        finally:
            parsed.close()

    def test_rdfxml_lines_after_line_65536_are_the_true_lines(self):
        head = '<?xml version="1.0"?>\n<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        body = ''.join(f'  <rdf:Description rdf:about="http://example.org/c{n}"/>\n' for n in range(70000))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'big.rdf'
            path.write_text(head + body + '</rdf:RDF>\n', encoding='utf-8')
            lines = rdfimport.xml_lines(path)
        for n in (0, 65533, 65534, 65535, 69999):
            self.assertEqual(lines[f'http://example.org/c{n}'], n + 3)


class Errors(unittest.TestCase):
    def test_broken_ntriples_file_gives_a_value_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'broken.nt'
            path.write_text('<http://example.org/a> <http://example.org/b> .\n', encoding='utf-8')
            with self.assertRaises(ValueError) as caught:
                rdfimport.Parsed(path)
            self.assertIn('no format of nt reads the file', str(caught.exception))
            self.assertIn(f'{path}:1: ', str(caught.exception))

    def test_ntriples_parse_error_names_the_line(self):
        text = FIXTURES.joinpath('stream.nt').read_text(encoding='utf-8').splitlines()[:3]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'broken.nt'
            path.write_text('\n'.join(text + ['"x'] + text) + '\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, f'{path}:4: '):
                rdfimport.Parsed(path)

    def test_ntriples_suffix_gets_no_turtle_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'prefix.nt'
            path.write_text('@prefix e: <http://e/> .\ne:a e:b e:c .\n', encoding='utf-8')
            self.assertEqual(rdfimport.formats(path), ('nt',))
            with self.assertRaisesRegex(ValueError, 'no format of nt reads the file'):
                rdfimport.Parsed(path)

    def test_byte_order_mark_streams_as_ntriples(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bom.nt'
            path.write_bytes(b'\xef\xbb\xbf' + (FIXTURES / 'stream.nt').read_bytes())
            parsed = rdfimport.Parsed(path)
            try:
                self.assertEqual(parsed.format, 'nt')
                self.assertIsInstance(parsed.graph, rdfimport.TripleStore)
            finally:
                parsed.close()
            self.assertEqual(records_without_passages(path), records_without_passages(FIXTURES / 'stream.nt'))

    def test_rdfxml_suffix_with_turtle_text_falls_back_to_turtle(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'turtle.owl'
            path.write_bytes((FIXTURES / 'stream.ttl').read_bytes())
            parsed = rdfimport.Parsed(path)
            self.assertEqual(parsed.format, 'turtle')
            self.assertIsInstance(parsed.graph, Graph)


class LanguageCase(unittest.TestCase):
    def test_language_tags_that_differ_in_case_give_one_triple(self):
        triples = ('<http://e/a> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> '
                   '<http://www.w3.org/2002/07/owl#Class> .\n'
                   '<http://e/a> <http://www.w3.org/2000/01/rdf-schema#label> "x"@EN-gb .\n'
                   '<http://e/a> <http://www.w3.org/2000/01/rdf-schema#label> "x"@en-GB .\n')
        with tempfile.TemporaryDirectory() as folder:
            nt, ttl = Path(folder) / 'a.nt', Path(folder) / 'a.ttl'
            nt.write_text(triples, encoding='utf-8')
            ttl.write_text(triples, encoding='utf-8')
            store = rdfimport.parse_format(nt, 'nt')
            try:
                self.assertEqual(len(store), 2)
                self.assertEqual([o.language for o in store.objects(None, RDFS.label)], ['EN-gb'])
                self.assertIn((URIRef('http://e/a'), RDFS.label, Literal('x', lang='en-gb')), store)
            finally:
                store.close()
            self.assertEqual(records_without_passages(nt), records_without_passages(ttl))


class Batches(unittest.TestCase):
    def test_batch_size_two_gives_the_records_and_lines_of_the_default_size(self):
        for name in ('stream.nt', 'stream.rdf'):
            with self.subTest(name):
                path = FIXTURES / name
                expected = records_without_passages(path)
                parsed = rdfimport.Parsed(path)
                try:
                    lines = dict(parsed.graph.db.execute('SELECT iri, line FROM subject_line'))
                finally:
                    parsed.close()
                with mock.patch.object(rdfimport.TripleStore, 'BATCH', 2):
                    self.assertEqual(records_without_passages(path), expected)
                    parsed = rdfimport.Parsed(path)
                    try:
                        self.assertEqual(dict(parsed.graph.db.execute('SELECT iri, line FROM subject_line')), lines)
                    finally:
                        parsed.close()


class RdfText(unittest.TestCase):
    """kb/build.py rdf_text reads an N-Triples file and an RDF/XML file with no whole rdflib Graph."""

    def test_rdfxml_and_ntriples_give_a_text_file_with_no_whole_graph(self):
        import build
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(Graph, 'parse', side_effect=AssertionError('whole load')):
                self.assertEqual(build.rdf_text(folder, 'x', FIXTURES / 'stream.rdf'), ('xml', FIXTURES / 'stream.rdf'))
                fmt, text = build.rdf_text(folder, 'n', FIXTURES / 'stream.nt')
            self.assertEqual((fmt, text), ('nt', Path(folder) / build.TERMS_INPUT_DIR / f"n.{build.acquire.sha256_file(FIXTURES / 'stream.nt')[:16]}.rdf"))
            copy, source = Graph(), Graph()
            copy.parse(str(text), format='xml')
            source.parse(str(FIXTURES / 'stream.nt'), format='nt')
            self.assertTrue(isomorphic(copy, source))
            self.assertFalse(list(text.parent.glob('*.partial')))
            fmt, turtle = build.rdf_text(folder, 't', FIXTURES / 'stream.ttl')
            self.assertEqual(fmt, 'turtle')
            self.assertTrue(turtle.exists())

    def test_a_changed_source_gets_a_new_copy_and_leaves_one_copy_for_its_id(self):
        import build
        label = '<http://e.example/a> <http://www.w3.org/2000/01/rdf-schema#label> "{} label" .\n'
        for suffix in ('ttl', 'nt'):
            with self.subTest(suffix), tempfile.TemporaryDirectory() as folder:
                source, copies = Path(folder) / f'a.{suffix}', Path(folder) / build.TERMS_INPUT_DIR
                copies.mkdir()
                # The copy of an earlier version, and the copies of two other IDs.
                for name in ('a.rdf', 'a.b.rdf', 'ba.rdf'):
                    (copies / name).write_text('stored')
                source.write_text(label.format('old'))
                first = build.rdf_text(folder, 'a', source)[1]
                self.assertIn('old label', first.read_text())
                self.assertEqual(build.rdf_text(folder, 'a', source)[1], first)
                source.write_text(label.format('new'))
                second = build.rdf_text(folder, 'a', source)[1]
                self.assertIn('new label', second.read_text())
                self.assertNotIn('old label', second.read_text())
                self.assertEqual({p.name for p in copies.iterdir()}, {second.name, 'a.b.rdf', 'ba.rdf'})

    def test_the_copy_of_a_file_with_a_relative_iri_names_the_entities_of_the_import(self):
        import build
        label = '<http://www.w3.org/2000/01/rdf-schema#label>'
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'a.ttl'
            source.write_text(f'<#valve> {label} "valve" . <> {label} "file" .\n')
            plain = build.rdf_text(folder, 'a', source)[1]
            for base in ('https://example.org/a', 'urn:engineering-skills:source:a'):
                with self.subTest(base):
                    text = build.rdf_text(folder, 'a', source, base)[1]
                    self.assertNotEqual(text, plain)
                    copy = Graph()
                    copy.parse(str(text), format='xml')
                    self.assertEqual({str(node) for node in copy.subjects()}, {base, base + '#valve'})
                    self.assertEqual(build.rdf_text(folder, 'a', source, base)[1], text)
            # A file without a relative IRI keeps its copy with each base.
            source.write_text(f'<http://e.example/a> {label} "a" .\n')
            self.assertEqual(build.rdf_text(folder, 'a', source)[1], build.rdf_text(folder, 'a', source, base)[1])

    def test_ntriples_copy_feeds_the_rdf_cut(self):
        import build
        import passages
        with tempfile.TemporaryDirectory() as folder:
            text = build.rdf_text(folder, 'n', FIXTURES / 'stream.nt')[1]
            copy = build.rdf_text(folder, 't', FIXTURES / 'stream.ttl')[1]
            ours = passages.normalize_rdf(text.read_text(encoding='utf-8'))
            theirs = passages.normalize_rdf(copy.read_text(encoding='utf-8'))
        self.assertTrue(ours[1])
        self.assertEqual(sorted(m['locator'] for m in ours[1]), sorted(m['locator'] for m in theirs[1]))


class WriteNTriples(unittest.TestCase):
    def test_write_streams_an_ntriples_file_into_the_knowledge_base(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = make_db(folder)
            result = rdfimport.write(db_path, FIXTURES / 'stream.nt', 'S1')
            self.assertEqual(result['counts']['format'], 'nt')
            self.assertGreater(result['inserted']['kb_fact'], 10)
            db = sqlite3.connect(db_path)
            try:
                locator = db.execute(
                    "SELECT p.locator FROM kb_fact f JOIN src_source_passage p USING(passage_id) "
                    "WHERE f.subject='http://example.org/stream/Part' AND f.predicate='rdf:type'").fetchone()[0]
                self.assertRegex(locator, r'^stream\.nt:\d+$')
            finally:
                db.close()


class ExtractNTriples(unittest.TestCase):
    def test_ntriples_suffix_is_a_structured_rdf_source(self):
        import extract
        self.assertIn('.nt', extract.STRUCTURED)
        self.assertEqual(extract.entry_class(Path('x.nt')), 'structured')
        self.assertTrue(extract.rdf_entry({'class': 'structured', 'file': 'x.nt'}))

    def test_metadata_of_an_ntriples_file_streams(self):
        import extract
        with mock.patch.object(Graph, 'parse', side_effect=AssertionError('whole load')):
            meta = extract.rdf_metadata(FIXTURES / 'stream.nt')
        self.assertEqual((meta['title'], meta['url']), ('Stream fixture', 'http://example.org/stream'))
        self.assertEqual(extract.rdf_metadata(FIXTURES / 'stream.rdf')['title'], 'Stream fixture')
        self.assertEqual(extract.rdf_metadata(FIXTURES / 'stream.ttl')['title'], 'Stream fixture')

    def test_metadata_of_a_broken_ntriples_file_gives_the_error(self):
        import extract
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'broken.nt'
            path.write_text('<http://example.org/a> <http://example.org/b> .\n', encoding='utf-8')
            errors = []
            self.assertIsNone(extract.rdf_metadata(path, errors)['title'])
            self.assertEqual(len(errors), 1)
            self.assertTrue(errors[0].startswith('nt: '))


if __name__ == '__main__':
    unittest.main()
