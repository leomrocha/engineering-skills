"""Private issue inventory fixtures. All words and policies below are project-authored."""

import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "language", ROOT / "kb/controlled_language.py"
)
lang = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lang)


def unit(uid, kind, **data):
    parent = data.pop("parent", None)
    refs = data.pop("references", [])
    return dict(
        id=uid,
        kind=kind,
        parent=parent,
        locator="fixture/" + uid,
        data=data,
        references=refs,
    )


def seed():
    units = [
        unit("P", "page", physical=1, printed="A", disposition="inventory"),
        unit(
            "R",
            "rule",
            section="1",
            condition="fixture only",
            applicability="fixture prose",
            exceptions=[],
            procedure="inspect operation",
            exception_evidence="fixture glossary",
            pass_criteria="operation named",
        ),
        unit(
            "GR",
            "recommendation",
            guidance="Supply context.",
            applicability="fixture captions",
        ),
        unit(
            "W",
            "word",
            label="sample clip",
            approval="approved",
            column_locators=["A", "B", "C", "D"],
        ),
        unit(
            "S1",
            "sense",
            parent="W",
            label="sample clip",
            part_of_speech="noun",
            meaning="fixture fastener",
            use_conditions=["assembly"],
        ),
        unit(
            "S2",
            "sense",
            parent="W",
            label="sample clip",
            part_of_speech="verb",
            meaning="secure the sample",
            use_conditions=["fixture"],
        ),
        unit(
            "F",
            "form",
            parent="S1",
            label="sample clips",
            grammatical_role="plural",
            transitivity=None,
            conditions=["countable"],
        ),
        unit(
            "V",
            "form",
            parent="S2",
            label="sample clips",
            grammatical_role="present",
            transitivity="object required",
            conditions=["fixture object"],
        ),
        unit(
            "U",
            "word",
            label="attach sample",
            approval="unapproved",
            column_locators=["A", "B", "C", "D"],
        ),
        unit(
            "SU",
            "sense",
            parent="U",
            label="attach sample",
            part_of_speech="verb",
            meaning="fixture action",
            use_conditions=[],
        ),
        unit(
            "A",
            "alternative",
            parent="SU",
            label="secure the coupon",
            position=1,
            target_kind="phrase",
            conditions=["reconstruct sentence"],
        ),
        unit(
            "AT",
            "alternative",
            parent="SU",
            label="coupon nest",
            position=2,
            target_kind="technical_term",
            conditions=[],
            references=[["target", "T"]],
        ),
        unit(
            "AW",
            "alternative",
            parent="SU",
            label="sample clip",
            position=3,
            target_kind="word",
            conditions=[],
            references=[["target", "W"]],
        ),
        unit(
            "EX",
            "example",
            parent="A",
            ste="Secure the fixture coupon.",
            non_ste="Attach sample here.",
        ),
        unit(
            "E",
            "exception",
            parent="F",
            condition="fixture mass noun",
            evidence="drawing 2",
        ),
        unit(
            "T",
            "technical_term",
            label="coupon nest",
            concept="coupon holder",
            domain="fixture",
            evidence="fixture drawing",
            category="technical_noun",
            usage="fixed name",
        ),
        unit(
            "TV",
            "technical_term",
            label="nest coupon",
            concept="insert coupon",
            domain="fixture",
            evidence="fixture drawing",
            category="technical_verb",
            usage="fixture operation",
        ),
        unit(
            "I",
            "index",
            label="fixture terms",
            references=[["canonical", "W"], ["applicable", "R"]],
        ),
    ]
    units.extend(
        unit(
            "H" + str(i), "help", parent="S1", category=i, text="Fixture help " + str(i)
        )
        for i in range(1, 5)
    )
    for u in units:
        u["source_page"] = 1
    return dict(
        edition="fixture-9",
        track="synthetic",
        representations=[lang.digest(b"authored fixture")],
        policy="policy-1",
        glossary="glossary-1",
        units=units,
    )


def earlier_file(root, pin, name, *more):
    """Write the file that an earlier program made for one snapshot, with more metadata rows. Return (path, digest of the file)."""
    path = root / name
    with lang.open_snapshot(root, pin) as db:
        rows = {table: db.execute("SELECT * FROM " + table).fetchall() for table in lang.COLUMNS}
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        for table, names in lang.COLUMNS.items():
            db.execute(f"CREATE TABLE {table}({names.replace(' ', ',')})")
            marks = ",".join("?" * len(names.split()))
            db.executemany(f"INSERT INTO {table} VALUES({marks})", rows[table] + (list(more) if table == "metadata" else []))
    path.chmod(0o600)
    return path, lang.digest(path.read_bytes())


def inventory(s):
    units = s["units"]
    counts = {kind: sum(u["kind"] == kind for u in units) for kind in lang.TYPES}
    counts.update(
        {
            k: sum(u["kind"] == "word" and u["data"]["approval"] == k for u in units)
            for k in ("approved", "unapproved")
        }
    )
    return dict(
        edition=s["edition"],
        track=s["track"],
        representations=s["representations"],
        units={u["id"]: lang.digest(lang.canonical(u).encode()) for u in units},
        counts=counts,
    )


class Project:
    def __init__(self, path, name):
        self.home = path
        self.private = path / ".engineering-skills/private"
        self.private.mkdir(parents=True, mode=0o700)
        self.s = seed()
        self.req = dict(
            project=name,
            edition=self.s["edition"],
            recipient="fixture-curator",
            purpose="qualification",
        )
        self.cfg = {
            **self.req,
            "curator": "fixture-curator",
            "uid": os.geteuid(),
            "policy": self.s["policy"],
            "glossary": self.s["glossary"],
            "grants": [],
        }
        self.inv = inventory(self.s)
        self.ipin = lang.digest(lang.canonical(self.inv).encode())
        for op in ("import", "promote", "rollback", "lookup"):
            self.cfg["grants"].append(
                dict(
                    operation=op,
                    edition=self.req["edition"],
                    recipient=self.req["recipient"],
                    purpose=self.req["purpose"],
                    evidence="Project-authored fixture permission",
                    representations=self.s["representations"],
                    inventories=[self.ipin],
                )
            )
        self.save()
        self.build_req = {
            **self.req,
            "seed": self.s,
            "inventory": self.inv,
            "inventory_digest": self.ipin,
        }

    def save(self):
        path = self.private / "issue9-access.json"
        path.write_text(json.dumps(self.cfg))
        path.chmod(0o600)

    def publish(self, previous=None):
        self.pin = lang.dispatch(self.private, self.build_req, "build")["snapshot"]
        return lang.dispatch(
            self.private,
            {**self.req, "snapshot": self.pin, "previous": previous},
            "promote",
        )

    def query(self, **changes):
        item = dict(
            id="q",
            role="caption",
            domain="fixture",
            context="fixture caption",
            term="sample clips",
        )
        return {
            **self.req,
            "snapshot": self.pin,
            "locale": "en",
            "request_id": "case",
            "items": [item],
            **changes,
        }

    def install(self):
        home = self.private.parent
        runtime = home / "runtime"
        kb = runtime / "kb"
        (kb / "engineering").mkdir(parents=True)
        for f in ("controlled_language.py", "controlled_language.sql"):
            shutil.copy(ROOT / "kb" / f, kb / f)
        shutil.copy(ROOT / "installers/multiclient/adapter/run.py", home / "run.py")
        for name in (
            "knowledge.py",
            "one_database.py",
            "ingestion.py",
            "relational.py",
            "database.py",
            "checks.py",
            "project_catalog.py",
            "collection_store.py",
            "file_cache.py",
            "resource_store.py",
            "resource_model.py",
            "units.py",
            "row_write.py",
            "table_rules.py",
            "schema.sql",
            "seed.json",
            "settings.py",
        ):
            shutil.copy(ROOT / "kb" / name, kb / name)
        (runtime / "harness").mkdir()
        for name in ("__init__.py", "checks.py"):
            shutil.copy(ROOT / "harness" / name, runtime / "harness" / name)
        subprocess.run(
            [sys.executable, "-B", kb / "knowledge.py", "--db", kb / "engineering" / "engineering.sqlite3", "build", "--seed",
             kb / "seed.json"],
            check=True,
            capture_output=True,
        )
        (runtime / "engineering-package.json").write_text('{"version":"fixture"}')
        (home / "binding.json").write_text(
            json.dumps(
                dict(
                    code_binding_version=1,
                    runtime_path=".engineering-skills/runtime",
                    package_version="fixture",
                    database_sha256=lang.digest(
                        (kb / "engineering" / "engineering.sqlite3").read_bytes()
                    ),
                )
            )
        )
        return home / "run.py"

    def cli(self, query):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                self.private.parent / "run.py",
                "kb/controlled_language.py",
                "lookup",
            ],
            input=json.dumps(query),
            text=True,
            capture_output=True,
            cwd=self.private,
        )


class PrivateEdition(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.p = Project(self.home / "alpha", "alpha")

    def test_named_candidate_inspection_and_promotion_boundary(self):
        p = self.p
        selection = p.publish()
        original = p.private / "issue9-selection.json"
        saved = original.read_bytes()
        named = p.private / "fixture-edition_knowledge-base.sqlite3"
        _, pin = earlier_file(p.private, p.pin, named.name, ("qualification", '"pending"'))
        pointer = p.private / "issue9-candidate.json"
        binding = dict(selection, qualification="pending", file=named.name, snapshot=pin)
        pointer.write_text(json.dumps(binding))
        pointer.chmod(0o600)
        query = p.query(snapshot=pin)
        result = lang.dispatch(p.private, query, "inspect-candidate")
        self.assertTrue(result["review_candidate"])
        self.assertEqual(result["items"][0]["disposition"], "review_sense")
        self.assertEqual(original.read_bytes(), saved)
        os.link(named, p.private / (pin + ".sqlite3"))
        with self.assertRaisesRegex(lang.Failure, "reconciliation_required"):
            lang.select(p.private, {**p.req, "snapshot": pin}, "promote")
        self.assertEqual(original.read_bytes(), saved)
        pointer.write_text(json.dumps(dict(binding, file="../outside.sqlite3")))
        with self.assertRaisesRegex(lang.Failure, "unsafe_private_path"):
            lang.dispatch(p.private, query, "inspect-candidate")
        pointer.write_text(json.dumps(binding))
        p.cfg["grants"] = [g for g in p.cfg["grants"] if g["operation"] != "lookup"]
        p.save()
        with self.assertRaisesRegex(lang.Failure, "permission_missing"):
            lang.dispatch(p.private, query, "inspect-candidate")

    def test_named_selected_snapshot_uses_configured_file(self):
        p = self.p
        p.pin = lang.dispatch(p.private, p.build_req, "build")["snapshot"]
        named = p.private / "fixture-knowledge.sqlite3"
        p.pin = earlier_file(p.private, p.pin, named.name)[1]
        p.cfg["snapshot_files"] = {p.pin: named.name}
        p.save()
        selected = lang.select(
            p.private, {**p.req, "snapshot": p.pin, "previous": None}, "promote"
        )
        self.assertEqual(selected["file"], named.name)
        self.assertEqual(lang.lookup(p.private, p.query())["snapshot"], p.pin)
        named.unlink()
        with self.assertRaises(FileNotFoundError):
            lang.lookup(p.private, p.query())

    def test_promotion_reads_the_configured_file_of_each_snapshot(self):
        p = self.p
        old = p.publish()["snapshot"]
        added = unit("later-rule", "rule", roles=["heading"], **p.s["units"][1]["data"])
        p.s = seed()
        p.s["units"].append(added)
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(seed=p.s, inventory=inv, inventory_digest=pin)
        new = lang.dispatch(p.private, p.build_req, "build")["snapshot"]
        old, new = (earlier_file(p.private, pin, file)[1] for pin, file in ((old, "old.sqlite3"), (new, "new.sqlite3")))
        p.cfg["snapshot_files"] = {old: "old.sqlite3", new: "new.sqlite3"}
        p.save()
        pointer = p.private / "issue9-selection.json"
        pointer.write_text(json.dumps(dict(lang.read(pointer), snapshot=old, file="old.sqlite3")))
        request = {**p.req, "snapshot": new, "previous": old}
        bytes_of_old = (p.private / "old.sqlite3").read_bytes()
        (p.private / "old.sqlite3").chmod(0o600)
        (p.private / "old.sqlite3").write_bytes(b"other bytes")
        with self.assertRaisesRegex(lang.Failure, "snapshot_corrupt"):
            lang.select(p.private, request, "promote")
        (p.private / "old.sqlite3").write_bytes(bytes_of_old)
        selected = lang.select(p.private, request, "promote")
        self.assertEqual((selected["snapshot"], selected["file"], selected["history"]), (new, "new.sqlite3", [old]))

    def test_source_word_totals_and_printed_entry_inventory(self):
        words = [
            {"id": "entry", "kind": "word", "locator": "p/row",
             "data": {"approval": "approved"}},
            {"id": "sense", "kind": "sense", "parent": "entry"},
        ]
        inv = {"publisher_word_counts": {"approved": 875, "unapproved": 1274},
               "printed_dictionary_entries": {"entry": {
                   "approval": "approved", "locator": "p/row", "senses": ["sense"]}}}
        lang.reconcile_issue9_dictionary(words, inv)
        inv["printed_dictionary_entries"]["entry"]["senses"] = ["other"]
        with self.assertRaisesRegex(lang.Failure, "printed_inventory_mismatch"):
            lang.reconcile_issue9_dictionary(words, inv)

    def test_build_replay_and_entire_inventory(self):
        p = self.p
        first = p.publish()
        repeated = lang.dispatch(p.private, p.build_req, "build")
        self.assertEqual(first["logical_digest"], repeated["logical_digest"])
        self.assertEqual(first["snapshot"], repeated["snapshot"])
        with lang.open_snapshot(p.private, first["snapshot"]) as a:
            with lang.open_snapshot(p.private, repeated["snapshot"]) as b:
                for table in ("unit", "reference", "term", "metadata"):
                    self.assertEqual(
                        sorted(a.execute("SELECT * FROM " + table)),
                        sorted(b.execute("SELECT * FROM " + table)),
                    )
        result = lang.lookup(p.private, p.query())
        self.assertEqual(result["items"][0]["disposition"], "review_sense")
        for u in p.s["units"]:
            query = p.query()
            item = query["items"][0]
            del item["term"]
            item["unit"] = u["id"]
            candidates = lang.lookup(p.private, query)["items"][0]["records"]
            actual = next(r for r in candidates if r["id"] == u["id"])
            self.assertEqual(actual["data"], u["data"])
            self.assertEqual(actual["locator"], u["locator"])
            self.assertEqual(actual["parent"], u["parent"])
            self.assertEqual(actual["source_page"], u["source_page"])
            self.assertEqual(
                sorted(map(tuple, actual["references"])),
                sorted(map(tuple, u["references"])),
            )
        item = p.query()["items"][0]
        self.assertEqual(
            lang.lookup(
                p.private,
                p.query(items=[{**item, "term": "coupon nest", "domain": "other"}]),
            )["items"][0]["disposition"],
            "absent",
        )

    def test_inventory_and_reference_failures(self):
        p = self.p
        for change in (
            "field",
            "omitted",
            "duplicate",
            "reference",
            "parent",
            "full_edition",
        ):
            obj = json.loads(json.dumps(p.build_req))
            s = obj["seed"]
            if change == "field":
                s["units"][0]["locator"] = "altered"
            if change == "omitted":
                s["units"].pop()
            if change == "duplicate":
                s["units"].append(s["units"][0])
            if change == "reference":
                s["units"][0]["references"] = [["missing", "XX"]]
            if change == "parent":
                s["units"][0]["parent"] = "W"
            if change == "full_edition":
                s["track"] = "issue9"
            if change in ("parent", "reference"):
                inv = inventory(s)
                pin = lang.digest(lang.canonical(inv).encode())
                p.cfg["grants"][0]["inventories"].append(pin)
                p.save()
                obj.update(inventory=inv, inventory_digest=pin)
            with self.subTest(change=change), self.assertRaises(lang.Failure):
                lang.dispatch(p.private, obj, "build")
        self.assertFalse(any(p.private.glob("*.sqlite3")))

    def test_interruption_preserves_the_selection_and_rollback(self):
        p = self.p
        first = p.publish()["snapshot"]
        p.s["units"].append(
            unit("P2", "page", physical=2, printed="B", disposition="blank")
        )
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=pin)
        newer = lang.dispatch(p.private, p.build_req, "build")["snapshot"]
        with (
            mock.patch.object(
                lang.os, "replace", side_effect=OSError("interrupted")
            ),
            self.assertRaises(OSError),
        ):
            lang.dispatch(
                p.private,
                {**p.req, "previous": first, "snapshot": newer},
                "promote",
            )
        self.assertEqual(
            lang.read(p.private / "issue9-selection.json")["snapshot"], first
        )
        p.publish(first)
        lang.dispatch(
            p.private, {**p.req, "previous": newer, "snapshot": first}, "rollback"
        )
        with lang.open_snapshot(p.private, first) as old:
            self.assertEqual(old.execute("SELECT count(*) FROM unit WHERE id='P2'").fetchone(), (0,))

    def test_two_snapshots_stand_in_one_file_and_share_their_rows(self):
        p = self.p
        first = p.publish()["snapshot"]
        rows = lambda: contextlib.closing(sqlite3.connect((p.private / lang.FILE).as_uri() + "?mode=ro", uri=True))
        with rows() as db:
            before = db.execute("SELECT count(*) FROM stored_unit").fetchone()[0]
        p.s["units"].append(unit("P2", "page", physical=2, printed="B", disposition="blank"))
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=pin)
        newer = p.publish(first)["snapshot"]
        self.assertEqual([path.name for path in p.private.iterdir() if path.read_bytes()[:16] == b"SQLite format 3\0"], [lang.FILE])
        with rows() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM stored_unit").fetchone()[0], before + 1)
        for name, count in ((first, 0), (newer, 1)):
            with lang.open_snapshot(p.private, name) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM unit WHERE id='P2'").fetchone(), (count,))

    def test_a_stopped_build_keeps_the_file_and_the_selected_snapshot_answers(self):
        p = self.p
        p.publish()
        p.s["units"].append(unit("P2", "page", physical=2, printed="B", disposition="blank"))
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=pin)
        code = ("import json,os,pathlib,signal,sys; sys.path.insert(0, sys.argv[1]); import controlled_language as lang\n"
                "real = lang.store_snapshot\n"
                "def stop(db, rows):\n    real(db, rows)\n    os.kill(os.getpid(), signal.SIGKILL)\n"
                "lang.store_snapshot = stop; lang.dispatch(pathlib.Path(sys.argv[2]), json.load(sys.stdin), 'build')")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT / "kb"), str(p.private)], input=json.dumps(p.build_req),
                              text=True, capture_output=True)
        self.assertEqual(done.returncode, -9, done.stderr)
        self.assertEqual(lang.lookup(p.private, p.query())["items"][0]["disposition"], "review_sense")
        self.assertNotEqual(lang.dispatch(p.private, p.build_req, "build")["snapshot"], p.pin)

    def test_a_changed_row_of_a_snapshot_gives_no_answer(self):
        p = self.p
        p.publish()
        with contextlib.closing(sqlite3.connect(p.private / lang.FILE)) as db, db:
            db.execute("UPDATE stored_unit SET locator='elsewhere' WHERE id='W'")
        with self.assertRaisesRegex(lang.Failure, "snapshot_corrupt"):
            lang.lookup(p.private, p.query())

    def test_revoked_cache(self):
        p = self.p
        p.publish()
        cache = {}
        live = lang.lookup(p.private, p.query(), cache)
        self.assertTrue(cache)
        self.assertEqual(live, lang.lookup(p.private, p.query(), cache))
        p.cfg["grants"][-1]["revoked"] = True
        p.save()
        with self.assertRaisesRegex(lang.Failure, "permission_missing"):
            lang.lookup(p.private, p.query(), cache)

    def test_retention_and_permissions(self):
        p = self.p
        first = p.publish()["snapshot"]
        p.s["units"][0]["data"]["printed"] = "changed"
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=pin)
        candidate = lang.dispatch(p.private, p.build_req, "build")["snapshot"]
        with self.assertRaisesRegex(lang.Failure, "retention_failure"):
            lang.dispatch(
                p.private,
                {**p.req, "previous": first, "snapshot": candidate},
                "promote",
            )
        self.assertEqual(
            lang.read(p.private / "issue9-selection.json")["snapshot"], first
        )
        p.cfg["curator"] = "other"
        p.save()
        with self.assertRaisesRegex(lang.Failure, "curator_required"):
            lang.dispatch(p.private, p.build_req, "build")
        p.cfg["curator"] = p.req["recipient"]
        p.cfg["grants"][0]["revoked"] = True
        p.save()
        with self.assertRaisesRegex(lang.Failure, "permission_missing"):
            lang.dispatch(p.private, p.build_req, "build")

    def test_interrupted_build_and_selection_tamper(self):
        p = self.p
        p.publish()
        existing = set(p.private.iterdir())
        with (
            mock.patch.object(lang, "store_snapshot", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            lang.dispatch(p.private, p.build_req, "build")
        self.assertEqual(set(p.private.iterdir()), existing)
        selection = p.private / "issue9-selection.json"
        value = lang.read(selection)
        value["project"] = "other"
        selection.write_text(json.dumps(value))
        with self.assertRaisesRegex(lang.Failure, "selection_conflict"):
            lang.lookup(p.private, p.query())

    def test_promotion_requires_old_inventory_and_role_lookup(self):
        p = self.p
        first = p.publish()["snapshot"]
        p.s["units"].extend(
            [
                unit(
                    "heading-rule", "rule", roles=["heading"], **p.s["units"][1]["data"]
                ),
                unit(
                    "procedure-rule",
                    "rule",
                    roles=["procedure"],
                    **p.s["units"][1]["data"],
                ),
            ]
        )
        inv = inventory(p.s)
        ip = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(ip)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=ip)
        newer = lang.dispatch(p.private, p.build_req, "build")["snapshot"]
        promote = next(g for g in p.cfg["grants"] if g["operation"] == "promote")
        promote["inventories"] = [ip]
        p.save()
        select = {**p.req, "previous": first, "snapshot": newer}
        with (
            mock.patch.object(lang, "open_snapshot", wraps=lang.open_snapshot) as opened,
            self.assertRaisesRegex(lang.Failure, "pin_conflict"),
        ):
            lang.dispatch(p.private, select, "promote")
        self.assertNotIn(first, [call.args[1] for call in opened.call_args_list])
        self.assertEqual(lang.lookup(p.private, p.query())["snapshot"], first)
        promote["inventories"].append(p.ipin)
        p.save()
        lang.dispatch(p.private, select, "promote")
        p.pin = newer
        p.install()
        q = p.query()
        for role in ("procedure", "heading", "caption"):
            q["items"].append(
                dict(
                    id=role,
                    role=role,
                    domain="fixture",
                    context="fixture",
                    rules_for_role=True,
                )
            )
        ans = json.loads(p.cli(q).stdout)["items"]
        self.assertEqual(ans[0]["disposition"], "review_sense")
        self.assertEqual(
            [[r["id"] for r in i["records"]] for i in ans[1:]],
            [["procedure-rule"], ["heading-rule"], []],
        )

    def test_role_lookup_returns_every_matching_rule(self):
        p = self.p
        p.s["units"].extend(unit(f"procedure-{i:03}", "rule", roles=["procedure"], **p.s["units"][1]["data"])
                            for i in range(65))
        inv = inventory(p.s)
        pin = lang.digest(lang.canonical(inv).encode())
        for grant in p.cfg["grants"]:
            grant["inventories"].append(pin)
        p.save()
        p.build_req.update(inventory=inv, inventory_digest=pin)
        p.publish()
        item = dict(id="all", role="procedure", domain="fixture", context="fixture", rules_for_role=True)
        answer = lang.lookup(p.private, p.query(items=[item]))["items"][0]
        self.assertEqual([row["id"] for row in answer["records"]],[f"procedure-{i:03}" for i in range(65)])

    def test_second_promotion_with_stale_previous(self):
        p = self.p
        pin = lang.dispatch(p.private, p.build_req, "build")["snapshot"]

        req = {**p.req, "previous": None, "snapshot": pin}
        self.assertEqual(lang.dispatch(p.private, req, "promote")["snapshot"], pin)
        with self.assertRaisesRegex(lang.Failure, "^selection_changed$"):
            lang.dispatch(p.private, req, "promote")

    def test_installed_isolation_revocation_and_corruption(self):
        p = self.p
        p.install()
        p.publish()
        q = Project(self.home / "beta", "beta")
        q.install()
        q.publish()
        self.assertNotEqual(p.pin, q.pin)
        self.assertEqual(p.cli(p.query()).returncode, 0)
        self.assertEqual(q.cli(q.query()).returncode, 0)
        for changed in (
            p.query(project="beta"),
            p.query(snapshot=q.pin),
            p.query(recipient="stranger"),
        ):
            res = p.cli(changed)
            self.assertEqual(res.returncode, 2)
            self.assertNotIn("fixture fastener", res.stdout + res.stderr)
        p.cfg["grants"][-1]["revoked"] = True
        p.save()
        res = p.cli(p.query())
        self.assertEqual(
            json.loads(res.stdout),
            {"status": "unavailable", "diagnostic": "permission_missing"},
        )
        p.cfg["grants"][-1]["revoked"] = False
        p.cfg["glossary"] = "changed"
        p.save()
        self.assertEqual(
            json.loads(p.cli(p.query()).stdout)["diagnostic"], "pin_conflict"
        )
        p.cfg["glossary"] = "glossary-1"
        p.save()
        path = p.private / lang.FILE
        path.write_bytes(b"broken")
        self.assertEqual(
            json.loads(p.cli(p.query()).stdout)["diagnostic"], "snapshot_corrupt"
        )
        self.assertEqual(q.cli(q.query()).returncode, 0)
        common = subprocess.run(
            [
                sys.executable,
                "-B",
                p.private.parent / "run.py",
                "kb/knowledge.py",
                "--db",
                p.private.parent / "runtime/kb/engineering/engineering.sqlite3",
                "search",
                "NASA",
            ],
            capture_output=True,
            text=True,
            cwd=p.private,
        )
        self.assertEqual(common.returncode, 0, common.stderr)
        self.assertTrue(json.loads(common.stdout))
        (p.private.parent / "runtime/kb/engineering/engineering.sqlite3").write_bytes(b"bad common")
        changed = p.cli(p.query())
        self.assertEqual(changed.returncode, 2, changed.stderr)
        self.assertEqual(json.loads(changed.stdout)["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
