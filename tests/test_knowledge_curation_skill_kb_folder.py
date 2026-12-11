"""Section "Creating a knowledge base" of skills/knowledge-curation/SKILL.md: the 10 items, the 3 JSON examples with
the readers of the code, a local file as a source, the licence sentence, the licence condition of the section
"Observe an existing source in place", and the file list of kb/ONTOLOGY.md. Fixtures lie in a tempfile folder."""
import json
from pathlib import Path
import re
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
import extract  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
import skillcheck  # noqa: E402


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

    def test_section_stands_before_the_build_section_with_10_items(self):
        lines = self.text.splitlines()
        self.assertEqual(lines.count(HEADING), 1)
        self.assertLess(lines.index(HEADING), lines.index('## Building an ontology'))
        numbers = [int(m.group(1)) for line in section(self.text, HEADING)
                   for m in [re.match(r'(\d+)\. \*\*', line)] if m]
        self.assertEqual(numbers, list(range(1, 11)))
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
        self.assertEqual(skillcheck.check_text(self.text), [])


if __name__ == '__main__':
    unittest.main()
