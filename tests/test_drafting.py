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

    def test_a_value_that_is_no_text_has_a_reason_and_a_control_character_goes_on(self):
        row = {"id": "A", "reason": "The face is displaced", "consequence": "clearance fails"}
        for field in ("reason", "consequence", "observation"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "must be text"):
                draft_sections([dict(row, **{field: 5})])
        self.assertEqual(draft_sections([dict(row, reason="a\x07b")])[0]["A"], "a\x07b clearance fails")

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


    def test_composition_preserves_observations_and_reuses_unchanged_sections(self):
        rows = [
            dict(id="service", deviation="Build 23 returned 503.", consequence="The queue stopped."),
            dict(id="port", observation="The gauge read 5 bar.", reason="The valve opened."),
            dict(id="sill", deviation="The gap measures 0 mm.", consequence="The faces touch."),
        ]
        for order in ("impact_first", "evidence_first"):
            batches = []
            def writer(payload):
                batches.append(payload["sections"])
                return {item["id"]: {"order": order} for item in payload["sections"]}
            prose, receipt = draft_sections(rows, writer=writer)
            self.assertEqual(len(batches), 1)
            self.assertEqual(receipt["composed"], ["service", "port", "sill"])
            for subject, observation, explanation in [
                ("service", "Build 23 returned 503.", "The queue stopped."),
                ("port", "The gauge read 5 bar.", "The valve opened."),
                ("sill", "The gap measures 0 mm.", "The faces touch.")]:
                self.assertEqual(prose[subject], " ".join(
                    [observation, explanation] if order == "evidence_first" else [explanation, observation]))
            revised = [rows[0], dict(rows[1], observation="The gauge read 4 bar."), rows[2]]
            updated, second = draft_sections(revised, cache=receipt["cache"], writer=writer)
            self.assertEqual(second["reused"], 2)
            self.assertEqual([x["id"] for x in batches[-1]], ["port"])
            self.assertIn("4 bar", updated["port"])
            self.assertNotIn("5 bar", updated["port"])
            invalid = {"service": {"order": "impact_first", "claim": "safe"},
                       "port": "The pressure rose to 6 bar.", "sill": {"order": "omit_evidence"}}
            _, failed = draft_sections(rows, writer=lambda _: invalid)
            self.assertEqual(failed["fallback"], ["service", "port", "sill"])
            self.assertEqual(failed["calls"], 1)
            self.assertFalse(failed["composed"])


if __name__ == "__main__":
    unittest.main()
