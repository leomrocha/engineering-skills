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


if __name__ == '__main__':
    unittest.main()
