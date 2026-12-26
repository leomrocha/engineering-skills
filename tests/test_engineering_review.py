"""Exercise the same engineering review from the library and terminal."""
import json
import unittest
from harness import engineering_review
try:
    from .test_discipline_checks import item
    from .test_software_checks import example
    from .test_dreamon import Project
except ImportError:
    from test_discipline_checks import item
    from test_software_checks import example
    from test_dreamon import Project


def review():
    entries = [example(), item(), item("electrical", value=21)]
    entries[1]["id"] = "fit"
    entries[2]["id"] = "loss"
    for entry in entries:
        entry.update(reasoning="The procedure fixes the test conditions.",
                     alternatives=["Repeat at another load"], conclusion="Check the named limit.",
                     proposition="Retest after adjustment.", verification="Compare the next reading.",
                     sources=["a"], evidence=[dict(kind="source-claim", text="Use the fixture.", source="a")])
    inventory = [{k: e[k] for k in ("id","subject","requirement","discipline")} for e in entries]
    return dict(subject="Fixture controller", intention="Check the controller and two independent limits.",
                purpose="audit", audience="engineer", inventory=inventory, items=entries,
                sources=[dict(id="a", name="Fixture checks", locator="section 1")])


class Review(unittest.TestCase):
    def setUp(self):
        self.review = review()

    def check(self):
        md, result = engineering_review.assess(self.review)
        self.md = md
        self.report = result
        return result["decisions"]

    def test_independent_results(self):
        rows = self.check()
        self.assertEqual([r["result"] for r in rows], ["PASS","PASS","FAIL"])
        self.assertEqual(rows[1]["physical_validation"], "UNDETERMINED")
        self.assertIsNone(self.report["owner_acceptance"])
        self.assertFalse(self.report["gaps"], self.report)

    def test_incomplete_software(self):
        self.review["items"][0]["software"]["executions"].pop()
        self.assertEqual([r["result"] for r in self.check()], ["UNKNOWN","PASS","FAIL"])

    def test_missing_decision(self):
        self.review["items"].pop(1)
        self.assertEqual(self.check()[1]["first_missing"], "missing decision")
        self.assertIn("clearance", self.md)

    def test_inventory_order(self):
        self.review["items"].reverse()
        self.assertEqual(self.check()[0]["id"], "count")

    def test_wrong_protocol(self):
        self.review["inventory"][1]["procedure_revision"] = "obsolete"
        self.assertEqual(self.check()[1]["result"], "UNKNOWN")

    def test_duplicate(self):
        self.review["items"].append(self.review["items"][2])
        self.assertEqual(self.check()[2]["first_missing"], "ambiguous identifier")

    def test_unlisted(self):
        self.review["inventory"].pop()
        self.assertEqual(self.check()[2]["first_missing"], "unlisted decision")

    def test_inventory_loss(self):
        self.review["inventory"].clear()
        self.check()
        self.assertIn("independent requirement inventory", self.report["gaps"])

    def test_invalid_claim(self):
        self.review["items"][1]["evidence"][0]["kind"] = "inference"
        self.assertIn("inference basis", self.check()[1]["missing"])

    def test_contradiction(self):
        self.review["items"][2].update(counterevidence="Second reading", verdict="PASS",
                                      conclusion="This reading passes.")
        self.assertIn("resolution of contrary evidence", self.check()[2]["missing"])
        self.assertNotIn("This reading passes.", self.md)

    def test_lost_reference(self):
        self.review["sources"][0].pop("locator")
        self.assertIn("source name and locator", self.check()[0]["missing"])

    def test_missing_calculation(self):
        self.review["inventory"][2]["required"] = ["calculation"]
        self.review["items"][2]["calculation"] = dict(result=0)
        missing = self.check()[2]["missing"]
        self.assertIn("calculation inputs", missing)
        self.assertNotIn("calculation result", missing)

    def test_private(self):
        self.review["items"][1]["private"] = True
        self.assertEqual(len(self.check()), 2)
        self.assertNotIn("clearance", self.md)

    def test_knowledge_gap(self):
        entry = self.review["items"][1]
        entry.pop("physical")
        entry["need"] = dict(kb="fixture", question="Which gauge?", target="spec",
                             evidence=dict(checked=["project","kb","procedures","sources"],
                                           checks=dict(inventory="pass", access="pass", configuration="pass",
                                                       integration="pass", selection="pass", method="missing")))
        self.assertTrue(self.check()[1]["need"]["diagnosis"]["eligible"])

    def test_malformed_row(self):
        self.review["items"][1]["evidence"] = [dict(kind=[], text="malformed")]
        self.assertEqual(self.check()[2]["result"], "FAIL")

    def test_boundary_uncertainty(self):
        self.review["items"][1]["physical"]["observation"]["uncertainty"] = 0.1
        self.assertEqual(self.check()[1]["result"], "INCONCLUSIVE")

    def test_date_mismatch(self):
        self.review["date"] = "2030-01-01"
        self.review["items"][0]["date"] = "2031-01-01"
        self.assertEqual(self.check()[0]["first_missing"], "question date differs")


class Reader(Project):
    def test_cli_mixed(self):
        payload = dict(request_id="mixed", original_request="Check controller limits", engineering_review=review())
        answer = self.eng("report", record=payload)
        self.assertEqual(answer["engineering_review"]["checked"], 3)
        self.assertEqual(answer["markdown"].count("## Bibliography"), 1)
        self.assertTrue(answer["markdown"].startswith("# Fixture controller"))

    def test_cli_omission(self):
        payload = review()
        payload["items"].pop()
        answer = self.eng("report", record=dict(request_id="missing", original_request="Check", engineering_review=payload))
        self.assertEqual(answer["status"], "REVIEW")
        self.assertIn("missing decision",answer["markdown"])

    def test_markdown(self):
        given = dict(request_id="render", original_request="Check", engineering_review=review())
        value = self.run_program("scripts/eng_sk.py", "report", "--view", "markdown", text=json.dumps(given))
        self.assertIn("## Bibliography", value.stdout)
        self.assertNotIn("executions", value.stdout)

    def test_project_figure_receipts(self):
        from harness.state import Store, digest
        from harness.reporting import IMAGE_SIGNATURES
        signature = next(data for fmt, data, _ in IMAGE_SIGNATURES if fmt.lower() == "png")
        (self.root / "spot.png").write_bytes(signature)
        for role, name, pin, expected in (
                ("overview", "spot.png", digest(signature), True),
                ("location", "spot.png", digest(signature), True),
                ("detail", "spot.png", digest(signature), True),
                ("detail", "absent.png", digest(signature), False),
                ("detail", "spot.png", "0"*64, False),
                ("detail", "../spot.png", digest(signature), False),
                ("detail", "spot.png", digest(signature), False)):
            data = review()
            pic = dict(role=role, path=name, sha256=pin, relevant=True, caption="Gauge location")
            if role == "detail" and name == "spot.png" and not expected and pin == digest(signature):
                pic["private"] = True
            data["items"][1].update(illustrations=[pic])
            text, result = engineering_review.assess(data, project=Store(self.root))
            self.assertEqual("Gauge location" in text, expected, result)


class Delivery(unittest.TestCase):
    def verify(self, *receipts, **change):
        value = review()
        scope = dict(project="project", event="startup", revision="R1", consumer="host")
        row = value["items"][0]
        row.pop("software")
        for r in (value["inventory"][0], row):
            r.update(method="event-delivery", delivery_scope=scope)
        row["receipts"] = [dict(scope, locator="fixture:1", delivered=v) for v in receipts]
        if receipts:
            row["receipts"][0].update(change)
        md, result = engineering_review.assess(value)
        self.assertEqual(result["decisions"][2]["result"], "FAIL")
        return result["decisions"][0]["result"]

    def test_delivery_success(self):
        self.assertEqual(self.verify(True), "PASS")

    def test_delivery_failure(self):
        self.assertEqual(self.verify(False), "FAIL")

    def test_consistent_replay(self):
        self.assertEqual(self.verify(True, True), "PASS")

    def test_no_receipt(self):
        self.assertEqual(self.verify(), "UNKNOWN")

    def test_conflicting(self):
        self.assertEqual(self.verify(False, True), "CONFLICT")

    def test_wrong_scope(self):
        for key in ("project", "event", "revision", "consumer", "locator"):
            self.assertEqual(self.verify(True, **{key:""}), "UNKNOWN")

    def test_missing_receipt_once(self):
        from harness import reporting
        for position in range(3):
            data = review()
            data["items"].pop(position)
            value = reporting.report(dict(request_id="missing", original_request="Check", engineering_review=data))
            self.assertEqual(value["markdown"].count("missing decision"), 1)
