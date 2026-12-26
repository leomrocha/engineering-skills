"""Reconcile expected software obligations with observed calls in an isolated fixture."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from harness import software_checks as sc
from harness.state import digest


def calculate():
    return 3 + 5


def service():
    return str(calculate())


def client():
    return "count " + service()


def package():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("count.txt", client())
    return stream


def package_check():
    with ZipFile(package()) as archive:
        return archive.namelist()


def install():
    with TemporaryDirectory() as folder, ZipFile(package()) as archive:
        archive.extract("count.txt", folder)
        return (Path(folder) / "count.txt").read_text()


def recover():
    with TemporaryDirectory() as folder, ZipFile(package()) as archive:
        path = Path(folder) / "count.txt"
        path.write_text("invalid")
        if path.read_text() != client():
            archive.extract("count.txt", folder)
        return path.read_text()


def example(**fields):
    cases = [("core", "implementation", calculate, 8), ("service", "regression", service, "8"),
             ("client", "regression", client, "count 8"), ("bundle", "packaging", package_check, ["count.txt"]),
             ("install", "installation", install, "count 8"), ("recover", "recovery", recover, "count 8")]
    item = dict(id="count", discipline="software", subject="Count package", requirement="Deliver count 8")
    tickets = [dict(id=name, caller=name, test=op.__name__, expected=expected, phase=phase)
               for name, phase, op, expected in cases]
    item["software"] = dict(revision="fixture-v1", changed=["core"],
                            dependencies=dict(core=[], service=["core"], client=["service"], bundle=["client"],
                                              install=["bundle"], recover=["bundle"], independent=[]),
                            inventory=dict(complete=True, revision="fixture-v1", evidence="tests/test_software_checks.py:12"),
                            tickets=tickets, executions=[])
    item.update(fields)
    if "revision" in fields:
        item["software"]["revision"] = item["software"]["inventory"]["revision"] = fields["revision"]
    for name, _, op, _ in cases:
        row = sc.observe(item, name, "run-" + name, "tests/test_software_checks.py:" + str(op.__code__.co_firstlineno), op)
        item["software"]["executions"].append(row)
    return item


class SoftwareChecks(unittest.TestCase):
    def setUp(self):
        self.item = example()
        self.sw = self.item["software"]
        self.runs = self.sw["executions"]

    def read(self, expected):
        value = sc.check(self.item)
        self.assertEqual(value["result"], expected, value)
        return value

    def test_change_reaches_all_callers(self):
        found = self.read("PASS")
        self.assertNotIn("independent", found["affected"])
        self.assertEqual(found["affected"]["service"]["relation"], "direct")
        self.assertEqual(found["affected"]["install"]["relation"], "indirect")
        self.assertEqual(found["coverage"]["passed"], 6)

    def test_cycle_and_diamond(self):
        self.sw["dependencies"]["core"] = ["bundle"]
        self.sw["dependencies"]["recover"].append("client")
        self.assertEqual(self.read("UNKNOWN")["coverage"]["affected"], 6)

    def test_multiple_changes_keep_both_causes(self):
        self.sw["changed"].append("client")
        self.assertEqual(set(self.read("UNKNOWN")["affected"]["bundle"]["roots"]), {"core", "client"})

    def test_two_hundred_is_not_a_traversal_limit(self):
        predecessor = "client"
        for index in range(220):
            name = "caller-" + str(index)
            self.sw["dependencies"][name] = [predecessor]
            predecessor = name
        self.assertIn(predecessor, self.read("UNKNOWN")["affected"])

    def test_malformed_graph(self):
        for value in (None, {}, {"core": None}, {"core": [["invalid"]]}):
            self.sw["dependencies"] = value
            self.read("UNKNOWN")

    def test_partial_inventory(self):
        self.sw["inventory"].update(complete=False, next="cursor", remaining=1)
        self.assertEqual(self.read("UNKNOWN")["continuation"], "cursor")

    def test_changed_requirement(self):
        self.item["requirement"] = "count 9"
        self.assertEqual(len(self.read("UNKNOWN")["excluded"]), 6)

    def test_caller_with_no_ticket(self):
        self.sw["tickets"].pop(2)
        self.assertIn("no ticket for client", self.read("UNKNOWN")["gaps"])

    def test_phase_missing(self):
        self.sw["tickets"].pop()
        self.assertIn("no ticket for recovery", self.read("UNKNOWN")["gaps"])

    def test_missing_revision_or_result(self):
        for key in ("scope", "evidence", "actual", "receipt", "revision"):
            old = self.runs[1].pop(key)
            self.assertEqual(self.read("UNKNOWN")["coverage"]["passed"], 5)
            self.runs[1][key] = old

    def test_no_physical_promotion(self):
        self.item["discipline"] = "mechanical"
        self.read("UNKNOWN")
        with self.assertRaises(ValueError):
            sc.observe(self.item, "core", "run", "log", calculate)

    def test_execution_observes_one_actual_call(self):
        counts = []
        def calculate():
            counts.append("core")
            return 8
        self.runs.append(sc.observe(self.item, "core", "again", "log", calculate))
        self.read("PASS")
        self.read("PASS")
        self.assertEqual(counts, ["core"])

    def test_same_receipt_counts_once(self):
        self.runs.append(self.runs[0])
        self.assertEqual(len(self.read("PASS")["evidence"]), 6)

    def test_unrelated_test_cannot_supply_receipt(self):
        for operation in (recover, service, client):
            with self.assertRaises(ValueError):
                sc.observe(self.item, "core", "run", "log", operation)

    def test_skip(self):
        def calculate():
            raise unittest.SkipTest("unavailable")
        self.runs[0] = sc.observe(self.item, "core", "skip", "log", calculate)
        self.assertEqual(self.read("UNKNOWN")["excluded"][0]["reason"], "skipped")

    def test_error_retains_independent_results(self):
        def calculate():
            raise RuntimeError("unavailable")
        self.runs[0] = sc.observe(self.item, "core", "error", "log", calculate)
        self.assertEqual(self.read("FAIL")["coverage"]["passed"], 5)

    def test_wrong_output_and_conflicting_replay(self):
        def calculate():
            return 0
        correct = self.runs[0]
        self.runs[0] = sc.observe(self.item, "core", "wrong", "log", calculate)
        self.assertEqual(self.read("FAIL")["evidence"][0]["actual"], 0)
        self.runs.append(correct)
        self.read("CONFLICT")

    def test_duplicate_ticket(self):
        self.sw["tickets"].append(self.sw["tickets"][0])
        self.assertIn("duplicate ticket core", self.read("UNKNOWN")["gaps"])

    def test_no_exit_code_substitution(self):
        self.runs[0].pop("actual")
        self.runs[0]["exit_code"] = 0
        self.runs[0]["receipt"] = digest({k: v for k, v in self.runs[0].items() if k != "receipt"})
        self.read("UNKNOWN")

    def test_conflicting_run_identity(self):
        self.runs.append(sc.observe(self.item, "core", "run-core", "another log", calculate))
        self.read("CONFLICT")

    def test_graph_omits_ticket_caller(self):
        self.sw["tickets"].append(dict(self.sw["tickets"][0], id="new", caller="unseen"))
        self.assertIn("unlisted ticket caller unseen", self.read("UNKNOWN")["gaps"])

    def test_changed_procedure(self):
        self.item["procedure_revision"] = "different"
        self.assertEqual(self.read("UNKNOWN")["coverage"]["evaluated"], 0)

    def test_missing_ticket_execution(self):
        self.runs.pop()
        self.assertIn("no current execution for recover", self.read("UNKNOWN")["gaps"])

    def test_observation_preserves_scope_before_mutation(self):
        def calculate():
            self.sw["revision"] = "changed"
            return 8
        self.runs[0] = sc.observe(self.item, "core", "different", "log", calculate)
        self.assertEqual(self.runs[0]["revision"], "fixture-v1")
        self.read("UNKNOWN")

    def test_bad_inventory_dates(self):
        self.item["date"] = "2030-01-01"
        self.sw["inventory"]["valid_until"] = "2030-01-01"
        self.assertEqual(self.read("UNKNOWN")["validity"][0]["validity"], "EXPIRED")

    def test_outer_revision_differs(self):
        self.item["revision"] = "v2"
        self.read("UNKNOWN")
