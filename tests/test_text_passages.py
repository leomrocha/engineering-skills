"""Passages of markup, JSON, Turtle, ZIP and legal act sources (kb/text_passages.py)."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import rdfimport  # noqa: E402
import text_passages as tp  # noqa: E402

RST = """.. redirect-from::

    Old-Name

Title
=====

Intro.

Part
----

======== =====
Column  Value
======== =====

Sub
^^^

Text.

Part
----

Again.
"""
RMD = """---
title: x
---

```{r setup}
# no heading
```

# One {#one}

Text.

```{console}
# comment
```

## Two
Body.
"""
ASC = "[[_a]]\n=== Objects\n\nText.\n\n----\n== no heading\n----\n\n====\nNote.\n====\n\n==== Trees\nMore.\n"
ORG = "#+TITLE: t\n* One\n  Text.\n#+BEGIN_SRC c\n* no heading\n#+END_SRC\n** Two :tag:\n   Body.\n"
TTL = """@prefix ex: <http://example.org/> .
@prefix dbo: <http://dbpedia.org/ontology/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Other dbo:wikiPageWikiLink ex:Testing .
ex:Tests dbo:wikiPageRedirects ex:Testing .
ex:Testing rdfs:label "Testing"@en , "Test"@de ;
    dbo:abstract "Testing finds defects."@en ;
    dbo:genre ex:Quality ;
    dbo:wikiPageWikiLink ex:Other .
"""


def act(recitals=12):
    lines = ['REGULATION (EU) 1/1', 'Having regard to the Treaty,', 'Whereas:']
    for number in range(1, recitals + 1):
        lines += [f'({number}) | Recital text {number}.', '(1)', 'footnote mark']
    lines += ['HAVE ADOPTED THIS REGULATION:', 'CHAPTER I', 'GENERAL', 'SECTION 1', 'Scope', 'Article 1', 'Subject',
              'See Article 2.', 'Article 2', 'Definitions', "(1) | 'software' means a set of", 'programs;',
              'CHAPTER II', 'AMENDMENTS', 'Article 3', 'The following article is inserted:', 'Article 14', 'Quoted text.',
              'Done at Brussels, 1 January 2025.', '(1)', 'OJ L 1.', 'ANNEX I', 'REQUIREMENTS', '1. General requirements',
              'The software shall log each access.', '2. | a table cell', '2. Security and logging.', 'Text.',
              'ANNEX II', 'Article 1 | Article 2', 'Appendix', 'List.']
    return '\n'.join(lines)


class Markup(unittest.TestCase):
    def test_rst_levels_tables_and_repeated_path(self):
        parts = tp.markup_parts(RST, 'rst')
        self.assertEqual([p[0] for p in parts], ['Title', 'Title > Part', 'Title > Part > Sub', 'Title > Part #2'])
        self.assertIn('Column  Value', parts[1][1])

    def test_rst_overline_is_a_level_of_its_own(self):
        parts = tp.markup_parts('=====\n Doc\n=====\n\nPart\n====\nText.\n', 'rst')
        self.assertEqual([p[0] for p in parts], ['Doc', 'Doc > Part'])
        self.assertTrue(parts[0][1].startswith('====='))

    def test_markdown_code_and_metadata_give_no_heading(self):
        self.assertEqual([p[0] for p in tp.markup_parts(RMD, 'markdown')], ['One', 'One > Two'])

    def test_text_before_the_first_heading_stays(self):
        parts = tp.markup_parts('A sentence.\n\n# One\nText.\n', 'markdown')
        self.assertEqual(parts[0], ('(front matter)', 'A sentence.'))

    def test_asciidoc_blocks(self):
        parts = tp.markup_parts(ASC, 'asciidoc')
        self.assertEqual([p[0] for p in parts], ['Objects', 'Objects > Trees'])
        self.assertIn('Note.', parts[0][1])

    def test_org_source_block_and_tag(self):
        self.assertEqual([p[0] for p in tp.markup_parts(ORG, 'org')], ['One', 'One > Two'])


class Json(unittest.TestCase):
    def test_entity_answer(self):
        data = {'entities': {'Q1': {'labels': {'fr': {'language': 'fr', 'value': 'essai'}, 'en': {'language': 'en', 'value': 'test'}},
                                    'descriptions': {}, 'aliases': {'en': [{'language': 'en', 'value': 'trial'}]},
                                    'claims': {'P1': []}, 'sitelinks': {'enwiki': {'title': 'Test'}}}}}
        self.assertEqual(tp.json_parts(json.dumps(data)), [
            ('/entities/Q1/labels', 'label (en): test\nlabel (fr): essai'),
            ('/entities/Q1/aliases', 'alias (en): trial'), ('/entities/Q1/sitelinks', 'page title (enwiki): Test')])

    def test_pointer_of_a_long_string(self):
        text = 'one two three four five six seven eight'
        self.assertEqual(tp.json_parts(json.dumps({'a/b': [{'c~d': text, 'id': 'x'}]})), [('/a~1b/0/c~0d', text)])


class Turtle(unittest.TestCase):
    def test_subject_passage_has_the_id_of_the_rdf_import(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.ttl'
            path.write_text(TTL)
            found, counts = tp.turtle_passages('S', path)
            parsed = rdfimport.Parsed(path)
            try:
                imported = rdfimport.records(parsed, 'sec:S')['passages']
            finally:
                parsed.close()
        self.assertEqual(len(found), 1)
        self.assertEqual(counts, {'untyped_links_only': 1, 'redirect': 1})
        self.assertEqual((found[0]['locator'], found[0]['ordinal']), ('a.ttl:6', 0))
        for line in ('label (de): Test', 'abstract (en): Testing finds defects.', 'dbo:genre: ex:Quality',
                     'redirect from: ex:Tests'):
            self.assertIn(line, found[0]['text'].split('\n'))
        self.assertNotIn('wikiPageWikiLink', found[0]['text'])
        same = [p for p in imported if p['locator'] == 'a.ttl:6']
        self.assertTrue(same)
        self.assertEqual({k: found[0][k] for k in same[0]}, same[0])


class Zip(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def archive(self, *members):
        path = self.root / 'a.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name, text in members:
                archive.writestr(name, text)
        return path

    def test_refused_members(self):
        link = zipfile.ZipInfo('link')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for member, word in ((('/etc/x', 'x'), 'absolute'), (('a/../../x', 'x'), "'..'"), (('C:/x', 'x'), 'absolute'),
                             ((link, 'target'), 'link')):
            with self.subTest(word=word), self.assertRaisesRegex(tp.SourceError, word):
                tp.extract_zip(self.archive(member), self.root / 'work', 'S')
        self.assertFalse((self.root / 'work').exists())

    def test_size_limit_and_repeated_name(self):
        info = zipfile.ZipInfo('a')
        info.file_size = 11
        with self.assertRaisesRegex(tp.SourceError, 'limit'):
            tp.check_members([info], limit=10)
        with self.assertRaisesRegex(tp.SourceError, 'repeated'):
            tp.check_members([zipfile.ZipInfo('a.md'), zipfile.ZipInfo('A.md')])

    def test_members_with_text_and_skipped_members(self):
        path = self.archive(('p10.md', '# Ten\nText.'), ('p2.md', '# Two\nText.'), ('x.bin', 'x'))
        found, details = tp.convert('S', path, self.root / 'work')
        self.assertEqual([(p['passage_id'], p['locator']) for p in found],
                         [('psg:S:0001', 'p2.md, Two'), ('psg:S:0002', 'p10.md, Ten')])
        self.assertEqual([m['member'] for m in details['skipped_members']], ['x.bin'])
        self.assertEqual(Path(details['directory']).parent, self.root / 'work')


class Act(unittest.TestCase):
    def setUp(self):
        self.pages = tp.act_passages('S', act())
        self.by = {p['passage_id'].split(':')[-1]: p for p in self.pages}

    def test_cuts(self):
        self.assertEqual([(k, p['locator']) for k, p in self.by.items()], [
            ('title-001', 'Title and preamble'), ('rec-010', 'Recitals 1 to 10'), ('rec-012', 'Recitals 11 to 12'),
            ('chp-01', 'Chapter I'), ('chp-01-sec-01', 'Chapter I, Section 1'), ('art-001', 'Article 1'),
            ('art-002', 'Article 2'), ('chp-02', 'Chapter II'), ('art-003', 'Article 3'),
            ('notes-001', 'Signatures and notes'), ('annex-01', 'Annex I'),
            ('annex-01-sec-01', 'Annex I, 1. General requirements'),
            ('annex-01-sec-02', 'Annex I, 2. Security and logging.'), ('annex-02', 'Annex II'),
            ('annex-02-app-01', 'Annex II, Appendix')])
        self.assertEqual([p['ordinal'] for p in self.pages], list(range(1001, 1001 + len(self.pages))))

    def test_quoted_article_stays_in_its_article(self):
        self.assertIn('Article 14\nQuoted text.', self.by['art-003']['text'])

    def test_passages_hold_the_full_text(self):
        self.assertEqual('\n'.join(p['text'] for p in self.pages), act())
        for page in self.pages:
            self.assertEqual(page['sha256'], hashlib.sha256(page['text'].encode()).hexdigest())

    def test_text_without_article(self):
        with self.assertRaises(tp.SourceError):
            tp.act_passages('S', 'Whereas:\nText.')

    def records(self, definition="'software' means a set of programs"):
        old = 'psg:S:0001'
        return dict(passages=[dict(passage_id=old, section_id='sec:S')], meanings=[dict(meaning_id='m1', entity_id='se:Software', definition=definition, passage_id=old),
                              dict(meaning_id='m2', entity_id='se:Program', definition='', passage_id=old)],
                    forms=[dict(meaning_id='m1', written_form='software'), dict(meaning_id='m2', written_form='programs')],
                    facts=[dict(triple=['se:Software', 'dcterms:hasPart', 'se:Program'], passage_id=old)],
                    rules=[dict(rule_id='r1', passage_id=old)])

    def test_cite(self):
        assign = {'m2': 'psg:S:art-002', 'r1': 'psg:S:annex-01-sec-01'}
        data, checks, missing, unused = tp.cite(self.records(), self.pages, assign)
        self.assertEqual((missing, unused), ([], []))
        self.assertEqual([data[k][0]['passage_id'] for k in ('meanings', 'facts', 'rules')],
                         ['psg:S:art-002', 'psg:S:art-002', 'psg:S:annex-01-sec-01'])
        self.assertEqual(checks['definitions_in_passage'], 1)
        self.assertEqual((data['passages'], checks['old_passage_rows_left_out']), ([], 1))

    def test_cite_reports_a_record_without_a_passage(self):
        _, _, missing, _ = tp.cite(self.records('software is something else'), self.pages, {'m2': 'psg:S:art-002'})
        self.assertEqual([m['record'] for m in missing], ['m1', 'se:Software dcterms:hasPart se:Program', 'r1'])
        with self.assertRaises(tp.SourceError):
            tp.cite(self.records(), self.pages, {'m2': 'psg:S:0001'})


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = tp.main([str(a) for a in args])
        return code, json.loads(out.getvalue())

    def test_convert_continues_after_an_error(self):
        rows = []
        for name, text in (('a.md', '# A\nText\u2028more.'), ('b.md', '# B\nText.'), ('c.json', '{"id": "x"}'), ('d.md', '# D')):
            (self.root / name).write_text(text)
            digest = hashlib.sha256((self.root / name).read_bytes()).hexdigest()
            rows.append(dict(id=name[0].upper(), path=name, sha256='0' * 64 if name == 'b.md' else digest))
        (self.root / 'list.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
        (self.root / 'skip.json').write_text('{"D": "a reason"}')
        code, result = self.run_main('convert', '--source-list', self.root / 'list.jsonl', '--out', self.root / 'out', '--id',
                                     'A', 'B', 'C', 'D', 'E', '--skip', self.root / 'skip.json', '--skip-list', self.root / 's.json')
        self.assertEqual(code, 1)
        self.assertEqual([r['source_id'] for r in result['converted']], ['A'])
        self.assertEqual([r['source_id'] for r in result['errors']], ['B', 'C'])
        self.assertEqual(result['absent'], ['E'])
        self.assertEqual(json.loads((self.root / 's.json').read_text()), [dict(source_id='D', reason='a reason')])
        self.assertEqual([p.name for p in (self.root / 'out/pages').iterdir()], ['A.jsonl'])
        page, = tp.read_pages(self.root / 'out/pages/A.jsonl')
        self.assertEqual((page['passage_id'], page['section_id'], page['ordinal'], page['locator']), ('psg:A:0001', 'sec:A', 1, 'A'))

    def test_queue(self):
        for name, size in (('A', 60), ('B', 60), ('C', 500), ('D', 10), ('E', 10), ('F', 10)):
            tp.write_pages(self.root, name, tp.numbered(name, [('x', 'x' * size)]))
        (self.root / 'records').mkdir()
        (self.root / 'records/F.done').touch()
        code, result = self.run_main('queue', self.root / 'pages', '--out', self.root / 'queue', '--records', self.root / 'records',
                                     '--max-sources', 2, '--max-chars', 100)
        self.assertEqual(code, 0)
        self.assertEqual([json.loads((self.root / 'queue' / r['file']).read_text()) for r in result['runs']],
                         [['A'], ['B'], ['C'], ['D', 'E']])


if __name__ == '__main__':
    unittest.main()
