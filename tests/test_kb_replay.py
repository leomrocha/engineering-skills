"""Regression cases for evidence retention, typed inference and offline source replay."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))
import annotation_schema
import checks
import discovery
import load_sources
import ontology
import owl2rl
import passages
import reasoning
import table_rules
import test_ontology


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'fixture.db'
        self.db.touch()
        self.register = self.root / 'sources.jsonl'
        self.source = self.root / 'paper.txt'
        self.source.write_text('The nominal value is 1.\n')
        self.entry = dict(id='spec', edition='A', path='paper.txt', title='Specification')
        self.register.write_text(json.dumps(self.entry) + '\n')

    def batch(self, name, evidence, **kwargs):
        path = self.root / name
        discovery.prepare_batch(self.register, 'spec', path, evidence=evidence, **kwargs)
        return path

    def connection(self, path=None):
        db = sqlite3.connect(path or self.db)
        db.row_factory = sqlite3.Row
        return db

    def test_derivative_pointer_and_malformed_evidence(self):
        path = self.batch('batch', {})
        self.register.write_text(json.dumps(dict(self.entry, extraction='new.json')))
        self.batch('batch', {})
        self.source.write_text('different bytes')
        with self.assertRaisesRegex(ValueError, 'source_sha256'):
            self.batch('batch', {})
        discovery.import_batch(self.db, path)
        args = ['prepare', '--source-list', str(self.register), '--source-id', 'spec',
                '--out', str(self.root / 'second'), '--evidence-json']
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            discovery.main(args + ['[1]'])
        self.assertFalse((self.root / 'second').exists())
        with redirect_stdout(io.StringIO()):
            discovery.main(args + ['{"review":"page 1"}'])
        data = json.loads((self.root / 'second/discovery-batch.json').read_text())
        self.assertEqual(data['evidence']['review'], 'page 1')

    def test_import_evidence_in_both_orders_and_atomic_conflict(self):
        originals, corrections = [], []
        for i in range(30):
            pages = self.root / f'pages-{i}'
            pages.write_text(''.join(json.dumps(dict(locator=f'row {j}', content=f'row {j}')) + '\n'
                                     for j in range(2 if i < 25 else 1)))
            evidence = {'document_scope': f'volume {i}'} if i < 4 else {}
            if i < 3:
                evidence['archive_members'] = list(range([14, 8, 4][i]))
            originals.append(self.batch(f'base-{i}', evidence, page_records=pages, edition_id=str(i)))
            if i < 11:
                corrections.append(self.batch(f'gap-{i}', {'source_review_gaps': [{'id': f'problem{i}'}]},
                                              edition_id=str(i)))
        for index, order in enumerate((originals + corrections, corrections + originals)):
            target = self.root / f'target-{index}'
            target.touch()
            for batch in order + corrections:
                discovery.import_batch(target, batch)
            with closing(self.connection(target)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM discovery_record').fetchone()[0], 85 + 11)
                for i in range(4):
                    source = discovery.get_discovery(db, 'spec', str(i))
                    self.assertEqual(source['evidence']['document_scope'], f'volume {i}')
                    self.assertEqual(source['text_status'], 'extracted_text')
                    if i < 3:
                        self.assertEqual(len(source['evidence']['archive_members']), [14, 8, 4][i])
                self.assertEqual(len(discovery.search_discoveries(db, {'term': 'problem1', 'edition_id': '1'})[0]), 1)
                bad = self.batch('conflict', {'archive_members': [0]}, edition_id='0')
                with self.assertRaisesRegex(ValueError, 'archive_members'):
                    discovery.import_batch(target, bad)
                self.assertEqual(len(discovery.get_discovery(db, 'spec', '0')['evidence']['archive_members']), 14)

    def test_failed_attempts_and_repeated_gaps(self):
        initial = self.batch('first', {'source_review_gaps': ['missingbox', 'missingbox']})
        with closing(self.connection()) as db:
            legacy = discovery.SCHEMA.read_text()
            start = legacy.index('source_sha256 TEXT CHECK((source_sha256')
            end = legacy.index('  kind TEXT', start)
            db.executescript(legacy[:start] + 'source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),\n' +
                             legacy[end:])
        discovery.import_batch(self.db, initial)
        with closing(self.connection()) as db:
            prior = list(map(tuple, db.execute('SELECT rowid,* FROM discovery_record ORDER BY rowid')))
            db.executescript('CREATE TABLE linked(id TEXT REFERENCES discovery_record ON DELETE CASCADE);'
                             'INSERT INTO linked SELECT discovery_id FROM discovery_record;')
        blocked = self.batch('blocked', {'reason': 'timeout'}, edition_id='failed', discovery_status='failed')
        with self.assertRaisesRegex(ValueError, 'linked references'):
            discovery.import_batch(self.db, blocked)
        with closing(self.connection()) as db:
            self.assertEqual(list(map(tuple, db.execute('SELECT rowid,* FROM discovery_record ORDER BY rowid'))), prior)
            self.assertEqual(db.execute('SELECT count(*) FROM linked').fetchone()[0], len(prior))
            db.execute('DROP TABLE linked')
        for i, reason in enumerate(('timeout', 'refusal', 'timeout')):
            invalid = self.batch(f'attempt-{i}', {'reason': reason}, edition_id='failed', discovery_status='failed')
            discovery.import_batch(self.db, invalid)
        with closing(self.connection()) as db:
            migrated = db.execute('SELECT rowid,* FROM discovery_record WHERE edition_id=? ORDER BY rowid', ('ed:spec',))
            self.assertEqual(list(map(tuple, migrated)), prior)
            self.assertEqual(len(discovery.search_discoveries(db, {'term': 'missingbox'})[0]), 2)
            records = discovery.get_discovery(db, 'spec', 'failed')['records']
            self.assertEqual(len(records), 2)
            for reason in ('timeout', 'refusal'):
                matches = discovery.search_discoveries(db, {'term': reason})[0]
                self.assertEqual(len(matches), 1)
                self.assertIsNone(matches[0]['source_sha256'])
                self.assertEqual(matches[0]['discovery_status'], 'failed')

    def test_acquisition_recovery_and_late_failure(self):
        failed = self.batch('timeout', {'reason': 'timeout'}, discovery_status='failed')
        discovery.import_batch(self.db, failed)
        verified = self.batch('ready', {})
        discovery.import_batch(self.db, verified)
        late = self.batch('late', {'reason': 'refusal'}, discovery_status='failed')
        discovery.import_batch(self.db, late)
        discovery.import_batch(self.db, failed)
        self.source.write_text('different bytes')
        with self.assertRaisesRegex(ValueError, 'another digest'):
            discovery.import_batch(self.db, self.batch('conflict', {}))
        with closing(self.connection()) as db:
            source = discovery.get_discovery(db, 'spec', 'ed:spec')
            self.assertEqual(source['source_sha256'], json.loads((verified / 'discovery-batch.json').read_text())['source_sha256'])
            self.assertEqual(source['discovery_status'], 'ready')
            self.assertEqual(len(source['evidence']['acquisition_attempts']), 2)
            for reason in ('timeout', 'refusal'):
                matches = discovery.search_discoveries(db, {'term': reason})[0]
                self.assertEqual([r['discovery_status'] for r in matches], ['failed'])
                self.assertIsNone(matches[0]['source_sha256'])

    def test_receipt_requires_existing_target_and_explicit_restore(self):
        selection = discovery.prepare_many(self.register, self.root / 'selected')['selection']
        self.assertEqual(discovery.import_many(self.db, selection)['imported'], 1)
        args = self.db, 'spec', 'ed:spec'
        discovery.remove_source(*args, confirm=discovery.remove_source(*args)['preview'])
        for action in ('removed', 'in-place', 'replacement'):
            if action == 'in-place':
                with closing(self.connection()) as db:
                    db.executescript('DELETE FROM discovery_record; DELETE FROM discovery_source;')
            elif action == 'replacement':
                fresh = self.root / 'fresh.db'
                fresh.touch()
                fresh.replace(self.db)
            result = discovery.import_many(self.db, selection)
            self.assertEqual((result['target_missing'], result['attempted']), (1, 0))
            with closing(self.connection()) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM discovery_source').fetchone()[0], 0)
            self.assertEqual(discovery.import_many(self.db, selection, restore_missing=True)['imported'], 1)
            self.assertFalse(discovery.import_many(self.db, selection)['items'])
        with closing(self.connection()) as db:
            db.executescript('DELETE FROM discovery_record;')
        self.assertEqual(discovery.import_many(self.db, selection)['target_missing'], 1)
        self.assertEqual(discovery.import_many(self.db, selection, restore_missing=True)['imported'], 1)
        with closing(self.connection()) as db:
            db.executescript("UPDATE discovery_source SET source_sha256='" + 'a' * 64 + "';")
        invalid = discovery.import_many(self.db, selection, restore_missing=True)
        self.assertEqual((invalid['target_invalid'], invalid['attempted']), (1, 0))

    def test_removal_preserves_case_distinct_reference_and_rolls_back_ignored_delete(self):
        # A file system can join two folder names that differ in the case only, so the names differ in the number.
        for number, edition in enumerate(("A", "a")):
            discovery.import_batch(self.db, self.batch(f"batch-{number}", {}, edition_id=edition))
        args = self.db, "spec", "A"
        with closing(self.connection()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE claim(s TEXT, e TEXT COLLATE NOCASE, "
                       "FOREIGN KEY(s,e) REFERENCES discovery_source(source_id,edition_id))")
            db.execute("INSERT INTO claim VALUES ('spec','a')")
            db.execute("CREATE TRIGGER skip BEFORE DELETE ON discovery_source BEGIN "
                       "DELETE FROM discovery_record WHERE edition_id='A'; SELECT RAISE(IGNORE); END")
        preview = discovery.remove_source(*args)
        self.assertEqual(preview["dependent_tables"], [])
        with self.assertRaisesRegex(ValueError, "source row"):
            discovery.remove_source(*args, confirm=preview["preview"])
        self.assertEqual(discovery.remove_source(*args), preview)
        with closing(self.connection()) as reader:
            reader.execute("DROP TRIGGER skip")
            reader.execute("BEGIN")
            query = "SELECT edition_id FROM discovery_record ORDER BY edition_id"
            previous = reader.execute(query).fetchall()
            self.assertEqual(discovery.remove_source(*args, confirm=preview["preview"])["removed"],
                             preview["record_rows"])
            self.assertEqual(reader.execute(query).fetchall(), previous)
            reader.rollback()
            self.assertEqual([r[0] for r in reader.execute(query)], [r[0] for r in previous if r[0] == "a"])
            self.assertEqual(reader.execute("SELECT count(*) FROM claim").fetchone()[0], 1)

    def test_image_selection_filters_before_offset_and_resumes_exact_rows(self):
        images = [dict(id="inline", path="page.html", asset_type="image"),
                  dict(id="opaque", path="item.img", file_format="WebP"),
                  dict(id="mime", path="blob", media_type="image/jpeg"),
                  dict(id="vector", path="figure.svg"), dict(id="moving", path="animation.GIF"),
                  dict(id="failed", path="absent", asset_type="image", status="invalid-source",
                       reason="transfer refused")]
        for entry in images[:-1]:
            (self.root / entry["path"]).write_text(entry["id"])
        self.register.write_text("".join(json.dumps(r) + "\n" for r in [self.entry, *images]))
        out = self.root / "selected"
        result = discovery.prepare_many(self.register, out, source_kinds=["image"], limit=1000)
        self.assertEqual([r["source_id"] for r in result["items"]], [i["id"] for i in images])
        for item in result["items"]:
            manifest, _ = discovery._validated_batch(item["batch"])
            self.assertEqual(manifest["source_kind"], "image")
            if item["source_id"] == "failed":
                self.assertEqual(manifest["discovery_status"], "failed")
                self.assertEqual(manifest["evidence"]["acquisition_attempts"][0]["reason"], "transfer refused")
        saved = Path(result["selection"]).read_bytes()
        discovery.prepare_many(self.register, out, resume=True)
        self.assertEqual(Path(result["selection"]).read_bytes(), saved)
        window = discovery.prepare_many(self.register, self.root / "window", source_kinds=["image"],
                                        offset=1, limit=1)
        self.assertEqual(window["items"][0]["source_id"], "opaque")
        single = discovery.prepare_batch(self.register, "mime", self.root / "single")
        self.assertEqual(discovery._validated_batch(single["batch"])[0]["source_kind"], "image")

    def test_inline_image_requires_matching_parent_and_embedded_bytes(self):
        import hashlib
        uri = "data:image/png;base64,YWJj"
        parent = self.root / "host.html"
        parent.write_text(f'<img src="{uri}">')
        image = dict(id="inline", path="host.html", asset_type="image", download_url=uri,
                     file_sha256=hashlib.sha256(parent.read_bytes()).hexdigest(),
                     sha256=hashlib.sha256(b"abc").hexdigest(), bytes=3)

        def prepare(entry):
            self.register.write_text(json.dumps(entry) + "\n")
            return discovery.prepare_batch(self.register, "inline", self.root / "batch")

        manifest, _ = discovery._validated_batch(prepare(image)["batch"])
        self.assertEqual(manifest["source_sha256"], image["sha256"])
        self.assertEqual(manifest["evidence"]["inline_image"]["parent_sha256"], image["file_sha256"])
        self.assertNotIn(uri, json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "source SHA-256"):
            prepare(dict(image, sha256="0" * 64))
        parent.write_text("removed")
        with self.assertRaisesRegex(ValueError, "parent"):
            prepare(image)
        with self.assertRaisesRegex(ValueError, "absent"):
            prepare(dict(image, file_sha256=hashlib.sha256(parent.read_bytes()).hexdigest()))

    def test_html_conversion_keeps_language_separate_from_register(self):
        source = self.root / "paper.html"
        source.write_text('<html lang="en"><body><p>Joinery details</p></body></html>')
        self.register.write_text(json.dumps(dict(self.entry, path=source.name, language="ja")) + "\n")
        result = discovery.prepare_many(self.register, self.root / "selection")
        manifest, records = discovery._validated_batch(result["items"][0]["batch"])
        row, = [r for r in records if r["content"]]
        self.assertEqual((row["language_candidate"], row["language_declared"], row["language_reviewed"]),
                         ("en", "ja", ""))
        self.assertEqual(manifest["evidence"]["extraction"]["parser"], "Docling")

    def test_html_conversion_failure_keeps_body_language_and_source_proof(self):
        import hashlib
        import extract
        from unittest.mock import patch
        source = self.root / "paper.html"
        source.write_text('<html lang="en"><head><title>Title</title><style>css</style></head>'
                          '<body>Joinery &amp; 木材<script>secret</script><img src="data:image/png;base64,abc">'
                          '<template>sample</template><div hidden>concealed</div></body></html>')
        self.register.write_text(json.dumps(dict(self.entry, path=source.name)) + "\n")
        out = self.root / "selection"
        with patch.object(extract, "convert_other", side_effect=ModuleNotFoundError("missing converter")):
            result = discovery.prepare_many(self.register, out)
            batch = Path(result["items"][0]["batch"])
            manifest, records = discovery._validated_batch(batch)
            row, = [r for r in records if r["content"]]
            self.assertEqual(row["content"].strip(), "Joinery & 木材")
            self.assertEqual((row["language_candidate"], row["language_declared"], row["language_reviewed"]),
                             ("en", "", ""))
            proof = manifest["evidence"]["extraction"]
            self.assertIn("ModuleNotFoundError", proof["reason"])
            self.assertEqual(proof["method"], "passages.normalize_html")
            self.assertEqual(proof["source_sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(proof["text_sha256"], hashlib.sha256(row["content"].encode()).hexdigest())
            self.assertEqual(manifest["discovery_status"], "partial")
            old = dict(method="kb/extract.py", status="partial", reason="source extraction produced no manifest entry")
            manifest["evidence"]["extraction"] = old
            (batch / "discovery-batch.json").write_text(json.dumps(manifest))
            self.assertEqual(discovery.prepare_many(self.register, out, resume=True)["prepared"], 1)
            updated, _ = discovery._validated_batch(batch)
            self.assertIn(old, updated["evidence"]["extraction_history"].values())
        discovery.import_batch(self.db, batch)
        with closing(self.connection()) as db:
            self.assertTrue(discovery.search_discoveries(db, {"term":"Joinery"})[0])
            self.assertFalse(discovery.search_discoveries(db, {"term":"concealed"})[0])

    def test_exact_removal(self):
        for edition in ('first', 'second'):
            discovery.import_batch(self.db, self.batch(edition, {}, edition_id=edition))
        args = self.db, 'spec', 'first'
        token = discovery.remove_source(*args)['preview']
        discovery.import_batch(self.db, self.batch('update', {'source_review_gaps': ['missing']}, edition_id='first'))
        with self.assertRaisesRegex(ValueError, 'stale'):
            discovery.remove_source(*args, confirm=token)
        token = discovery.remove_source(*args)['preview']
        self.assertEqual(discovery.remove_source(*args, confirm=token)['removed'], 2)
        self.assertEqual(discovery.remove_source(*args, confirm=token)['removed'], 0)
        with closing(self.connection()) as db:
            self.assertEqual([r['edition_id'] for r in discovery.search_discoveries(db, {'term': 'Specification'})[0]],
                             ['second'])
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_removal_preview_reports_indexed_alias_and_preserves_independent_edition(self):
        target = self.root / "aliased.jsonl"
        target.write_text(json.dumps(dict(locator="line 1", content="Original label", evidence={
            "reviewed_aliases": [dict(written="Original label", equivalent="Fixture reviewed alias",
                                      start=0, review="checked fixture")]
        })) + "\n")
        selected = self.batch("aliased", {}, page_records=target, edition_id="selected")
        sibling = self.batch("sibling", {}, edition_id="sibling")
        for batch in (selected, sibling):
            discovery.import_batch(self.db, batch)
        with closing(self.connection()) as db:
            before, _ = discovery.search_discoveries(db, {"term":"Fixture reviewed alias", "edition_id":"selected"})
            self.assertTrue(before)
        preview = discovery.remove_source(self.db, "spec", "selected")
        passage, = [r for r in preview["records"] if r["locator"] == "line 1"]
        self.assertEqual(passage["discovery_id"], before[0]["discovery_id"])
        self.assertEqual(passage["reviewed_aliases"][0]["written"], "Original label")
        self.assertEqual(preview["used_terms"], ["Original label"])
        self.assertEqual(preview["affected_indexes"], ["discovery_fts"])
        self.assertEqual(preview["reviewed_search_aliases"], ["Fixture reviewed alias"])
        self.assertEqual(preview["record_kinds"], {"discovery": 2})
        self.assertEqual(preview["record_rows"], 2)
        with self.assertRaisesRegex(ValueError, "another target"):
            discovery.remove_source(self.db, "spec", "sibling", confirm=preview["preview"])
        receipt = discovery.remove_source(self.db, "spec", "selected", confirm=preview["preview"])
        self.assertEqual(receipt["removed"], 2)
        self.assertEqual(discovery.remove_source(self.db, "spec", "selected", confirm=preview["preview"])["outcome"],
                         "already_absent")
        with closing(self.connection()) as db:
            self.assertFalse(discovery.search_discoveries(db, {"term":"Fixture reviewed alias", "edition_id":"selected"})[0])
            self.assertEqual(discovery.get_discovery(db, "spec", "sibling")["edition_id"], "sibling")
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        discovery.import_batch(self.db, selected)
        with closing(self.connection()) as db:
            self.assertTrue(discovery.search_discoveries(db, {"term":"Fixture reviewed alias", "edition_id":"selected"})[0])

    def test_removal_keeps_external_dependent_claim_and_identifies_missing_alias_detail(self):
        for edition in ("selected", "independent"):
            discovery.import_batch(self.db, self.batch(edition, {}, edition_id=edition))
        initial = discovery.remove_source(self.db, "spec", "selected")
        with closing(self.connection()) as db, db:
            db.execute("CREATE TABLE external_claim(id TEXT PRIMARY KEY, ref TEXT REFERENCES discovery_record(discovery_id) ON DELETE CASCADE)")
            chosen, = db.execute("SELECT discovery_id FROM discovery_record WHERE edition_id='selected'").fetchone()
            sibling, = db.execute("SELECT discovery_id FROM discovery_record WHERE edition_id='independent'").fetchone()
            db.executemany("INSERT INTO external_claim VALUES (?,?)", [("chosen", chosen), ("sibling", sibling)])
            db.execute("UPDATE discovery_record SET evidence_json='null' WHERE discovery_id=?", (chosen,))
        preview = discovery.remove_source(self.db, "spec", "selected")
        self.assertEqual(preview["unreadable_alias_records"], 1)
        self.assertEqual(preview["dependent_tables"], [
            dict(table="external_claim", foreign_key=0, target="discovery_record", rows=1)])
        with self.assertRaisesRegex(ValueError, "stale"):
            discovery.remove_source(self.db, "spec", "selected", confirm=initial["preview"])
        with self.assertRaisesRegex(ValueError, "dependent rows outside discovery"):
            discovery.remove_source(self.db, "spec", "selected", confirm=preview["preview"])
        with closing(self.connection()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM external_claim").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM discovery_source").fetchone()[0], 2)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_member_line_locators_and_per_target_import(self):
        entries = []
        for i, data in enumerate((b'# reserved\nunique_identifier = 1\n', b'\x00')):
            path = self.root / f'source{i}.py'
            path.write_bytes(data)
            entries.append(dict(id=f'id{i}', path=path.name, member_path=f'package{i}/module.py',
                                member_sha256=discovery._digest(path)))
        self.register.write_text(''.join(json.dumps(e) + '\n' for e in entries))
        selection = discovery.prepare_many(self.register, self.root / 'selected')['selection']
        for target in (self.db, self.root / 'second.db'):
            target.touch()
            self.assertEqual(discovery.import_many(target, selection)['imported'], 2)
            self.assertEqual(discovery.import_many(target, selection)['attempted'], 0)
            with closing(self.connection(target)) as db:
                self.assertEqual(discovery.get_discovery(db, 'id0')['text_status'], 'extracted_text')
                self.assertEqual(discovery.get_discovery(db, 'id1')['text_status'], 'metadata_only')
                match = discovery.search_discoveries(db, {'term': 'unique_identifier'})[0]
                self.assertEqual(match[0]['locator'], 'package0/module.py:2')

    def test_typed_code_reopens_source_bytes_in_multiple_languages(self):
        snippets = {
            'module.py': 'import missing_target\n\ndef bridge_example():\n    return 17\n',
            'module.ts': 'import { item } from "./missing";\nfunction tsBridge() { return item; }\n',
            'module.go': 'package bridge\nfunc rawCodeStillVisible() {}\n',
        }
        entries = []
        for name, text in snippets.items():
            path = self.root / name
            path.write_text(text)
            entries.append(dict(id=name, path=name, member_path='src/' + name, edition='revision A',
                                sha256=discovery._digest(path), repository_commit='a' * 40))
        self.register.write_text(''.join(json.dumps(row) + '\n' for row in entries))

        def command(*args):
            result = subprocess.run([sys.executable, '-B', discovery.__file__, *map(str, args)],
                                    capture_output=True, text=True, check=True)
            return json.loads(result.stdout)

        selection = command('prepare-many', '--source-list', self.register, '--out', self.root / 'typed')['selection']
        self.assertEqual(command('import-many', '--db', self.db, '--selection', selection)['imported'], 3)
        self.assertEqual(command('import-many', '--db', self.db, '--selection', selection)['attempted'], 0)
        with closing(self.connection()) as db:
            for name in ('module.py', 'module.ts'):
                view = discovery.get_discovery(db, name)
                typed = {row['evidence'].get('type'): row for row in view['records'] if row.get('evidence')}
                self.assertTrue({'code-declaration', 'code-import', 'code-gap'} <= typed.keys())
                for kind in ('code-declaration', 'code-import'):
                    row = typed[kind]
                    evidence = row['evidence']
                    location = evidence['observation']['location']
                    value = snippets[name].encode()[location['start_byte']:location['end_byte']].decode()
                    self.assertEqual(row['content'], value)
                    self.assertEqual(evidence['repository_revision'], 'a' * 40)
                    self.assertEqual(evidence['source_sha256'], discovery._digest(self.root / name))
                    self.assertEqual(location['path'], 'src/' + name)
            rows, _ = discovery.search_discoveries(db, {'term': 'rawCodeStillVisible'})
            self.assertTrue(any(row['locator'] == 'src/module.go:2' for row in rows))
            gap = [row for row in discovery.get_discovery(db, 'module.go')['records']
                   if row.get('evidence', {}).get('type') == 'code-gap']
            self.assertEqual(len(gap), 1)
            self.assertEqual(gap[0]['discovery_status'], 'partial')
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

        snippets['module.py'] = snippets['module.py'].replace('return 17', 'return 29')
        python = self.root / 'updated.py'
        python.write_text(snippets['module.py'])
        entry = dict(entries[0], path=python.name, edition='revision B', sha256=discovery._digest(python),
                     repository_commit='b' * 40)
        self.register.write_text(''.join(json.dumps(row) + '\n' for row in (entries[0], entry)))
        second = command('prepare-many', '--source-list', self.register, '--out', self.root / 'changed',
                         '--offset', 1)['selection']
        self.assertEqual(command('import-many', '--db', self.db, '--selection', second)['imported'], 1)
        with closing(self.connection()) as db:
            self.assertEqual([row['source_id'] for row in db.execute(
                "SELECT source_id FROM discovery_source ORDER BY source_id"
            )], ['module.go', 'module.py', 'module.py', 'module.ts'])

    def test_archive_pins_outside_selection_and_resume(self):
        commit = 'a' * 40
        edition = f'Git tag v1.2.3 peeled commit {commit}; tag date 2026-01-01'
        parent = dict(id='package', path='package.zip', sha256='b' * 64, edition=edition)
        children = []
        for name in ('helper.py', 'guide.md', 'notice.txt'):
            path = self.root / name
            path.write_text(f'Example text {name}\n')
            children.append(dict(id=name, path=name, edition=edition, archive=parent['id'],
                                 member='project/' + name, sha256=discovery._digest(path)))

        def register(entries):
            self.register.write_text(''.join(json.dumps(row) + '\n' for row in entries))

        register([parent, *children])
        out = self.root / 'members'
        result = discovery.prepare_many(self.register, out, offset=1, limit=3)
        self.assertEqual(result['prepared'], 3, result['items'])
        for item, entry in zip(result['items'], children):
            manifest, rows = discovery._validated_batch(item['batch'])
            expected = dict(archive='package', archive_sha256=parent['sha256'], member_path=entry['member'],
                            member_sha256=entry['sha256'], tag='v1.2.3', commit=commit)
            content = [row for row in rows if row['content'].strip()]
            self.assertTrue(content)
            for evidence in [manifest['evidence']['extraction'], *(row['evidence'] for row in content)]:
                self.assertEqual({key: evidence[key] for key in expected}, expected)
                self.assertNotIn(str(self.root), json.dumps(evidence))
            self.assertEqual(manifest['metadata']['edition'], edition)
            if entry['id'].endswith('.py'):
                self.assertEqual(content[0]['locator'], 'project/helper.py:1')
            else:
                self.assertIn('span_sha256', content[0]['evidence'])
        register([dict(parent, extraction='different.json'), *children, self.entry])
        self.assertEqual(discovery.prepare_many(self.register, out, resume=True)['prepared'], 3)
        for replacement in ([dict(parent, sha256='c' * 64)], [dict(parent, edition='new')], []):
            register([*replacement, *children])
            with self.assertRaisesRegex(ValueError, 'archive parent'):
                discovery.prepare_many(self.register, out, resume=True)

        pinned = dict(children[2], archive_sha256=parent['sha256'], member_sha256=children[2]['sha256'],
                      tag='v1.2.3', commit=commit)
        register([pinned])
        self.assertEqual(discovery.prepare_many(self.register, self.root / 'standalone')['prepared'], 1)
        for i, changes in enumerate([dict(tag='wrong'), dict(archive_sha256='e' * 64),
                                     dict(member_sha256='d' * 64), dict(repository_commit='f' * 40)]):
            register([parent, dict(pinned, **changes), children[0]])
            result = discovery.prepare_many(self.register, self.root / f'conflict{i}', offset=1)
            self.assertEqual((result['prepared'], result['failed']), (1, 1))
            self.assertIn('conflicting archive', result['items'][0]['reason'])

    def test_legacy_archive_replay_keeps_history_and_adds_pins(self):
        from unittest.mock import patch
        code = self.root / 'reader.py'
        code.write_text('reading = True\n')
        parent = dict(id='parent', path='package.zip', sha256='d' * 64)
        entries = [dict(id=p.name, path=p.name, archive='parent', member='src/' + p.name,
                        sha256=discovery._digest(p), extraction=None) for p in (code, self.source)]
        self.register.write_text(''.join(json.dumps(row) + '\n' for row in [parent, *entries]))
        out = self.root / 'legacy'
        original = discovery._extract_records
        legacy = dict(method='kb/extract.py', extraction_class='unsupported', status='partial',
                      source_sha256=entries[0]['sha256'], reason='unsupported source')

        def old_reader(entry, *args):
            if entry['id'] == code.name:
                return None, legacy
            return original(entry, *args)

        def old_evidence(item, digest):
            item.pop('archive_parents', None)
            return {}

        with patch.object(discovery, '_source_entry', side_effect=lambda entry: entry), \
                patch.object(discovery, '_extract_records', side_effect=old_reader), \
                patch.object(discovery, '_member_evidence', side_effect=old_evidence):
            first = discovery.prepare_many(self.register, out, offset=1)
        self.assertEqual(first['prepared'], 2, first)
        path = Path(first['items'][0]['batch']) / 'discovery-batch.json'
        data = json.loads(path.read_text())
        archive = dict(archive_sha256=parent['sha256'], archive_member_path=entries[0]['member'])
        data['evidence']['archive_member_provenance'] = archive
        path.write_text(json.dumps(data))
        self.assertEqual(discovery.import_many(self.db, first['selection'])['imported'], 2)
        with closing(self.connection()) as db:
            prior_ids = {row[0] for row in db.execute('SELECT discovery_id FROM discovery_record')}
        fresh = discovery.prepare_many(self.register, self.root / 'fresh', offset=1)
        self.assertEqual(fresh['prepared'], 2, fresh)
        updated = discovery.import_many(self.db, fresh['selection'])
        self.assertEqual(updated['imported'], 2, updated)
        for item in fresh['items']:
            discovery.import_batch(self.db, item['batch'])
        self.assertEqual(discovery.import_many(self.db, fresh['selection'])['attempted'], 0)
        resumed = discovery.prepare_many(self.register, out, resume=True)
        self.assertEqual(resumed['prepared'], 2, resumed)
        imported = discovery.import_many(self.db, first['selection'])
        self.assertEqual(imported['imported'], 2, imported)
        with closing(self.connection()) as db:
            stored_ids = {row[0] for row in db.execute('SELECT discovery_id FROM discovery_record')}
            self.assertTrue(prior_ids < stored_ids)
            for entry in entries:
                proof = discovery.get_discovery(db, entry['id'])['evidence']
                self.assertEqual(proof['source_entry_sha256'], discovery._entry_digest(discovery._source_entry(entry)))
                self.assertEqual(proof['source_entry_history'], {discovery._entry_digest(entry): {'extraction': None}})
            source = discovery.get_discovery(db, code.name)
            self.assertEqual(source['evidence']['archive_member_provenance'], archive)
            self.assertEqual(list(source['evidence']['extraction_history'].values()), [legacy])
            self.assertEqual(source['evidence']['extraction']['method'], 'utf8-lines')
            self.assertEqual(source['text_status'], 'extracted_text')
            rows = db.execute("SELECT evidence_json FROM discovery_record WHERE locator!='source metadata'").fetchall()
            evidence_rows = [json.loads(row[0]) for row in rows]
            gaps = [row for row in evidence_rows if row.get('type') == 'code-gap']
            self.assertEqual(len(evidence_rows) - len(gaps), 2)
            self.assertEqual(len(gaps), 1)
            self.assertIn('pinned repository commit', gaps[0]['observation']['reason'])
            for row in evidence_rows:
                self.assertEqual(row['archive_sha256'], parent['sha256'])
        for changes in (dict(source_sha256='e' * 64), dict(method='another-reader')):
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                discovery._merge_source_evidence({'extraction': legacy},
                    {'extraction': {**source['evidence']['extraction'], **changes}}, legacy['source_sha256'])

        changed = dict(entries[0], title='different registration')
        self.register.write_text(json.dumps(parent) + '\n' + json.dumps(changed))
        mismatch = discovery.prepare_many(self.register, self.root / 'mismatch', offset=1)
        with self.assertRaisesRegex(ValueError, 'source_entry_sha256'):
            discovery.import_batch(self.db, mismatch['items'][0]['batch'])

    def test_selection_rejects_modified_entry(self):
        for index, derivative in enumerate(({}, {'extraction': None})):
            out = self.root / f'entry-{index}'
            result = discovery.prepare_many(self.register, out)
            path = Path(result['selection'])
            selection = json.loads(path.read_text())
            item = selection['items'][0]
            item['entry'].update(derivative)
            item['entry_sha256'] = discovery._entry_digest(item['entry'])
            item['entry']['title'] = 'edited after selection'
            path.write_text(json.dumps(selection))
            with self.assertRaisesRegex(ValueError, 'stored SHA-256'):
                discovery.prepare_many(self.register, out, resume=True)
            with self.assertRaisesRegex(ValueError, 'stored SHA-256'):
                discovery.import_many(self.db, path)
            self.assertEqual(self.db.stat().st_size, 0)

    def test_exact_cross_span_term_counts(self):
        self.source.write_text('# One\n' + 'cognitive architecture\n' * 1001 +
                               '# Two\n' + 'cognitive architecture\n' * 20)
        rows = passages.terms(self.source, 'markdown', 1, None, 'en', max_words=2)
        term = next(row for row in rows if row['term'] == 'cognitive architecture')
        self.assertEqual((term['count'], term['spans']), (1021, 2))

    def test_public_locator_projection(self):
        evidence = dict(source_id='manual', passage_id='psg:manual:1', physical_pdf_page=8, printed_page=7,
                        docling_text='#/texts/3', cited_reference_as_printed='(Ref 2)', cited_reference_resolved=False)
        self.assertEqual(annotation_schema.public_annotations({'source_evidence': evidence, 'private': 'x'}),
                         {'source_evidence': evidence, 'schema_version': 1})
        for bad in (dict(evidence, private='x'), dict(evidence, physical_pdf_page=False)):
            self.assertFalse(annotation_schema.public_annotations({'source_evidence': bad}))

    def test_cardinality_must_use_the_required_datatype(self):
        tested = []
        for name, asserted, expected in test_ontology.RULE_CASES:
            if not name.startswith('cls-max'):
                continue
            tested.append(name)
            for datatype in ('xsd:nonNegativeInteger', 'xsd:string', 'xsd:integer', 'xsd:decimal'):
                with self.subTest(rule=name, datatype=datatype), closing(test_ontology.new_db()) as db:
                    assertions = test_ontology.facts(*asserted)
                    assertions[0]['datatype'] = datatype
                    ontology.load(db, dict(facts=assertions))
                    reasoning.reason(db, test_ontology.AS_OF, identity='merge')
                    actual = test_ontology.derived(db, *expected)
                    if datatype != 'xsd:nonNegativeInteger':
                        self.assertIsNone(actual)
                    else:
                        self.assertEqual(actual, 'owl2rl:' + name)
                        derived_id = db.execute(
                            "SELECT f.fact_id FROM kb_fact f JOIN kb_fact_trace t USING(fact_id) WHERE t.rule_id=?",
                            (actual,)).fetchone()[0]
                        trace = reasoning.explain(db, derived_id)['steps']
                        premise = next(step for step in trace if step['triple'] == assertions[0]['triple'])
                        self.assertEqual(premise['datatype'], datatype)
                        self.assertEqual(trace[0]['rule']['version'], 1)
        self.assertEqual(len(tested), 6)
        self.assertEqual(set(owl2rl.DATATYPE_COVERAGE), {'dt-type1', 'dt-type2', 'dt-eq', 'dt-diff', 'dt-not-type'})
        for name, record in owl2rl.DATATYPE_COVERAGE.items():
            self.assertFalse(record['supported'])
            self.assertIn('Table 8', record['locator'])
            self.assertIn(name, record['locator'])
        self.assertIn('W3C-OWL2-RL-T8', [r['id'] for r in owl2rl.source_seed()['evidence']])

    def test_cardinality_correction_preserves_the_earlier_rule_version(self):
        from unittest.mock import patch

        original = owl2rl.records

        def prior_records(passages):
            rows = original(passages)
            for row in rows:
                if row['rule_id'].startswith('owl2rl:cls-max'):
                    row['body'] = [pattern[:4] for pattern in row['body']]
            return rows

        name, assertions, expected = next(row for row in test_ontology.RULE_CASES if row[0] == 'cls-maxc1')
        asserted = test_ontology.facts(*assertions)
        asserted[0]['datatype'] = 'xsd:integer'
        with patch.object(owl2rl, 'records', side_effect=prior_records):
            db = test_ontology.new_db()
        with closing(db):
            ontology.load(db, dict(facts=asserted))
            change = ontology.load_owl2rl(db, valid_from='2026-01-02')
            self.assertEqual(len(change['added']), 6)
            versions = db.execute(
                "SELECT version, valid_from, valid_until FROM kb_inference_rule WHERE rule_id=? ORDER BY version",
                ('owl2rl:' + name,)).fetchall()
            self.assertEqual(versions, [(1, None, '2026-01-02'), (2, '2026-01-02', None)])
            reasoning.reason(db, '2026-01-01')
            self.assertEqual(test_ontology.derived(db, *expected), 'owl2rl:' + name)
            reasoning.reason(db, '2026-01-02')
            self.assertIsNone(test_ontology.derived(db, *expected))

    def test_candidate_context_round_trip(self):
        with closing(test_ontology.new_db()) as db:
            citation = 'psg:TEST-OD101-S3'
            ontology.load(db, dict(
                entities=[dict(entity_id=k, kind='class') for k in ('ex:A', 'ex:B')],
                meanings=[dict(meaning_id=k, entity_id='ex:' + k, domain_id='general',
                               authority='domain_passage', definition=k, passage_id=citation) for k in 'AB'],
                forms=[dict(meaning_id=k, written_form='term', language='en', form_type='canonical',
                            passage_id=citation) for k in 'AB']))
            occurrences = [dict(passage_id=citation, start_offset=i, end_offset=i+4, method='pattern',
                                language='en', written_form='term', candidate_meaning_ids=ids)
                           for i, ids in enumerate([['A'], ['A', 'B'], []])]
            for _ in range(2):
                ontology.load(db, {'occurrences': occurrences})
            self.assertEqual(ontology.closure(db)['pending_context']['count'], 1)
            _, exported = ontology.export_records(db)
            self.assertEqual({row['start_offset']: row['candidate_meaning_ids'] for row in exported['occurrences']},
                             {0: ['A'], 1: ['A', 'B'], 2: []})
            self.assertFalse(any(row.get('meaning_id') for row in exported['occurrences']))
            ontology.load(db, dict(occurrences=[dict(occurrences[0], meaning_id='A')]))
            self.assertEqual(ontology.closure(db)['pending_context']['count'], 0)

    def test_a_later_reason_replaces_the_review_of_an_occurrence_and_keeps_the_earlier_one(self):
        with closing(test_ontology.new_db()) as db:
            row = dict(passage_id='psg:TEST-OD101-S3', start_offset=0, end_offset=4, method='pattern', language='en',
                       written_form='term', candidate_meaning_ids=[])
            read = "SELECT reason FROM src_occurrence_review"
            ontology.load(db, {'occurrences': [row]})
            for reason in ('The passage names a period of time.', 'The passage names a school term.'):
                ontology.load(db, {'occurrences': [dict(row, review_reason=reason)]})
                self.assertEqual(db.execute(read).fetchall(), [(reason,)])
            ontology.load(db, {'occurrences': [row]})
            self.assertEqual(db.execute(read).fetchall(), [('The passage names a school term.',)])
            history = db.execute("SELECT record FROM hist_record_withdrawal WHERE table_name='src_occurrence_review'")
            self.assertEqual({json.loads(record)['reason'] for record, in history},
                             {'unresolved', 'The passage names a period of time.'})

    def test_review_withdrawal_form_change_and_migration(self):
        import test_ontology_iteration4
        with closing(test_ontology_iteration4.old_layer()[0]) as db:
            oid = db.execute('SELECT occurrence_id FROM src_entity_occurrence WHERE start_offset=1').fetchone()[0]
            ontology.insert_legacy(db, 'src_occurrence_review', (oid, '[]', 'unresolved', 'Needs review'))
            ontology.create(db)
            history = db.execute("SELECT record FROM hist_record_withdrawal WHERE table_name='src_occurrence_review'").fetchall()
            self.assertEqual([json.loads(r[0])['reason'] for r in history], ['Needs review'])
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

        with closing(test_ontology.new_db()) as db:
            citation = 'psg:TEST-OD101-S3'
            form = dict(written_form='term', language='en')
            ontology.load(db, dict(
                entities=[dict(entity_id='ex:' + k, kind='class') for k in 'AB'],
                meanings=[dict(meaning_id=k, entity_id='ex:' + k, domain_id='general',
                               authority='domain_passage', definition=k, passage_id=citation) for k in 'AB'],
                forms=[dict(form, meaning_id=k, form_type='canonical', passage_id=citation) for k in 'AB'],
                occurrences=[dict(form, passage_id=citation, start_offset=i, end_offset=i+4, method='pattern',
                                  candidate_meaning_ids=ids, review_reason='Needs qualified review')
                             for i, ids in enumerate([['A'], ['A', 'B']])]))
            ontology.withdraw(db, dict(reason='direct', occurrences=[dict(form, passage_id=citation, start_offset=0)]))
            ontology.withdraw(db, dict(reason='change', forms=[dict(form, meaning_id='A')]))
            records, exported = ontology.export_records(db)
            self.assertEqual(exported['occurrences'][0]['candidate_meaning_ids'], ['B'])
            with closing(test_ontology.new_db()) as other:
                ontology.load(other, records)
                ontology.load(other, exported)
                self.assertEqual(ontology.closure(other)['pending_context']['count'], 1)
            ontology.withdraw(db, dict(reason='all', forms=[dict(form, meaning_id='B', all_occurrences=True)]))
            history = {k: json.loads(v) for k, v in db.execute(
                "SELECT reason,record FROM hist_record_withdrawal WHERE table_name='src_occurrence_review'")}
            for reason, candidates, state in [('direct', ['A'], 'pending_context'), ('change', ['A', 'B'], 'ambiguous'),
                                              ('all', ['B'], 'pending_context')]:
                self.assertEqual(json.loads(history[reason]['candidate_meaning_ids']), candidates)
                self.assertEqual(history[reason]['review_state'], state)
                self.assertEqual(history[reason]['reason'], 'Needs qualified review')

    def test_source_batch_targets_keep_rights_gaps_and_facts(self):
        batch = self.root / 'source-batch'
        self.register.write_text(json.dumps(dict(self.entry, licence='notice paragraph 2', language='en')))
        load_sources.prepare_batch(self.register, 'spec', batch, 'revA')
        review = json.loads((batch / 'review.json').read_text())
        review['evidence_gaps'] = [dict(gap_id='missing', source_locator=f'page {i}', finding='lost header')
                                   for i in [3, 5]]
        (batch / 'review.json').write_text(json.dumps(review))
        (batch / 'records.json').write_text(json.dumps(dict(facts=[
            dict(triple=['ex:item', 'ex:reported', 'value'], object_kind='literal', passage_id='psg:spec:0001')])))
        load_sources.mark_batch_ready(batch)
        targets = [self.root / f'candidate{i}' / 'kb.db' for i in range(2)]
        for target in targets:
            target.parent.mkdir()
            ontology.open_db(target, 'init').close()
        keys = []
        for target in targets + targets:
            result = load_sources.import_batch(batch, target, 'revA')
            keys.append(result['import_target'])
            with closing(self.connection(target)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 1)
                self.assertEqual(db.execute('SELECT count(*) FROM src_review_gap').fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT json_extract(rights_json,'$.licence') FROM src_edition_evidence")
                                 .fetchone()[0], 'notice paragraph 2')
        self.assertEqual(keys[:2], keys[2:])
        self.assertNotEqual(keys[0], keys[1])
        with closing(ontology.open_db(targets[0])) as db:
            gap = db.execute("SELECT gap_key FROM src_review_gap WHERE locator='page 3'").fetchone()[0]
            ontology.load(db, dict(gap_resolutions=[dict(gap_key=gap, resolution='verified on original page 3')]))
            self.assertEqual(db.execute('SELECT locator FROM src_review_gap WHERE resolution IS NULL').fetchall(),
                             [('page 5',)])

        self.assertEqual(load_sources.import_batch(batch, targets[0], 'revA')['status'], 'complete')

    def test_source_receipt_detects_changes_before_replay(self):
        import build
        from unittest.mock import patch
        batch = self.root / 'replay'
        load_sources.prepare_batch(self.register, 'spec', batch, 'revA')
        fact = dict(triple=['ex:item', 'ex:reported', 'value'], object_kind='literal', passage_id='psg:spec:0001')
        (batch / 'records.json').write_text(json.dumps(dict(facts=[fact])))
        media = dict(provider='url', record_id='picture', revision='1',
                     canonical_uri='https://example.test/figure', media_type='image',
                     mime_type='image/png', title='Figure', observed_at='2026-12-17T00:00:00Z',
                     passage_id=fact['passage_id'],
                     segments=[dict(segment_type='figure', page_number=1, text='Plan')])
        (batch / 'media.jsonl').write_text(json.dumps(media))
        load_sources.mark_batch_ready(batch)
        target, independent = self.root / 'first/kb.db', self.root / 'second/kb.db'
        target.parent.mkdir()
        with patch.object(ontology, 'cover_new_tables'):        # the file of a program of before the column check_errors
            ontology.open_db(target, 'init').close()
        independent.parent.mkdir()
        ontology.open_db(independent, 'init').close()
        args = batch, target, 'revA'
        with patch.object(ontology.RecordLoader, 'load', side_effect=RuntimeError('interrupt')):
            with self.assertRaisesRegex(RuntimeError, 'interrupt'):
                load_sources.import_batch(*args)
        with closing(self.connection(target)) as db:
            db.executescript('DELETE FROM src_source_passage;')
        with self.assertRaisesRegex(ValueError, 'target_missing: source-loaded'):
            load_sources.import_batch(*args)
        with patch('media_reference.add_reference', side_effect=RuntimeError('media interrupt')):
            with self.assertRaisesRegex(RuntimeError, 'media interrupt'):
                load_sources.import_batch(*args, restore_missing=True)
        with closing(self.connection(target)) as db:
            db.executescript("DELETE FROM kb_fact WHERE subject='ex:item';")
        with self.assertRaisesRegex(ValueError, 'target_missing: records-loaded'):
            load_sources.import_batch(*args)
        load_sources.import_batch(*args, restore_missing=True)
        self.assertTrue(table_rules.add_to_file(target)['written'])
        load_sources.import_batch(*args)        # the digests of the first import stay valid
        load_sources.import_batch(batch, independent, 'revA')
        cmd = ['import-batch', '--batch', str(batch), '--db', str(target), '--kb-revision', 'revA']
        with closing(self.connection(target)) as db:
            db.executescript("UPDATE kb_fact SET object='changed' WHERE subject='ex:item';")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(build.main(cmd + ['--restore-missing']), 2)
                self.assertIn('target_invalid', errors.getvalue())
            self.assertEqual(db.execute("SELECT object FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 'changed')
            db.executescript("DELETE FROM kb_fact WHERE subject='ex:item';")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(build.main(cmd), 2)
                self.assertIn('target_missing', errors.getvalue())
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject='ex:item'").fetchone()[0], 0)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(cmd + ['--restore-missing']), 0)
            for table in ('media_segment', 'media_reference'):
                db.executescript('PRAGMA foreign_keys=ON; DELETE FROM ' + table + ';')
                with self.assertRaisesRegex(ValueError, 'target_missing.*' + table):
                    load_sources.import_batch(*args)
                load_sources.import_batch(*args, restore_missing=True)
                self.assertEqual(db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 1)
        fresh = self.root / 'rebuilt.db'
        ontology.open_db(fresh, 'init').close()
        fresh.replace(target)
        with self.assertRaisesRegex(ValueError, 'target_missing'):
            load_sources.import_batch(*args)
        with closing(self.connection(target)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)
        self.assertEqual(load_sources.import_batch(batch, independent, 'revA')['status'], 'complete')
        self.assertEqual(load_sources.import_batch(*args, restore_missing=True)['status'], 'complete')
        with patch.object(load_sources, 'load', side_effect=AssertionError('unexpected source rewrite')):
            self.assertEqual(load_sources.import_batch(*args)['status'], 'complete')

    def test_reviewed_alias_keeps_original_spelling(self):
        pages = self.root / 'pages.jsonl'
        alias = dict(written='I CARUS', equivalent='ICARUS', start=0, review='visual check at page 2')
        first = dict(content='I CARUS in the diagram.', locator='page 2', evidence={'reviewed_aliases': [alias]})
        second = dict(content='I CARUS in a different context.', locator='page 3')
        pages.write_text(json.dumps(dict(first, evidence={})) + '\n' + json.dumps(second))
        original = self.batch('unreviewed', {}, page_records=pages)
        discovery.import_batch(self.db, original)
        pages.write_text(json.dumps(first) + '\n' + json.dumps(second))
        discovery.import_batch(self.db, self.batch('reviewed', {}, page_records=pages))
        discovery.import_batch(self.db, original)
        with closing(self.connection()) as db:
            rows = discovery.search_discoveries(db, {'term': 'icarus'})[0]
            self.assertEqual([r['locator'] for r in rows], ['page 2'])
            self.assertEqual(rows[0]['excerpt'], first['content'])
            self.assertEqual(rows[0]['evidence']['reviewed_aliases'], [alias])
        alias['start'] = 1
        pages.write_text(json.dumps(first))
        with self.assertRaisesRegex(ValueError, 'original text'):
            self.batch('invalid', {}, page_records=pages)

    def test_multilingual_names_and_explicit_length_bound(self):
        self.source.write_text('# Span\n' + 'logic for discrete event control\n' * 3)
        def candidates(size):
            return {r['term'] for r in passages.terms(self.source, 'markdown', 1, None, 'en', max_words=size)}
        self.assertIn('logic for discrete event control', candidates(5))
        self.assertNotIn('logic for discrete event control', candidates(4))
        self.assertIn('discrete event', candidates(4))
        with checks.collected_warnings() as warnings:
            self.assertEqual(candidates(33), candidates(32))
        self.assertIn('max_words must be between 1 and 32', warnings[0])
        self.assertEqual(len(passages._japanese_grams('建築 ' * 1021)['建築']['offsets']), 1021)
