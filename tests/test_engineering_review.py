"""Exercise the same engineering review from the library and terminal."""
import json
import unittest
from copy import deepcopy
from shutil import copyfile
from unittest.mock import patch
from harness import engineering_review
try:
    from .test_discipline_checks import item
    from . import test_software_checks as software_fixture
    from .test_dreamon import Project
except ImportError:
    from test_discipline_checks import item
    import test_software_checks as software_fixture
    from test_dreamon import Project


def review():
    entries = [software_fixture.example(), item(), item("electrical", value=21)]
    entries[1]["id"] = "fit"
    entries[2]["id"] = "loss"
    for entry in entries:
        entry.update(reasoning="The procedure fixes the test conditions.",
                     alternatives=["Repeat at another load"], conclusion="Check the named limit.",
                     proposition="Retest after adjustment.", verification="Compare the next reading.",
                     sources=["a"], evidence=[dict(kind="source-claim", text="Use the fixture.", source="a")])
    inventory = [{k: e[k] for k in ("id","subject","requirement","discipline")} for e in entries]
    for duty, entry in zip(inventory[1:], entries[1:]):
        physical = entry["physical"]
        procedure = physical["procedure"]
        procedure.update(subject=entry["subject"], requirement=entry["requirement"])
        physical["observation"]["subject"] = entry["subject"]
        for field in ("quantity", "unit", "method", "conditions", "limits"):
            duty[field] = deepcopy(procedure[field])
        duty.update(procedure_id=procedure["id"], procedure_revision=procedure["revision"])
    return dict(subject="Fixture controller", intention="Check the controller and two independent limits.",
                purpose="audit", audience="engineer", inventory=inventory, items=entries,
                sources=[dict(id="a", name="Fixture checks", locator="section 1"),
                         *[dict(id=ident, name="Fixture checks", locator=locator) for ident, locator in (
                             ("procedure", "Fixture requirements §2"), ("observation", "Fixture reading 1"),
                             ("limit", "Fixture requirements §1"))]])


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
        self.assertEqual([r["result"] for r in rows], ["UNKNOWN","PASS","FAIL"])
        self.assertEqual(rows[1]["physical_validation"], "UNDETERMINED")
        self.assertIsNone(self.report["owner_acceptance"])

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

    def test_inventory_quantity_conditions_and_component_bind_physical_evidence(self):
        for field, value in (("quantity", "diameter"), ("conditions", {"state": "unloaded"}),
                             ("subject", "Other bearing"), ("revision", "R2")):
            with self.subTest(field=field):
                self.review = review()
                physical = self.review["items"][1]["physical"]
                for evidence in (physical["procedure"], physical["observation"]):
                    evidence[field] = value
                self.assertEqual([r["result"] for r in self.check()], ["UNKNOWN", "UNKNOWN", "FAIL"])

    def test_units_do_not_override_independent_inventory(self):
        self.review["inventory"][1]["unit"] = self.review["items"][1]["unit"] = "m"
        self.assertIn("inventory unit differs from the procedure", self.check()[1]["missing"])
        self.assertEqual(self.report["decisions"][1]["result"], "UNKNOWN")

    def test_different_limit_cannot_prove_duty(self):
        row = self.review["items"][1]["physical"]
        row["procedure"]["limits"][0]["value"] = 0.01
        self.assertIn("procedure limits differ from the inventory", self.check()[1]["missing"])
        self.assertEqual(self.report["decisions"][1]["result"], "UNKNOWN")

    def test_missing_independent_scope_stays_unknown(self):
        self.review["inventory"][1].pop("quantity")
        self.assertEqual(self.check()[1]["result"], "UNKNOWN")

    def test_observation_conversion_requires_explicit_compatible_units(self):
        obs = self.review["items"][1]["physical"]["observation"]
        obs.update(unit="m", value="0.0001", uncertainty={"value": 0, "unit": "m"})
        self.assertEqual(self.check()[1]["result"], "UNKNOWN")
        obs["conversion"] = {"from": "m", "to": "mm"}
        self.assertEqual(self.check()[1]["result"], "PASS")
        obs["uncertainty"]["value"] = "0.00001"
        self.assertEqual(self.check()[1]["result"], "INCONCLUSIVE")
        obs.update(unit="mV", conversion={"from": "mV", "to": "mm"})
        self.assertEqual(self.check()[1]["result"], "UNKNOWN")
        self.assertEqual(self.report["decisions"][2]["result"], "FAIL")

    def test_nested_objection_preserves_independent_outcomes(self):
        item = self.review["items"][1]
        objection = dict(kind="counterevidence", text="Second reading disagrees", source="a")
        item["evidence"][0]["support"] = {"readings": [[objection]]}
        item["resolution"] = "The first reading is preferred."
        self.assertEqual([r["result"] for r in self.check()], ["UNKNOWN", "CONFLICT", "FAIL"])
        objection["scope"] = {"subject": "Adjacent bearing"}
        self.assertEqual(self.check()[1]["result"], "CONFLICT")
        self.review["sources"][0]["scope"] = deepcopy(objection["scope"])
        self.assertEqual(self.check()[1]["result"], "PASS")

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

    def test_cli_withholds_nested_observation_and_derived_text(self):
        data = review()
        row = data["items"][1]
        marker = "fixture-hidden-reading"
        row["physical"]["observation"].update(private=True, source=marker)
        for field in ("conclusion", "reasoning", "verification", "proposition"):
            row[field] = marker
        data["conclusion"] = marker
        result = self.eng("report", record=dict(request_id="private", original_request="Check limits",
                                                engineering_review=data))
        checks = result["engineering_review"]["decisions"]
        self.assertEqual([r["result"] for r in checks], ["UNKNOWN", "UNKNOWN", "FAIL"])
        self.assertNotIn("evidence_digest", checks[1])
        self.assertNotIn(marker, json.dumps(result))

    def test_cli_withholds_nonpermitted_reference_and_its_reading(self):
        data = review()
        marker = "fixture-withdrawn-source"
        data["sources"].append(dict(id="withdrawn", name=marker, locator=marker, permitted=False))
        data["items"][1]["physical"]["observation"]["source"] = marker
        data["items"][1]["evidence"][0]["metadata"] = {"source": {"id": "withdrawn", "text": marker}}
        data["items"][1]["evidence"][0]["text"] = marker
        result = self.eng("report", record=dict(request_id="withdrawn", original_request="Check limits",
                                                engineering_review=data))
        self.assertEqual([r["result"] for r in result["engineering_review"]["decisions"]],
                         ["UNKNOWN", "UNKNOWN", "FAIL"])
        self.assertNotIn(marker, json.dumps(result))

    def test_visibility_uses_full_item_context_for_nested_conditions(self):
        data = review()
        marker = "fixture-hidden-condition"
        row = data["items"][1]
        row["verdict"] = "PASS"
        for parent in (data["inventory"][1], row["physical"]["procedure"], row["physical"]["observation"]):
            parent["conditions"]["location"] = marker
        layers = ([dict(field="conditions", action="hide", when=dict(field="verdict", equals="PASS"))],
                  [dict(field="conditions", action="show")])
        md, result = engineering_review.assess(data, layers=layers)
        self.assertEqual([r["result"] for r in result["decisions"]], ["UNKNOWN", "UNKNOWN", "FAIL"])
        self.assertNotIn(marker, md + json.dumps(result))

    def test_cli_uses_owner_registered_executions_and_pins_inventory(self):
        from harness import dreamon_evidence
        from harness.state import Store

        payload = review()
        row = payload["items"][0]
        row["conditions"] = {"platform": "fixture"}
        row["software"]["executions"] = []
        scope = dict(component=row["subject"], conditions=row["conditions"], requirement=row["requirement"],
                     revision=row["software"]["revision"], dependencies=row["software"]["dependencies"])
        request = dict(request_id="software", original_request="Check the package", engineering_review=payload)
        with patch.dict("os.environ", self.env):
            store = Store(self.root)
            for ticket in row["software"]["tickets"]:
                operation = getattr(software_fixture, ticket["test"])
                locator = dreamon_evidence.observe_check(store, "fixture-observation", scope, row,
                                                         ticket["id"], ticket["id"], operation)
                observation = store.snapshot()["dreamon_checks"][locator]["execution"]
                row["software"]["executions"].append(observation)
        answer = self.eng("report", record=request)["engineering_review"]["decisions"]
        self.assertEqual([r["result"] for r in answer], ["PASS", "PASS", "FAIL"])
        row["software"]["tickets"][0]["expected"] = 9
        answer = self.eng("report", record=request)["engineering_review"]["decisions"]
        self.assertEqual([r["result"] for r in answer], ["UNKNOWN", "PASS", "FAIL"])

    def test_package_producer_retains_the_normal_check_result(self):
        from harness import dreamon_evidence, software_checks
        from harness.state import Store
        from scripts import package

        manifest = package.manifest()
        names = {"engineering-package.json", package.ROUTE_SECTIONS,
                 *(row["path"] for row in package.indexed_components(manifest).values())}
        for name in names:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(package.ROOT / name, target)
        with patch.dict("os.environ", self.env):
            store = Store(self.root)
            receipt = software_checks.observe_route_inventory(store, "route-case", "run-1")
            proofs = store.snapshot()["dreamon_checks"]
            execution = proofs[receipt]["execution"]
            self.assertIs(execution["actual"], True)
            self.assertIn(execution["receipt"], software_checks.owner_execution_ids(store))
            (self.root / package.ROUTE_SECTIONS).write_text("{}")
            next_receipt = software_checks.observe_route_inventory(store, "route-case", "run-2")
            retry = store.snapshot()["dreamon_checks"][next_receipt]["execution"]
            self.assertEqual(retry["state"], "error")
            self.assertEqual(store.snapshot()["dreamon_checks"][receipt]["execution"], execution)
            copyfile(package.ROOT / package.ROUTE_SECTIONS, self.root / package.ROUTE_SECTIONS)
            scope, _, _, _ = software_checks.route_inventory_check(store)
            source = {"observations": [{"id": "reviewed-route", "scope": scope, "prior_remedy": {"scope": scope}}]}
            self.assertEqual(dreamon_evidence.verify_route_observations(store, source, permit=lambda: "denied"), [])
            matched, = dreamon_evidence.verify_route_observations(store, source, permit=lambda: None)
            assessed = dreamon_evidence.finalize_checks(store, store.snapshot(), source)
            proof, = assessed["observations"][0]["verification_receipts"]
            self.assertEqual((proof["result"], proof["evidence"]), ("PASS", [matched]))
            self.assertEqual(dreamon_evidence.verify_route_observations(store, source), [])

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
