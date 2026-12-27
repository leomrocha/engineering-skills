"""Instruction text for languages, lexicons and translations: sub-section "Languages, lexicons and translations" of
skills/knowledge-curation/SKILL.md, the facts agent, the meanings agent and item 7 of the knowledge search skill. The
JSON example of the sub-section loads into a fixture database and passes the lexicon checks of kind sql; the SQL
example of the knowledge search skill runs on the same database."""
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import skillcheck  # noqa: E402
from test_ontology import P3, new_db  # noqa: E402

SKILL = ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md'
AGENTS = ROOT / 'skills' / 'knowledge-curation' / 'agents'
SEARCH_SKILL = ROOT / 'skills' / 'knowledge-search' / 'SKILL.md'
CHECKS = json.loads((ROOT / 'kb' / 'checks.json').read_text(encoding='utf-8'))
LEXICON_SETS = [c['set'] for c in CHECKS['checks'] if c.get('kind') == 'sql' and c.get('group') == 'lexicon']
HEADING = '### Languages, lexicons and translations'
IRIS = ('http://www.w3.org/ns/lemon/ontolex#', 'http://www.w3.org/ns/lemon/lime#',
        'http://www.w3.org/ns/lemon/vartrans#')
LEXICAL_TYPES = ('ontolex:LexicalEntry', 'ontolex:Word', 'ontolex:MultiWordExpression', 'ontolex:Affix',
                 'ontolex:Form', 'ontolex:LexicalSense', 'vartrans:Translation')


def subsection():
    text = SKILL.read_text(encoding='utf-8')
    start = text.index('\n' + HEADING + '\n')
    end = text.index('\n## ', start + 1)
    return text[start:end]


def fenced(text, language):
    blocks = re.findall(r'```' + language + r'\n(.*?)```', text, re.S)
    if len(blocks) != 1:
        raise AssertionError(f'expected 1 block {language}, found {len(blocks)}')
    return blocks[0]


def example_db(with_forms=True):
    """A fixture database with the load file of the sub-section and the records that the example names: the entity,
    its meaning, the lexicon entity and the 2 lexicon facts. with_forms=False drops the list forms of the example."""
    example = json.loads(fenced(subsection(), 'json'))
    passage = example['facts'][0]['passage_id']
    example = json.loads(json.dumps(example).replace(json.dumps(passage), json.dumps(P3)))
    senses = [f['triple'] for f in example['facts'] if f['triple'][1] == 'ontolex:reference']
    entity = senses[0][2]
    lexicon = next(f['triple'][0] for f in example['facts'] if f['triple'][1] == 'lime:entry')
    meaning = example['forms'][0]['meaning_id']
    db = new_db()
    ontology.load(db, dict(
        entities=[dict(entity_id=entity, kind='class'), dict(entity_id=lexicon, kind='individual')],
        meanings=[dict(meaning_id=meaning, entity_id=entity, domain_id='general', authority='domain_passage',
                       definition='A check of a thing under test.', passage_id=P3)]))
    ontology.load(db, dict(namespaces=example['namespaces'], facts=[
        dict(triple=[lexicon, 'rdf:type', 'lime:Lexicon'], object_kind='entity', passage_id=P3),
        dict(triple=[lexicon, 'lime:language', 'en'], object_kind='literal', datatype='xsd:language',
             passage_id=P3)]))
    if not with_forms:
        example = {key: value for key, value in example.items() if key != 'forms'}
    ontology.load(db, example)
    db.commit()
    return db, example, entity, lexicon


class LanguageSubsectionTests(unittest.TestCase):
    def test_heading_stands_once_between_the_steps_and_the_benchmark_with_items_1_to_10(self):
        text = SKILL.read_text(encoding='utf-8')
        self.assertEqual(text.count(HEADING), 1)
        self.assertLess(text.index('### Steps of the build'), text.index(HEADING))
        self.assertLess(text.index(HEADING), text.index('## Measuring a built knowledge base with the benchmark'))
        numbers = [int(m.group(1)) for line in subsection().splitlines() for m in [re.match(r'(\d+)\. \*\*', line)] if m]
        self.assertEqual(numbers, list(range(1, 11)))

    def test_subsection_names_the_terms_the_iris_the_command_and_the_lexicon_lists(self):
        section = subsection()
        self.assertEqual(len(LEXICON_SETS), 13)
        for text in ('lime:Lexicon', 'lime:language', 'lime:entry', 'ontolex:LexicalEntry', 'ontolex:canonicalForm',
                     'ontolex:writtenRep', 'ontolex:LexicalSense', 'ontolex:sense', 'ontolex:reference',
                     'vartrans:translation', 'sql-checks lexicon', 'source.lexicon') + IRIS + tuple(LEXICON_SETS):
            with self.subTest(text=text):
                self.assertIn(text, section)

    def test_json_example_loads_and_passes_the_lexicon_checks(self):
        db, example, entity, lexicon = example_db()
        self.assertEqual(len(example['facts']), 8)
        self.assertEqual(sorted(example), ['facts', 'forms', 'namespaces'])
        result = ontology.gate_sql(db, CHECKS, 'lexicon')
        self.assertEqual(result['status'], 'COMPLETE')
        lexicons = db.execute("SELECT count(*) FROM current_fact WHERE subject=? AND predicate IN "
                              "('rdf:type','lime:language') AND origin='asserted'", (lexicon,)).fetchone()[0]
        self.assertEqual(lexicons, 2)
        nodes = {f['triple'][0] for f in example['facts']
                 if f['triple'][1] == 'rdf:type' and f['triple'][2] in LEXICAL_TYPES}
        self.assertEqual(len(nodes), 3)
        unknown = {row[0] for row in db.execute('SELECT term FROM fact_unknown_term')}
        self.assertEqual(nodes & unknown, set())
        self.assertNotIn(lexicon, unknown)
        self.assertNotIn(entity, unknown)

    def test_json_example_without_forms_fails_the_form_attachment_check(self):
        db, example, _, _ = example_db(with_forms=False)
        form = next(f['triple'][0] for f in example['facts'] if f['triple'][1] == 'ontolex:writtenRep')
        result = ontology.gate_sql(db, CHECKS, 'lexicon')
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertEqual([row[0] for row in result['form_not_attached']['items']], [form])

    def test_sql_example_of_the_search_skill_returns_the_written_form_and_the_entity(self):
        db, example, entity, _ = example_db()
        written = next(f for f in example['facts'] if f['triple'][1] == 'ontolex:writtenRep')
        sql = fenced(SEARCH_SKILL.read_text(encoding='utf-8'), 'sql')
        rows = db.execute(sql).fetchall()
        self.assertEqual(rows, [(written['triple'][2], written['language'], entity)])

    def test_agent_prompts_hold_the_lexicon_command_and_the_exclusions(self):
        facts = (AGENTS / 'facts.md').read_text(encoding='utf-8')
        for text in ('sql-checks lexicon',
                     '- Write no `kb_entity` record and no meaning for a lexical entry, a form or a lexical sense.',
                     '- Write no second entity for a word of another language.',
                     'Initial task difficulty level'):
            with self.subTest(text=text):
                self.assertIn(text, facts)
        numbers = [int(m.group(1)) for line in facts.splitlines() for m in [re.match(r'(\d+)\. \*\*', line)] if m]
        self.assertEqual(numbers, list(range(1, 10)))
        self.assertIn('no second entity', (AGENTS / 'meanings.md').read_text(encoding='utf-8'))

    def test_subsection_names_no_default_language(self):
        tags = re.compile(r'`(?:[a-z]{2,3})(?:-[A-Za-z0-9]+)?`')
        for sentence in re.split(r'(?<=[.!?])\s+|\n', subsection()):
            if 'default' in sentence.lower():
                self.assertIsNone(tags.search(sentence), sentence)

    def test_skillcheck_gives_no_finding_for_the_two_skills(self):
        for path in (SKILL, SEARCH_SKILL):
            with self.subTest(path=path.name):
                self.assertEqual(skillcheck.check_text(path.read_text(encoding='utf-8'), skill_file=path), [])

    def test_text_avoids_the_banned_word_and_untracked_folders(self):
        for path in (SKILL, SEARCH_SKILL, AGENTS / 'facts.md', AGENTS / 'meanings.md', ROOT / 'kb' / 'ONTOLOGY.md'):
            text = path.read_text(encoding='utf-8')
            with self.subTest(path=path.name):
                self.assertNotIn('whether', text.lower())
        section = subsection()
        self.assertNotIn('tmp/', section)
        self.assertNotIn('_local/', section)


if __name__ == '__main__':
    unittest.main()
