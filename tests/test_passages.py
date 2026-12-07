"""Passage spans, span digests and pattern named entity recognition (kb/passages.py)."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import passages  # noqa: E402

HTML = """<html><head><style>p {color: red}</style><script>var x = 1;</script></head><body>
<p>Front   text.</p>
<section id="sec-a"><h2>1 Alpha</h2><p>A class is a set.</p><p>An ex:Thing is a term.</p></section>
<h2><a id="sec-b"></a>2 Beta</h2><p>A class and a property.</p>
</body></html>
"""
MARKDOWN = "# Title\nIntro line.\n\n## Part one\nA property here.\n"
TEXT = "Preface\n1 Introduction\nA class.\n1.1 Scope\nThe domain.\n"


def tree_db():
    db = sqlite3.connect(':memory:')
    db.executescript("""
CREATE TABLE domain(domain_id TEXT PRIMARY KEY, parent_domain_id TEXT);
CREATE TABLE lexical_form(form_id TEXT PRIMARY KEY, written_form TEXT, language TEXT);
CREATE TABLE meaning(meaning_id TEXT PRIMARY KEY, domain_id TEXT);
CREATE TABLE meaning_form(meaning_id TEXT, form_id TEXT);
INSERT INTO domain VALUES('root',NULL),('lang','root'),('sub','lang'),('method','root');
INSERT INTO lexical_form VALUES('f1','class','en'),('f2','property','en'),('f3','ex:Thing','zxx');
INSERT INTO meaning VALUES('m-class-lang','lang'),('m-class-method','method'),('m-prop','method'),('m-thing','lang');
INSERT INTO meaning_form VALUES('m-class-lang','f1'),('m-class-method','f1'),('m-prop','f2'),('m-thing','f3');
""")
    return db


class Cut(unittest.TestCase):
    def write(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text)
        return path

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_html_spans_anchors_and_digest(self):
        text, spans = passages.spans(self.write('a.html', HTML))
        self.assertEqual([s['locator'] for s in spans], ['(front matter)', '1 Alpha', '2 Beta'])
        self.assertEqual([s['anchor'] for s in spans], [None, 'sec-a', 'sec-b'])
        self.assertNotIn('color', text)
        self.assertNotIn('var x', text)
        self.assertIn('Front text.', text)
        for s in spans:
            self.assertEqual(s['span_sha256'], hashlib.sha256(text[s['start']:s['end']].encode()).hexdigest())

    def test_digest_ignores_white_space_layout(self):
        one = passages.spans(self.write('a.html', HTML))[1]
        two = passages.spans(self.write('b.html', HTML.replace('<p>A class is a set.</p>', '<p>A  class\n is a set.</p>')))[1]
        self.assertEqual([s['span_sha256'] for s in one], [s['span_sha256'] for s in two])

    def test_markdown_and_text_headings(self):
        md = passages.spans(self.write('a.md', MARKDOWN))[1]
        self.assertEqual([s['locator'] for s in md], ['Title', 'Part one'])
        self.assertEqual([s['level'] for s in md], [1, 2])
        tx = passages.spans(self.write('a.txt', TEXT))[1]
        self.assertEqual([s['locator'] for s in tx], ['(front matter)', '1 Introduction', '1.1 Scope'])

    def test_cli_cut(self):
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), 'cut', str(self.write('a.md', MARKDOWN))],
                             capture_output=True, text=True, check=True)
        self.assertEqual(len(json.loads(out.stdout)), 2)


class Resolve(unittest.TestCase):
    PARENTS = {'root': None, 'lang': 'root', 'sub': 'lang', 'method': 'root', 'other': 'method'}

    def chain(self, domain):
        return passages._chain(self.PARENTS, domain)

    def test_single_meaning(self):
        self.assertEqual(passages.resolve([('m', 'method')], self.chain('sub')), 'm')

    def test_nearest_ancestor(self):
        meanings = [('a', 'lang'), ('b', 'method')]
        self.assertEqual(passages.resolve(meanings, self.chain('sub')), 'a')
        self.assertEqual(passages.resolve(meanings, self.chain('other')), 'b')

    def test_two_meanings_in_one_domain(self):
        self.assertIsNone(passages.resolve([('a', 'lang'), ('b', 'lang')], self.chain('sub')))

    def test_tree_distance_fallback(self):
        parents = dict(self.PARENTS, side='lang', far='other')
        meanings = [('near', 'side'), ('far', 'far')]
        chain = passages._chain(parents, 'sub')
        self.assertIsNone(passages.resolve(meanings, chain))
        self.assertEqual(passages.resolve(meanings, chain, parents), 'near')

    def test_tie_stays_open(self):
        parents = dict(self.PARENTS, x='lang', y='lang')
        self.assertIsNone(passages.resolve([('a', 'x'), ('b', 'y')], passages._chain(parents, 'sub'), parents))


class Find(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'a.html'
        self.path.write_text(HTML)
        self.db = tree_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_find_resolves_by_domain_and_lists_candidates(self):
        mapping = {'sec-a': 'psg:a', '2 Beta': 'psg:b'}
        out = passages.find(self.path, self.db, mapping, domain='sub', first=True, candidates=r'ex:[A-Za-z]+|zz:[A-Za-z]+')
        got = {(o['passage_id'], o['written_form'], o.get('meaning_id')) for o in out['occurrences']}
        self.assertEqual(got, {('psg:a', 'class', 'm-class-lang'), ('psg:a', 'ex:Thing', 'm-thing'),
                               ('psg:b', 'class', 'm-class-lang'), ('psg:b', 'property', 'm-prop')})
        self.assertTrue(all(o['method'] == 'pattern' for o in out['occurrences']))

    def test_unknown_candidate_has_no_meaning(self):
        self.path.write_text(HTML.replace('ex:Thing', 'ex:Other'))
        out = passages.find(self.path, self.db, {'sec-a': 'psg:a'}, domain='sub', candidates=r'ex:[A-Za-z]+')
        other = [o for o in out['occurrences'] if o['written_form'] == 'ex:Other']
        self.assertEqual(len(other), 1)
        self.assertEqual(other[0]['language'], 'zxx')
        self.assertNotIn('meaning_id', other[0])

    def test_unmapped_spans_are_skipped(self):
        out = passages.find(self.path, self.db, {}, domain='sub')
        self.assertEqual(out['occurrences'], [])


GLOSSARY = """<html><body><h2 id="g">1 Glossary</h2>
<p>A <dfn>default graph</dfn> is unnamed. The <dfn>lexical
 space</dfn> of a datatype. <abbr title="Web Ontology Language">OWL</abbr>.</p>
<dl><dt>focus node</dt><dd>A node under test.</dd></dl>
<h2 id="t">2 Text</h2><p>First-order logic is used. A default graph exists.</p>
<p>First-order logic again. A default graph again.</p><p>We use first-order logic.</p>
</body></html>
"""
RDFXML = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:skos="http://www.w3.org/2004/02/skos/core#">
  <owl:Ontology rdf:about="https://example.org/onto"><rdfs:comment>An example.</rdfs:comment></owl:Ontology>
  <owl:Class rdf:about="https://example.org/onto#Part">
    <rdfs:label xml:lang="en">temporal part</rdfs:label><skos:definition>A part over time.</skos:definition></owl:Class>
  <owl:Class rdf:about="https://example.org/onto#Whole"/>
</rdf:RDF>
"""


class Terms(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text)
        return path

    def test_html_definition_markup_and_statistical_terms(self):
        found = {(t['term'], t['method']) for t in passages.terms(self.write('g.html', GLOSSARY))}
        self.assertTrue({('default graph', 'parser'), ('lexical space', 'parser'), ('focus node', 'parser'),
                         ('Web Ontology Language', 'parser'), ('first-order logic', 'statistical')} <= found)
        self.assertFalse(any(term == 'the' or term.startswith('a ') for term, _ in found))

    def test_known_forms_are_left_out(self):
        db = sqlite3.connect(':memory:')
        db.executescript("CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);"
                         "INSERT INTO lexical_form VALUES('f','focus node','en');")
        found = {t['term'] for t in passages.terms(self.write('g.html', GLOSSARY), db=db)}
        self.assertNotIn('focus node', found)

    def test_rdf_spans_and_labels(self):
        path = self.write('o.owl', RDFXML)
        text, items = passages.spans(path)
        self.assertEqual([(s['locator'], s['anchor']) for s in items],
                         [('https://example.org/onto', 'onto'), ('https://example.org/onto#Part', 'Part')])
        found = {(t['term'], t['language'], t['method']) for t in passages.terms(path)}
        self.assertIn(('temporal part', 'en', 'parser'), found)

    def test_find_turns_candidate_terms_into_open_occurrences(self):
        path = self.write('g.html', GLOSSARY)
        out = passages.find(path, tree_db(), {'t': 'psg:t'}, domain='sub', candidate_terms=passages.terms(path))
        got = {(o['written_form'], o['method']) for o in out['occurrences'] if 'meaning_id' not in o}
        self.assertIn(('first-order logic', 'statistical'), got)
        self.assertIn(('default graph', 'parser'), got)


class Overlap(unittest.TestCase):
    def test_a_copied_definition_is_listed_and_own_words_are_not(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE meaning(meaning_id TEXT, definition TEXT, passage_id TEXT);
CREATE TABLE source_passage(passage_id TEXT, summary TEXT);
CREATE TABLE inference_rule(rule_id TEXT, version INTEGER, condition TEXT, action TEXT, passage_id TEXT);
CREATE TABLE rule_exception(rule_id TEXT, version INTEGER, position INTEGER, description TEXT, passage_id TEXT);
INSERT INTO meaning VALUES('copied','First-order logic is used. A default graph exists.','psg:t'),
                          ('own','A logic with quantifiers over individuals.','psg:t');
""")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'g.html'
            path.write_text(GLOSSARY)
            out = passages.overlap(path, db, {'t': 'psg:t'}, min_words=5)
        self.assertEqual([(r['record'], r['words']) for r in out], [('copied', 8)])
        self.assertEqual(passages.longest_run('a b c d'.split(), 'x b c d y'.split()), 3)


DUPLICATE = """<html><body><h2>Example</h2><p>A class here.</p><h2>Example</h2><p>A class there.</p>
<h2 id="end">End</h2><p>The type of a thing. A class.</p></body></html>
"""
NOISY = """<html><body><h2 id="a">1 Text</h2>
<p>A graph pattern matches. A graph pattern binds. A graph pattern fails.</p>
<pre>ex:shoe size ex:shoe size ex:shoe size http://www.example.org/a http://www.example.org/b http://www.example.org/c</pre>
</body></html>
"""


class Iteration2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text)
        return path

    def test_repeated_locators_get_numbered_keys_and_map_to_their_own_passage(self):
        path = self.write('d.html', DUPLICATE)
        keys = [s['key'] for s in passages.spans(path)[1]]
        self.assertEqual(keys, ['Example', 'Example #2', 'end'])
        out = passages.find(path, tree_db(), {'Example': 'psg:one', 'Example #2': 'psg:two'}, domain='lang')
        self.assertEqual(sorted({o['passage_id'] for o in out['occurrences']}), ['psg:one', 'psg:two'])

    def test_terms_give_the_span_and_flag_identifier_parts_and_urls(self):
        found = {t['term']: t for t in passages.terms(self.write('n.html', NOISY))}
        self.assertEqual((found['graph pattern']['key'], found['graph pattern']['noise']), ('a', None))
        self.assertEqual(found['ex shoe']['noise'] if 'ex shoe' in found else found['shoe size']['noise'], 'identifier_part')
        self.assertEqual(found['www example']['noise'], 'url')
        glossary = {t['term']: t for t in passages.terms(self.write('g.html', GLOSSARY))}
        self.assertEqual((glossary['focus node']['key'], glossary['first-order logic']['key']), ('g', 't'))
        rdf = {t['term']: t for t in passages.terms(self.write('o.owl', RDFXML))}
        self.assertEqual(rdf['temporal part']['anchor'], 'Part')
        ordered = passages.terms(self.write('n2.html', NOISY))
        self.assertIsNone(ordered[0]['noise'])
        records = passages.candidates(ordered, 'doc-1', {'a': 'psg:a'})['candidates']
        self.assertTrue(all(r['document_id'] == 'doc-1' and r['passage_id'] == 'psg:a' for r in records))

    def test_terms_leave_out_excluded_digests(self):
        db = sqlite3.connect(':memory:')
        digest = hashlib.sha256('focus node'.encode()).hexdigest()
        db.executescript("CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);"
                         f"CREATE TABLE excluded_form(term_sha256 TEXT); INSERT INTO excluded_form VALUES('{digest}');")
        found = {t['term'] for t in passages.terms(self.write('g.html', GLOSSARY), db=db)}
        self.assertNotIn('focus node', found)
        self.assertIn('default graph', found)

    def test_stop_forms_and_source_resolution(self):
        path = self.write('d.html', DUPLICATE)
        mapping = {'Example': 'psg:one', 'Example #2': 'psg:two', 'end': 'psg:end'}
        plain = passages.find(path, tree_db(), mapping)
        self.assertTrue(all('meaning_id' not in o for o in plain['occurrences'] if o['written_form'] == 'class'))
        stopped = passages.find(path, tree_db(), mapping, stop_forms=['class'])
        self.assertFalse([o for o in stopped['occurrences'] if o['written_form'] == 'class'])
        resolved = passages.find(path, tree_db(), mapping, resolutions={'class': 'm-class-method'})
        self.assertEqual({o.get('meaning_id') for o in resolved['occurrences'] if o['written_form'] == 'class'},
                         {'m-class-method'})

    def test_overlap_masks_names_and_finds_six_word_runs(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE meaning(meaning_id TEXT, definition TEXT, passage_id TEXT);
CREATE TABLE source_passage(passage_id TEXT, summary TEXT);
CREATE TABLE inference_rule(rule_id TEXT, version INTEGER, condition TEXT, action TEXT, passage_id TEXT);
CREATE TABLE rule_exception(rule_id TEXT, version INTEGER, position INTEGER, description TEXT, passage_id TEXT);
INSERT INTO lexical_form VALUES('f','the very long name of one thing','en');
INSERT INTO meaning VALUES('named','The very long name of one thing is a kind of entity.','psg:t'),
                          ('close','A default graph again and a logic.','psg:t');
""")
        source = GLOSSARY.replace('<p>We use', '<p>The very long name of one thing. We use')
        path = self.write('g.html', source)
        out = passages.overlap(path, db, {'t': 'psg:t'})
        self.assertEqual([r['record'] for r in out], [])
        db.execute("UPDATE meaning SET definition='First-order logic again. A default graph again here.' WHERE meaning_id='close'")
        out = passages.overlap(path, db, {'t': 'psg:t'})
        self.assertEqual([r['record'] for r in out], ['close'])
        unmasked = passages.overlap(path, db, {'t': 'psg:t'}, mask_words=0)
        self.assertIn('named', [r['record'] for r in unmasked])

    def test_support_lists_short_spans_and_spans_without_the_term(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""
CREATE TABLE lexical_form(form_id TEXT, written_form TEXT, language TEXT);
CREATE TABLE meaning(meaning_id TEXT, passage_id TEXT, valid_until TEXT);
CREATE TABLE meaning_form(meaning_id TEXT, form_id TEXT);
INSERT INTO lexical_form VALUES('f1','default graph','en'),('f2','focus node','en');
INSERT INTO meaning VALUES('m1','psg:g',NULL),('m2','psg:t',NULL),('m3','psg:t','2000-01-01');
INSERT INTO meaning_form VALUES('m1','f1'),('m2','f2'),('m3','f2');
""")
        out = passages.support(self.write('g.html', GLOSSARY), db, {'g': 'psg:g', 't': 'psg:t'}, min_words=5)
        self.assertEqual([(r['meaning_id'], r['form_found']) for r in out], [('m2', False)])

    def test_inspect_reports_duplicates_order_and_line_quality(self):
        path = self.write('x.txt', "1 Intro\ntext-\n2 Next\na\n1.5 Back\nmore \u2022\u2022 text\n2 Next\nend\n")
        report = passages.inspect(path)
        self.assertEqual(report['duplicate_locators'], [['2 Next', 2]])
        self.assertEqual(report['numbered_out_of_order'], ['1.5 Back'])
        self.assertEqual(report['hyphen_line_ends'], 1)
        self.assertGreater(report['short_line_share'], 0)
        self.assertGreater(report['odd_character_share'], 0)

    def test_cli_map_and_terms_document_output(self):
        path = self.write('d.html', DUPLICATE)
        run = lambda *args: json.loads(subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), *args],  # noqa: E731
                                                      capture_output=True, text=True, check=True).stdout)
        self.assertEqual(run('map', str(path), '--prefix', 'psg:D:'),
                         {'Example': 'psg:D:Example', 'Example #2': 'psg:D:Example-2', 'end': 'psg:D:end'})
        self.assertIn('candidates', run('terms', str(path), '--document', 'doc-1', '--min-count', '2'))


if __name__ == '__main__':
    unittest.main()
