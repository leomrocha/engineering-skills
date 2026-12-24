import unittest

from harness.drafting import draft_sections


class DraftingTests(unittest.TestCase):
    def test_writer_gets_only_selected_explanation_fields_and_keyed_output(self):
        calls = []

        def writer(payload):
            calls.append(payload)
            return {"A": "clearance fails because The face is displaced"}

        rows = [{"id": "A", "reason": "The face is displaced", "consequence": "clearance fails",
                 "verdict": "FAIL", "evidence": [{"claim": "secret"}], "hidden": "secret"}]
        prose, receipt = draft_sections(rows, writer=writer)
        self.assertEqual(prose["A"], "clearance fails because The face is displaced")
        self.assertEqual(receipt["calls"], 1)
        self.assertNotIn("hidden", calls[0]["sections"][0])
        self.assertNotIn("evidence", calls[0]["sections"][0])
        self.assertNotIn("secret", repr(calls[0]))

    def test_writer_cannot_change_protected_facts_or_add_text(self):
        row = {"id": "A", "reason": "The face is displaced", "consequence": "clearance fails"}
        for answer in ("The face is displaced; clearance passes", "The face is displaced because it is unsafe",
                       "PASS", ""):
            prose, receipt = draft_sections([row], writer=lambda payload, answer=answer: {"A": answer})
            self.assertEqual(prose["A"], "The face is displaced clearance fails")
            self.assertEqual(receipt["fallback"], ["A"])

    def test_cache_is_keyed_by_selected_input_and_revalidated(self):
        row = {"id": "A", "reason": "The face is displaced", "consequence": "clearance fails"}
        cache = {}
        prose, first = draft_sections([row], writer=lambda _: {"A": "clearance fails because The face is displaced"},
                                      cache=cache)
        reused, second = draft_sections([row], writer=lambda _: self.fail("writer called"), cache=cache)
        self.assertEqual(reused, prose)
        self.assertEqual((first["calls"], second["calls"], second["reused"]), (1, 0, 1))
        changed = dict(row, consequence="bearing load fails")
        _, third = draft_sections([changed], writer=None, cache=cache)
        self.assertEqual(third["reused"], 0)
        self.assertEqual(third["fallback"], ["A"])

    def test_one_batch_and_failure_templates(self):
        rows = [{"id": "A", "reason": "Reason A", "consequence": "Effect A"},
                {"id": "B", "reason": "Reason B", "consequence": "Effect B"}]
        count = []
        prose, receipt = draft_sections(rows, writer=lambda payload: count.append(payload) or {"A": "Reason A. Effect A"})
        self.assertEqual(len(count), 1)
        self.assertEqual(receipt["calls"], 1)
        self.assertEqual(receipt["fallback"], ["B"])
        self.assertEqual(prose["B"], "Reason B Effect B")
        failed, failed_receipt = draft_sections(rows, writer=lambda _: (_ for _ in ()).throw(RuntimeError()))
        self.assertEqual(failed["A"], "Reason A Effect A")
        self.assertEqual(failed_receipt["calls"], 1)


if __name__ == "__main__":
    unittest.main()
