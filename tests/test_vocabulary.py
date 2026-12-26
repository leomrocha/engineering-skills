"""Check the authored vocabulary, offline projection and the normal prompt consumer."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness import flags, operations, vocabulary
from kb import units


class VocabularyTests(unittest.TestCase):
    def test_scoped_plan_forms_keep_distinct_senses(self):
        for language in ("en", "fr"):
            with self.subTest(language=language):
                forms = vocabulary.resolve("plan", language, "artifact")
                self.assertEqual(forms["status"], "AMBIGUOUS")
                self.assertEqual({row["id"] for row in forms["matches"]},
                                 {"artifact.building_plan", "artifact.work_plan"})
        self.assertEqual(vocabulary.resolve("plan", "en", "activity")["matches"][0]["id"], "activity.planning")
        self.assertEqual(vocabulary.resolve("planifier", "fr", "activity")["matches"][0]["id"], "activity.planning")
        self.assertEqual(vocabulary.resolve("recherche", "fr", "activity")["status"], "AMBIGUOUS")

    def test_profile_only_names_wait_and_keep_professional_scope(self):
        for request, owner in (("architect", "architect"), ("Load the software architect", "software-engineer"),
                               ("architecte logiciel", "software-engineer")):
            with self.subTest(request=request):
                route = operations.classify_prompt(request)
                self.assertEqual((route["owner_profile"], route["mode"]), (owner, "wait"))
        route = operations.classify_prompt("Plan the software implementation.")
        self.assertEqual((route["owner_profile"], route["activity"]), ("software-engineer", "planning"))

    def test_explicit_revision_requires_a_matching_form(self):
        source = deepcopy(vocabulary.load())
        historical = next(entry for entry in source["concepts"] if entry["id"] == "artifact.work_plan")
        current = deepcopy(historical)
        current["revision"] = 2
        current["translations"]["en"]["aliases"] = ["delivery plan"]
        historical.update(status="deprecated", replacement={"id": historical["id"], "revision": 2})
        source["concepts"].append(current)
        with patch.object(vocabulary, "snapshot", return_value=vocabulary.compile_index(source)):
            self.assertEqual(vocabulary.resolve("implementation plan", "en", "artifact")["status"], "NOT_FOUND")
            old = vocabulary.resolve("implementation plan", "en", "artifact", revision=1)["matches"][0]
            self.assertEqual((old["id"], old["status"], old["replacement"]["revision"]),
                             (historical["id"], "deprecated", 2))
            self.assertEqual(vocabulary.resolve("delivery plan", "en", "artifact", revision=1)["status"], "NOT_FOUND")

    def test_duplicate_identity_missing_provenance_and_bad_replacement_fail(self):
        source = vocabulary.load()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "vocabulary.json"
            for defect in ("duplicate", "missing provenance", "broken replacement"):
                with self.subTest(defect=defect):
                    bad = deepcopy(source)
                    first = bad["concepts"][0]
                    if defect == "duplicate":
                        bad["concepts"].append(deepcopy(first))
                    elif defect == "missing provenance":
                        del first["provenance"]
                    else:
                        first.update(status="deprecated", replacement={"id": "missing.target", "revision": 1})
                    path.write_text(json.dumps(bad))
                    with self.assertRaises(ValueError):
                        vocabulary.load(path)

    def test_exact_unit_case_and_compound_units_remain_distinct(self):
        self.assertEqual(vocabulary.resolve("mohm", "en", "unit")["matches"][0]["id"], "unit.milliohm")
        self.assertEqual(vocabulary.resolve("Mohm", "en", "unit")["matches"][0]["id"], "unit.megaohm")
        self.assertEqual(vocabulary.resolve("MOHM", "en", "unit")["status"], "NOT_FOUND")
        self.assertEqual(units.base(1, "N/mm²"), units.base(1, "MPa"))
        self.assertNotEqual(units.base(1, "mW"), units.base(1, "MW"))
        self.assertEqual(units.base(Fraction(3, 2), "kN·m"), units.base(1500, "N·m"))
        self.assertNotEqual(units.base(1, "kN/m"), units.base(1000, "N/m"))

    def test_validity_end_rules_and_unavailable_question_date(self):
        exclusive = {"valid_until": "2026-12-26"}
        inclusive = {"applicable_until": "2026-12-26"}
        self.assertEqual(flags.validity(exclusive, "2026-12-26")["validity"], "EXPIRED")
        self.assertEqual(flags.validity(inclusive, "2026-12-26")["validity"], "VALID")
        self.assertEqual(flags.validity(inclusive)["validity"], "NO_DATE_IN_QUESTION")
        partial = flags.flags("PASS", ["clearance unit"], [inclusive], "bad date")
        self.assertEqual((partial["result"], partial["information"]), ("PASS", "INCOMPLETE"))
        self.assertEqual(partial["validity"][0]["validity"], "NO_DATE_IN_QUESTION")
        with self.assertRaises(ValueError):
            flags.validity(inclusive, "bad date")

    def test_offline_store_and_source_flags_match(self):
        vocabulary.verify()
        for scope, rows in (("result", flags.RESULT), ("information", flags.INFORMATION), ("validity", flags.VALIDITY)):
            for key, meaning in rows.items():
                reference = vocabulary.reference(f"check.{scope}.{key.lower()}", revision=1)
                self.assertEqual(reference["translations"]["en"]["definition"], meaning["definition"])
        self.assertEqual(vocabulary.resolve("architecture logicielle", "fr")["status"], "FOUND")
