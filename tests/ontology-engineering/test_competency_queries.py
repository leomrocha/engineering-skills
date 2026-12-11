"""Competency question queries of the ontology engineering knowledge base.

The query file tests/ontology-engineering/ontology_creation_competency_queries.sql holds one block for each question
of ontology_creation_competency_expect.json, in the format that `kb/ontology.py cq` reads. The tests run each block
on the knowledge base kb/ontology-engineering/ontology.sqlite3, read-only, at the as-of date of
kb/ontology-engineering/checks.json, and compare the rows with the answer of the expectation file. The questions on
derived facts (DERIVED) run on a copy of the knowledge base after the build steps load-owl2rl and reason of
kb/build.py."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
import build  # noqa: E402
import ontology  # noqa: E402

FOLDER = ROOT / 'tests' / 'ontology-engineering'
QUERIES = FOLDER / 'ontology_creation_competency_queries.sql'
EXPECT = FOLDER / 'ontology_creation_competency_expect.json'
KB = ROOT / 'kb' / 'ontology-engineering'
DB = KB / 'ontology.sqlite3'
# Questions on derived facts (section "Derived facts" of ontology_creation_competency_questions.md).
DERIVED = ('CQ-OC-81', 'CQ-OC-82')


def expected_rows(entry):
    """Rows of the answer of an expectation entry: one row for each value of a set, sorted; one row for a number or
    a yes/no answer."""
    if entry['answer_kind'] in ('label_set', 'iri_set'):
        return [[value] for value in sorted(entry['answer'])]
    return [[entry['answer']]]


def read_blocks():
    """Blocks of the query file: ID to the question, the expected rows and the SQL text."""
    blocks, current = {}, None
    for line in QUERIES.read_text().splitlines():
        head = re.match(r'--\s*CQ:\s*(\S+)', line)
        question = re.match(r'--\s*question:\s*(.+)', line)
        expect = re.match(r'--\s*expect:\s*(.+)', line)
        if head:
            current = blocks[head.group(1)] = dict(question=None, expect=None, sql=[])
        elif current is None:
            continue
        elif question:
            current['question'] = question.group(1).strip()
        elif expect:
            current['expect'] = json.loads(expect.group(1))
        else:
            current['sql'].append(line)
    for block in blocks.values():
        block['sql'] = '\n'.join(block['sql']).strip().rstrip(';')
    return blocks


class QueryFileTests(unittest.TestCase):
    """The query file against the expectation file. No database."""

    def test_one_block_for_each_question_with_its_question_and_answer(self):
        expect = json.loads(EXPECT.read_text())
        blocks = read_blocks()
        self.assertEqual(list(blocks), [entry['id'] for entry in expect])
        for entry in expect:
            with self.subTest(question=entry['id']):
                block = blocks[entry['id']]
                self.assertEqual(block['question'], entry['question'])
                self.assertEqual(block['expect'], expected_rows(entry))
                self.assertTrue(block['sql'])


class BuiltDatabaseTests(unittest.TestCase):
    """The queries on the knowledge base of the repository. A failed comparison names a question that the query and
    the knowledge base do not answer."""

    @classmethod
    def setUpClass(cls):
        cls.db = ontology.open_db(DB, 'read')
        ontology.use_as_of(cls.db, json.loads((KB / 'checks.json').read_text())['as_of'])
        cls.expect = json.loads(EXPECT.read_text())

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_each_query_returns_the_expected_answer(self):
        """The questions of DERIVED ask for derived facts. The knowledge base of the repository holds asserted facts
        only, so DerivedFactQueryTests tests these questions on a copy after the reasoning steps."""
        results = {result['id']: result for result in ontology.competency(self.db, QUERIES)}
        for entry in self.expect:
            if entry['id'] in DERIVED:
                continue
            with self.subTest(question=entry['id']):
                self.assertEqual(results[entry['id']]['rows'], expected_rows(entry))

    def test_each_query_starts_from_the_terms_of_the_question(self):
        blocks = read_blocks()
        for entry in self.expect:
            block = blocks[entry['id']]
            with self.subTest(question=entry['id']):
                named = ontology.named_answers(self.db, block['sql'], expected_rows(entry), (), block['question'])
                unanchored = ontology.unanchored_terms(self.db, block['sql'], (), block['question'])
                self.assertEqual((named, unanchored), ([], []))


class DerivedFactQueryTests(unittest.TestCase):
    """The queries of DERIVED on a copy of the knowledge base, with its checks.json, after the build steps
    load-owl2rl and reason. The knowledge base of the repository stays unchanged."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        copy = Path(folder.name) / DB.name
        shutil.copyfile(DB, copy)
        shutil.copyfile(KB / 'checks.json', Path(folder.name) / 'checks.json')
        for step in build.REASONING_STEPS:
            build.run_step(step, copy, None, folder.name, None)
        cls.db = ontology.open_db(copy, 'read')
        cls.addClassCleanup(cls.db.close)
        ontology.use_as_of(cls.db, json.loads((KB / 'checks.json').read_text())['as_of'])
        cls.expect = {entry['id']: entry for entry in json.loads(EXPECT.read_text())}

    def test_each_question_on_derived_facts_returns_the_expected_answer(self):
        results = {result['id']: result for result in ontology.competency(self.db, QUERIES)}
        for question in DERIVED:
            with self.subTest(question=question):
                self.assertEqual(self.expect[question]['level'], 'L2')
                self.assertEqual(results[question]['rows'], expected_rows(self.expect[question]))
                self.assertEqual(results[question]['status'], 'PASS')


if __name__ == '__main__':
    unittest.main()
