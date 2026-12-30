"""The check of the programs of the computer and their search. No test runs a program of the computer."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import operations, programs  # noqa: E402
from harness.state import PassageMatch  # noqa: E402

MACOS = """cmp(1)                   - compare two files
comm(1)                  - select or reject lines common to two files
jq(1)                    - Command-line JSON processor
json_pp(1)               - JSON::PP command utility
grep(1), egrep(1), fgrep(1) - file pattern searcher
patch(1)                 - apply a diff file to an original
sort(1)                  - sort or merge records (lines) of text and binary files
wc(1)                    - word, line, character, and byte count
ca(1ssl)                 - sample minimal CA application
printf(3)                - formatted output conversion
"""
LINUX = """cmp (1)              - compare two files byte by byte
grep (1)             - print lines that match patterns
lsblk (8)            - list block devices
printf (3)           - formatted output conversion
"""
MAN_PROGRAMS = {"cmp", "comm", "jq", "json_pp", "grep", "egrep", "patch", "sort", "wc", "man", "lsblk", "ca"}
QUESTIONS = {
    "edit text in several files": "git-apply", "read a JSON file": "jq", "compare two files": "diff",
    "search text in files": "rg", "replace a short text inside one line": "sed", "extract the text of a PDF file": "pdftotext",
    "count the pages of a PDF file": "pdfinfo", "read the text of a scanned image": "tesseract",
    "which process listens on a port": "lsof", "show the history of a file": "git",
    "run a Python script with its dependencies": "uv", "count the lines of a file": "wc",
}
ABSENT = {"gh", "ast-grep", "jscpd"}


def computer(text=MACOS, absent=ABSENT, form="BSD", man=True):
    """Return `which` and `run` of an invented computer."""
    present = {row["program"] for row in programs.recommended().values()} | MAN_PROGRAMS
    present -= set(absent) | (set() if man else {"man"})

    def which(name):
        return f"/bin/{name}" if name in present else None

    def run(*command):
        return text if command[:2] == ("man", "-k") else f"{Path(command[0]).name} ({form}) 1.2\n"

    return dict(which=which, run=run)


class CheckTests(unittest.TestCase):
    def test_the_index_of_macos_and_of_linux(self):
        self.assertEqual(set(programs.man_pages(MACOS)), {"cmp", "comm", "jq", "json_pp", "grep", "egrep", "fgrep", "patch", "sort", "wc"})
        self.assertEqual(programs.man_pages(LINUX), {"cmp": "compare two files byte by byte", "grep": "print lines that match patterns",
                                                     "lsblk": "list block devices"})
        found = programs.scan(name="debian", **computer(LINUX, form="GNU coreutils"))["programs"]
        self.assertEqual(found["lsblk"]["example"], "man lsblk")

    def test_each_form_of_an_example(self):
        for form, example in (("BSD", "sed -i '' 's/OLD/NEW/' FILE"), ("GNU sed", "sed -i 's/OLD/NEW/' FILE")):
            self.assertEqual(programs.scan(name="macos", **computer(form=form))["programs"]["sed"]["example"], example)

    def test_an_absent_program_has_its_installation_command(self):
        result = programs.scan(name="debian", **computer(absent={"rg"}))
        self.assertNotIn("rg", result["programs"])
        self.assertEqual(result["absent"]["rg"]["install"], "sudo apt install ripgrep")
        self.assertIn("no installation command", programs.scan(name="fedora", **computer(absent={"rg"}))["absent"]["rg"]["install"])

    def test_a_computer_without_man_has_the_programs_of_the_table(self):
        result = programs.scan(name="macos", **computer(man=False))
        self.assertEqual(set(result["programs"]), set(programs.recommended()) - ABSENT)

    def test_the_system_of_a_linux_distribution(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sys, "platform", "linux"):
            release = Path(folder) / "os-release"
            for text, name in (('ID=ubuntu\nID_LIKE=debian\n', "debian"), ('ID="fedora"\n', "fedora")):
                release.write_text(text)
                self.assertEqual(programs.system(release), name)
            self.assertEqual(programs.system(Path(folder) / "absent"), "linux")

    def test_each_library_has_its_purpose(self):
        found = programs.libraries()
        self.assertEqual((found["pyyaml"], found["psycopg"]), ("YAML files", "Connection to PostgreSQL"))


class SearchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.machine = computer()

    def names(self, question, key="programs"):
        with patch.object(operations.shutil, "which", self.machine["which"]):
            return [row["name"] for row in operations.find_programs(self.project, PassageMatch([question]), 40)[key]["rows"]]

    def test_twelve_questions_give_the_program_in_the_first_three(self):
        programs.write(self.project, programs.scan(name="macos", **self.machine))
        for question, name in QUESTIONS.items():
            with self.subTest(question):
                self.assertIn(name, self.names(question)[:3])
        self.assertIn("pyyaml", self.names("read a YAML file", "libraries")[:3])

    def test_an_absent_program_gives_the_program_in_its_place(self):
        programs.write(self.project, programs.scan(name="macos", **self.machine))
        found = self.names("rewrite program code by its syntax")
        self.assertIn("rg", found[:3])
        self.assertNotIn("ast-grep", found)
        # A program that left the computer after the check gives no row.
        self.machine = computer(absent=ABSENT | {"jq"})
        self.assertNotIn("jq", self.names("read a JSON file"))

    def test_a_project_without_a_check_still_searches(self):
        found = operations.find_programs(self.project, PassageMatch(["read a YAML file"]), 40)
        self.assertEqual(found["programs"], dict(status="not_checked", command="eng_sk programs"))
        self.assertIn("pyyaml", [row["name"] for row in found["libraries"]["rows"]])

    def test_the_session_start_names_the_absent_programs_one_time(self):
        with patch.object(programs.subprocess, "Popen") as start:
            self.assertEqual(programs.start_text(self.project), "")
        self.assertIn("--untold", start.call_args.args[0])
        programs.write(self.project, programs.scan(name="macos", **self.machine))
        text = programs.start_text(self.project)
        self.assertIn("`brew install ast-grep`", text)
        self.assertIn("Ask the user", text)
        self.assertEqual(programs.start_text(self.project), "")


if __name__ == "__main__":
    unittest.main()
