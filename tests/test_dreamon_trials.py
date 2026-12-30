"""The text of a DreamOn commit and the proof of an earlier correction. No test starts a test sandbox."""
import unittest
from unittest import mock

from harness import dreamon_effect
import test_dreamon_effect as effects
import test_dreamon_permission as permission
import test_engine_loop as engine_fixture

TEST = effects.CHECKS["failure"]


def run_tests(tree, names, output, *_, **__):
    """The outcome of the test of the bug from the content of the program."""
    outcome = "passed" if (tree / "harness/torque.py").read_text() == engine_fixture.FIXED else "failure"
    return dict(isolation="sandbox-exec", outcomes={TEST: outcome}, passed=outcome == "passed")


class Trials(permission.RunPermission):
    def test_the_commit_names_the_wrong_behavior_and_the_change(self):
        _, packet = self.start()
        said = dict(counterexample="A load of 60 N m gives false, and the limit is 60 N m.", text="The limit itself counts as reached.")
        self.patch_answer(packet, counterexample=said["counterexample"], method=said["text"])
        with mock.patch.object(self.improve, "run_tests", side_effect=run_tests):
            fix, = self.run_again()["fixes"]
        subject, _, *body = self.git("show", "-s", "--format=%B", fix["commit"]).split("\n")
        self.assertEqual((subject, body[:4]), ("fix(harness): repair torque", [said["counterexample"], "", said["text"], ""]))
        self.assertIn("- harness/torque.py", body)
        # A text with a private value or an object ID stays out of the commit.
        plain = self.improve.public_change_message(files=["harness/torque.py"]) + "\n\n" + self.improve.DID_NOT_RUN
        for text in ("The file /Users/somebody/notes.txt holds the limit.", "Commit " + self.head + " holds the limit."):
            self.assertEqual(dreamon_effect.correction_message(self.store, self.improve, ["harness/torque.py"], dict(
                dreamon_answer=dict(said, text=text))), plain)

    def test_a_patch_that_puts_the_bug_back_proves_a_correction_of_the_first_commit(self):
        self.update_baseline("harness/torque.py", engine_fixture.FIXED)
        back = engine_fixture.diff("harness/torque.py", engine_fixture.FIXED, engine_fixture.CODE)
        other = engine_fixture.diff("harness/torque.py", engine_fixture.FIXED, engine_fixture.FIXED + "\n# A note.\n")
        in_test = engine_fixture.diff("tests/test_torque.py", (self.root / "tests/test_torque.py").read_text(), "")

        def run_tests(tree, names, output, *_):
            correct = (tree / "harness/torque.py").read_text() == engine_fixture.FIXED
            return dict(outcomes={TEST: "passed" if correct or "A note" in (tree / "harness/torque.py").read_text() else "failure"})

        _, packet = self.start()
        with mock.patch.object(self.improve, "run_tests", side_effect=run_tests):
            for text, reason in ((in_test, "changes a test"), (other, "does not fail with the patch that puts the bug back"), (back, None)):
                path = self.root / "tmp" / (packet["assignment"] + ".patch")
                path.write_text(text)
                binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
                permission.assistance.receive(self.store, dict(
                    binding, outcome="answer", source="harness/torque.py", text="The first commit of the file holds the correction",
                    already_corrected=dict(patch_sha256=permission.digest(path.read_bytes()), test=TEST)))
                reply = self.run_again()
                self.assertEqual((reply["fixes"], self.git("rev-parse", "HEAD")), ([], self.head))
                if reason:
                    packet, = [new for run in reply["iterations"] for new in run.get("pending_assignments", ())]
                    self.assertIn(reason, packet["question"])
        self.assertEqual(reply["stops"], {"already_corrected": 1})


for _name in dir(permission.RunPermission):
    if _name.startswith("test_"):
        setattr(Trials, _name, None)

if __name__ == "__main__":
    unittest.main()
