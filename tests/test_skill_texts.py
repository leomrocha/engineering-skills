"""Check the texts that a user or an agent reads in the skills, the profiles and the templates."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "skills/knowledge-curation/agents"
FORBIDDEN = re.compile(r"\byours?\b|\bprovisional(?:ly)?\b", re.I)
# A quotation of a source or of a user keeps its words.
QUOTATION = re.compile(r"“[^”\n]*”|(?<!\w)\"[^\"\n]*\"(?!\w)")
STEP_PROMPTS = ("terms.md", "checks.md", "facts.md", "link.md", "meanings.md", "recovery.md", "cq-writer.md",
                "decision-review.md", "benchmark-builder.md")


def forbidden(text, code=False):
    """The lines with a forbidden word. In prose, a quotation can hold it."""
    return [(number, line) for number, line in enumerate(text.splitlines(), 1)
            if FORBIDDEN.search(line if code else QUOTATION.sub("", line))]


class SkillTextTests(unittest.TestCase):
    def setUp(self):
        self.files = json.loads((ROOT / "engineering-package.json").read_text(encoding="utf-8"))["files"]

    def test_no_text_holds_a_forbidden_word(self):
        paths = [path for folder in ("skills", "profiles") for path in sorted((ROOT / folder).rglob("*"))
                 if path.suffix in (".md", ".py", ".yaml", ".json") and "__pycache__" not in path.parts]
        paths += [ROOT / "docs/controlled-language.md", ROOT / "kb/skillcheck.py"]
        self.assertGreater(len(paths), 40)
        found = [f"{path.relative_to(ROOT)}:{number}: {line[:160]}" for path in paths
                 for number, line in forbidden(path.read_text(encoding="utf-8"), path.suffix != ".md")]
        self.assertEqual(found, [])

    def test_the_check_finds_both_words_and_leaves_a_quotation(self):
        for line in ("Name your model.", "The result is PROVISIONAL.", "A choice of yours.", "status: Provisional"):
            self.assertEqual(forbidden("Text.\n" + line), [(2, line)])
        self.assertEqual(forbidden('The guide says “check your units”.\nThe title is "Creating Your First Ontology".'), [])
        self.assertTrue(forbidden('print("your file")', code=True))

    def test_no_page_links_to_a_file_outside_the_package(self):
        pages = [name for name in self.files if name.startswith(("skills/", "profiles/")) and name.endswith(".md")]
        self.assertIn("profiles/specialists.md", pages)
        for name in pages:
            page = ROOT / name
            for target in re.findall(r"\]\(([^)#\s]+)", page.read_text(encoding="utf-8")):
                if not re.match(r"[a-z]+:", target):
                    with self.subTest(page=name, target=target):
                        self.assertTrue((page.parent / target).resolve().is_relative_to(ROOT))

    def test_profiles_name_the_external_repository_and_the_reply_when_it_is_absent(self):
        for name in ("specialists.md", "README.md"):
            text = (ROOT / "profiles" / name).read_text(encoding="utf-8")
            self.assertIn("`3dmodeling/", text)
            self.assertIn("This package does not hold these files. When the repository is absent, name the missing "
                          "procedure in the reply", text)

    def test_skill_commands_use_the_folder_of_the_active_skill(self):
        for name in ("engineering-format", "feature-tolerances", "verified-improvement"):
            text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn(".agents/skills", text)
            self.assertIn("Set `SKILL_DIR` to the directory containing the active `SKILL.md`", text)

    def test_step_prompts_define_the_start_of_each_command(self):
        for name in STEP_PROMPTS:
            with self.subTest(prompt=name):
                text = (AGENTS / name).read_text(encoding="utf-8")
                self.assertNotIn("uv run python -B kb/", text)
                self.assertNotIn("sys.path.insert(0, 'kb')", text)
                self.assertIn("`RUN` is ", text)
                self.assertIn('uv run python -B "PROJECT/.engineering-skills/run.py"', text)
                self.assertRegex(text, r"RUN kb/(?:ontology|passages)\.py ")
        skill = (ROOT / "skills/knowledge-curation/SKILL.md").read_text(encoding="utf-8")
        for field in ("`command` is the start of each command", "`runtime` is the package folder"):
            self.assertIn(field, skill)

    def test_each_diagnosis_path_names_the_consultation_of_the_rules(self):
        search = (ROOT / "skills/knowledge-search/SKILL.md").read_text(encoding="utf-8")
        for name in ("answer_goal", "consult_case", "kb/consult.py", "`questions`", "`withdrawn`"):
            self.assertIn(name, search)
        for name in ("engineering-discussion", "software-engineering"):
            text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("`consult_case`", text)
            self.assertIn("(../knowledge-search/SKILL.md#query-the-ontology-layer-and-explain-a-derived-fact)", text)


if __name__ == "__main__":
    unittest.main()
