"""Check the text, the registration and the method records of the software engineering skill."""
import json
import re
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import old_schema  # noqa: E402

SKILL = ROOT / 'skills/software-engineering/SKILL.md'
PARTS = ('Trigger', 'Inputs', 'Dependencies', 'Outputs', 'Check', 'Failure behavior')


def numbered_titles(text):
    return re.findall(r'^\d+\. \*\*(.+?)\*\*$', text, re.M)


class SoftwareEngineeringSkillTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding='utf-8')
        self.manifest = json.loads((ROOT / 'engineering-package.json').read_text())

    def test_front_matter_names_the_skill(self):
        head = self.text.split('---')[1]
        self.assertIn('\nname: software-engineering\n', head)
        self.assertRegex(head, r'\ndescription: \S')

    def test_contract_has_the_six_parts_in_order(self):
        contract = self.text.split('## Contract of this skill', 1)[1].split('\n## ', 1)[0]
        self.assertEqual(tuple(numbered_titles(contract)), PARTS)
        for part in PARTS:
            body = contract.split(f'**{part}**', 1)[1].split('\n\n\n', 1)[0].strip()
            self.assertTrue(body, part)

    def test_procedures_and_evidence_sections(self):
        specialties = self.text.split('## Method selection for each specialty', 1)[1].split('\n## ', 1)[0]
        self.assertEqual(numbered_titles(specialties), [
            'Requirements', 'Architecture and interfaces', 'Implementation and code change',
            'Verification', 'Configuration and maintenance'])
        self.assertIn('"absent method"', specialties)
        self.assertIn('"unresolved"', specialties)
        review = self.text.split('## Code change review', 1)[1].split('\n## ', 1)[0]
        self.assertIn('references/change-impact.md', review)
        impact = (SKILL.parent.parent / 'engineering-discussion/references/change-impact.md').read_text()
        for command in ('project-inventory', 'project-impact', 'project-graph-trace'):
            self.assertIn(command, review)
            self.assertIn(command, impact)
        for step in ('--direction forward', '--direction reverse', '--candidates', 'active assignments',
                     'independent source search', 'stale'):
            self.assertIn(step, review)
        self.assertIn('"possible dependent"', review)
        self.assertIn('R-SW-MAINTENANCE-IMPACT', review)
        evidence = self.text.split('## Kinds of evidence about code', 1)[1]
        self.assertIn('A name match alone supports no claim of a dependency.', evidence)

    def test_text_rules(self):
        lowered = self.text.lower()
        for word in ('whether', 'consequence'):
            self.assertNotIn(word, lowered)
        for line in self.text.splitlines():
            if line.startswith('#') or re.match(r'^\s*(\d+\.|[-*+]) ', line):
                title = re.sub(r'^\s*(#+|\d+\.|[-*+]) (\*\*)?', '', line)
                self.assertFalse(re.match(r'(The|\d+)\b', title), line)

    def test_manifest_component_and_file(self):
        component = [c for c in self.manifest['components'] if c['id'] == 'software-engineering']
        self.assertEqual(component, [{
            'id': 'software-engineering', 'name': 'Software engineering', 'kind': 'skill',
            'owner': 'engineering-skills', 'path': 'skills/software-engineering/SKILL.md'}])
        self.assertIn('skills/software-engineering/SKILL.md', self.manifest['files'])
        self.assertIn('tests/test_software_engineering_skill.py', self.manifest['files'])

    def test_profile_and_skill_lists_link_the_skill(self):
        profile = (ROOT / 'profiles/disciplines.md').read_text(encoding='utf-8').split('## 8. Software engineer', 1)[1]
        self.assertIn('load [Software engineering](../skills/software-engineering/SKILL.md)', profile)
        self.assertIn('[Software engineering](skills/software-engineering/SKILL.md)', (ROOT / 'README.md').read_text())
        self.assertIn('skills/software-engineering/SKILL.md)', (ROOT / 'docs/index.md').read_text())
        for target in re.findall(r'\]\(([^)#]+)', self.text):
            if not target.startswith('http'):
                self.assertTrue((SKILL.parent / target).resolve().is_file(), target)

    @old_schema.needs_old_schema
    def test_each_resource_id_exists_in_the_engineering_alias(self):
        cited = re.findall(r'`(R-[A-Z0-9-]+)`, revision (\d+)', self.text)
        named = set(re.findall(r'\bR-[A-Z0-9][A-Z0-9-]*[A-Z0-9]\b', self.text))
        self.assertTrue(cited)
        self.assertEqual(named, {resource_id for resource_id, _ in cited})
        with closing(sqlite3.connect(old_schema.OLD_SCHEMA_DB.as_uri() + '?mode=ro', uri=True)) as db:
            for resource_id, revision in cited:
                revisions = {row[0] for row in db.execute(
                    'SELECT revision FROM resource_revision WHERE resource_id=?', (resource_id,))}
                self.assertIn(int(revision), revisions, (resource_id, revision))


if __name__ == '__main__':
    unittest.main()
