import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kb"))
import wave_report


class WaveReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cases = []
        for n in range(1, 4):
            path = self.root / f"tmp/improvement-loop/loops/engine/iteration-{n}/report.json"
            path.parent.mkdir(parents=True)
            data = dict(identity=dict(area="engine", iteration=n), statistics=dict(measure=[]))
            path.write_text(json.dumps(data))
            self.cases.append(dict(iteration=n, goal="verify", result="checked", evidence=["log.time", "file"]))
        (self.root / "file").write_text("測")
        (self.root / "log.time").write_text("elapsed_s=1 cpu_user_s=0.1 cpu_sys_s=0.2 max_rss_kib=100 exit=1\n")

    def test_wave_counts_shared_evidence_once(self):
        for count in (1, 2, 3):
            data = wave_report.build(self.root, {"iterations": self.cases[:count]})
            self.assertEqual(data["files"], count + 2)
            self.assertEqual(data["resources"]["failed"], 1)
            self.assertEqual(data["iterations"][0]["evidence"][-1]["bytes"], 3)
            self.assertIn(f"Iteration {count}", wave_report.markdown(data))
            self.assertIsNone(data["charge"])

    def test_rejects_wrong_scope(self):
        for item in (dict(iteration=0), dict(iteration=True), dict(iteration=2),
                     dict(evidence=["../wrong"]), dict(evidence=["/outside"])):
            with self.assertRaises(ValueError):
                wave_report.build(self.root, {"iterations": [dict(self.cases[0], **item), self.cases[1]]})

    def test_missing_files_do_not_hide_independent_evidence(self):
        for name in ("log.time", "file", "tmp/improvement-loop/loops/engine/iteration-1/report.json"):
            (self.root / name).unlink()
            data = wave_report.build(self.root, {"iterations": self.cases})
            self.assertIn(name, data["missing"])
            self.assertIn("Iteration 3", wave_report.markdown(data))
