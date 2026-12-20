"""Skill text of skills/knowledge-curation/SKILL.md: ontology build in the description, gate and checks.json in
step 11, and the order of build step 1 and the derived-fact step (point 29). The package listing of the agent prompt
files."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md'
AGENTS = ROOT / 'skills' / 'knowledge-curation' / 'agents'
SEARCH_SKILL = ROOT / 'skills' / 'knowledge-search' / 'SKILL.md'
DESCRIPTION = ('description: Acquire approved publisher material, build the ontology layer of a knowledge base '
               'from sources, and test a proposed local knowledge snapshot.')


class KnowledgeCurationSkillTests(unittest.TestCase):
    def setUp(self):
        self.lines = SKILL.read_text(encoding='utf-8').splitlines()

    def test_description_on_line_3_names_the_ontology_build(self):
        self.assertEqual(self.lines[0], '---')
        self.assertEqual(self.lines[1], 'name: knowledge-curation')
        self.assertEqual(self.lines[2], DESCRIPTION)
        self.assertEqual(self.lines[3], '---')

    def test_step_11_names_gate_and_checks_json(self):
        build = self.lines[self.lines.index('## Building an ontology'):]
        steps = [line for line in build if line.startswith('11. **')]
        self.assertEqual(len(steps), 1)
        step = steps[0]
        for text in ('`gate`', '`checks.json`', '`NONSTANDARD`', '`closure`', '`coverage`', '`structure`',
                     '`gate --out DIR` takes its input paths from options',
                     'It takes no option value of a check from the command line', '`source`', '`derived`'):
            self.assertIn(text, step)

    def test_one_section_states_the_order_of_the_two_build_steps(self):
        headings = [i for i, line in enumerate(self.lines)
                    if line.startswith('#') and 'build step 1, then the derived-fact step' in line]
        self.assertEqual(len(headings), 1)
        start = headings[0]
        end = next(i for i in range(start + 1, len(self.lines)) if self.lines[i].startswith('#'))
        section = '\n'.join(self.lines[start:end])
        self.assertLess(section.index('Build step 1 loads and validates source facts only'),
                        section.index('derived-fact step starts only after build step 1 ends'))
        for text in ('It runs no `reason` command', '`reason --as-of DATE`', '`checks.json`',
                     'corrects asserted records in its own run', 'No step starts again'):
            self.assertIn(text, section)
        # The numbered steps of the build keep their own heading and their numbers 1 to 16.
        rest = self.lines[end:]
        self.assertEqual(rest[0], '### Steps of the build')
        numbers = [int(m.group(1)) for line in rest for m in [re.match(r'(\d+)\. \*\*', line)] if m]
        self.assertEqual(numbers[:16], list(range(1, 17)))

    def test_checks_step_has_one_fix_round(self):
        # SKILL.md and the prompt of step checks state one run per step and one fix round, with no repeat until the
        # checks pass. Each open_work entry of a structure item names the passages read.
        skill = SKILL.read_text(encoding='utf-8')
        checks = (AGENTS / 'checks.md').read_text(encoding='utf-8')
        for text in (skill, checks):
            self.assertNotIn('5 fix rounds', text)
            self.assertNotIn('repeats until its checks pass', text)
        self.assertIn('Build step 1 runs each agent step one time', skill)
        self.assertIn('Step `checks` has one fix round', skill)
        self.assertIn('Run steps 3 to 9 one time', skill)
        self.assertIn('The step has one fix round', checks)
        self.assertIn('Run no second fix round', checks)
        self.assertIn('`fix_rounds` (`1`)', checks)
        self.assertIn('"fix_rounds": 1,', checks)
        self.assertIn('The key `passages` of a structure item holds a list with at least one passage ID', checks)

    def test_edition_review_checks_media_sources_and_limits(self):
        text = SKILL.read_text().split('**New editions.**')[1].splitlines()[0]
        for field in ('media-source-statement', 'media-source-passage', 'old_passages',
                      'affected.media_reference', 'page.snapshot', 'unavailable'):
            self.assertIn(field, text)

    def test_skill_text_avoids_the_banned_word(self):
        self.assertNotIn('whether', SKILL.read_text(encoding='utf-8').lower())

    def test_package_lists_every_file_of_the_agents_folder(self):
        # The test passes when the folder skills/knowledge-curation/agents/ does not exist.
        files = set(json.loads((ROOT / 'engineering-package.json').read_text(encoding='utf-8'))['files'])
        present = sorted(path.relative_to(ROOT).as_posix() for path in AGENTS.rglob('*') if path.is_file())
        self.assertEqual([path for path in present if path not in files], [])

    def test_tested_prompts_of_the_decision_review_and_the_competency_query_writer(self):
        # Plan item "Keeping the working prompts and testing the new prompts": the PDF and recovery prompts stay,
        # SKILL.md names the 2 tested prompt files, each kb/ontology.py command of the 2 prompts gives --db DB, the
        # 2 prompts name no untracked folder, and kb/ontology.py `competency` reads the block of cq-writer.md.
        for name in ('pdf.md', 'pdf-recovery.md', 'decision-review.md', 'cq-writer.md'):
            self.assertTrue((AGENTS / name).is_file(), name)
        skill = SKILL.read_text(encoding='utf-8')
        for name in ('decision-review.md', 'cq-writer.md'):
            self.assertIn(f'`skills/knowledge-curation/agents/{name}`', skill)
            text = (AGENTS / name).read_text(encoding='utf-8')
            commands = [line for line in text.splitlines() if 'uv run' in line and 'kb/ontology.py' in line]
            self.assertTrue(commands, name)
            for line in commands:
                self.assertIn('--db DB ', line)
            self.assertNotIn('_local/', text)
            self.assertNotIn('tmp/', text)
        writer = (AGENTS / 'cq-writer.md').read_text(encoding='utf-8')
        section = writer.split('## Output file', 1)[1].split('```')[1]
        self.assertEqual(len([line for line in section.splitlines() if line.startswith('--')]), 3)
        # The template block, filled with fixture values, goes through kb/ontology.py `competency` on a fixture
        # database. A block without a parsed question line gets a note; a block without a parsed expectation gets
        # no status.
        filled = (section.replace('ID', 'CQ-FIXTURE-01').replace('QUESTION TEXT', 'Which fixture number is one?')
                  .replace('EXPECT AS ONE LINE OF JSON', '[[1]]').replace('SQL QUERY', 'SELECT 1'))
        sys.path.insert(0, str(ROOT / 'kb'))
        import ontology
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cq.sql'
            path.write_text(filled.lstrip('\n'), encoding='utf-8')
            db = ontology.open_db(Path(tmp) / 'fixture.sqlite3', 'init')
            try:
                results = ontology.competency(db, path)
            finally:
                db.close()
        self.assertEqual([(r['id'], r.get('status'), 'note' in r) for r in results],
                         [('CQ-FIXTURE-01', 'PASS', False)])

    def test_item_schema_file_equals_the_output_of_its_generator(self):
        import sys
        sys.path.insert(0, str(ROOT / 'kb'))
        import docling_schemas
        stored = json.loads((AGENTS / docling_schemas.ITEMS_FILE).read_text(encoding='utf-8'))
        self.assertEqual(stored, docling_schemas.items_schema())

    def test_selection_section_names_the_official_database_of_each_kb(self):
        # Each skill selects the consolidated file and leaves the old file unreferenced.
        for path in (SKILL, SEARCH_SKILL):
            section = section_text(path, '## Select the knowledge base of a question')
            self.assertIn('`kb/engineering/engineering.sqlite3`', section, path)
            self.assertIn('`kb/ontology-engineering/ontology.sqlite3`', section, path)
            self.assertNotIn('kb/engineering/ontology.sqlite3', section, path)
            self.assertIn('Database of the resource schema', section, path)
        section = section_text(SKILL, '## Select the knowledge base of a question')
        self.assertIn('kb.json', section)
        self.assertNotIn('kb/resources.py evaluate', section)

    def test_build_text_holds_no_rule_of_the_resource_seal(self):
        text = SKILL.read_text(encoding='utf-8')
        start = text.index('\n## Building an ontology\n')
        end = text.index('\n## Measuring a built knowledge base with the benchmark\n')
        build = text[start:end]
        for word in ('--source-seed', 'shipped database', 'sealed'):
            self.assertNotIn(word, build)

    def test_agent_prompts_name_no_database_of_one_kb(self):
        for path in AGENTS.glob('*.md'):
            self.assertNotIn('engineering.sqlite3', path.read_text(encoding='utf-8'), path.name)
        for name in ('benchmark-builder.md', 'checks.md', 'cq-writer.md', 'decision-review.md', 'facts.md',
                     'meanings.md', 'terms.md'):
            self.assertIn('Open no database except', (AGENTS / name).read_text(encoding='utf-8'), name)

    def test_build_database_holds_no_table_of_the_resource_seal(self):
        sys.path.insert(0, str(ROOT / 'kb'))
        import ontology
        with tempfile.TemporaryDirectory() as tmp:
            db = ontology.open_db(Path(tmp) / 'build.sqlite3', 'init')
            try:
                names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            finally:
                db.close()
        self.assertTrue(names)
        self.assertNotIn('snapshot_export_seal', names)

    def test_skillcheck_gives_no_finding_for_the_two_skills(self):
        sys.path.insert(0, str(ROOT / 'kb'))
        import skillcheck
        for path in (SKILL, SEARCH_SKILL):
            self.assertEqual(skillcheck.check_text(path.read_text(encoding='utf-8')), [], path)

    def test_skill_files_name_no_old_database(self):
        # Change item of the readers of the old engineering database: no skill file names the file
        # engineering.sqlite3. A command of the resource schema takes the database through $RESOURCE_DB, and each
        # file with such a command defines RESOURCE_DB.
        paths = sorted((ROOT / 'skills').glob('*/SKILL.md')) + sorted((ROOT / 'skills').glob('*/references/*.md'))
        self.assertTrue(paths)
        users = 0
        for path in paths:
            text = path.read_text(encoding='utf-8')
            name = path.relative_to(ROOT).as_posix()
            with self.subTest(file=name):
                self.assertNotIn('kb/engineering/ontology.sqlite3', text)
                self.assertNotIn('RUNTIME_PATH', text)
                if '"$RESOURCE_DB"' in text:
                    users += 1
                    self.assertRegex(text, r'`?RESOURCE_DB`?(:| is) the path of a database of the resource schema')
        self.assertGreater(users, 0)


def section_text(path, heading):
    """The text of the section of PATH from the line HEADING to the next heading of level 2."""
    text = path.read_text(encoding='utf-8')
    start = text.index('\n' + heading + '\n') + 1
    end = text.find('\n## ', start + len(heading))
    return text[start:] if end < 0 else text[start:end]


if __name__ == '__main__':
    unittest.main()
