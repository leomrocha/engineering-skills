"""The three flags of the answer to a check: words, dates and independence of the flags."""

from pathlib import Path
import re
import unittest

from harness import flags


LIMIT = dict(id="limit", valid_from="2015-01-01", valid_until="2021-01-01")
LAST = dict(id="statement", applicable_from="2015-01-01", applicable_until="2020-12-31")


class Flags(unittest.TestCase):
    def test_the_words_equal_the_list_of_the_repository_rules(self):
        text = (Path(__file__).resolve().parents[1] / "AGENTS.md").read_text()
        section = text.split("## Information is always incomplete")[1].split("\n## ")[0]
        words = re.findall(r"^ +- `([A-Z_]+)`:", section, re.M)
        self.assertEqual(words, [*flags.RESULT, *flags.INFORMATION, *flags.VALIDITY])
        for word, row in {**flags.RESULT, **flags.INFORMATION, **flags.VALIDITY}.items():
            self.assertTrue(row["definition"] and row["example"], word)

    def test_each_boundary_day_of_both_end_fields(self):
        cases = (("2014-12-31", "NOT_YET_VALID"), ("2015-01-01", "VALID"), ("2018-06-01", "VALID"),
                 ("2020-12-31", "VALID"), ("2021-01-01", "EXPIRED"), ("2023-01-01", "EXPIRED"), (None, "NO_DATE_IN_QUESTION"))
        for source in (LIMIT, LAST):
            for asked, word in cases:
                with self.subTest(source=source["id"], asked=asked):
                    row = flags.validity(source, asked)
                    self.assertEqual((row["validity"], row["last_valid_day"]), (word, "2020-12-31"))

    def test_one_known_date_decides_and_the_other_one_stays_absent(self):
        for source, asked, word in ((dict(valid_from="2015-01-01"), "2012-01-01", "NOT_YET_VALID"),
                                    (dict(valid_from="2015-01-01"), "2030-01-01", "VALID"),
                                    (dict(valid_until="2021-01-01"), "2021-01-01", "EXPIRED"),
                                    (dict(valid_until="2021-01-01"), "1990-01-01", "VALID")):
            row = flags.validity(source, asked)
            self.assertEqual(row["validity"], word)
            self.assertIn(None, (row["start"], row["end"]))
        self.assertIn("no end date", flags.sentence(flags.flags("PASS", sources=[dict(valid_from="2015-01-01")])))

    def test_no_date_in_the_source_wins_when_neither_side_has_a_date(self):
        for asked in (None, "2018-01-01"):
            self.assertEqual(flags.validity(dict(id="s"), asked)["validity"], "NO_DATE_IN_SOURCE")

    def test_an_unread_date_is_named_and_decides_nothing(self):
        value = flags.flags("PASS", sources=[dict(id="s", valid_from="spring", valid_until="2021-01-01")], asked="2010-01-01")
        self.assertEqual((value["validity"][0]["validity"], value["validity"][0]["start"]), ("VALID", "spring"))
        self.assertEqual((value["information"], value["missing"][0]["field"]), ("INCOMPLETE", "valid_from"))
        with self.assertRaisesRegex(ValueError, "no ISO date"):
            flags.validity(LIMIT, "last year")

    def test_no_flag_changes_another_one(self):
        for result, missing, asked, information, word in (
                ("PASS", (), "2023-01-01", "COMPLETE", "EXPIRED"), ("FAIL", (), "2023-01-01", "COMPLETE", "EXPIRED"),
                ("PASS", ["unit"], "2018-01-01", "INCOMPLETE", "VALID"), ("CONFLICT", (), "2012-01-01", "COMPLETE", "NOT_YET_VALID"),
                ("PASS", (), None, "INCOMPLETE", "NO_DATE_IN_QUESTION")):
            value = flags.flags(result, missing, [LIMIT], asked)
            self.assertEqual((value["result"], value["information"], value["validity"][0]["validity"]), (result, information, word))
        self.assertEqual(flags.flags("PASS", ["unit"])["missing"], [dict(field="unit", affects=None)])

    def test_the_text_shows_the_three_flags_and_the_last_valid_day(self):
        text = flags.sentence(flags.flags("PASS", [dict(field="unit", id="c1", affects="the comparison")], [LIMIT]))
        for part in ("Result: PASS.", "Information: INCOMPLETE", "unit of c1 (affects the comparison)", "date of the question",
                     "limit: NO_DATE_IN_QUESTION, valid from 2015-01-01, last valid day 2020-12-31"):
            self.assertIn(part, text)

    def test_an_old_record_with_one_word_shows_the_other_flags_as_not_recorded(self):
        value = flags.stored("PASS")
        self.assertEqual((value["result"], value["information"], value["validity"]), ("PASS", "not recorded", "not recorded"))
        self.assertEqual(flags.stored(None)["result"], "not recorded")
        self.assertEqual(flags.stored("OPEN")["stored_word"], "OPEN")
        self.assertIn("Validity: not recorded", flags.sentence(value))

    def test_an_unknown_word_is_an_error_of_the_caller(self):
        for word in ("OPEN", "pass", None):
            with self.assertRaisesRegex(ValueError, "unknown result word"):
                flags.flags(word)


if __name__ == "__main__":
    unittest.main()
