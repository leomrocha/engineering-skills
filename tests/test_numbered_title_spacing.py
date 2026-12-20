"""Check raw Markdown spacing around numbered bold-title items."""

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "skills/engineering-controlled-language/check.py"
spec = importlib.util.spec_from_file_location("controlled_language_check", CHECKER)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class NumberedTitleSpacing(unittest.TestCase):
    def test_first_and_subsequent_titles_and_bodies_pass(self):
        text = (
            "# Report\n\n\n"
            "1. **First title**\n\n"
            "   First body.\n\n\n"
            "2. **Second title**\n\n"
            "   Second body."
        )
        self.assertEqual(check.numbered_title_spacing(text), [])

    def test_first_title_after_heading_requires_two_empty_lines(self):
        text = "# Report\n\n1. **First title**\n\nBody."
        self.assertEqual(
            check.numbered_title_spacing(text),
            [{"line": 3, "issue": "before_title", "expected": 2, "actual": 1}],
        )

    def test_subsequent_title_requires_two_empty_lines(self):
        text = (
            "# Report\n\n\n"
            "1. **First title**\n\n"
            "First body.\n\n"
            "2. **Second title**\n\n"
            "Second body."
        )
        self.assertEqual(
            check.numbered_title_spacing(text),
            [{"line": 8, "issue": "before_title", "expected": 2, "actual": 1}],
        )

    def test_title_body_requires_exactly_one_empty_line(self):
        no_gap = "# Report\n\n\n1. **Title**\nBody."
        extra_gap = "# Report\n\n\n1. **Title**\n\n\nBody."
        self.assertEqual(
            check.numbered_title_spacing(no_gap),
            [{"line": 4, "issue": "after_title", "expected": 1, "actual": 0}],
        )
        self.assertEqual(
            check.numbered_title_spacing(extra_gap),
            [{"line": 4, "issue": "after_title", "expected": 1, "actual": 2}],
        )
        subsequent_no_gap = (
            "# Report\n\n\n"
            "1. **First title**\n\n"
            "First body.\n\n\n"
            "2. **Second title**\nBody."
        )
        self.assertEqual(
            check.numbered_title_spacing(subsequent_no_gap),
            [{"line": 9, "issue": "after_title", "expected": 1, "actual": 0}],
        )

    def test_headings_ordinary_lists_and_proposal_fields_are_not_titles(self):
        text = (
            "# 1. **Markdown heading**\n"
            "1. Ordinary list item\n"
            "\n**What**\n\nField text."
        )
        self.assertEqual(check.numbered_title_spacing(text), [])

    def test_code_blocks_do_not_trigger_spacing_findings(self):
        text = "```markdown\n1. **Example**\nBody.\n```"
        self.assertEqual(check.numbered_title_spacing(text), [])

    def test_existing_checker_reports_raw_spacing_failures(self):
        request = {
            "request_id": "spacing-fixture",
            "owner": "writer",
            "original_request": "Check numbered item spacing.",
            "text": "# Report\n\n1. **Title**\nBody.",
        }
        result = check.review(request)
        spacing = [
            item for item in result["checks"]
            if item["rule"] == "format.numbered_title_spacing"
        ]
        self.assertEqual(len(spacing), 2)
        self.assertTrue(all(item["finding"] == "confirmed" for item in spacing))


if __name__ == "__main__":
    unittest.main()
