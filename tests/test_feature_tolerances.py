"""Exercise the bundled checker through the project-file handoff."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/feature-tolerances/scripts/assess.py"


def endpoint(value, inclusive=True):
    return {"value": value, "inclusive": inclusive}


def specified(**bounds):
    return {"state": "SPECIFIED", "source": "Illustrative fixture drawing C, detail 1", "range": bounds}


class ToleranceTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "project": "Fixture", "revision": "A", "feature": "Bearing seat",
            "characteristic": "Elevation", "unit": "mm", "datum": "Project datum",
            "requirement": {"state": "UNDEFINED", "reason": "Intentionally open"},
            "observation": {"value": "2.0", "unit": "mm", "source": "Fixture reading 1"},
        }

    def run_record(self, expected=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "record.json"
            path.write_text(json.dumps(self.record))
            run = subprocess.run([sys.executable, str(SCRIPT), str(path)], cwd=folder,
                                 capture_output=True, text=True)
        if expected is None:
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
        else:
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(run.stdout)
            self.assertEqual(result["comparison"], expected)
            self.assertEqual(result["record"], self.record)
            return result

    def selection(self, **overrides):
        value = {"characteristic": "mating_fit", "feature": "tenon_mortise",
                 "material": "softwood", "quality": "hand_fit", "purpose": "joinery",
                 "scale": "small_joint", "unit": "mm"}
        value.update(overrides)
        return value

    def rule(self, selection=None, *, rule_id="fixture-rule", size=(1, 10), allowed=("0.1", "0.5"),
             state="SPECIFIED", source=None):
        return {"id": rule_id, "state": state, "selection": selection or self.selection(),
                "size_interval": {"lower": endpoint(str(size[0])), "upper": endpoint(str(size[1]))},
                "range": {"lower": endpoint(str(allowed[0])), "upper": endpoint(str(allowed[1]))},
                "source": source or {"id": "fixture-drawing-1", "title": "Fixture drawing",
                                     "revision": "A", "locator": "detail 1"}}

    def configured_record(self, *, opening="5", male="5.3", selection=None, requirement=None,
                          measurement_type="mating_fit", value=None, size=None):
        record = {"project": "Fixture project", "revision": "A",
                  "selection": selection or self.selection(),
                  "measurement": {"type": measurement_type, "unit": "mm", "source": "Fixture measurement"}}
        if measurement_type == "mating_fit":
            record["measurement"].update(male=str(male), opening=str(opening), axis="x")
        else:
            record["measurement"].update(value=str(value), size=str(size))
        record["requirement"] = requirement or {"state": "UNDEFINED", "reason": "Fixture has no inline rule"}
        return record

    def run_configured(self, record, rules, expected_returncode=0):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "record.json"
            rules_path = Path(folder) / "rules.json"
            path.write_text(json.dumps(record))
            rules_path.write_text(json.dumps(rules))
            run = subprocess.run([sys.executable, str(SCRIPT), str(path), "--rules", str(rules_path)],
                                 cwd=folder, capture_output=True, text=True)
        self.assertEqual(run.returncode, expected_returncode, run.stderr)
        return json.loads(run.stdout)

    def assert_configured_open(self, record, rules):
        result = self.run_configured(record, rules, expected_returncode=1)
        self.assertEqual(result["assessment"]["status"], "OPEN")
        self.assertFalse(result["assessment"]["resolved"])
        return result

    def test_proposal_stays_separate_through_handoffs(self):
        self.record["proposal"] = {"basis": "Fixture interface study A", "range": {"lower": endpoint("3")}}
        for stage in ("CAD", "simulation", "inspection"):
            self.record["handoff"] = stage
            self.run_record("OPEN")
        self.record["requirement"] = specified(lower=endpoint("1"))
        self.run_record("WITHIN")

    def test_limits_and_boundaries(self):
        for bounds, expected in [
            ({"lower": endpoint("2")}, "WITHIN"),
            ({"upper": endpoint("2", False)}, "OUTSIDE"),
            ({"lower": endpoint("2.00000000000000000001")}, "OUTSIDE"),
            ({"lower": endpoint("1"), "upper": endpoint("1.9")}, "OUTSIDE"),
            ({"lower": endpoint("1.9"), "upper": endpoint("2.2")}, "WITHIN"),
        ]:
            with self.subTest(bounds=bounds):
                self.record["requirement"] = specified(**bounds)
                self.run_record(expected)

    def test_no_observation(self):
        del self.record["observation"]
        self.record["requirement"] = specified(upper=endpoint("1"))
        self.run_record("OPEN")

    def test_record_errors(self):
        for req in [specified(), specified(lower=endpoint("3"), upper=endpoint("1")),
                    specified(lower=endpoint("NaN")), specified(upper=endpoint("1", "false")),
                    {"state": "UNDEFINED", "reason": "Open", "range": {"upper": endpoint("2")}}]:
            with self.subTest(req=req):
                self.record["requirement"] = req
                self.run_record()
        self.record["requirement"] = specified(lower=endpoint("2"))
        self.record["observation"]["unit"] = "m"
        self.run_record()

    def test_uncertainty_interval_decides_the_result_and_keeps_the_point_result(self):
        self.record["requirement"] = specified(lower=endpoint("9.9"), upper=endpoint("10.1"))
        for value, uncertainty, expected, point in (
                ("10.08", "0.05", "OPEN", "WITHIN"), ("10.0", "0.05", "WITHIN", "WITHIN"),
                ("10.12", "0.05", "OPEN", "OUTSIDE"), ("10.2", "0.05", "OUTSIDE", "OUTSIDE"),
                ("10.05", "0.05", "WITHIN", "WITHIN"), ("10.0", "0.5", "OPEN", "WITHIN"),
                ("10.08", {"lower": "0.05", "upper": "0.01"}, "WITHIN", "WITHIN"),
                ("9.80", {"lower": "0.05", "upper": "0.2"}, "OPEN", "OUTSIDE")):
            with self.subTest(value=value, uncertainty=uncertainty):
                self.record["observation"].update(value=value, uncertainty=uncertainty)
                result = self.run_record(expected)
                self.assertEqual(result["point_status"], point)
                self.assertEqual("the interval crosses a limit" in result["reason"], expected == "OPEN")
        self.record["requirement"] = specified(upper=endpoint("10.1", False))
        self.record["observation"].update(value="10.05", uncertainty="0.05")
        self.run_record("OPEN")
        for bad in ("-0.1", "NaN", {"both": "0.1"}):
            self.record["observation"]["uncertainty"] = bad
            self.run_record()

    def test_text_names_each_absent_input_and_keeps_the_possible_result(self):
        self.record["requirement"] = specified(upper=endpoint("10"))
        complete = json.dumps(self.record)
        self.assertEqual(self.run_record("WITHIN")["missing_fields"], ["observation.uncertainty"])
        for path, expected in (
                ("project", "WITHIN"), ("revision", "WITHIN"), ("feature", "WITHIN"), ("characteristic", "WITHIN"),
                ("unit", "OPEN"), ("requirement", "OPEN"), ("requirement.state", "OPEN"),
                ("requirement.source", "WITHIN"), ("requirement.range", "OPEN"), ("observation", "OPEN"),
                ("observation.value", "OPEN"), ("observation.unit", "OPEN"), ("observation.source", "WITHIN")):
            with self.subTest(path=path):
                self.record = json.loads(complete)
                target = self.record
                *folders, name = path.split(".")
                for folder in folders:
                    target = target[folder]
                del target[name]
                result = self.run_record(expected)
                self.assertIn(path, result["missing_fields"])
                self.assertRegex(result["reason"], rf"Fields without a value: [^:]*{path}\b")
        self.record = json.loads(complete)
        self.record["observation"]["uncertainty"] = {"lower": "0.1"}
        self.assertEqual(self.run_record("WITHIN")["missing_fields"], ["observation.uncertainty.upper"])

    def test_text_names_each_field_that_the_comparison_does_not_use(self):
        self.record["requirement"] = specified(upper=endpoint("10.00"))
        self.record["uncertainty"] = "0.05"
        self.record["observation"].update(value="9.99", operator="Fixture reader")
        result = self.run_record("WITHIN")
        self.assertEqual(result["unused_fields"], ["datum", "uncertainty", "observation.operator"])
        self.assertIn("Fields that the comparison does not use: datum, uncertainty, observation.operator. "
                      "The result WITHIN states nothing about them.", result["reason"])
        self.record["observaton"] = self.record.pop("observation")
        result = self.run_record("OPEN")
        self.assertTrue(result["reason"].startswith("no observation."), result["reason"])
        self.assertIn("observaton", result["unused_fields"])

    def test_different_conditions_of_the_observation_and_the_record_leave_the_result_open(self):
        self.record["requirement"] = specified(upper=endpoint("10"))
        self.record["temperature"] = "20 degC"
        self.record["observation"].update(datum="Project datum", temperature="20 degC")
        result = self.run_record("WITHIN")
        self.assertEqual(result["unused_fields"], [])
        self.record["observation"].update(datum="Column base", temperature="80 degC")
        result = self.run_record("OPEN")
        self.assertEqual(result["point_status"], "WITHIN")
        self.assertIn('datum ("Column base" and "Project datum"), temperature ("80 degC" and "20 degC")',
                      result["reason"])

    def test_configured_rule_reads_uncertainty_and_names_unused_fields(self):
        record = self.configured_record(opening="5", male="5.48")
        record["measurement"].update(uncertainty="0.05", temperature="20 degC")
        record["datum"] = "Fixture datum"
        result = self.assert_configured_open(record, [self.rule()])["assessment"]
        self.assertEqual((result["point_status"], result["unused_fields"]),
                         ("WITHIN", ["datum", "measurement.temperature"]))
        self.assertIn("the interval crosses a limit", result["reason"])
        record["measurement"]["uncertainty"] = "0.01"
        self.assertEqual(self.run_configured(record, [self.rule()])["assessment"]["status"], "WITHIN")
        inline = self.configured_record(requirement=specified(lower=endpoint("1")))
        result = self.assert_configured_open(inline, [self.rule()])["assessment"]
        self.assertTrue(result["reason"].startswith("no observation."), result["reason"])

    def test_different_conditions_leave_the_result_of_a_configured_rule_open(self):
        def scalar(**fields):
            selection = self.selection(characteristic="diameter", feature="shaft")
            record = self.configured_record(selection=selection, measurement_type="scalar", value="9.99", size="10")
            record.update(datum="A", temperature="20 degC")
            record["measurement"].update(fields)
            return record, [self.rule(selection=selection, size=("5", "15"), allowed=("9", "10"))]

        for fields, text in (
                (dict(datum="B", temperature="80 degC"), 'datum ("B" and "A"), temperature ("80 degC" and "20 degC")'),
                (dict(datum="A", temperature="80 degC"), 'temperature ("80 degC" and "20 degC")'),
                (dict(datum="A", temperature="20 degC", material="oak"), 'material ("oak" and "softwood")')):
            with self.subTest(fields=fields):
                result = self.assert_configured_open(*scalar(**fields))["assessment"]
                self.assertEqual((result["point_status"], result["unused_fields"]), ("WITHIN", []))
                self.assertIn("state different values for " + text, result["reason"])
        result = self.run_configured(*scalar(datum="A", temperature="20 degC"))["assessment"]
        self.assertEqual((result["status"], result["unused_fields"]), ("WITHIN", []))
        # One side without the condition: the result stays, and the text names the field.
        result = self.run_configured(*scalar(datum="A"))["assessment"]
        self.assertEqual((result["status"], result["unused_fields"]), ("WITHIN", ["temperature"]))
        self.assertIn("does not use: temperature", result["reason"])
        result = self.run_configured(*scalar(datum="A", temperature=""))["assessment"]
        self.assertEqual((result["status"], result["missing_fields"]),
                         ("WITHIN", ["measurement.temperature", "measurement.uncertainty"]))
        self.assertIn("Fields without a value: measurement.temperature", result["reason"])

    def test_an_empty_text_counts_as_an_absent_field(self):
        self.record["requirement"] = specified(upper=endpoint("10"))
        complete = json.dumps(self.record)
        for path, expected in (
                ("project", "WITHIN"), ("unit", "OPEN"), ("requirement.state", "OPEN"), ("requirement.source", "WITHIN"),
                ("observation.value", "OPEN"), ("observation.unit", "OPEN"), ("observation.source", "WITHIN"),
                ("observation.uncertainty", "WITHIN"), ("observation.datum", "WITHIN")):
            for empty in ("", "  ", None):
                with self.subTest(path=path, empty=empty):
                    self.record = json.loads(complete)
                    *folders, name = path.split(".")
                    target = self.record[folders[0]] if folders else self.record
                    target[name] = empty
                    result = self.run_record(expected)
                    self.assertIn(path, result["missing_fields"])
                    self.assertRegex(result["reason"], rf"Fields without a value: [^:]*{path}\b")

    def test_uncertainty_object_with_one_value_names_the_fields_that_it_does_not_use(self):
        self.record["requirement"] = specified(upper=endpoint("10"))
        self.record["observation"].update(value="9.98", uncertainty={"value": "0.05", "unit": "mm", "coverage": "k=2"})
        result = self.run_record("OPEN")
        self.assertEqual((result["point_status"], result["unused_fields"]),
                         ("WITHIN", ["datum", "observation.uncertainty.coverage"]))
        self.assertIn("uncertainty interval 9.93 mm to 10.03 mm: the interval crosses a limit", result["reason"])
        self.record["observation"]["uncertainty"]["value"] = "0.01"
        self.run_record("WITHIN")
        self.record["observation"]["uncertainty"]["value"] = ""
        self.assertEqual(self.run_record("WITHIN")["missing_fields"],
                         ["observation.uncertainty.lower", "observation.uncertainty.upper"])
        self.record["observation"]["uncertainty"] = {"value": "0.05", "unit": "m"}
        self.run_record()

    def test_same_signed_difference_remains_open_without_a_matching_size_rule(self):
        rules = [self.rule(size=("25", "40"))]
        for opening in ("5", "200"):
            with self.subTest(opening=opening):
                result = self.assert_configured_open(
                    self.configured_record(opening=opening, male={"5": "5.3", "200": "200.3"}[opening]), rules)
                self.assertIsNone(result["assessment"].get("rule_id"))
                self.assertEqual(result["assessment"]["observed"], {"value": "0.3", "unit": "mm"})
                self.assertEqual(result["assessment"]["fit_condition"], "INTERFERENCE")

    def test_narrow_and_broad_size_bands_select_only_the_matching_rule(self):
        rules = [self.rule(rule_id="small-joint", size=("1", "10"), allowed=("0.2", "0.4")),
                 self.rule(rule_id="large-joint", size=("100", "300"), allowed=("0.25", "0.35"))]
        for opening, male, selected in (("5", "5.3", "small-joint"), ("200", "200.3", "large-joint")):
            with self.subTest(opening=opening):
                result = self.run_configured(self.configured_record(opening=opening, male=male), rules)
                self.assertEqual(result["assessment"]["status"], "WITHIN")
                self.assertTrue(result["assessment"]["resolved"])
                self.assertEqual(result["assessment"]["rule_id"], selected)
                selected_rule = next(rule for rule in rules if rule["id"] == selected)
                self.assertEqual(result["assessment"]["source"], selected_rule["source"])
                self.assertEqual(result["assessment"]["range"], selected_rule["range"])
        self.assert_configured_open(self.configured_record(opening="50", male="50.3"), rules)

    def test_signed_fit_values_report_interference_clearance_and_contact(self):
        rules = [self.rule(size=("1", "100"), allowed=("-0.5", "0.5"))]
        for male, expected in (("30.3", "INTERFERENCE"), ("29.7", "CLEARANCE"), ("30", "CONTACT")):
            with self.subTest(male=male):
                result = self.run_configured(self.configured_record(opening="30", male=male), rules)
                self.assertEqual(result["assessment"]["status"], "WITHIN")
                self.assertEqual(result["assessment"]["fit_condition"], expected)
        outside = self.run_configured(self.configured_record(opening="30", male="30.6"),
                                       [self.rule(size=("1", "100"), allowed=("-0.5", "0.5"))])
        self.assertEqual(outside["assessment"]["status"], "OUTSIDE")
        negative = self.run_configured(self.configured_record(opening="30", male="29.7"),
                                       [self.rule(size=("1", "100"), allowed=("0.1", "0.5"))])
        self.assertEqual(negative["assessment"]["status"], "OUTSIDE")
        self.assertEqual(negative["assessment"]["observed"]["value"], "-0.3")
        self.assertEqual(negative["assessment"]["fit_condition"], "CLEARANCE")

    def test_rule_selection_requires_every_selector_key_and_one_match(self):
        selection = self.selection()
        rules = [self.rule(selection=selection, rule_id="first"),
                 self.rule(selection=selection, rule_id="conflicting", allowed=("0.2", "0.6"))]
        self.assert_configured_open(self.configured_record(opening="5", male="5.3"), rules)
        missing_id = self.rule()
        del missing_id["id"]
        self.assert_configured_open(self.configured_record(), [missing_id])
        incomplete_rule = self.rule()
        del incomplete_rule["selection"]["quality"]
        self.assert_configured_open(self.configured_record(), [incomplete_rule])
        for key in selection:
            with self.subTest(missing_key=key):
                incomplete = dict(selection)
                del incomplete[key]
                self.assert_configured_open(self.configured_record(selection=incomplete), [self.rule()])
        for key in selection:
            with self.subTest(mismatched_key=key):
                mismatched = dict(selection)
                mismatched[key] = "other-" + mismatched[key]
                self.assert_configured_open(self.configured_record(selection=mismatched), [self.rule()])

    def test_requirement_of_another_state_stays_open_and_specified_requirement_takes_precedence(self):
        external = [self.rule()]
        # The first state is a word of earlier records.
        for state in ("PROVISIONAL", "DRAFT"):
            result = self.assert_configured_open(self.configured_record(
                requirement={"state": state, "reason": "Fixture source needs review"}), external)
            self.assertEqual(result["assessment"]["reason"],
                             "the state of the record requirement is neither SPECIFIED nor UNDEFINED")

        record = self.configured_record()
        record.update(feature="Bearing seat", characteristic="Elevation", unit="mm",
                      requirement=specified(lower=endpoint("1")),
                      observation={"value": "2", "unit": "mm", "source": "Fixture reading"})
        result = self.run_configured(record, external)
        self.assertEqual(result["assessment"]["status"], "WITHIN")
        self.assertNotEqual(result["assessment"].get("rule_id"), "fixture-rule")

    def test_member_length_does_not_select_a_joinery_fit_rule(self):
        fit_rule = self.rule()
        length_selection = self.selection(characteristic="member_length", feature="beam_length",
                                          purpose="member_sizing", scale="multi_metre_member")
        record = self.configured_record(selection=length_selection, measurement_type="scalar",
                                        value="3000", size="3000")
        self.assert_configured_open(record, [fit_rule])

        length_rule = self.rule(selection=length_selection, rule_id="member-length",
                                size=("1000", "5000"), allowed=("2999", "3001"))
        result = self.run_configured(record, [length_rule])
        self.assertEqual(result["assessment"]["status"], "WITHIN")
        self.assertEqual(result["assessment"]["rule_id"], "member-length")

    def test_measurement_type_must_match_characteristic_and_allowed_measurement_keys(self):
        fit_rule = self.rule()
        mismatched = self.configured_record(selection=self.selection(characteristic="member_length"))
        self.assert_configured_open(mismatched, [fit_rule])

        scalar = self.configured_record(selection=self.selection(characteristic="member_length"),
                                        measurement_type="scalar", value="3000", size="3000")
        scalar["measurement"].update(male="3000.3", opening="3000", axis="x")
        self.assert_configured_open(scalar, [self.rule(selection=scalar["selection"])])

        mating_fit = self.configured_record()
        mating_fit["measurement"].update(value="0.3", size="5")
        self.assert_configured_open(mating_fit, [fit_rule])

    def test_unrelated_clearance_arithmetic_and_numerical_precision_remain_separate(self):
        from decimal import Decimal

        x_difference = Decimal("70") - Decimal("72.98")
        tip_difference = Decimal("90") - Decimal("95")
        self.assertEqual(x_difference, Decimal("-2.98"))
        self.assertEqual(tip_difference, Decimal("-5"))
        self.assertEqual(Decimal("2.98"), Decimal("1.49") * 2)
        self.assertEqual(Decimal("5"), -tip_difference)
        fixture = self.configured_record(opening="72.98", male="70",
                                         selection=self.selection(feature="blind_joint"))
        fixture["measurement"]["axis"] = "x"
        fixture["geometry_checks"] = {"x_gap_total_mm": "2.98", "x_gap_per_face_mm": "1.49",
                                      "y_gap_mm": "0", "tip_male_mm": "90",
                                      "tip_opening_mm": "95", "tip_gap_mm": "5",
                                      "collision_precision_mm": "0.000001"}
        no_rules = self.assert_configured_open(fixture, [])
        self.assertEqual(no_rules["record"], fixture)
        self.assertEqual(no_rules["assessment"]["observed"], {"value": "-2.98", "unit": "mm"})
        self.assertEqual(no_rules["assessment"]["fit_condition"], "CLEARANCE")
        rule = self.rule(selection=fixture["selection"], rule_id="fixture-clearance",
                         size=("70", "75"), allowed=("-3", "-2"))
        configured = self.run_configured(fixture, [rule])
        self.assertEqual(configured["record"]["geometry_checks"], fixture["geometry_checks"])
        self.assertEqual(configured["record"], no_rules["record"])

        self.record["requirement"] = specified(lower=endpoint("1.9"), upper=endpoint("2.1"))
        legacy = self.run_record("WITHIN")
        self.assertEqual(legacy["comparison"], "WITHIN")

    def test_accumulated_dimension_arithmetic_stays_separate_from_acceptance(self):
        from decimal import Decimal

        self.assertEqual(Decimal("0.1") * 20, Decimal("2.0"))

    def test_other_fixture_characteristics_do_not_reuse_press_fit_rule(self):
        press_fit = self.rule()
        examples = [
            self.selection(characteristic="compression_kigoroshi", feature="wood_joint", purpose="fit"),
            self.selection(characteristic="shoji_fusuma_top_clearance", feature="sliding_panel", purpose="operation"),
            self.selection(characteristic="groove_lateral_play", feature="groove", purpose="assembly"),
            self.selection(characteristic="kumiko_spacing", feature="lattice", purpose="pattern"),
            self.selection(characteristic="plane_shaving_depth", feature="wood_surface", purpose="process"),
        ]
        for selection in examples:
            with self.subTest(characteristic=selection["characteristic"]):
                self.assert_configured_open(self.configured_record(selection=selection), [press_fit])


if __name__ == "__main__":
    unittest.main()
