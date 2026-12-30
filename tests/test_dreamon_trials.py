"""The text of a DreamOn commit, a repeated trial and the proof of an earlier correction. No test starts a test sandbox."""
import unittest
from unittest import mock

from harness import dreamon_effect
import test_dreamon_effect as effects
import test_dreamon_permission as permission
import test_engine_loop as engine_fixture

TEST = effects.CHECKS["failure"]


def proof(*warnings):
    return dict(before={TEST: "failure"}, after={TEST: "passed"}, cause=None, warnings=list(warnings),
                test_result=dict(isolation="sandbox-exec", outcomes={TEST: "passed"}, passed=True))


class Trials(permission.RunPermission):
    def test_the_commit_names_the_wrong_behavior_and_the_change(self):
        _, packet = self.start()
        said = dict(counterexample="A load of 60 N m gives false, and the limit is 60 N m.", text="The limit itself counts as reached.")
        self.patch_answer(packet, counterexample=said["counterexample"], method=said["text"])
        with mock.patch.object(self.improve, "replay", return_value=proof()):
            fix, = self.run_again()["fixes"]
        subject, _, *body = self.git("show", "-s", "--format=%B", fix["commit"]).split("\n")
        self.assertEqual((subject, body[:4]), ("fix(harness): repair torque", [said["counterexample"], "", said["text"], ""]))
        self.assertIn("- harness/torque.py", body)
        # A text with a private value or an object ID stays out of the commit.
        plain = self.improve.public_change_message(files=["harness/torque.py"])
        for text in ("The file /Users/somebody/notes.txt holds the limit.", "Commit " + self.head + " holds the limit."):
            self.assertEqual(dreamon_effect.correction_message(self.store, self.improve, ["harness/torque.py"], dict(
                dreamon_answer=dict(said, text=text))), plain)


for _name in dir(permission.RunPermission):
    if _name.startswith("test_"):
        setattr(Trials, _name, None)

if __name__ == "__main__":
    unittest.main()
