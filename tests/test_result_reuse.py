"""One verified calculation serves distinct decisions, and unchanged evidence keeps its result."""

from contextlib import closing
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "kb")]
from harness import operations, registry  # noqa: E402
from harness.state import Store, digest  # noqa: E402

# Each result holds a random mark. An equal mark in two requests proves that the program ran one time.
PROGRAM = "import json, os, sys\ngiven = json.load(open(sys.argv[1]))\nprint(json.dumps(dict({body}, mark=os.urandom(8).hex())))\n"
ALIAS = "project.shop." + hashlib.sha256(b"kb/shop.sqlite3").hexdigest()[:16]


def amount(value, unit):
    return dict(value=value, unit=unit)


# Invented calculations of three subjects. The last value of each row is one input in another unit.
FLOW = ("pump-flow", "mechanical-engineer", "flow", dict(speed=amount(3, "mm")), "given['speed']['value'] * 2", 6,
        dict(speed=amount(0.3, "cm")))
DROP = ("cable-drop", "electrical-engineer", "drop", dict(length=amount(10, "m"), current=amount(2, "A")),
        "given['length']['value'] * given['current']['value']", 20, dict(current=amount(2000, "mA")))
COPY = ("table-copy", "software-engineer", "time", dict(rows=5000, delay=amount(20, "ms")),
        "given['rows'] * given['delay']['value']", 100000, dict(rows=5000.0, delay=amount(0.02, "s")))


class Project(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        home = Path(workspace.name).resolve()
        self.project = home / "p"
        (self.project / "kb").mkdir(parents=True)
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "private"),
                                 XDG_CONFIG_HOME=str(home / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)

    def contract(self, known=FLOW, **changes):
        name, role, field, given, body, expected, _ = known
        (self.project / f"{field}.py").write_text(PROGRAM.format(body=f"{field}={body}"))
        inputs = [dict(name=key, type="number", **({"unit": value["unit"]} if isinstance(value, dict) else {}))
                  for key, value in given.items()]
        spec = dict(
            operation=name, role=role, entry=f"{field}.py", term="pump", source="Invented note", owner="author", aliases=[],
            conditions={"site": "A"}, checks=[field], cases=[dict(input=given, expected={field: expected})],
            definition=dict(goal=f"Give the {field}", inputs=inputs, outputs=[dict(name=field, type="number")]),
            calculation=dict(access="read-only", deterministic=True, inputs=list(given), assumptions={}, formula=body,
                             result_reference=field))
        return copy.deepcopy(spec | changes)

    def ready(self, known=FLOW, **changes):
        return self.activate(self.contract(known, **changes))

    def activate(self, spec):
        receipt = registry.stage(self.store, spec)
        current = self.store.snapshot()["active"].get(spec["operation"])
        if current != receipt["revision"]:
            registry.activate(self.store, spec["operation"], receipt["revision"], current, "reviewer")
        return receipt

    def request(self, ident, known=FLOW, *, conditions=None, fields=(), **given):
        data = dict(known[3], object="part 1", purpose="size the part", input_revision="R1") | given
        return dict(request_id=ident, conditions=conditions or {"site": "A"},
                    input={key: value for key, value in data.items() if value is not None}, **dict(fields))

    def run_job(self, ident, known=FLOW, **given):
        prepared = operations.prepare(self.store, known[0], self.request(ident, known, **given))
        return operations.run(self.store, ident) if prepared["status"] == "PENDING" else prepared

    def command(self, *args, data=None, code=0):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), *args],
                              capture_output=True, text=True, cwd=self.project, input=json.dumps(data))
        self.assertEqual(done.returncode, code, done.stderr[-800:] + done.stdout[:800])
        return json.loads(done.stderr if code == 2 else done.stdout)

    def change_state(self, action):
        with self.store.transaction() as state:
            action(state)

    def differs(self, job):
        self.assertEqual((job["status"], job["calculation_record"]["invocation_count"]), ("VERIFIED", 1), job.get("gap"))
        return job["calculation_record"].get("not_reused", {}).get("differs")


class Purposes(Project):
    def test_another_purpose_and_an_equal_quantity_use_one_run_in_three_subjects(self):
        for known in (FLOW, DROP, COPY):
            with self.subTest(known[0]):
                receipt = self.command("stage", data=self.contract(known))
                self.assertEqual((receipt["purpose"], "purpose_note" in receipt), ("shared", False))
                self.command("activate", known[0], receipt["revision"], "--reviewer", "reviewer")
                first, second, third = (self.command("execute", known[0], data=self.request(
                    f"{known[0]}-{number}", known, **given)) for number, given in enumerate(
                        ({}, dict(purpose="order the material"), known[6])))
                record = second["calculation_record"]
                self.assertEqual((first["calculation_record"]["purpose"], first["calculation_record"]["invocation_count"]),
                                 ("size the part", 1))
                self.assertNotIn("not_reused", first["calculation_record"])
                self.assertEqual((record["purpose"], record["invocation_count"]), ("order the material", 0))
                stored = self.store.snapshot()["jobs"][first["request_id"]]
                self.assertEqual(record["reused_from"], dict(
                    request_id=first["request_id"], receipt_digest=digest(stored), result_digest=digest(first["result"]),
                    purpose="size the part"))
                self.assertEqual((second["result"], second["checks"], second["status"]), (first["result"], first["checks"], "VERIFIED"))
                self.assertEqual((third["result"], third["calculation_record"]["invocation_count"]), (first["result"], 0))
                self.assertEqual(second["request"]["input"]["purpose"], "order the material")
                shown = self.command("status", second["request_id"])
                self.assertEqual(shown["calculation_record"], record)

    def test_each_changed_part_runs_the_program_and_has_its_name(self):
        self.ready()
        first = self.run_job("base")
        for number, (given, names) in enumerate((
                (dict(speed=amount(4, "mm")), ["input.speed"]), (dict(note=dict(page=2)), ["input.note"]),
                (dict(input_revision="R2"), ["input_revision"]), (dict(object="part 2"), ["object"]),
                (dict(function="drain"), ["function"]), (dict(occurrence="second"), ["occurrence"]),
                (dict(interface="flange"), ["interface"]), (dict(purpose=None), ["input.purpose"]),
                (dict(purpose=7), ["input.purpose"]))):
            with self.subTest(names=names, given=given):
                # Each request differs from the base in one part, and the base is the nearest earlier result.
                self.change_state(lambda state: [state["jobs"].pop(key) for key in list(state["jobs"]) if key != "base"])
                job = self.run_job(f"other-{number}", **given)
                self.assertEqual(self.differs(job), names)
                self.assertEqual(job["calculation_record"]["not_reused"]["request_id"], "base")
                self.assertNotEqual(job["result"]["mark"], first["result"]["mark"])

    def test_a_return_to_an_earlier_state_gives_the_result_of_that_state(self):
        self.ready()
        states = [amount(3, "mm"), amount(4, "mm"), amount(0.3, "cm")]
        jobs = [self.run_job(f"state-{number}", speed=value) for number, value in enumerate(states)]
        self.assertEqual([job["calculation_record"]["invocation_count"] for job in jobs], [1, 1, 0])
        self.assertEqual(jobs[2]["result"], jobs[0]["result"])
        self.assertEqual(self.differs(self.run_job("next", speed=amount(5, "mm"))), ["input.speed"])

    def test_the_procedure_the_host_the_policy_and_the_stage_have_names(self):
        self.ready()
        first = self.run_job("one")
        other = self.contract()
        other["cases"].append(dict(input=dict(speed=amount(5, "mm")), expected=dict(flow=10)))
        self.activate(other)
        self.assertEqual(self.differs(self.run_job("two")), ["procedure"])
        job = self.store.snapshot()["jobs"]["two"]
        state = self.store.snapshot()
        contract = state["stages"][job["revision"]]["contract"]
        basis = operations.calculation_basis(state, job, contract, True)
        for name, value in dict(policy="p", evidence="e", route=["route", 2], artifact_revision="B", prerequisites=dict(a="1"), conditions={}).items():
            self.assertEqual(operations.basis_differences(state, contract, basis, dict(basis, **{name: value})), [name])
        state["stages"]["moved"] = dict(state["stages"][job["revision"]], host="another")
        self.assertEqual(operations.basis_differences(state, contract, basis, dict(basis, procedure="moved")), ["host"])
        self.assertNotEqual(first["revision"], job["revision"])

    def test_a_declared_purpose_stays_an_input(self):
        ways = dict(calculation=lambda spec: spec["calculation"]["inputs"].append("purpose"),
                    definition=lambda spec: spec["definition"]["inputs"].append(dict(name="purpose", type="text", required=False)),
                    require_input=lambda spec: spec.update(require_input={"purpose": "size the part"}))
        for name, change in ways.items():
            with self.subTest(name):
                spec = self.contract(operation="flow-" + name)
                change(spec)
                self.assertEqual(self.activate(spec)["purpose"], "input")
                known = ("flow-" + name, *FLOW[1:])
                self.run_job(name + "-1", known)
                if name != "require_input":
                    self.assertEqual(self.differs(self.run_job(name + "-2", known, purpose="order")), ["input.purpose"])
                same = self.run_job(name + "-3", known)
                self.assertEqual(same["calculation_record"]["reused_from"]["request_id"], name + "-1")

    def test_a_case_that_needs_the_purpose_keeps_the_complete_input(self):
        spec = self.contract()
        (self.project / "flow.py").write_text(PROGRAM.format(
            body="flow=given['speed']['value'] * dict(size=2, order=3)[given['purpose']]"))
        spec["cases"] = [dict(input=dict(speed=amount(3, "mm"), purpose="order"), expected=dict(flow=9)),
                         dict(input=dict(speed=amount(3, "mm"), purpose="size"), expected=dict(flow=6))]
        receipt = self.activate(spec)
        self.assertEqual((receipt["purpose"], "purpose_note" in receipt), ("input", True))
        self.assertEqual(self.run_job("size", purpose="size")["result"]["flow"], 6)
        order = self.run_job("order", purpose="order")
        self.assertEqual((order["result"]["flow"], self.differs(order)), (9, ["input.purpose"]))
        spec["cases"][0]["expected"] = dict(flow=1)
        with self.assertRaisesRegex(ValueError, "unexpected result at flow"):
            registry.stage(self.store, spec)

    def test_a_program_that_reads_an_undeclared_purpose_with_a_default_gets_it(self):
        bodies = dict(get="flow=given['speed']['value'] * (3 if given.get('purpose') == 'order' else 2)",
                      member="flow=given['speed']['value'] * (3 if 'order' in given.get('pur' 'pose', '') else 2)",
                      unpacked="flow=(lambda speed, purpose=None, **rest: speed['value'] * (3 if purpose == 'order' else 2))(**given)")
        for name, body in bodies.items():
            with self.subTest(name):
                known = ("flow-" + name, *FLOW[1:])
                spec = self.contract(known)
                (self.project / "flow.py").write_text(PROGRAM.format(body=body))
                receipt = self.activate(spec)
                self.assertEqual(receipt["purpose"], "input")
                self.assertIn("flow.py names purpose, and the contract does not", receipt["purpose_note"])
                first, second = self.run_job(name + "-1", known), self.run_job(name + "-2", known, purpose="order")
                self.assertEqual((first["result"]["flow"], second["result"]["flow"]), (6, 9))
                self.assertEqual(self.differs(second), ["input.purpose"])
                self.assertEqual(self.run_job(name + "-3", known, object="part 1")["calculation_record"]["reused_from"]["request_id"],
                                 name + "-1")

    def test_a_stage_that_missed_the_purpose_of_the_program_shares_nothing_more(self):
        spec = self.contract()
        (self.project / "flow.py").write_text(PROGRAM.format(
            body="flow=given['speed']['value'] * (3 if given.get('purpose') == 'order' else 2)"))
        with patch.object(registry, "purpose_readers", return_value=[]):
            self.assertEqual(self.activate(spec)["purpose"], "shared")
            self.assertEqual(self.run_job("one", purpose="order")["result"]["flow"], 6)
        job = self.run_job("two", purpose="order", object="part 1")
        self.assertEqual((job["result"]["flow"], self.differs(job)), (9, ["input.purpose"]))

    def test_a_comment_and_a_description_do_not_read_the_purpose(self):
        spec = self.contract()
        (self.project / "flow.py").write_text('"""The purpose of this file: a flow."""\n# Each purpose has one flow.\n' + PROGRAM.format(
            body="flow=given['speed']['value'] * 2, names=sorted(given)"))
        receipt = self.activate(spec)
        self.assertEqual((receipt["purpose"], "purpose_note" in receipt), ("shared", False))
        first, second = self.run_job("one"), self.run_job("two", purpose="order")
        self.assertEqual(first["result"]["names"], ["input_revision", "object", "speed"])
        self.assertEqual(second["result"], first["result"])

    def test_the_purpose_of_the_input_comes_before_the_one_of_the_conditions(self):
        conditions = dict(site="A", purpose="torque table")
        self.ready(conditions=conditions)
        first, second, third = (self.run_job(ident, conditions=conditions, purpose=purpose) for ident, purpose in (
            ("one", "select the bolt"), ("two", "check the bearing"), ("three", None)))
        self.assertEqual([job["calculation_record"]["purpose"] for job in (first, second, third)],
                         ["select the bolt", "check the bearing", "torque table"])
        self.assertEqual(second["calculation_record"]["reused_from"]["purpose"], "select the bolt")

    def test_a_new_route_text_keeps_a_verified_result_and_stops_a_prepared_request(self):
        self.ready()
        first = self.run_job("one")
        operations.prepare(self.store, FLOW[0], self.request("waiting", purpose="sell"))
        present = operations.route
        with patch.object(operations, "route", lambda *args, **more: dict(present(*args, **more), version="next")):
            self.assertEqual(operations.run(self.store, "one")["result"], first["result"])
            self.assertEqual(self.run_job("two", purpose="order")["calculation_record"]["reused_from"]["request_id"], "one")
            with self.assertRaisesRegex(ValueError, "route changed"):
                operations.run(self.store, "waiting")
            self.change_state(lambda state: state["jobs"]["one"].update(route_digest="0" * 64))
            with self.assertRaisesRegex(ValueError, "route changed"):
                operations.run(self.store, "one")

    def refusal(self, ident, **changes):
        """The text that `eng_sk execute` and the action service give for a prepared request after a change of the route."""
        present = operations.route

        def changed(*args, **more):
            result = copy.deepcopy(present(*args, **more))
            for name, value in changes.items():
                result[name] = result[name] | value if type(value) is dict else value
            return result

        with patch.object(operations, "route", changed), self.assertRaises(ValueError) as caught:
            operations.run(self.store, ident)
        return operations.safe_failure(caught.exception)["reason"]

    def test_a_changed_route_names_its_files_and_the_next_call(self):
        self.ready()
        operations.prepare(self.store, FLOW[0], self.request("waiting"))
        end = ". Send the same request with a new request ID"
        manifest = operations.package.manifest()
        for role in ("mechanical-engineer", "software-engineer"):
            for name in operations.route(role, "local-retrieval")["skill_digests"]:
                self.assertEqual(self.refusal("waiting", skill_digests={name: "0"}),
                                 f"route changed: skills/{name}/SKILL.md differs from the preparation" + end)
        profile = next(row["path"] for row in manifest["components"] if row["id"] == FLOW[1])
        self.assertEqual(self.refusal("waiting", route=dict(profile="other")), f"route changed: {profile} differs from the preparation" + end)
        self.assertEqual(self.refusal("waiting", route=dict(profile="other"), skill_digests={"knowledge-search": "0"}),
                         f"route changed: skills/knowledge-search/SKILL.md, {profile} differ from the preparation" + end)
        self.assertEqual(self.refusal("waiting", version="next"), "route changed: the preparation used package version "
                         f"{manifest['version']}, and the present version is next" + end)
        self.assertEqual(self.refusal("waiting", route=dict(mode="other")), "route changed: the route field mode differs from the preparation" + end)
        self.change_state(lambda state: state["route_texts"].clear())
        self.assertEqual(self.refusal("waiting", version="next"), "route changed: the journal holds no route text of the preparation, "
                         "so the changed file is unknown" + end)
        self.assertEqual(self.run_job("waiting")["status"], "VERIFIED")
        self.assertEqual(self.run_job("next")["status"], "VERIFIED")

    def test_a_state_of_an_earlier_version_keeps_its_rule_until_the_next_stage(self):
        spec = self.contract()
        revision = self.activate(spec)["revision"]
        self.change_state(lambda state: state.pop("calculation_inputs"))
        first = self.run_job("one")
        self.assertNotIn("calculation_input", first)
        self.assertEqual(self.differs(self.run_job("two", purpose="order")), ["input.purpose"])
        self.assertEqual(self.run_job("three", object="part 1")["calculation_record"]["invocation_count"], 0)
        self.assertEqual(registry.stage(self.store, spec)["revision"], revision)
        # The program of an earlier run got the purpose, so its result serves this purpose only.
        self.assertEqual(self.differs(self.run_job("four", purpose="sell")), ["input.purpose"])
        self.assertEqual(self.run_job("five", purpose="store")["calculation_record"]["reused_from"]["request_id"], "four")
        self.assertEqual(self.run_job("six", purpose="order")["calculation_record"]["reused_from"]["request_id"], "four")

    def test_a_procedure_in_steps_shares_its_result(self):
        spec = self.contract()
        spec["definition"]["steps"] = [dict(id="only", action="Give the flow.", entry="flow.py", inputs=["speed"], needs=[],
                                            outputs=[dict(name="flow", type="number")])]
        self.activate(spec)
        first, second = self.run_job("one"), self.run_job("two", purpose="order")
        self.assertEqual((second["result"], second["calculation_record"]["reused_from"]["request_id"]), (first["result"], "one"))
        self.assertEqual([row["state"] for row in second["steps"]], ["reused"])

    def test_two_results_of_one_basis_are_a_conflict(self):
        self.ready()
        self.run_job("one")
        again = operations.prepare(self.store, FLOW[0], self.request("two", purpose="order", fields=dict(
            recheck=dict(previous_request_id="one", reason="a second reading"))))
        self.assertEqual(operations.run(self.store, again["request_id"])["calculation_record"]["invocation_count"], 1)
        job = self.run_job("three", purpose="sell")
        self.assertEqual((job["status"], [row["request_id"] for row in job["calculation_candidates"]]), ("CONFLICT", ["one", "two"]))

    def test_a_rejected_or_changed_source_serves_no_request(self):
        self.ready()
        for number, (change, reason) in enumerate((
                (lambda jobs: jobs["one"].update(engineering_verdict="REJECTED"), "result rejected"),
                (lambda jobs: jobs["one"]["result"].update(flow=7), "receipt unavailable"),
                (lambda jobs: jobs.pop("one"), "receipt unavailable"))):
            with self.subTest(reason=reason, number=number):
                self.change_state(lambda state: state["jobs"].clear())
                self.run_job("one")
                self.assertEqual(self.run_job("two", purpose="order")["calculation_record"]["invocation_count"], 0)
                self.change_state(lambda state: change(state["jobs"]))
                job = self.run_job("three", purpose="sell")
                self.assertEqual(self.differs(job), [reason])

    def test_a_write_and_a_recheck_run_the_program(self):
        self.ready()
        first = self.run_job("one")
        for ident, fields in (("write", dict(output_path="flow.json", previous_digest=None)),
                              ("again", dict(recheck=dict(previous_request_id="one", reason="a second reading")))):
            operations.prepare(self.store, FLOW[0], self.request(ident, purpose=ident, fields=fields))
            job = operations.run(self.store, ident)
            self.assertEqual((job["status"], job["calculation_record"]["invocation_count"]), ("VERIFIED", 1))
            self.assertNotEqual(job["result"]["mark"], first["result"]["mark"])
            self.assertNotIn("not_reused", job["calculation_record"])


class Levels(Project):
    def prefer(self, level):
        operations.record_conflict_decision(self.store, dict(
            event_id=f"level-{level}", action="preference", preference=level, scope=dict(object_id="part 1")))

    def test_each_level_applies_to_a_reused_result(self):
        self.ready()
        first = self.run_job("one")
        for level, status in (("stop", "BLOCKED"), ("ask", "BLOCKED"), ("draft", "INTERRUPTED"),
                              ("through_stage", "VERIFIED"), ("to_goal", "VERIFIED")):
            with self.subTest(level):
                self.prefer(level)
                job = self.run_job("use-" + level, purpose=level)
                self.assertEqual(job["status"], status, job.get("gap"))
                if status != "BLOCKED":
                    self.assertEqual((job["result"], job["calculation_record"]["invocation_count"]), (first["result"], 0))


def fill(db):
    for name in ("schema.sql", "resources.sql", "ontology.sql", "discovery.sql"):
        db.executescript((ROOT / "kb" / name).read_text())
    db.executescript("""
        INSERT INTO source_document(document_id,issuer,title) VALUES('D','Invented','Invented pump manual');
        INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','fixture','urn:x');
        INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','2.1');
        INSERT INTO resource_snapshot(snapshot_id,base_sha256,input_sha256,reviewer,reviewed_at,rights_basis,review_sha256)
        VALUES('pump-01','a','b','fixture','2026-01-01','fixture','c');""")
    statement(db, "S0", "The list of the valves is complete.", "valve")
    statement(db, "S1", "The flow of the pump is the speed times the displacement.")
    procedure(db, "P1", "Set the pump", "pump")


def procedure(db, ident, title, scope):
    db.execute("INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,content_sha256) "
               "VALUES(?,1,'procedure',?,?,?,'S0',?)", (ident, title, scope, title, digest([ident, title])))
    db.execute("INSERT INTO resource_dates(resource_id,revision) VALUES(?,1)", (ident,))
    db.execute("INSERT INTO protocol_step(resource_id,revision,position,step_id,action,required_input,criterion) "
               "VALUES(?,1,1,'a','Set the speed','speed','stable')", (ident,))
    db.execute("INSERT INTO reasoning_comparison(resource_id,revision,position,field,input_type,operator,expected_number) "
               "VALUES(?,1,1,'turns','number','le',9)", (ident,))
    db.execute("INSERT INTO snapshot_member(snapshot_id,resource_id,revision) VALUES('pump-01',?,1)", (ident,))


def statement(db, ident, words, scope="pump"):
    db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
               "VALUES(?,'S','recommendation',?,?,'','active','invented')", (ident, words, scope))


RULE = dict(kb=ALIAS, kind="statement", record_id="S1", term="pump")
KINDS = {
    "search": dict(require_search=True),
    "provision": dict(evidence_requirements=dict(rule=RULE)),
    "retrieval": dict(retrieval=dict(subject="pump", scope="pump"), require_method=True),
    "resource": dict(resource=dict(kb=ALIAS, id="P1", rev=1, snapshot="pump-01", scope="pump")),
}


class Evidence(Project):
    def setUp(self):
        super().setUp()
        self.shop = self.project / "kb/shop.sqlite3"
        self.change(fill)

    def change(self, action):
        from resource_store import distribution_digest, rebuild_resource_index

        with closing(sqlite3.connect(self.shop)) as db:
            db.row_factory = sqlite3.Row
            action(db)
            rebuild_resource_index(db)
            db.execute("INSERT OR REPLACE INTO snapshot_export_seal(snapshot_id,canonical_rows_sha256) VALUES('pump-01',?)",
                       (distribution_digest(db),))
            db.commit()

    def known(self, kind):
        return ("flow-" + kind, *FLOW[1:])

    def evidence_contract(self, kind, **more):
        return self.contract(operation="flow-" + kind, aliases=[ALIAS], **copy.deepcopy(KINDS[kind] | more))

    def send(self, kind, ident, **given):
        return self.run_job(ident, self.known(kind), facts=dict(turns=3), **given)

    def test_a_new_file_and_an_unrelated_record_keep_the_result_and_a_changed_record_has_its_name(self):
        def copied():
            twin = self.shop.with_name("twin")
            twin.write_bytes(self.shop.read_bytes())
            os.replace(twin, self.shop)

        def unrelated(db):
            statement(db, "U1", "Paint the door of the store in blue.", "store")
            procedure(db, "U2", "Paint the door", "store")

        for kind in KINDS:
            with self.subTest(kind):
                self.shop.unlink(missing_ok=True)
                self.change(fill)
                self.activate(self.evidence_contract(kind))
                first = self.send(kind, kind + "-1")
                self.assertEqual((first["status"], first.get("evidence_pins")), ("VERIFIED", 2), first.get("gap"))
                for number, action in enumerate((lambda: os.utime(self.shop), copied, lambda: self.change(unrelated))):
                    action()
                    self.assertEqual(self.send(kind, kind + "-1")["result"], first["result"])
                    other = self.send(kind, f"{kind}-next-{number}", purpose=f"decision {number}")
                    self.assertEqual((other["result"], other["calculation_record"]["reused_from"]["request_id"]),
                                     (first["result"], kind + "-1"))
                manual = kind in ("retrieval", "resource")
                self.change(lambda db: db.execute(
                    "UPDATE protocol_step SET criterion='stable for one hour' WHERE resource_id='P1'" if manual else
                    "UPDATE source_statement SET statement_text='The flow of the pump is 5.' WHERE statement_id='S1'"))
                with self.assertRaisesRegex(ValueError, "^required knowledge changed: " + (
                        "resource P1" if manual else "statement S1") + f" of {ALIAS}: content$"):
                    self.send(kind, kind + "-1")
                self.assertEqual(self.differs(self.send(kind, kind + "-2")), ["evidence"])

    def test_an_absent_record_and_a_new_match_have_names(self):
        open_rule = {key: value for key, value in RULE.items() if key != "record_id"}
        for kind, more in (("search", {}), ("provision", dict(evidence_requirements=dict(rule=open_rule)))):
            with self.subTest(kind):
                self.shop.unlink(missing_ok=True)
                self.change(fill)
                self.activate(self.evidence_contract(kind, **more))
                self.send(kind, kind)
                self.change(lambda db: statement(db, "S2", "Fill the pump before the start."))
                with self.assertRaisesRegex(ValueError, f"^required knowledge changed: statement S2 of {ALIAS}: new match$"):
                    self.send(kind, kind)
                self.change(lambda db: db.execute("DELETE FROM source_statement WHERE statement_id IN ('S1','S2')"))
                with self.assertRaisesRegex(ValueError, f"^required knowledge changed: statement S1 of {ALIAS}: no longer found$"):
                    self.send(kind, kind)
                self.shop.unlink(missing_ok=True)
                with self.assertRaises(ValueError) as refusal:
                    self.send(kind, kind)
                self.assertNotIn("no longer found", str(refusal.exception))

    def test_a_changed_field_outside_the_text_of_a_provision_is_a_change(self):
        self.activate(self.evidence_contract("provision"))
        self.send("provision", "one")
        self.change(lambda db: db.execute("UPDATE source_statement SET limits='water only' WHERE statement_id='S1'"))
        with self.assertRaisesRegex(ValueError, f"statement S1 of {ALIAS}: content$"):
            self.send("provision", "one")

    def test_a_requirement_for_one_record_depends_on_this_record(self):
        self.activate(self.evidence_contract("provision"))
        first = self.send("provision", "one")
        self.change(lambda db: statement(db, "S2", "Fill the pump before the start."))
        self.assertEqual(self.send("provision", "one")["result"], first["result"])
        self.assertEqual(self.send("provision", "two", purpose="order")["calculation_record"]["reused_from"]["request_id"], "one")
        self.change(lambda db: db.execute("UPDATE source_statement SET scope='pump of the hall' WHERE statement_id='S1'"))
        with self.assertRaisesRegex(ValueError, f"^required knowledge changed: statement S1 of {ALIAS}: content$"):
            self.send("provision", "one")
        self.change(lambda db: db.execute("DELETE FROM source_statement WHERE statement_id='S1'"))
        with self.assertRaisesRegex(ValueError, f"statement S1 of {ALIAS}: no longer found"):
            self.send("provision", "one")

    def test_a_contradiction_beside_the_named_record_ends_the_result(self):
        self.activate(self.evidence_contract("provision", evidence_requirements=dict(rule=dict(RULE, claim_field="statement_text"))))
        self.assertEqual(self.send("provision", "one")["status"], "VERIFIED")
        self.change(lambda db: statement(db, "S2", "The flow of the pump is half of it."))
        with self.assertRaisesRegex(ValueError, f"^required knowledge changed: statement S2 of {ALIAS}: new match$"):
            self.send("provision", "one")

    def test_another_state_of_the_used_source_refuses_the_result(self):
        states = dict(
            superseded="INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('N1','supersedes','{0}','x')",
            successor="INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E2','D','2','x','urn:y');"
                      "INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES('E','E2')",
            ended="INSERT INTO edition_timing(edition_id,applicable_until) VALUES('E','2020-01-01')")
        for kind in KINDS:
            for name, script in states.items():
                with self.subTest(kind=kind, state=name):
                    self.shop.unlink(missing_ok=True)
                    self.change(fill)
                    self.change(lambda db: statement(db, "N1", "Count the doors.", "store"))
                    self.activate(self.evidence_contract(kind))
                    ident = f"{kind}-{name}"
                    first = self.send(kind, ident)
                    self.change(lambda db: db.executescript(script.format("S0" if kind in ("retrieval", "resource") else "S1")))
                    record = "resource P1" if kind in ("retrieval", "resource") else "statement S1"
                    with self.assertRaisesRegex(ValueError, f"^required knowledge changed: .*{record} of {ALIAS}: source state$"):
                        self.send(kind, ident)
                    later = self.send(kind, ident + "-next", purpose="order")
                    self.assertEqual(self.differs(later), ["evidence"])
                    self.assertNotEqual(later["result"]["mark"], first["result"]["mark"])
                    os.utime(self.shop)
                    self.assertEqual(self.send(kind, ident + "-next", purpose="order")["result"], later["result"])
                    # The next kind uses a new file with the first content, so no result of this turn serves it.
                    self.change_state(lambda state: state["jobs"].clear())

    def test_a_state_of_another_record_keeps_the_result(self):
        self.change(lambda db: (statement(db, "N1", "Count the doors.", "store"), statement(db, "N2", "Count the windows.", "store")))
        for kind in ("search", "provision"):
            self.activate(self.evidence_contract(kind))
            first = self.send(kind, kind)
            self.change(lambda db: db.executescript(
                "INSERT OR IGNORE INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('N2','supersedes','N1','store');"
                "INSERT OR IGNORE INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('S1','supersedes','N1','store')"))
            self.assertEqual(self.send(kind, kind)["result"], first["result"])

    STATES = dict(
        superseded_by=(["N1"], "INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('N1','supersedes','{0}','x')"),
        replaced_by_editions=(["E2"], "INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E2','D','2','x','urn:y');"
                              "INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES('E','E2')"),
        edition_applicable_until=("2020-01-01", "INSERT INTO edition_timing(edition_id,applicable_until) VALUES('E','2020-01-01')"))

    def test_a_new_result_names_the_later_source_of_a_used_record(self):
        for kind in KINDS:
            linked = kind in ("retrieval", "resource")
            for name, (value, script) in self.STATES.items():
                with self.subTest(kind=kind, state=name):
                    self.shop.unlink(missing_ok=True)
                    self.change(fill)
                    self.change(lambda db: statement(db, "N1", "Count the doors.", "store"))
                    self.change(lambda db: db.executescript(script.format("S0" if linked else "S1")))
                    self.activate(self.evidence_contract(kind))
                    job = self.send(kind, "one")
                    self.assertEqual((job["status"], job["result"]["flow"]), ("VERIFIED", 6))
                    row = dict(kind="resource" if linked else "statement", id="P1" if linked else "S1", kb=ALIAS, **{name: value})
                    self.assertIn(row, job["source_state"])
                    self.assertEqual(self.command("status", "one")["source_state"], job["source_state"])
                    again = self.send(kind, "two", purpose="order")
                    self.assertEqual((again["calculation_record"]["invocation_count"], again["source_state"]), (0, job["source_state"]))
                    self.change_state(lambda state: state["jobs"].clear())

    def test_a_result_with_a_current_source_has_no_source_state(self):
        self.change(lambda db: (statement(db, "N1", "Count the doors.", "store"), statement(db, "N2", "Count the windows.", "store"),
                                db.execute("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) "
                                           "VALUES('N2','supersedes','N1','store')"),
                                db.execute("INSERT INTO edition_timing(edition_id,applicable_from,applicable_until) VALUES('E','2020-01-01','9999-01-01')")))
        for kind in KINDS:
            self.activate(self.evidence_contract(kind))
            job = self.send(kind, kind)
            self.assertEqual((job["status"], "source_state" in job), ("VERIFIED", False), kind)
        self.ready()
        self.assertNotIn("source_state", self.run_job("plain"))

    def test_the_end_date_of_an_edition_counts_from_the_next_day(self):
        today = operations.time.strftime("%Y-%m-%d")
        for value, named in ((today, False), (today[:4], False), ("9999", False), ("1999", True), ("1999-12", True)):
            result = dict(search=dict(matches=[dict(kind="statement", id="S1", kb="a", record_sha256="x",
                                                    record_state=dict(edition_applicable_until=value))]))
            self.assertEqual(bool(operations.source_state(dict(require_search=True), result)), named, value)

    def test_a_second_record_of_the_first_lookup_stays_a_provision(self):
        self.change(lambda db: statement(db, "S2", "Fill the pump before the start."))
        self.activate(self.evidence_contract("provision"))
        job = self.send("provision", "one")
        self.assertEqual(job["status"], "VERIFIED", job.get("gap"))
        rows, = (item["provisions"] for item in job["evidence"]["required_evidence"])
        self.assertEqual({row["pin"]["id"] for row in rows}, {"S1", "S2"})
        os.utime(self.shop)
        self.assertEqual(self.send("provision", "one")["result"], job["result"])

    def test_a_requirement_for_one_file_revision_refuses_another_one(self):
        contract = self.evidence_contract("provision")
        with patch.dict(os.environ):
            found = operations.evidence(contract, {}, store=self.store)
        revision, = (row["revision"] for row in found["aliases"])
        contract["evidence_requirements"]["rule"]["matching"] = dict(source_revision=revision)
        self.activate(contract)
        self.assertEqual(self.send("provision", "one")["status"], "VERIFIED")
        os.utime(self.shop)
        with self.assertRaisesRegex(ValueError, "required knowledge changed"):
            self.send("provision", "one")

    def earlier(self, ident):
        """Give a job the evidence digest of the earlier version, which pins the state of each file."""
        def action(state):
            job = state["jobs"][ident]
            contract = state["stages"][job["revision"]]["contract"]
            job["evidence_digest"] = operations.required_pins(contract, job["evidence"], 1)
            for item in job["evidence"].get("required_evidence") or ():
                for row in item["provisions"]:
                    row.pop("record_sha256", None)
            job.pop("evidence_pins")
            job["execution_key"] = operations.execution_key(job, state["stages"][job["revision"]])

        self.change_state(action)
        return self.store.snapshot()["jobs"][ident]

    def test_a_receipt_of_the_earlier_version_stays_usable(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.shop.unlink(missing_ok=True)
                self.change(fill)
                self.activate(self.evidence_contract(kind))
                result = self.send(kind, kind)["result"]
                stored = self.earlier(kind)
                self.assertEqual(self.send(kind, kind)["result"], result)
                os.utime(self.shop)
                if kind == "provision":
                    # This receipt holds the text of the record and no digest of its other fields.
                    with self.assertRaisesRegex(ValueError, f"statement S1 of {ALIAS}: the earlier receipt holds no digest of the record$"):
                        self.send(kind, kind)
                else:
                    self.assertEqual(self.send(kind, kind)["result"], result)
                self.assertEqual(self.store.snapshot()["jobs"][kind], stored)
                self.assertEqual(self.differs(self.send(kind, kind + "-new")), ["evidence"])
                evidence = copy.deepcopy(stored["evidence"])
                self.change_state(lambda state: state["jobs"][kind]["evidence"].update(
                    required_evidence=[], search=dict(evidence["search"], matches=[]), resource={}, relevance=dict(
                        records=[], decisions=[], applicable=True)))
                with self.assertRaisesRegex(ValueError, "required knowledge changed"):
                    self.send(kind, kind)
                self.change_state(lambda state: state["jobs"][kind].update(evidence=evidence))
                self.change(lambda db: db.executescript(
                    "UPDATE source_statement SET statement_text='The flow of the pump is 5.' WHERE statement_id='S1';"
                    "UPDATE protocol_step SET criterion='stable for one hour' WHERE resource_id='P1'"))
                with self.assertRaisesRegex(ValueError, "required knowledge changed: .* of .*: content"):
                    self.send(kind, kind)

    def test_a_receipt_of_the_earlier_version_refuses_a_changed_field_of_its_record(self):
        changes = ("UPDATE source_statement SET limits='cold water only' WHERE statement_id='S1'",
                   "UPDATE source_statement SET scope='pump below 1 m' WHERE statement_id='S1'",
                   "UPDATE source_statement SET statement_kind='definition' WHERE statement_id='S1'",
                   "UPDATE document_edition SET revision='2'")
        self.activate(self.evidence_contract("provision"))
        for number, change in enumerate(changes):
            with self.subTest(change):
                self.shop.unlink()
                self.change(fill)
                self.change_state(lambda state: state["jobs"].clear())
                self.send("provision", f"job-{number}")
                self.earlier(f"job-{number}")
                self.change(lambda db: db.execute(change))
                with self.assertRaisesRegex(ValueError, f"^required knowledge changed: statement S1 of {ALIAS}: "):
                    self.send("provision", f"job-{number}")

    def test_an_earlier_receipt_beside_a_stated_successor_stays_usable_in_the_same_file(self):
        self.change(lambda db: db.executescript(
            "INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E2','D','2','x','urn:y');"
            "INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES('E','E2')"))
        for kind in KINDS:
            with self.subTest(kind):
                self.activate(self.evidence_contract(kind))
                result = self.send(kind, kind)["result"]
                self.earlier(kind)
                self.change_state(lambda state: state["jobs"][kind].update(
                    evidence=operations.without(state["jobs"][kind]["evidence"], "record_state")))
                self.assertEqual(self.send(kind, kind)["result"], result)

    def test_the_pins_of_an_investigation_hold_the_content_and_no_rank(self):
        matching = dict(scope="pump", quantity="flow", unit="m3/h", conditions="water")
        contract = dict(evidence_requirements=dict(rule=dict(RULE, claim_field="value", matching=matching)), investigation=dict(
            id="I", question_id="Q", required_groups=[dict(id="rule", question_id="Q1", scope="pump", permitted_uses=["size"])],
            claims=[dict(evidence_requirement="rule", field="value", quantity="flow", unit="m3/h", conditions="water")]))

        def result(revision, value=5, order=1):
            rows = [dict(pin=dict(kb=ALIAS, kind="statement", id=ident, revision=None, source_revision=revision, edition_id="E",
                                  locator="2.1"), content="flow", content_sha256="c", record_sha256=ident + str(value), claim=value)
                    for ident in ("S1", "S2")][::order]
            found = dict(required_evidence=[dict(id="rule", status="PASS", provisions=rows)], evidence_status="PASS")
            operations.investigation_result(contract, found, "revision")
            return found

        first = result("a" * 64)
        self.assertEqual(operations.required_pins(contract, first), operations.required_pins(contract, result("b" * 64, order=-1)))
        self.assertNotEqual(operations.required_pins(contract, first, 1), operations.required_pins(contract, result("b" * 64), 1))
        self.assertNotEqual(operations.required_pins(contract, first), operations.required_pins(contract, result("a" * 64, 6)))

    def test_a_match_without_a_content_digest_keeps_the_revision_of_its_file(self):
        def result(revision):
            return dict(lookup=dict(term="pump", sources=[ALIAS]), search=dict(
                outcome="complete", sources=[dict(kb=ALIAS, revision=revision)],
                matches=[dict(kb=ALIAS, kind="statement", id="S1", revision=None)]))

        contract = dict(require_search=True)
        self.assertNotEqual(*(operations.required_pins(contract, result(revision)) for revision in ("a", "b")))

    def test_a_reply_without_the_record_id_keeps_the_known_cause(self):
        reply = operations.safe_failure(ValueError("required knowledge changed: statement " + "A1" * 20 + " of x: content"))
        self.assertEqual(reply["reason"], "required knowledge changed")


if __name__ == "__main__":
    unittest.main()
