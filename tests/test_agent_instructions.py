"""The instruction file of a client loads the complete rules of the repository."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AgentInstructions(unittest.TestCase):
    def test_the_client_file_loads_the_complete_rules(self):
        lines = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
        self.assertIn("@AGENTS.md", lines, "CLAUDE.md names AGENTS.md and does not load it")


if __name__ == "__main__":
    unittest.main()
