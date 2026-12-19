"""Competency question queries of the ontology engineering knowledge base.

The query file tests/ontology-engineering/ontology_creation_competency_queries.sql holds one block for each question
of ontology_creation_competency_expect.json, in the format that `kb/ontology.py cq` reads. The tests run each block
on a shared test fixture from the knowledge base kb/ontology-engineering/ontology.sqlite3, at the as-of date of
kb/ontology-engineering/checks.json, and compare the rows with the answer of the expectation file. The tests use the
inputs of `kb/ontology.py gate`: the questions of level L1 run on the fixture without derived facts (section source of the
gate), the questions of level L2 run on the same fixture after the build steps load-owl2rl and reason of kb/build.py (section
derived of the gate). The knowledge base of the repository stays unchanged."""
import json
import re
import shutil
import sys
from contextlib import closing
from functools import cache
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))
from db_fixture import ModuleFixture  # noqa: E402
import build  # noqa: E402
import ontology  # noqa: E402

FOLDER = ROOT / 'tests' / 'ontology-engineering'
QUERIES = FOLDER / 'ontology_creation_competency_queries.sql'
EXPECT = FOLDER / 'ontology_creation_competency_expect.json'
KB = ROOT / 'kb' / 'ontology-engineering'
DB = KB / 'ontology.sqlite3'


FIXTURE = ModuleFixture()


@cache
def source_results():
    """Capture L1 observations before L2 changes the same fixture, in either test order."""
    unittest.addModuleCleanup(source_results.cache_clear)
    path = FIXTURE.writable(DB)
    shutil.copyfile(KB / 'checks.json', path.with_name('checks.json'))
    build.clear_derived_facts(path)
    expect = json.loads(EXPECT.read_text())
    blocks = read_blocks()
    with closing(ontology.open_db(path, 'read')) as db:
        ontology.use_as_of(db, json.loads(path.with_name('checks.json').read_text())['as_of'])
        results = {result['id']: result for result in ontology.competency(db, QUERIES)}
        terms = {}
        for entry in expect:
            block = blocks[entry['id']]
            named = ontology.named_answers(db, block['sql'], expected_rows(entry), (), block['question'])
            unanchored = ontology.unanchored_terms(db, block['sql'], (), block['question'])
            terms[entry['id']] = (named, unanchored)
    return expect, results, terms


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
    """The queries of level L1 on a shared test fixture from the knowledge base without derived facts (build step clear-derived), as in
    section source of the gate. A failed comparison names a question that the query and the knowledge base do not
    answer."""

    def test_each_query_returns_the_expected_answer(self):
        expect, results, _ = source_results()
        for entry in expect:
            if entry['level'] == 'L2':
                continue
            with self.subTest(question=entry['id']):
                self.assertEqual(results[entry['id']]['rows'], expected_rows(entry))

    def test_each_query_starts_from_the_terms_of_the_question(self):
        expect, _, terms = source_results()
        for entry in expect:
            with self.subTest(question=entry['id']):
                self.assertEqual(terms[entry['id']], ([], []))


class DerivedFactQueryTests(unittest.TestCase):
    """The queries of level L2 on a shared test fixture from the knowledge base, with its checks.json, after the build steps
    load-owl2rl and reason, as in section derived of the gate. The knowledge base of the repository stays
    unchanged."""

    @classmethod
    def setUpClass(cls):
        source_results()
        copy = FIXTURE.writable(DB)
        for step in build.REASONING_STEPS:
            build.run_step(step, copy, None, copy.parent, None)
        cls.db = ontology.open_db(copy, 'read')
        cls.addClassCleanup(cls.db.close)
        ontology.use_as_of(cls.db, json.loads(copy.with_name('checks.json').read_text())['as_of'])
        cls.expect = {entry['id']: entry for entry in json.loads(EXPECT.read_text())}

    def test_each_question_on_derived_facts_returns_the_expected_answer(self):
        results = {result['id']: result for result in ontology.competency(self.db, QUERIES)}
        for question in [key for key, entry in self.expect.items() if entry['level'] == 'L2']:
            with self.subTest(question=question):
                self.assertEqual(results[question]['rows'], expected_rows(self.expect[question]))
                self.assertEqual(results[question]['status'], 'PASS')


if __name__ == '__main__':
    unittest.main()
