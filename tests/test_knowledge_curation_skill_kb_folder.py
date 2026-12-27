"""Section "Creating a knowledge base" of skills/knowledge-curation/SKILL.md: the 11 items, the 3 JSON examples with
the readers of the code, a local file as a source, the licence sentence, the licence condition of the section
"Observe an existing source in place", and the file list of kb/ONTOLOGY.md. Section "Build inputs", item 1: the
suffixes and classes of kb/extract.py, the rule that Docling reads no structured source and the row locator of a
database source. Section "Building an ontology",
item 1: the options --extractions and --rerun. Fixtures lie in a tempfile folder."""
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md'
ONTOLOGY_TEXT = ROOT / 'kb' / 'ONTOLOGY.md'
HEADING = '## Creating a knowledge base'
LICENCE_SENTENCE = ('No step of the acquisition, of the build or of the improvement loop takes a decision from a '
                    'licence')
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
import skillcheck  # noqa: E402

# Rule of the scope of Docling: the skill, kb/EXTRACT.md, kb/ONTOLOGY.md and the module text of kb/extract.py and
# kb/build.py state it.
DOCLING_RULE = 'Docling reads text documents, image documents and PDF files only.'
STRUCTURED_RULE = ('A structured source gets no Docling representation: RDF, CSV, TSV, XML, JSON, XLS, XLSX, other '
                   'spreadsheets, Parquet and SQLite files.')


def section(text, heading):
    """The lines from the heading to the next heading of level 2, without the heading."""
    lines = text.splitlines()
    start = lines.index(heading)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
    return lines[start + 1:end]


def items(text):
    """The numbered items of the section "Creating a knowledge base": {number: line}."""
    return {int(m.group(1)): line for line in section(text, HEADING) for m in [re.match(r'(\d+)\. \*\*', line)] if m}


def example(item):
    """The first span in backticks of the item that starts with '{', parsed as JSON."""
    return json.loads(next(span for span in re.findall(r'`([^`\n]+)`', item) if span.startswith('{')))


class CreatingKnowledgeBaseSectionTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding='utf-8')
        self.items = items(self.text)

    def test_section_stands_before_the_build_section_with_11_items(self):
        lines = self.text.splitlines()
        self.assertEqual(lines.count(HEADING), 1)
        self.assertLess(lines.index(HEADING), lines.index('## Building an ontology'))
        numbers = [int(m.group(1)) for line in section(self.text, HEADING)
                   for m in [re.match(r'(\d+)\. \*\*', line)] if m]
        self.assertEqual(numbers, list(range(1, 12)))
        joined = '\n'.join(self.items.values())
        for text in ('kb.json', 'checks.json', 'sources.jsonl', 'kb/acquire.py', 'domains.json', '--licence',
                     'local file: ', 'Building an ontology'):
            self.assertIn(text, joined)

    def test_json_examples_pass_through_the_readers_of_the_code(self):
        kb_json, checks_json, domains_json = (example(self.items[number]) for number in (2, 4, 8))
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            db_path = folder / 'ontology.sqlite3'
            (folder / 'kb.json').write_text(json.dumps(kb_json), encoding='utf-8')
            (folder / 'checks.json').write_text(json.dumps(checks_json), encoding='utf-8')
            domain, label = load_sources.kb_domain(db_path)
            self.assertEqual((domain, label), (kb_json['domain'], kb_json['domain_label']))
            self.assertIsInstance(extract.kb_extractions(folder), Path)
            self.assertEqual(passages.checks_as_of(passages.kb_checks(db_path)), checks_json['as_of'])
            db = ontology.open_db(db_path, 'init')
            try:
                with db:
                    load_sources.seed(db, [], domain, label)
                ontology.load(db, domains_json)
                rows = db.execute('SELECT domain_id,parent_domain_id FROM kb_domain WHERE domain_id<>? ORDER BY 1',
                                  (domain,)).fetchall()
                self.assertEqual(rows, sorted((d['domain_id'], d['parent_domain_id'])
                                              for d in domains_json['domains']))
                self.assertTrue(all(parent == domain for _, parent in rows))
                count = db.execute('SELECT count(*) FROM kb_domain').fetchone()[0]
                ontology.load(db, domains_json)
                self.assertEqual(db.execute('SELECT count(*) FROM kb_domain').fetchone()[0], count)
            finally:
                db.close()

    def test_sub_domain_item_names_each_run_that_reaches_step_seed_again(self):
        domain, label = 'fixture', 'Fixture'
        domains_json = {'domains': [{'domain_id': 'fixture.part', 'label': 'Part', 'parent_domain_id': domain}]}
        with tempfile.TemporaryDirectory() as folder:
            db = ontology.open_db(Path(folder) / 'ontology.sqlite3', 'init')
            try:
                with db:
                    load_sources.seed(db, [], domain, label)
                ontology.load(db, domains_json)
                try:
                    with db:
                        load_sources.seed(db, [], domain, label)
                    stops = False
                except ValueError:
                    stops = True
            finally:
                db.close()
        item = self.items[8]
        for text in ('`--rerun init`', '`--rerun extract`', '`--rerun plan`', '`--rerun seed`', 'new `--out` folder'):
            self.assertEqual(text in item, stops, text)

    def test_local_file_enters_the_source_list_without_a_download(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'fixture.txt'
            source.write_text('fixture text\n', encoding='utf-8')
            source_list = folder / 'sources.jsonl'
            first = acquire.fetch('local file: fixture', source, source_list, 'fixture', licence='not stated')
            second = acquire.fetch('local file: fixture', source, source_list, 'fixture', licence='other text')
        for result in (first, second):
            self.assertFalse(result['downloaded'])
            self.assertRegex(result['entry']['sha256'], r'^[0-9a-f]{64}$')
            self.assertNotIn('status', result['entry'])
        self.assertEqual(first['entry']['sha256'], second['entry']['sha256'])
        self.assertEqual(first['entry']['path'], second['entry']['path'])

    def test_licence_item_holds_the_sentence_of_the_owner_rule(self):
        self.assertIn(LICENCE_SENTENCE, self.items[7])

    def test_observe_section_checks_the_evidence_for_disclosure_and_distribution_only(self):
        observe = '\n'.join(section(self.text, '## Observe an existing source in place'))
        sentences = re.split(r'(?<=[.!?])\s+', observe)
        self.assertTrue(any('check the evidence' in sentence for sentence in sentences))
        for sentence in sentences:
            if 'check the evidence' in sentence:
                self.assertNotIn('extracting, indexing', sentence)

    def test_ontology_text_lists_the_files_of_the_kb_folder(self):
        folders = '\n'.join(section(ONTOLOGY_TEXT.read_text(encoding='utf-8'), '## Folders of a knowledge base'))
        for name in ('kb.json', 'checks.json', 'sources.jsonl', 'domains.json'):
            self.assertIn(name, folders)

    def test_skillcheck_gives_no_finding_for_the_curation_skill(self):
        self.assertEqual(skillcheck.check_text(self.text, skill_file=SKILL), [])



def build_inputs_item(text, number):
    """The line of item number of the subsection "### Build inputs"."""
    lines = text.splitlines()
    start = lines.index('### Build inputs')
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith('#'))
    return next(line for line in lines[start + 1:end] if line.startswith(f'{number}. **'))


def build_item(text, number):
    """The line of item number of the section "## Building an ontology"."""
    return next(line for line in section(text, '## Building an ontology') if line.startswith(f'{number}. **'))


class SourceClassAndSourceAdditionTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding='utf-8')
        self.source_item = build_inputs_item(self.text, 1)

    def test_suffix_classes_of_the_source_item_equal_the_classes_of_the_code(self):
        pairs = ([(suffix, 'docling') for suffix in extract.DOCLING_SUFFIXES]
                 + [(suffix, 'structured') for suffix in extract.STRUCTURED]
                 + [(suffix, 'structured') for suffix in extract.DATABASE_SUFFIXES]
                 + [(suffix, 'structured') for suffix in extract.TABLE_SUFFIXES])
        for suffix, kind in pairs:
            self.assertEqual(extract.entry_class(Path('x' + suffix)), kind, suffix)
            self.assertIn(f'`{suffix}`', self.source_item)
        stated = {}
        for kind, names in re.findall(r'Class `(\w+)`, suffix(?:es)? ([^:]+):', self.source_item):
            for suffix in re.findall(r'`(\.[\w]+)`', names):
                self.assertNotIn(suffix, stated, suffix)
                stated[suffix] = kind
        self.assertEqual(stated, dict(pairs))
        self.assertEqual(extract.entry_class(Path('x.java')), 'unsupported')
        self.assertIn('Class `unsupported`: each other suffix.', self.source_item)

    def test_database_source_gives_the_row_locator_of_the_source_item(self):
        self.assertIn('`TABLE {"KEY":VALUE}`', self.source_item)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            database = folder / 'fixture.sqlite3'
            connection = sqlite3.connect(database)
            try:
                connection.executescript(
                    'CREATE TABLE zorbel (zorbel_nr INTEGER PRIMARY KEY, quab TEXT);'
                    "INSERT INTO zorbel VALUES (7, 'first'), (8, 'second');"
                    'CREATE TABLE flonk (glim TEXT);'
                    "INSERT INTO flonk VALUES ('only');"
                    'CREATE TABLE plimb (snar TEXT PRIMARY KEY, quab TEXT);'
                    "INSERT INTO plimb VALUES (NULL, 'empty key');")
                connection.commit()
            finally:
                connection.close()
            source_list = folder / 'sources.jsonl'
            result = acquire.fetch('local file: fixture', database, source_list, 'fixture')
            self.assertFalse(result['downloaded'])
            manifest = extract.main(source_list, folder / 'out')
            entry = manifest['files'][0]
            self.assertEqual((entry['class'], entry['docling']), ('structured', None))
            locators = [line['locator'] for line in extract.read_row_file(folder / 'out' / entry['rows'])]
            self.assertFalse(any((folder / 'out' / 'docling').iterdir()))
        row = 'zorbel ' + json.dumps({'zorbel_nr': 7}, separators=(',', ':'))
        self.assertIn(row, locators)
        self.assertIn('flonk ' + json.dumps({'rowid': 1}, separators=(',', ':')), locators)
        self.assertIn('plimb ' + json.dumps({'snar': None, 'rowid': 1}, separators=(',', ':')), locators)
        self.assertIn('the key of that table also takes the first free row number name', self.source_item)
        self.assertIn('plimb', entry['database_gaps']['tables_with_null_key'])
        for key in entry['database_gaps']:
            self.assertIn(f'`{key}`', self.source_item)
        self.assertIn('`rows/ID.jsonl`', self.source_item)
        self.assertNotIn('`(database)`', self.source_item)

    def test_rule_of_the_docling_scope_stands_in_the_skill_the_texts_and_the_code(self):
        self.assertIn(DOCLING_RULE, self.source_item)
        self.assertIn(STRUCTURED_RULE, self.source_item)
        for path in (ROOT / 'kb' / 'EXTRACT.md', ONTOLOGY_TEXT, ROOT / 'kb' / 'CODE-RECORD.md'):
            self.assertIn(DOCLING_RULE, path.read_text(encoding='utf-8'), path.name)
        for module in (extract, build):
            self.assertIn('Docling reads text documents, image documents and PDF files only',
                          ' '.join(module.__doc__.split()), module.__name__)
        self.assertIn(DOCLING_RULE, ' '.join(extract.entry_class.__doc__.split()) + ' ' +
                      ' '.join((ROOT / 'kb' / 'extract.py').read_text(encoding='utf-8').split()))
        for suffix in extract.DATABASE_SUFFIXES + extract.TABLE_SUFFIXES:
            self.assertEqual(extract.entry_class(Path('x' + suffix)), 'structured', suffix)
            self.assertNotIn(suffix, extract.DOCLING_SUFFIXES)

    def test_build_command_names_the_options_extractions_and_rerun(self):
        command = build_item(self.text, 1)
        for option in ('[--extractions DIR]', '[--rerun STEP]'):
            self.assertIn(option, command)
        build_source = (ROOT / 'kb' / 'build.py').read_text(encoding='utf-8')
        for option in ("'--extractions'", "'--rerun'"):
            self.assertIn(option, build_source)
        addition = next(line for line in section(self.text, '## Building an ontology')
                        if line.startswith('Addition of a source to a built knowledge base'))
        self.assertIn('`--rerun extract`', addition)
        self.assertIn('Step `extract` is the first step that reads the source list.', addition)
        with tempfile.TemporaryDirectory() as folder:
            order = build.FIRST_STEPS + list(build.AGENT_STEPS) + build.REASONING_STEPS + [build.GATE_STEP]
            state = {'finished': list(order)}
            entry = build.rerun_from(folder, state, 'extract')
        self.assertEqual(entry['steps'][0], 'extract')
        self.assertIn('load', entry['steps'])
        self.assertNotIn('init', entry['steps'])
        self.assertEqual(state['finished'], ['init'])
        self.assertEqual(skillcheck.check_text(self.text, skill_file=SKILL), [])

    def test_ontology_text_names_the_class_and_the_file_of_a_database_source(self):
        build_text = '\n'.join(section(ONTOLOGY_TEXT.read_text(encoding='utf-8'), '## Build from a source list'))
        for suffix in extract.DATABASE_SUFFIXES:
            self.assertIn(f'`{suffix}`', build_text)
        self.assertIn('database source of the class `structured`', build_text)
        self.assertIn('`rows/<id>.jsonl`', build_text)
        self.assertIn(DOCLING_RULE, build_text)


if __name__ == '__main__':
    unittest.main()
