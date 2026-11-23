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
                    {"state": "UNDEFINED", "reason": "Open", "range": {"upper": endpoint("2")}},
                    {"state": "SPECIFIED", "range": {"upper": endpoint("2")}}]:
            with self.subTest(req=req):
                self.record["requirement"] = req
                self.run_record()
        self.record["requirement"] = specified(lower=endpoint("2"))
        self.record["observation"]["unit"] = "m"
        self.run_record()


if __name__ == "__main__":
    unittest.main()
