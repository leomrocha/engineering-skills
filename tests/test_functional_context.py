"""Source entry-point coverage for I3 compact routing and verified context."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workflow_fixtures import choose_route
from harness import cli, disclosure, operations, session_start
from harness.state import RelatedObjects, Store
from installers.native import activate_local
import test_functional_intent
import test_functional_recall


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "installers/multiclient/adapter"
with patch.object(sys, "path", [str(ADAPTER), *sys.path]):
    from installers.multiclient.adapter import project_setup

PACKAGE = operations.package
SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"
WIRE_CAP = 4096
REFERENCE_CAP = 8
HOST_ENVELOPE = dict(context_bytes=WIRE_CAP, references=REFERENCE_CAP)
DRAFTING = {"engineering-writing", "engineering-controlled-language"}
BASELINE_WAITS = {
    # The I3 profile bodies. Commit 7a1f35eb records the later CAD catalogue wording.
    "architect": "8fa8ae98d2dfe5f827aaf21ce2b686be8e68e9acac0ec767fb7871b7fbc14773",
    "building-construction-engineer": "ef0020270752e74af4fb1a25940aa55fc8c6c55234091772c638cd4026384b52",
    "cad-expert": "08fc73381d7b245f4f0ebb46c681322b4529e59cccb01be828e47952103d0709",
    "civil-engineer": "e6636d095ccbaa62493009e96f3ccca26e87f3731ada6dff3e4d1bb94a8d52d3",
    "electrical-engineer": "1750762b80b10e2fdebf5c9e3f62b0219b53f8b5aec557a165dfd29d2e8da8de",
    "electronics-engineer": "4dfc3a50ac7b3aed30403169eebc1e48c4dbcdfd07a1bde9a5fd9254dd467378",
    "independent-technical-reviewer": "18722bd2268f6031d7394c6a0936421c7886c7a6638707420f6b1e4999c32162",
    "knowledge-base-curator": "4c1591a4f84b6ebdb80e9f34fad652f8a95ea5721ebd76266dc8c6bd876a0a35",
    "mechanical-engineer": "600ffcc946042b1486deaeff0d1e18447b9a45cd89994e6ff3431595beac2bc4",
    "research-clerk": "3137c567f8e07121c8cd766eda05c3b514ca520550d130ac64ac77cb13bf090c",
    "simulation-expert": "fb74fa872d018ea4b97115f69c4becf9093e1e9d0c1b0f88b4edfb013f04871e",
    "software-engineer": "be76dda878241b676a80fdb1e8f223fcfe8bc4bc2c27eda523d0cdc24ec2ac5a",
    "structural-engineer": "15ebc4884a77d72ba07223421c63bfa42d98f0095c77655af68e6abbb671abb5",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(record):
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def prompt_event(prompt, **extra):
    return dict(hook_event_name="UserPromptSubmit", prompt=prompt, **extra)


class ContextSelectionTests(unittest.TestCase):
    def stable_route(self, route):
        self.assertEqual(route["digest"], operations.digest(
            {key: value for key, value in route.items() if key != "digest"}))
        access = route["message_access"]
        self.assertIn(access["status"], {"available", "unavailable"})
        stable = deepcopy(route)
        stable.pop("digest")
        if access["status"] == "available":
            self.assertEqual(access["expand"]["tool"], "eng_sk_recall")
            arguments = access["expand"]["arguments"]
            self.assertEqual(arguments["operation_version"], "1")
            self.assertRegex(arguments["continuation"], r"^[0-9a-f]{48}$")
            stable["message_access"]["expand"]["arguments"]["continuation"] = "<per-call>"
        else:
            self.assertNotIn("expand", access)
        return stable

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        isolated = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                              XDG_STATE_HOME=str(self.root / "state"), XDG_CONFIG_HOME=str(self.root / "config"))
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop("ENGINEERING_SKILLS_BINDING", None)
        os.environ.pop("ENGINEERING_SKILLS_RUNTIME", None)
        operations.local_models.change(classifier=False)
        self.store = Store(self.project)
        self.manifest = PACKAGE.manifest()
        self.index = PACKAGE.read_route_sections(self.manifest)

    def cli(self, name, *args, data=None, expected=0, cwd=None):
        completed = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts" / (name + ".py"), *args],
            cwd=cwd or self.project,
            input=json.dumps(data, ensure_ascii=False).encode(),
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(completed.returncode, expected, (completed.stderr or completed.stdout)[:800])
        return completed

    def hook(self, prompt, **extra):
        with patch.object(sys, "stdin", io.StringIO(json.dumps(prompt_event(prompt, **extra)))):
            return cli.invoke(self.store, SimpleNamespace(action="hook"))

    def read_route(self, reply):
        if reply.get("decision") == "block":
            return json.loads(reply["reason"])["route"]
        guidance = reply["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(guidance.count("Routing decision: "), 1)
        return json.loads(guidance.rsplit("Routing decision: ", 1)[1])

    def files(self):
        return {file.relative_to(self.root).as_posix(): sha(file.read_bytes())
                for file in self.root.rglob("*") if file.is_file()}

    def current_profile(self, role, mode):
        row = next(item for item in self.manifest["components"] if item["id"] == role)
        text = (ROOT / row["path"]).read_text()
        start = text.index("## " + row["heading"] + "\n")
        end = re.search(r"^#{1,2} ", text[start + 3:], re.M)
        body = text[start:start + 3 + end.start()] if end else text[start:]
        return body.splitlines()[0] if role == "software-engineer" and mode == "wait" else body

    def test_legacy_full_defaults_for_all_profile_mode_pairs(self):
        profiles = {row["id"] for row in self.manifest["components"] if row["kind"] == "profile"}
        self.assertEqual(set(BASELINE_WAITS), profiles)
        before = self.files()
        for role in sorted(profiles):
            for mode in ("wait", "discussion", "local-retrieval"):
                with self.subTest(role=role, mode=mode):
                    arguments = [role] if mode == "wait" else [role, "--mode", mode]
                    harness = json.loads(self.cli("eng_sk", "route", *arguments).stdout)
                    package = json.loads(self.cli("package", "route", *arguments).stdout)
                    route = harness["route"]
                    self.assertEqual(set(harness), {"route", "skill_digests", "version"})
                    self.assertEqual(harness["version"], self.manifest["version"])
                    self.assertEqual((route["role"], route["mode"]), (role, mode))
                    self.assertEqual(route["profile"], self.current_profile(role, mode))
                    expected = {"engineering-router"}
                    if mode == "wait":
                        self.assertEqual(set(route), {"role", "mode", "profile"})
                        self.assertEqual(sha(canonical(package)), BASELINE_WAITS[role])
                    else:
                        procedure = "engineering-discussion" if mode == "discussion" else "knowledge-search"
                        self.assertEqual(route["procedure"]["id"], procedure)
                        self.assertEqual({row["id"] for row in route["drafting"]}, DRAFTING)
                        expected.update((procedure, *DRAFTING))
                        if role == "software-engineer":
                            self.assertEqual(route["specialist"]["id"], "software-engineering")
                            expected.add("software-engineering")
                    self.assertEqual(set(harness["skill_digests"]), expected)
                    index = self.index["components"]
                    self.assertEqual(harness["skill_digests"], {
                        skill: sha(canonical((ROOT / index[skill]["path"]).read_text())) for skill in expected
                    })
                    expected_package = dict(route)
                    if "specialist" in route:
                        expected_package["skill_digests"] = harness["skill_digests"]
                    self.assertEqual(package, expected_package)
        self.assertEqual(self.files(), before)

    def test_route_errors_preserve_an_independent_valid_route(self):
        for name in ("package", "eng_sk"):
            with self.subTest(command=name):
                unknown = self.cli(name, "route", "unknown-profile", expected=2)
                self.assertIn(b"unknown profile", unknown.stderr)
                wrong_mode = self.cli(name, "route", "architect", "--mode", "unsupported", expected=2)
                self.assertIn(b"invalid choice", wrong_mode.stderr)
                self.assertTrue(self.cli(name, "route", "architect").stdout)

    def assert_compact(self, row, role, mode):
        self.assertEqual(row["detail"], "compact")
        self.assertEqual((row["owner_profile"], row["mode"]), (role, mode))
        self.assertTrue(row["operation"])
        self.assertTrue(row["reason"])
        self.assertTrue(row["next_action"])
        self.assertTrue(row["evidence_obligation"])
        self.assertEqual(row["package_version"], self.manifest["version"])
        self.assertEqual(row["digest"], sha(canonical({key: value for key, value in row.items() if key != "digest"})))
        self.assertEqual(row["obligation_ids"][:2],
                         ["apply-project-instructions", "preserve-trusted-authorization"])
        found = row["skill_references"]
        for ref in found:
            self.assertNotIn("content", ref)
            indexed = self.index["components"][ref["skill_id"]]
            self.assertEqual(ref["path"], indexed["path"])
            self.assertEqual(ref["revision"], self.manifest["version"])
            body = (ROOT / ref["path"]).read_bytes()[ref["start_byte"]:ref["end_byte"]]
            self.assertEqual(ref["sha256"], sha(body))
        return {ref["skill_id"] for ref in found}

    def test_compact_cli_bytes_specialist_and_wait(self):
        for name in ("package", "eng_sk"):
            for mode in ("wait", "discussion", "local-retrieval"):
                with self.subTest(command=name, mode=mode):
                    args = ("route", "software-engineer", "--mode", mode)
                    full = self.cli(name, *args).stdout
                    compact = self.cli(name, *args, "--detail", "compact").stdout
                    row = json.loads(compact)
                    found = self.assert_compact(row, "software-engineer", mode)
                    if mode == "wait":
                        self.assertEqual(found, {"software-engineer"})
                        self.assertEqual(row["skill_references"][0]["section"], "first-line")
                        self.assertEqual(row["skills"], [])
                        self.assertIn("acknowledge-role-and-wait", row["obligation_ids"])
                    else:
                        self.assertLess(len(compact), len(full))
                        self.assertTrue(DRAFTING | {"software-engineer", "software-engineering",
                                                    "engineering-router"} <= found)
                        procedure = "engineering-discussion" if mode == "discussion" else "knowledge-search"
                        self.assertIn(procedure, found)
        wait = self.read_route(self.hook("Load the mechanical engineer profile and wait."))
        self.assertEqual(self.assert_compact(wait, "mechanical-engineer", "wait"), {"mechanical-engineer"})

    def test_non_wait_sections_use_verified_retrieval_and_full_fallback(self):
        route = self.read_route(self.hook("Review software architecture and implementation changes"))
        self.assertIn("apply-project-instructions", route["obligation_ids"])
        self.assertIn("preserve-trusted-authorization", route["obligation_ids"])
        self.assertIn("verify-required-context", route["obligation_ids"])
        self.assertIn("apply-engineering-drafting", route["obligation_ids"])
        self.assertTrue(route["skill_references"])
        sections = {ref["skill_id"]: ref["section"] for ref in route["skill_references"]}
        self.assertTrue(all(section == ("follow-a-compact-retrieval-route" if skill == "knowledge-search" else "full")
                            for skill, section in sections.items()))
        for ref in route["skill_references"]:
            with self.subTest(skill=ref["skill_id"]):
                resolved = operations.route_section(
                    self.store, self.manifest, ref["skill_id"], ref["section"], ref["sha256"]
                )
                self.assertEqual({key: resolved[key] for key in ref}, ref)
                self.assertEqual(sha(resolved["content"].encode()), ref["sha256"])

    def test_hook_preserves_frozen_intent_and_references(self):
        for case in test_functional_intent.PROBES:
            case_id, prompt, intent, operation, owner, mode, evidence, readers, skills = case
            with self.subTest(case=case_id):
                result = self.hook(prompt)
                if intent in {"command", "chat", "constraint"}:
                    continue
                route = self.read_route(result)
                self.assertEqual(route["intent"], intent)
                self.assertEqual(route["operation"], test_functional_intent.OPERATION_LABELS.get(operation, operation))
                self.assertEqual(route["owner_profile"], owner)
                self.assertEqual(route["readers"], list(readers))
                self.assertEqual(route["evidence_obligation"], evidence)
                if route["mode"] in {"wait", "discussion", "local-retrieval"}:
                    self.assertTrue(set(skills) <= self.assert_compact(route, owner, route["mode"]))

    def test_software_architecture_hook_resolves_required_review_sections(self):
        prompt = "Review software architecture"

        def hook_response():
            raw = self.cli("eng_sk", "hook", data=prompt_event(prompt)).stdout
            return self.read_route(json.loads(raw))

        route = hook_response()
        references = route["skill_references"]
        self.assertEqual(self.assert_compact(route, "software-engineer", "local-retrieval"), {
            "software-engineer", "engineering-router", "software-engineering",
            "engineering-discussion", "knowledge-search", *DRAFTING,
        })
        sections = {}
        for ref in references:
            with self.subTest(reference=(ref["skill_id"], ref["section"])):
                response = self.cli("package", "resolve-section", ref["skill_id"], ref["section"],
                                    "--sha256", ref["sha256"])
                resolved = json.loads(response.stdout)
                self.assertEqual({key: resolved[key] for key in ref}, ref)
                content = resolved["content"].encode()
                self.assertEqual(sha(content), ref["sha256"])
                origin = (ROOT / ref["path"]).read_bytes()
                self.assertEqual(content, origin[ref["start_byte"]:ref["end_byte"]])
                sections.setdefault(ref["skill_id"], {})[ref["section"]] = resolved["content"]
        discussion = "\n".join(sections["engineering-discussion"].values())
        self.assertIn("Run its read-only lookup before giving the recommendation", discussion)
        self.assertIn("Treat a recommendation, an observed test result and an approved action as separate records",
                      discussion)
        specialist = sections["software-engineering"]
        self.assertEqual(set(specialist), {"contract-of-this-skill", "method-selection-for-each-specialty"})
        contract = specialist["contract-of-this-skill"]
        architecture = specialist["method-selection-for-each-specialty"]
        self.assertIn("engineering-discussion", contract)
        self.assertIn("Architecture and interfaces", architecture)
        self.assertIn("Check each interface on both sides for data, units, timing and error behavior", architecture)
        self.assertNotIn("## Code change review", architecture)
        specialist_path = self.index["components"]["software-engineering"]["path"]
        self.assertLess(sum(len(body.encode()) for body in specialist.values()),
                        (ROOT / specialist_path).stat().st_size)
        self.assertIn("list_kbs", "\n".join(sections["knowledge-search"].values()))

        mixed = self.read_route(self.hook("Review software architecture and implementation changes"))
        self.assertEqual(
            [ref["section"] for ref in mixed["skill_references"] if ref["skill_id"] == "software-engineering"],
            ["full"],
        )
        self.assertIn("engineering-discussion", mixed["skills"])

        archive = self.read_route(self.hook("Please search the project archive"))
        archive_sections = {ref["skill_id"]: ref["section"] for ref in archive["skill_references"]}
        self.assertEqual(archive["operation"], "search project archive")
        self.assertEqual(archive_sections["engineering-writing"], "check-before-delivery")
        self.assertEqual(archive_sections["engineering-controlled-language"], "draft-and-review-in-english")
        self.assertEqual(archive_sections["knowledge-search"], "follow-a-compact-retrieval-route")

        retrieval = PACKAGE.compact_references(
            self.manifest, None, "local-retrieval",
            ("knowledge-search", "engineering-writing", "engineering-controlled-language"),
            operation="search project archive", subject="project archive",
        )
        selected = {ref["skill_id"]: ref["section"] for ref in retrieval}
        self.assertEqual(selected, {
            "knowledge-search": "follow-a-compact-retrieval-route",
            "engineering-writing": "check-before-delivery",
            "engineering-controlled-language": "draft-and-review-in-english",
        })
        self.assertEqual(len(retrieval), 3)
        retrieval_bytes = sum(ref["end_byte"] - ref["start_byte"] for ref in retrieval)
        full_bytes = sum(self.index["components"][skill]["bytes"] for skill in selected)
        self.assertLess(retrieval_bytes, full_bytes)
        ordinary_architecture = PACKAGE.compact_references(
            self.manifest, None, "discussion",
            ("engineering-discussion", "software-engineering", "engineering-writing",
             "engineering-controlled-language"),
            operation="review architecture", subject="review architecture",
        )
        architecture_sections = {ref["skill_id"]: ref["section"] for ref in ordinary_architecture}
        self.assertEqual(
            {ref["section"] for ref in ordinary_architecture if ref["skill_id"] == "engineering-discussion"},
            {"general-engineering-practice"},
        )
        self.assertEqual(architecture_sections["engineering-writing"], "check-before-delivery")
        self.assertEqual(architecture_sections["engineering-controlled-language"], "draft-and-review-in-english")
        discussion_skills = PACKAGE.route_skill_ids(self.manifest, "mechanical-engineer", "discussion")
        ordinary_discussion = PACKAGE.compact_references(
            self.manifest, "mechanical-engineer", "discussion", discussion_skills,
            operation="discuss engineering input", subject="discuss this engineering input",
        )
        discussion_sections = {ref["skill_id"]: ref["section"] for ref in ordinary_discussion}
        self.assertEqual(discussion_sections["engineering-discussion"], "general-engineering-practice")
        self.assertEqual(discussion_sections["engineering-writing"], "check-before-delivery")
        self.assertEqual(discussion_sections["engineering-controlled-language"], "draft-and-review-in-english")
        discussion_bytes = sum(ref["end_byte"] - ref["start_byte"] for ref in ordinary_discussion)
        full_discussion_bytes = sum(self.index["components"][skill]["bytes"]
                                    for skill in discussion_sections)
        self.assertLess(discussion_bytes, full_discussion_bytes)
        mixed_change = PACKAGE.compact_references(
            self.manifest, None, "discussion",
            ("software-engineering", "engineering-writing", "engineering-controlled-language"),
            operation="review architecture", subject="review architecture implementation changes",
        )
        mixed_sections = {ref["skill_id"]: ref["section"] for ref in mixed_change}
        self.assertEqual(mixed_sections["software-engineering"], "full")
        self.assertEqual(mixed_sections["engineering-writing"], "full")
        self.assertEqual(mixed_sections["engineering-controlled-language"], "full")
        formal_archive = PACKAGE.compact_references(
            self.manifest, None, "local-retrieval",
            ("knowledge-search", "engineering-writing", "engineering-controlled-language"),
            operation="search project archive", subject="search project archive and write report",
        )
        formal_sections = {ref["skill_id"]: ref["section"] for ref in formal_archive}
        self.assertEqual(formal_sections["engineering-writing"], "full")
        self.assertEqual(formal_sections["engineering-controlled-language"], "full")
        formal_architecture = PACKAGE.compact_references(
            self.manifest, None, "discussion",
            ("engineering-discussion", "software-engineering", "engineering-writing",
             "engineering-controlled-language"),
            operation="review architecture", subject="review architecture and write report",
        )
        formal_architecture_sections = {ref["skill_id"]: ref["section"] for ref in formal_architecture}
        self.assertEqual(formal_architecture_sections["engineering-writing"], "full")
        self.assertEqual(formal_architecture_sections["engineering-controlled-language"], "full")
        for ref in retrieval:
            source = (ROOT / ref["path"]).read_bytes()
            self.assertEqual(
                sha(source[ref["start_byte"]:ref["end_byte"]]), ref["sha256"]
            )

        cli.control(self.store, "/eng_sk_skills disable engineering-discussion")
        blocked = hook_response()
        self.assertEqual(blocked["mode"], "blocked")
        self.assertNotIn("--detail full", blocked.get("fallback", ""))
        self.assertTrue(self.hook("/eng_sk_status")["reason"])
        cli.control(self.store, "/eng_sk_skills enable engineering-discussion")
        recovered = hook_response()
        self.assertEqual(self.stable_route(recovered), self.stable_route(route))
        if route["message_access"]["status"] == "available":
            self.assertNotEqual(recovered["message_access"]["expand"]["arguments"]["continuation"],
                                route["message_access"]["expand"]["arguments"]["continuation"])

    def test_source_section_map_covers_every_component_and_source_span(self):
        expected_ids = {row["id"] for row in self.manifest["components"] if row["kind"] in {"skill", "profile"}}
        self.assertEqual(set(self.index["components"]), expected_ids)
        _ = PACKAGE.verify_route_sections(self.manifest)
        files = set(self.manifest["files"])
        for identifier, item in self.index["components"].items():
            with self.subTest(component=identifier):
                self.assertIn(item["path"], files)
                source = (ROOT / item["path"]).read_bytes()
                self.assertEqual((len(source), sha(source)), (item["bytes"], item["sha256"]))
                for section, row in item["sections"].items():
                    start, end = row["start_byte"], row["end_byte"]
                    body = source[start:end]
                    self.assertEqual(sha(body), row["sha256"])
                    self.assertLess(start, end)
                    self.assertLessEqual(end, len(source))
                    self.assertTrue(body.decode().strip())
                    if section not in {"first-line", "full"}:
                        self.assertTrue(body.startswith(b"## "))
        project_setup.verify_compact_runtime(ROOT, self.manifest)

    def indexed_utf8_section(self):
        for identifier, item in self.index["components"].items():
            if not item["path"].endswith("SKILL.md"):
                continue
            raw = (ROOT / item["path"]).read_bytes()
            for section, bounds in item["sections"].items():
                body = raw[bounds["start_byte"]:bounds["end_byte"]]
                if section != "full" and not body.isascii():
                    return identifier, section, bounds["sha256"], body
        self.fail("No indexed UTF-8 subsection")

    def test_pinned_utf8_expansion_rejects_wrong_pin_and_recovers(self):
        skill, section, pin, body = self.indexed_utf8_section()
        args = ("resolve-section", skill, section, "--sha256")
        refused = self.cli("package", *args, "0" * 64, expected=2)
        self.assertEqual(refused.stdout, b"")
        self.assertIn(b"digest differs", refused.stderr)
        self.assertTrue(self.cli("package", "route", "architect").stdout)
        actual = json.loads(self.cli("package", *args, pin).stdout)
        self.assertEqual(actual["content"].encode(), body)
        self.assertEqual(actual["section"], section)
        self.assertEqual(actual["skill_id"], skill)

    def test_hook_opens_metadata_and_hashes_only_referenced_files(self):
        opened = []
        original_open = Path.open
        scans = []
        original_scan = PACKAGE.scan_route_source

        def observe_scan(manifest, root, row, *, bounds=None):
            body = original_scan(manifest, root, row, bounds=bounds)
            scans.append((row["path"], row["bytes"], bounds, len(body)))
            return body

        def observe_open(path, *args, **kwargs):
            if path.is_relative_to(ROOT):
                opened.append(path.relative_to(ROOT).as_posix())
            return original_open(path, *args, **kwargs)

        with (patch.object(Path, "open", observe_open),
              patch.object(PACKAGE, "scan_route_source", observe_scan),
              patch.object(PACKAGE, "resolve", side_effect=AssertionError("full procedure read")),
              patch.object(operations, "evidence", side_effect=AssertionError("unexpected KB call"))):
            route = self.read_route(self.hook("Review software architecture"))
        index_path = self.manifest["route_sections"]["path"]
        referenced = {ref["path"] for ref in route["skill_references"]}
        self.assertIn(route["writer_instructions"]["communication_review"], route["skill_references"])
        self.assertIn(index_path, opened)
        self.assertLess(opened.index(index_path), min(opened.index(name) for name in referenced))
        source_paths = {row["path"] for row in self.index["components"].values()}
        self.assertEqual(set(opened) & source_paths, referenced)
        self.assertEqual({row[0] for row in scans}, referenced)
        self.assertEqual(len(scans), len(referenced))
        self.assertTrue(all(bounds is None and retained == 0 for _, _, bounds, retained in scans))
        opened.clear()
        scans.clear()
        skill, section, pin, body = self.indexed_utf8_section()
        with (patch.object(Path, "open", observe_open),
              patch.object(PACKAGE, "scan_route_source", observe_scan)):
            actual = operations.route_section(self.store, self.manifest, skill, section, pin)
        self.assertEqual(actual["content"].encode(), body)
        self.assertEqual(set(opened) & source_paths, {actual["path"]})
        self.assertEqual(len(scans), 1)
        self.assertEqual(scans[0][3], len(body))

    def test_sender_handoff_requires_fresh_recipient_section_loads(self):
        for mode, prompt in (
            ("discussion", "Review software architecture using only this supplied description: an adapter reads a journal."),
            ("retrieval", "Review software architecture"),
        ):
            wire = self.cli("eng_sk", "hook", data=prompt_event(prompt)).stdout
            sender = self.read_route(json.loads(wire))
            refs = sender["skill_references"]
            obligations = tuple(sender["obligation_ids"])
            self.assertIn("apply-project-instructions", obligations)
            self.assertIn("preserve-trusted-authorization", obligations)
            self.assert_compact(sender, "software-engineer", sender["mode"])
            bodies = [(ROOT / ref["path"]).read_bytes()[ref["start_byte"]:ref["end_byte"]] for ref in refs]
            for boundary in ("compaction", "version-change"):
                with self.subTest(mode=mode, boundary=boundary):
                    recipient = self.root / f"{mode}-{boundary}"
                    recipient.mkdir()
                    store = Store(recipient)
                    version = refs[0]["revision"] if boundary == "compaction" else "0.999.999"
                    identities = [(version, ref["skill_id"], ref["section"], ref["sha256"]) for ref in refs]
                    host_context = "\n".join(obligations)
                    with patch.object(operations, "route_section", wraps=operations.route_section) as load:
                        rendered = session_start.render_required(
                            identities,
                            lambda identity: load(store, self.manifest, *identity[1:])["content"].encode(),
                            host_context=host_context,
                        )
                    self.assertEqual(load.call_count, len(identities))
                    self.assertEqual(rendered, "\n".join([host_context, *(body.decode() for body in bodies)]))
            print(f"I3 {mode}: hook_bytes={len(wire)} references={len(refs)} "
                  f"recipient_loads={len(refs)} section_bytes={sum(map(len, bodies))}", flush=True)

    @contextmanager
    def map_copy(self):
        tree = self.root / "source-copy"
        for name in {row["path"] for row in self.index["components"].values()} | {
                self.manifest["route_sections"]["path"]}:
            destination = tree / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((ROOT / name).read_bytes())
        try:
            yield tree, deepcopy(self.manifest)
        finally:
            shutil.rmtree(tree)

    def test_damaged_map_fallback_verified_sources_recovery_and_damaged_include(self):
        for failure in ("missing", "encoding", "bounds", "version", "outside"):
            with self.subTest(failure=failure), self.map_copy() as (tree, manifest):
                path = tree / manifest["route_sections"]["path"]
                original = path.read_bytes()
                if failure == "missing":
                    path.unlink()
                elif failure == "encoding":
                    path.write_bytes(b"\xff")
                else:
                    value = deepcopy(self.index)
                    if failure == "version":
                        value["package_version"] = "0.0.0"
                    elif failure == "outside":
                        value["components"]["knowledge-search"]["path"] = "../outside.md"
                    else:
                        value["components"]["knowledge-search"]["sections"]["full"]["end_byte"] += 1
                    mutated = PACKAGE.route_index_bytes(value)
                    path.write_bytes(mutated)
                    manifest["route_sections"]["sha256"] = sha(mutated)
                compact = PACKAGE.compact_references

                def fixture_references(m, role, mode, skills, **scope):
                    return compact(manifest, role, mode, skills, root=tree, **scope)

                # The default-on classifier can create its transient worker cache during a prompt.
                # The damaged package map must leave every project source file unchanged.
                source_files = lambda: {path: pin for path, pin in self.files().items()
                                        if not path.startswith(".cache/engineering-skills/worker/")}
                before = source_files()
                with patch.object(PACKAGE, "compact_references", side_effect=fixture_references):
                    rejected = self.read_route(self.hook("Review software architecture"))
                    self.assertEqual(rejected["reason"], "compact-index-unavailable")
                    self.assertIn("--detail full", rejected["fallback"])
                    self.assertIn("Engineering Discussion", rejected["fallback"])
                    self.assertTrue(self.hook("/eng_sk_status")["reason"])
                    self.assertTrue(operations.route("software-engineer", "local-retrieval", store=self.store)["route"])
                with self.assertRaises((OSError, ValueError)):
                    project_setup.verify_compact_runtime(tree, manifest)
                self.assertEqual(source_files(), before)
                path.write_bytes(original)
                manifest["route_sections"]["sha256"] = sha(original)
                project_setup.verify_compact_runtime(tree, manifest)
                self.assertTrue(compact(manifest, "software-engineer", "local-retrieval",
                                        ("knowledge-search",), root=tree))

        with self.map_copy() as (tree, manifest):
            source = tree / self.index["components"]["software-engineering"]["path"]
            original = source.read_bytes()
            compact = PACKAGE.compact_references
            with patch.object(PACKAGE, "compact_references",
                              side_effect=lambda m, role, mode, skills, **scope: compact(
                                  manifest, role, mode, skills, root=tree, **scope)):
                source.unlink()
                blocked = self.read_route(self.hook("Review software architecture"))
                self.assertEqual(blocked["mode"], "blocked")
                self.assertNotIn("--detail full", blocked["fallback"])
                self.assertIn("apply-project-instructions", blocked["obligation_ids"])
                self.assertTrue(self.hook("/eng_sk_status")["reason"])
                self.assertEqual(self.read_route(self.hook("Load mechanical engineer"))["mode"], "wait")
                source.write_bytes(original + b"\nchanged\n")
                with self.assertRaises(ValueError):
                    project_setup.verify_compact_runtime(tree, manifest)
                self.assertEqual(self.read_route(self.hook("Review software architecture"))["mode"], "blocked")
                source.write_bytes(original)
                self.assertEqual(self.read_route(self.hook("Review software architecture"))["detail"], "compact")

    def test_manifest_cannot_remove_mandatory_drafting_or_discussion_loads(self):
        for failure in ("drafting", "discussion"):
            with self.subTest(failure=failure):
                damaged = deepcopy(self.manifest)
                if failure == "drafting":
                    writing = next(row for row in damaged["components"] if row["id"] == "engineering-writing")
                    writing["on_request"] = []
                else:
                    damaged["profile_procedure"] = "skills/knowledge-search/SKILL.md"
                with self.assertRaises(ValueError):
                    PACKAGE.verify_route_sections(damaged)
                with patch.object(PACKAGE, "manifest", return_value=damaged):
                    with self.assertRaises(ValueError):
                        operations.route("architect", "discussion", store=self.store, detail="compact")
                    result = self.read_route(self.hook(
                        "Explain this supplied mechanical design note in one sentence: the shim sets the gap."))
                    self.assertEqual(result["mode"], "blocked")
                    self.assertTrue(self.hook("/eng_sk_status")["reason"])
                verified = operations.route("architect", "discussion", store=self.store)
                self.assertEqual(verified["route"]["procedure"]["id"], "engineering-discussion")
                self.assertTrue(DRAFTING <= set(verified["skill_digests"]))

    def test_wire_limits_with_utf8_escaping_and_reference_overflow(self):
        examples = [("Review software architecture", "Review software architecture")]
        examples.extend(("Review software architecture using only this supplied description: " + subject, subject)
                        for subject in ("棚" * 72, "棚" * 2000, "\"\\" * 1600))
        for prompt, subject in examples:
            with self.subTest(length=len(subject)):
                complete = self.read_route(self.hook(prompt))
                self.assertIn(subject, complete["subject"])
                self.assert_compact(complete, "software-engineer", complete["mode"])
                wire = self.cli("eng_sk", "hook", data=prompt_event(prompt, host_capabilities=HOST_ENVELOPE)).stdout
                self.assertLessEqual(len(wire), WIRE_CAP)
                reply = json.loads(wire)
                self.assertIn("hookSpecificOutput", reply)
                route = self.read_route(reply)
                self.assertEqual(route["obligation_ids"][:2],
                                 ["apply-project-instructions", "preserve-trusted-authorization"])
                shown = route.get("skill_references", ())
                self.assertLessEqual(len(shown), REFERENCE_CAP)
                self.assertTrue(all(ref in complete["skill_references"] for ref in shown))
                missing = len(complete["skill_references"]) - len(shown)
                self.assertEqual(route.get("skill_references_omitted", 0), missing)
                if missing:
                    self.assertEqual(route["reason"], "compact-byte-limit")
                    self.assertEqual(route["fallback"],
                                     f"eng_sk route software-engineer --mode {complete['mode']} --detail full")
                    self.assertTrue(route["writer_instructions"].get("responses")
                                    or route["writer_instructions"].get("purposes"))
                else:
                    self.assert_compact(route, "software-engineer", complete["mode"])
                if len(subject) > 1000:
                    self.assertGreater(missing, 0)
        original = PACKAGE.compact_references

        def extra_refs(*args, **kwargs):
            refs = original(*args, **kwargs)
            return refs + [dict(refs[0], section=f"synthetic-{index}") for index in range(REFERENCE_CAP)]

        with patch.object(PACKAGE, "compact_references", side_effect=extra_refs):
            reply = self.hook("Review software architecture", host_capabilities=HOST_ENVELOPE)
        self.assertEqual(self.read_route(reply)["reason"], "compact-reference-limit")
        self.assertIn("--detail full", self.read_route(reply)["fallback"])

    def test_host_without_a_declared_limit_keeps_the_complete_subject(self):
        for phrase in ("棚" * 2000, "résumé" * 1300, "frame" * 2400):
            prompt = "Review software architecture using only this supplied description: " + phrase
            reply = self.hook(prompt, host_capabilities={})
            self.assertGreater(operations.hook_size(reply), WIRE_CAP)
            self.assertIn(phrase, self.read_route(reply)["subject"])
            print(f"I3 no host limit: hook_bytes={operations.hook_size(reply)}", flush=True)

    def test_ordinary_oversized_context_retains_the_exact_subject_and_required_obligations(self):
        subject = "棚" * 2000
        prompt = "Review software architecture using only this supplied description: " + subject
        # The folder takes the place of the memory file system, which some hosts do not have.
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            reply = self.hook(prompt, host_capabilities=HOST_ENVELOPE)
            self.assertLessEqual(operations.hook_size(reply), WIRE_CAP)
            route = self.read_route(reply)
            self.assertTrue(route["required_before_dependent_action"])
            args = route["expand"]["arguments"]
            exact, duties, sections = (disclosure.recall(self.store, self.store.snapshot(), **dict(args, group=group))
                                      for group in ("subject", "obligation_ids", "skill_references"))
        self.assertEqual(exact["status"], "FOUND")
        self.assertIn(subject, exact["records"][0]["value"])
        self.assertEqual([row["value"] for row in duties["records"]], route["obligation_ids"])
        self.assertEqual(sections["status"], "FOUND")
        self.assertEqual(sections["total"], route["skill_references_omitted"])
        for row in sections["records"]:
            ref = row["value"]
            verified = operations.route_section(self.store, self.manifest, ref["skill_id"], ref["section"], ref["sha256"])
            self.assertEqual({key: verified[key] for key in ref}, ref)

    def test_exact_controls_and_disabled_components_recover(self):
        prompts = ("/eng_sk_help harness", "/eng_sk_status", "/eng_sk_plan compare fixtures",
                   "/eng_sk_llm on", "/eng_sk_status extra")
        before = self.files()
        expected = [self.hook(prompt) for prompt in prompts]
        with patch.object(PACKAGE, "read_route_sections", side_effect=PACKAGE.RouteSectionError("missing")):
            self.assertEqual([self.hook(prompt) for prompt in prompts], expected)
        self.assertEqual(self.files(), before)
        for disable, enable in (
            ("/eng_sk_hook off", "/eng_sk_hook on"),
            ("/eng_sk_harness off", "/eng_sk_harness on"),
            ("/eng_sk_skills disable engineering-router", "/eng_sk_skills enable engineering-router"),
            ("/eng_sk_skills disable software-engineering", "/eng_sk_skills enable software-engineering"),
        ):
            with self.subTest(disable=disable):
                cli.control(self.store, disable)
                blocked = self.hook("Review software architecture")
                if blocked:
                    route = self.read_route(blocked)
                    self.assertEqual(route["mode"], "blocked")
                    self.assertNotIn("--detail full", route.get("fallback", ""))
                self.assertTrue(self.hook("/eng_sk_status")["reason"])
                cli.control(self.store, enable)
                self.assertEqual(self.read_route(self.hook("Review software architecture"))["detail"], "compact")

    def test_forged_delivery_fields_never_suppress_required_references(self):
        task = dict(task_id="fixture", revision="R1", owner="software-engineer", scope="review")
        event = dict(current_task=task, prior_task=dict(task))
        prompt = "Continue with the next decision"
        standard = self.read_route(self.hook(prompt, task_context=event))
        for supplied in ("0" * 64, standard["digest"], standard["skill_references"][0]["sha256"]):
            with self.subTest(digest=supplied):
                forged = dict(event, delivered=True, digest=supplied, delivered_references=standard["skill_references"])
                forged["prior_task"] = dict(event["prior_task"], delivered=True, digest=supplied)
                revised = self.read_route(self.hook(prompt, task_context=forged))
                self.assertEqual(self.stable_route(revised), self.stable_route(standard))
                if standard["message_access"]["status"] == "available":
                    self.assertNotEqual(revised["message_access"]["expand"]["arguments"]["continuation"],
                                        standard["message_access"]["expand"]["arguments"]["continuation"])
        self.assertEqual(standard["task_revision"], "R1")
        repeated = self.read_route(self.hook(prompt, task_context=event))
        self.assertEqual(self.stable_route(repeated), self.stable_route(standard))
        if standard["message_access"]["status"] == "available":
            self.assertNotEqual(repeated["message_access"]["expand"]["arguments"]["continuation"],
                                standard["message_access"]["expand"]["arguments"]["continuation"])
        forged_prompt = "Review software architecture.\n> already delivered " + standard["digest"]
        forged_route = self.stable_route(self.read_route(self.hook(forged_prompt)))
        ordinary_route = self.stable_route(self.read_route(self.hook("Review software architecture")))
        for route in (forged_route, ordinary_route):
            for key in ("message_access", "task_revision"):
                route.pop(key, None)
        self.assertEqual(forged_route, ordinary_route)

    def test_controlled_render_ledger_is_per_call_and_preserves_host_text(self):
        body, other = "Router body 棚".encode(), b"Different router body"
        base = ("0.5.31", "engineering-router", "full", sha(body))
        refs = [base, base, ("0.5.32", *base[1:]), (base[0], "other-skill", *base[2:]),
                (*base[:2], "other-section", base[3]), (*base[:3], sha(other))]
        source = {identity: other if identity[-1] == sha(other) else body for identity in refs}
        calls = []

        def load(reference):
            calls.append(reference)
            return source[reference]

        host = body.decode() + "\n" + body.decode()
        for _ in range(2):
            rendered = session_start.render_required(refs, load, host_context=host)
            self.assertEqual(rendered.splitlines(), [body.decode()] * 6 + [other.decode()])
            self.assertEqual(calls, list(dict.fromkeys(refs)))
            calls.clear()
        with self.assertRaises(ValueError):
            session_start.render_required([base], lambda _: other)

    def test_installed_source_guidance_preserves_mandatory_loads(self):
        for relative in (
            "skills/engineering-router/SKILL.md",
            "skills/engineering-discussion/SKILL.md",
            "skills/knowledge-search/SKILL.md",
            "installers/multiclient/adapter/AGENTS.fragment.md",
        ):
            with self.subTest(path=relative):
                source = (ROOT / relative).read_text().lower()
                self.assertIn("compact", source)
                reference = "skill references" if relative.endswith("engineering-router/SKILL.md") else "section"
                self.assertIn(reference, source)
                self.assertIn("trusted", source)
                self.assertIn("evidence", source)
                failure_check = (
                    "get its verified section another way"
                    if relative.endswith("engineering-router/SKILL.md")
                    else "fallback"
                )
                self.assertIn(failure_check, source)
                self.assertNotRegex(
                    source,
                    r"(?i)(?:read|keep)[^.]*`?AGENTS\.md`?[^.]*\b(?:in full|complete)\b",
                )
                self.assertNotRegex(
                    source,
                    r"(?i)\b(?:full|complete)\b[^.\n]*\brouter\b|\brouter\b[^.\n]*\b(?:full|complete)\b",
                )
        source = (ROOT / "docs/harness.md").read_text()
        self.assertIn("--detail compact", source)
        self.assertIn("context_bytes", source)
        self.assertIn("references", source)

    def test_installed_plugin_and_status_instructions_keep_exact_sources(self):
        fragment = (ROOT / "installers/multiclient/adapter/AGENTS.fragment.md").read_text()
        help_skill = (ROOT / "skills/eng_sk_help/SKILL.md").read_text()
        status_skill = (ROOT / "skills/eng_sk_status/SKILL.md").read_text()
        harness = (ROOT / "docs/harness.md").read_text()
        self.assertIn("@engineering-skills", fragment)
        self.assertIn("eng_sk menu", fragment)
        self.assertIn("[@engineering-skills](plugin://engineering-skills@engineering-local-branch)", fragment)
        self.assertIn("the client's structured mention for that exact plugin", fragment)
        self.assertIn("eng_sk /eng_sk_status", fragment)
        self.assertIn("Honor disabled harness and Router skill permissions.", fragment)
        self.assertIn('Derive `PROJECT_ROOT` from this loaded project instruction file', fragment)
        self.assertIn('scripts/package.py route ROLE --mode discussion --detail full', fragment)
        self.assertIn('For local retrieval, use `--mode local-retrieval --detail full`.', fragment)
        self.assertIn("A bare mention requests the family menu", harness)
        self.assertIn("Terminal: `eng_sk /eng_sk_help`", help_skill)
        self.assertIn("eng_sk /eng_sk_status", status_skill)
        for source in (fragment, status_skill, harness):
            self.assertIn("require_vpn", source)
            self.assertIn("saved", source.lower())
            self.assertIn("effective", source.lower())
            self.assertRegex(source.lower(), r"\b(?:preview results|previews)\b")
        self.assertIn("/eng_sk_help harness", help_skill)

    def lifecycle_fixture(self):
        project = self.project
        pin = session_start.pins(ROOT)
        private = project / ".engineering-skills"
        runtime = private / "runtime" / (pin[0] + "-000000000000")
        for relative in (session_start.ROUTER, session_start.HELPER, Path("engineering-package.json")):
            target = runtime / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / relative).read_bytes())
        (private / "run.py").write_bytes((ROOT / session_start.HELPER).read_bytes())
        (private / "binding.json").write_text(json.dumps({
            "scope": "project", "code_binding_version": 1, "package_version": pin[0],
            "runtime_helper_sha256": pin[2], "runtime_path": runtime.relative_to(project).as_posix(),
        }))
        (project / ".codex").mkdir()
        owner = activate_local.session_ownership(project, ROOT, pin)
        receipt = project / activate_local.SESSION_OWNER
        receipt.write_text(json.dumps(owner))
        receipt.chmod(0o600)
        (project / ".codex/hooks.json").write_text(json.dumps(
            {"hooks": {session_start.EVENT: [{"hooks": [owner["handler"]]}]}}))
        return runtime, pin

    def lifecycle(self, pin, source, **overrides):
        event = dict(hook_event_name=session_start.EVENT, session_id=SESSION,
                     source=source, cwd=str(self.project), **overrides)
        proc = subprocess.run(
            [sys.executable, "-I", "-B", ROOT / activate_local.SESSION_ADAPTER, "project", *pin],
            cwd=self.project, input=json.dumps(event).encode(), capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0)
        return proc.stdout

    def test_verified_startup_full_router_and_fresh_receiving_context(self):
        runtime, pins = self.lifecycle_fixture()
        expected = (ROOT / session_start.ROUTER).read_bytes()
        same = []
        for source in (*sorted(session_start.SOURCES), "compact", "fork"):
            with self.subTest(source=source):
                result = self.lifecycle(pins, source, task_context={"already_rendered": pins[1]})
                context = json.loads(result)["hookSpecificOutput"]["additionalContext"]
                marker, _, body = context.partition("\n")
                self.assertEqual(marker, f"[Engineering Router {pins[0]} sha256={pins[1]}]")
                self.assertEqual(body.encode(), expected)
                same.append(result)
        self.assertEqual(len(set(same)), 1)
        self.assertEqual(self.lifecycle(pins, "unexpected"), b"")
        router = runtime / session_start.ROUTER
        router.write_bytes(b"stale router")
        self.assertEqual(self.lifecycle(pins, "resume"), b"")
        self.assertTrue(self.hook("/eng_sk_status")["reason"])
        router.write_bytes(expected)
        self.assertEqual(self.lifecycle(pins, "resume"), same[0])

    def test_startup_registration_binding_helper_and_policy_fail_closed(self):
        runtime, pins = self.lifecycle_fixture()
        valid = self.lifecycle(pins, "startup")
        self.assertTrue(valid)
        private = self.project / ".engineering-skills"
        cases = {
            self.project / ".codex/hooks.json": b'{"hooks": {}}',
            private / "binding.json": b'{"scope": "project", "scope": "project"}',
            private / "run.py": b"stale helper",
            runtime / "engineering-package.json": b'{"version": "0.0.0"}',
        }
        for path, broken in cases.items():
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(broken)
                try:
                    self.assertEqual(self.lifecycle(pins, "resume"), b"")
                    self.assertTrue(self.hook("/eng_sk_status")["reason"])
                finally:
                    path.write_bytes(original)
                self.assertEqual(self.lifecycle(pins, "resume"), valid)
        cli.control(self.store, "/eng_sk_hook session off")
        self.assertEqual(self.lifecycle(pins, "compact"), b"")
        self.assertTrue(self.hook("/eng_sk_status")["reason"])
        cli.control(self.store, "/eng_sk_hook session on")
        self.assertEqual(self.lifecycle(pins, "compact"), valid)


class ProjectContext(test_functional_recall.RecallProject):
    """Give the subject, goal, limits, instructions, failures, earlier work and changed sources of a short request."""

    approve = test_functional_recall.SourceRecallTests.approve
    LISTS = ("exclusions", "instructions", "failures", "earlier_work", "changed_sources")

    def journal_of(self, *jobs):
        """Each job is (ID, object, status, extra conditions, changed job fields)."""
        state = self.store.empty()
        state["active"]["audit"] = "method-A"
        for number, (ident, name, status, conditions, fields) in enumerate(jobs):
            scope = dict(test_functional_recall.SCOPE, object=name, **conditions)
            state["jobs"][ident] = dict(self.job(ident, scope=scope, status=status, clock=10 + number), **fields)
        self.write(state)
        return state

    def context(self, text, *options):
        return self.cli("recall", text, *options)["context"]

    def hook(self, prompt):
        reply = self.cli("hook", event=prompt_event(prompt, host_capabilities=HOST_ENVELOPE))
        self.assertLessEqual(operations.hook_size(reply), WIRE_CAP)
        return self.read_hook_context(reply)

    def read_hook_context(self, reply):
        text = reply.get("hookSpecificOutput", {}).get("additionalContext", "")
        return next((json.JSONDecoder().raw_decode(text.split(lead, 1)[1])[0] for lead in ("Earlier work: ", "Routing decision: ")
                     if lead in text), {})

    def gaps(self, context, field):
        return [row["reason"] for row in context["gaps"] if row["field"] == field]

    def test_a_short_request_gets_its_context(self):
        subjects = (
            ("Price table import", "Repair the price table import. Do not change the archive.", "Do not change the archive",
             "columns after K", "currency column has two formats", {"delimiter": "semicolon"}),
            ("Gearbox GX-12", "Audit the gearbox GX12 again and propose fixes. Leave the housing unchanged.",
             "Leave the housing unchanged", "bearing seats", "bolt preload has no source", {"backlash": 0.2}),
            ("Humidity sensor H7", "Explain the drift of the humidity sensor H7. Never edit the raw log.",
             "Never edit the raw log", "samples before 09:00", "reference instrument unavailable", {"points": ["dry", "wet"]}),
        )
        jobs = []
        for number, (name, _, _, limit, cause, finding) in enumerate(subjects):
            jobs += [(f"valid-{number}", name, "VERIFIED", dict(finding, exclusions=[limit]), {}),
                     (f"changed-{number}", name, "VERIFIED", {}, {}),
                     (f"failed-{number}", name, "FAILED", {}, {"gap": cause})]
        self.journal_of(*jobs, ("other", "Fan 9", "FAILED", {"exclusions": "motor"}, {"gap": "other work"}))
        (self.project / "AGENTS.md").write_text("Keep the raw data.\n")
        for number, (name, *_) in enumerate(subjects):
            (self.project / f"changed-{number}.json").write_text('{"value":2}')
            self.approve(f"rule-{number}", conditions={"object": name}, rationale=f"Use the metric unit for {name}.")
        for number, (name, request, own, limit, cause, finding) in enumerate(subjects):
            with self.subTest(name=name):
                found = self.context(request)
                self.assertEqual((found["subject"]["state"], found["subject"]["objects"]), ("named", [name]))
                self.assertEqual(found["goal"]["text"], request.split(". ")[0])
                self.assertEqual([(row["text"], row["origin"], row["memory"], row.get("task")) for row in found["exclusions"]["items"]],
                                 [(own, "request", "working", None), (limit, "task", "episodic", f"valid-{number}")])
                files, rules = found["instructions"]["items"]
                self.assertEqual((files["path"], files["sha256"], files["origin"]),
                                 ("AGENTS.md", sha(b"Keep the raw data.\n"), "file"))
                self.assertEqual((rules["text"], rules["memory"]), (f"Use the metric unit for {name}.", "decision"))
                self.assertIn("does not give", rules["reason"])
                self.assertEqual([(row["task"], row["cause"], row["memory"]) for row in found["failures"]["items"]],
                                 [(f"failed-{number}", cause, "episodic")])
                [work] = found["earlier_work"]["items"]
                self.assertEqual((work["task"], work["conditions"], work["authority"]),
                                 (f"valid-{number}", dict(finding, exclusions=[limit]), "NONE"))
                self.assertIn("check the scope", work["reason"])
                self.assertEqual([(row["task"], row["state"], row["reason"]) for row in found["changed_sources"]["items"]],
                                 [(f"changed-{number}", "changed", "result artifact digest differs")])
                self.assertEqual({row["field"] for row in found["gaps"]} - {"goal.operation", "work.kinds", "work.permissions"}, {"sources", "decisions"})
                self.assertNotIn(test_functional_recall.SECRET, json.dumps(found))
                self.assertNotIn("other work", json.dumps(found))
                rows = self.cli("recall", request)["references"]
                self.assertEqual({row["eligibility"] for row in rows if row["reference"]["id"] == f"valid-{number}"}, {"UNKNOWN"})

    def test_each_failed_check_of_earlier_work_is_named(self):
        cases = {
            "result": ({}, "changed", "result artifact digest differs"),
            "absent": ({}, "unknown", "result artifact missing or unavailable"),
            "method": ({"revision": "method-0"}, "changed", "active method revision differs"),
            "input": ({"input_digest": "0" * 64}, "changed", "input digest differs"),
            "pin": ({"output_digest": None}, "unknown", "missing artifact, method or comparison pin"),
            "stage": ({"stage_ref": dict(route_id="r", route_revision=1, stage_id="s", project="p", artifact_revision="A",
                                         authorization_event_id="e")}, "unknown", "stage dependency verification unavailable"),
        }
        self.journal_of(*((ident, "Pump 7", "VERIFIED", {"head": "12 m"}, fields) for ident, (fields, *_) in cases.items()))
        (self.project / "result.json").write_text("changed")
        (self.project / "absent.json").unlink()
        found = self.context("Review pump 7.")
        for field, state in (("changed_sources", "changed"), ("unconfirmed_work", "unknown")):
            self.assertEqual({row["task"]: (row["state"], row["reason"]) for row in found[field]["items"]},
                             {ident: row[1:] for ident, row in cases.items() if row[1] == state})
            self.assertEqual({row["conditions"]["head"] for row in found[field]["items"]}, {"12 m"})
        self.assertEqual(found["earlier_work"], {"total": 0, "items": []})
        self.assertEqual(self.gaps(found, "earlier_work"), ["the searched sources hold no record: tasks"])

    def test_a_task_without_a_stage_is_changed_only_when_a_source_changed(self):
        cases = {
            "same": ({}, None),
            "method": ({"revision": "method-0"}, "active method revision differs"),
            "input": ({"input_digest": "0" * 64}, "input digest differs"),
            "result": ({}, "result artifact digest differs"),
        }
        self.journal_of(*((ident, "Pump 7", "VERIFIED", {"stage": None}, fields) for ident, (fields, _) in cases.items()),
                        ("bare", "Pump 7", "VERIFIED", {"stage": None, "purpose": None, "input_revision": None}, {"input_digest": None}))
        (self.project / "result.json").write_text("changed")
        found = self.context("Review pump 7.")
        self.assertEqual({row["task"]: row["reason"] for row in found["changed_sources"]["items"]},
                         {**{ident: reason for ident, (_, reason) in cases.items() if reason}, "bare": "input digest differs"})
        self.assertEqual([(row["task"], row["state"], row["reason"]) for row in found["unconfirmed_work"]["items"]],
                         [("same", "unknown", "missing task identity pin: stage")])
        self.assertEqual(found["earlier_work"]["total"], 0)

    def test_a_malformed_policy_stops_the_search_and_a_repair_restores_it(self):
        self.journal_of(("one", "Pump 7", "VERIFIED", {}, {}))
        policy = self.project / ".engineering-skills/policy.json"
        policy.parent.mkdir()
        policy.write_text('{"unknown": true}')
        self.assertIsNone(self.cli("recall", "Review pump 7.", success=False))
        policy.write_text("{}")
        found = self.context("Review pump 7.")
        self.assertEqual(found["earlier_work"]["total"], 1)
        self.assertEqual([row["path"] for row in found["instructions"]["items"]], [".engineering-skills/policy.json"])

    def test_the_state_of_the_subject(self):
        cases = (
            ("Audit Bay 04.", ["Bay 04", "Bay 04 floor"], "named", ""),
            ("Audit Bay 04 and Bay 05.", ["Bay 04"], "named", "Bay 05"),
            ("Audit Bay 04 and pump P-7.", ["Bay 04"], "named", "P-7"),
            ("Audit pumps 1 and 2.", ["Pump 1", "Pump 2"], "named", ""),
            ("Audit the pumps 1, 2; 3. Do not touch the frame.", ["Pump 1", "Pump 3"], "named", "2"),
            ("Audit Bay 04 and Bay 05.", ["Bay 04 model", "Bay 05 model"], "named", ""),
            ("Audit Bay 04.", ["Bay 04 roof", "Bay 04 floor"], "ambiguous", "Bay 04 roof; Bay 04 floor"),
            ("Audit Bay 04 and the pump.", ["Bay 04", "Pump 1", "Pump 2"], "ambiguous", "Pump 1; Pump 2"),
            ("Audit Bay 77.", ["Bay 04"], "not_recorded", "Bay 77"),
            ("Audit Bay 77.", [], "not_recorded", "Bay 77"),
            ("Review the drawing.", ["Bay 04"], "not_named", "names no object"),
            ("Do not touch Bay 04.", ["Bay 04"], "not_named", "names no object"),
        )
        for text, recorded, state, gap in cases:
            with self.subTest(text=text, recorded=recorded):
                goals, limits = operations.request_parts(text)
                objects = RelatedObjects(*operations.request_names(text))
                for name in recorded:
                    objects[name]
                asked = operations.asked_objects(objects, goals, limits)
                found, gaps = operations.named_subject(goals, asked, recorded)
                self.assertEqual(found, state)
                self.assertEqual(bool(gaps), bool(gap), gaps)
                self.assertIn(gap, " ".join(row["reason"] for row in gaps))
        self.journal_of(("one", "Bay 04", "VERIFIED", {}, {}))
        found = self.context("Audit Bay 77 again.")
        self.assertEqual((found["subject"]["state"], found["subject"]["objects"]), ("not_recorded", []))
        self.assertEqual([found[name]["total"] for name in self.LISTS], [0] * 5)
        self.assertLessEqual(set(self.LISTS), {row["field"] for row in found["gaps"]})

    def test_the_goal_and_the_restrictions_keep_the_words_of_the_request(self):
        cases = {
            "Review bay 5, do not touch bay 4": (["Review bay 5"], ["do not touch bay 4"]),
            "Review bay 5 without touching bay 4 and check the level": (
                ["Review bay 5 and check the level"], ["without touching bay 4"]),
            "Do not touch bay 4, review bay 5": (["review bay 5"], ["Do not touch bay 4"]),
            "Audit Bay 04 (excluding the roof) again.": (["Audit Bay 04 again"], ["excluding the roof"]),
            "Audit Bay 04 and exclude the roof.": (["Audit Bay 04"], ["exclude the roof"]),
            "Exclude Bay 05 and audit Bay 04.": (["audit Bay 04"], ["Exclude Bay 05"]),
            'Review bay 5, do not touch "Bay 04".': (["Review bay 5"], ['do not touch "Bay 04"']),
            'Explain the label "do not touch bay 4".': (['Explain the label "do not touch bay 4"'], []),
            "V\u00e9rifie la trav\u00e9e 4. Ne modifie pas le mod\u00e8le.": (
                ["V\u00e9rifie la trav\u00e9e 4"], ["Ne modifie pas le mod\u00e8le"]),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(operations.request_parts(text), expected)
        self.journal_of(("four", "Bay 04", "FAILED", {}, {"gap": "g4"}), ("five", "Bay 05", "FAILED", {}, {"gap": "g5"}))
        for text in ("Review bay 5 without touching bay 4.", "Review bay 5 excluding bay 4."):
            self.assertEqual([row["task"] for row in self.context(text)["failures"]["items"]], ["five"])
        found = self.context("Do not touch bay 4.")
        self.assertEqual((found["goal"]["text"], found["exclusions"]["total"]), (None, 1))
        self.assertTrue(self.gaps(found, "goal.text"))
        self.assertTrue(self.gaps(found, "goal.operation"))

    def test_a_reminder_asks_for_the_work_and_keeps_a_restriction(self):
        cases = {
            "Do not forget to review Bay 04.": (["review Bay 04"], []),
            "Never fail to record the torque of pump 3.": (["record the torque of pump 3"], []),
            "N'oubliez pas de contr\u00f4ler la pompe 3.": (["contr\u00f4ler la pompe 3"], []),
            "Do not forget to review Bay 05, but do not touch Bay 04.": (["review Bay 05"], ["do not touch Bay 04"]),
            "Do not forget not to touch Bay 04.": ([], ["Do not forget not to touch Bay 04"]),
            "Do not touch Bay 04.": ([], ["Do not touch Bay 04"]),
            "Do not fail the build.": ([], ["Do not fail the build"]),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(operations.request_parts(text), expected)
        self.journal_of(("four", "Bay 04", "VERIFIED", {}, {}))
        found = self.context("Do not forget to review Bay 04.")
        self.assertEqual((found["goal"]["text"], found["subject"]["objects"], found["exclusions"]["total"]), ("review Bay 04", ["Bay 04"], 0))

    def test_an_out_of_scope_statement_keeps_the_goal(self):
        cases = {
            "Audit Bay 04, the roof is out of scope": (["Audit Bay 04"], ["the roof is out of scope"]),
            "Audit Bay 04 (the roof is out of scope) and propose fixes": (
                ["Audit Bay 04 and propose fixes"], ["the roof is out of scope"]),
            "Audit Bay 04 while the roof is excluded": (["Audit Bay 04"], ["the roof is excluded"]),
            "Audite la trav\u00e9e 4, le toit est exclu": (["Audite la trav\u00e9e 4"], ["le toit est exclu"]),
            "Design a bracket, holes and slots are out of scope": (["Design a bracket"], ["holes and slots are out of scope"]),
            "Audit Bay 04 with Bay 05 out of scope": (["Audit Bay 04"], ["Bay 05 out of scope"]),
            "The roof is out of scope, audit Bay 04": (["audit Bay 04"], ["The roof is out of scope"]),
            "The roof, the floor and the walls are out of scope.": ([], ["The roof, the floor and the walls are out of scope"]),
            "Pumps 1, 2 and 3 are excluded.": ([], ["Pumps 1, 2 and 3 are excluded"]),
            "Audit Bay 04 the roof is out of scope": (["Audit Bay 04 the roof is out of scope"],) * 2,
            "Which parts of Bay 04 are out of scope?": (["Which parts of Bay 04 are out of scope"], []),
            "Is the roof of Bay 04 out of scope?": (["Is the roof of Bay 04 out of scope"], []),
            "Explain why the roof is excluded.": (["Explain why the roof is excluded"], []),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(operations.request_parts(text), expected)
        self.journal_of(("four", "Bay 04", "VERIFIED", {}, {}))
        found = self.context("Audit Bay 04, the roof is out of scope")
        self.assertEqual((found["goal"]["text"], found["subject"]["objects"]), ("Audit Bay 04", ["Bay 04"]))
        self.assertEqual([row["text"] for row in found["exclusions"]["items"]], ["the roof is out of scope"])
        self.assertEqual(self.gaps(found, "goal.text"), [])

    def test_an_excluded_object_is_no_subject(self):
        self.journal_of(("four", "Bay 04", "VERIFIED", {}, {}),
                        ("five", "Bay 05", "FAILED", {"exclusions": "EX05"}, {"gap": "g5"}))
        for part in (", exclude Bay 05", " - exclude Bay 05", ": exclude Bay 05", "; skip Bay 05", " except Bay 05", ", not Bay 05",
                     ", sauf Bay 05", " and leave Bay 05 alone", " other than Bay 05", ", ignore Bay 05"):
            with self.subTest(part=part):
                goals, limits = operations.request_parts("Audit Bay 04" + part)
                self.assertEqual((goals, limits), (["Audit Bay 04"], [part.strip(" ,:;-").removeprefix("and ")]))
        for text in ("Audit Bay 04, exclude Bay 05", "Audit Bay 04 - exclude Bay 05"):
            found = self.context(text)
            self.assertEqual((found["subject"]["objects"], found["failures"]["total"]), (["Bay 04"], 0))
            self.assertEqual([row["text"] for row in found["exclusions"]["items"]], ["exclude Bay 05"])
            self.assertNotIn("EX05", json.dumps(self.hook(text)))
        for text in ("Fix the except clause of the parser", "Explain the options include, exclude and skip",
                     "Audit pump 4, not working since May"):
            self.assertEqual(operations.request_parts(text), ([text], []))

    def test_a_preservation_statement_keeps_its_object_and_the_review(self):
        examples = (
            ("Audit Bay 04, the roof must not change", ["Audit Bay 04"], "the roof must not change"),
            ("The roof must not change, audit Bay 04", ["audit Bay 04"], "The roof must not change"),
            ("Audit Bay 04 (the roof shall not change) and propose fixes",
             ["Audit Bay 04 and propose fixes"], "the roof shall not change"),
        )
        for text, goals, restriction in examples:
            with self.subTest(text=text):
                self.assertEqual(operations.request_parts(text), (goals, [restriction]))
                work = operations.request_work(text)
                self.assertEqual(work["permissions"]["edit"]["state"], "not_stated")
        for detail in ("the roof must not leak", "the roof must not move", "the roof that must not change"):
            text = f"Audit Bay 04, {detail}"
            with self.subTest(text=text):
                self.assertEqual(operations.request_parts(text), ([text], []))
                self.assertEqual(operations.request_work(text)["permissions"]["edit"]["state"], "not_stated")

    def test_a_goal_ends_without_the_conjunction_of_a_removed_restriction(self):
        for text, goal in {
            "Audit Bay 04 and keep the model unchanged": "Audit Bay 04",
            "Audit Bay 04 and keep the model unchanged and propose fixes": "Audit Bay 04 and propose fixes",
            "Audite Bay 04 et exclus le toit": "Audite Bay 04",
        }.items():
            self.assertEqual(operations.request_parts(text)[0], [goal])

    def test_a_private_text_stays_in_the_receipt(self):
        private = ("read /Users/example/x", "token=abc123", "access_token abc123", "api_key=abc123")
        self.journal_of(
            ("one", "Bay 04", "VERIFIED", {"exclusions": [*private, "roof"], "note": "password=hunter2", "password": "hunter2",
                                           "level": "3 m"}, {}))
        found = self.context("Audit Bay 04")
        reply = self.hook("Audit Bay 04")
        for value in (json.dumps(found), json.dumps(reply)):
            for part in ("abc123", "hunter2", "/Users/example"):
                self.assertNotIn(part, value)
        self.assertEqual([row["text"] for row in found["exclusions"]["items"]], ["roof"])
        [gap] = [row for row in found["gaps"] if row["field"] == "exclusions"]
        self.assertIn("4 of the texts", gap["reason"])
        self.assertIn("abc123", json.dumps(self.cli(*shlex.split(gap["search"])[1:])))
        [work] = found["earlier_work"]["items"]
        self.assertEqual(work["conditions"], {"level": "3 m"})
        self.assertIn("note", self.gaps(found, "conditions")[0])
        self.assertEqual((reply["exclusions"], reply["recall_exclusions_omitted"]), (["roof"], 4))
        self.assertIn("eng_sk recall", reply["recall_next"])

    def test_two_occurrences_of_one_object_stay_distinct(self):
        self.journal_of(("north", "Pump", "VERIFIED", {"occurrence": "north"}, {}),
                        ("south", "Pump", "FAILED", {"occurrence": "south", "exclusions": "motor"}, {"gap": "leak"}))
        found = self.context("Audit the north pump")
        self.assertEqual((found["subject"]["state"], self.gaps(found, "subject")), ("named", []))
        self.assertEqual(found["earlier_work"]["items"][0]["scope"]["occurrence"], "north")
        self.assertEqual(found["failures"]["items"][0]["scope"]["occurrence"], "south")
        self.assertEqual(found["exclusions"]["items"][0]["scope"]["occurrence"], "south")
        found = self.context("Audit the pump")
        self.assertEqual(found["subject"]["state"], "ambiguous")
        self.assertIn("north; south", self.gaps(found, "subject")[0])
        self.journal_of(("north", "Pump", "VERIFIED", {"occurrence": "north"}, {}), ("plain", "Pump", "FAILED", {}, {"gap": "leak"}))
        self.assertEqual(self.context("Audit the pump")["subject"]["state"], "named")

    def test_a_private_rule_rationale_keeps_only_its_reference(self):
        self.journal_of(("one", "Bay 04", "VERIFIED", {}, {}))
        rationale = "See /home/fixture/marked.txt."
        public = "Review the supplied drawing."
        self.approve("private", conditions={"object": "Bay 04"}, rationale=rationale)
        self.approve("public", conditions={"object": "Bay 04"}, rationale=public)
        state = self.store.snapshot()
        reply = operations.recall_page(self.store, state, "Audit Bay 04.")
        context = reply["context"]
        rules = {row["reference"]["id"]: row for row in context["instructions"]["items"]
                 if row["origin"] == "decision-rule"}
        self.assertIsNone(rules["private"]["text"])
        self.assertEqual(rules["public"]["text"], public)
        self.assertNotIn(rationale, json.dumps(reply))
        [gap] = [row for row in context["gaps"] if row["field"] == "instructions.rationale"]
        self.assertEqual(gap["reference"], rules["private"]["reference"])

    def test_an_exclusion_gives_its_origin(self):
        self.journal_of(
            ("text", "Bay 04", "FAILED", {"Exclusions": "underground parts"}, {}),
            ("list", "Bay 04", "PENDING", {"constraints": ["north wall", "south wall"]}, {}),
            ("odd", "Bay 04", "FAILED", {"excluded": {"part": "roof"}}, {}))
        (self.project / "SITE.md").write_text(
            "- Do not include the cellar of Bay 04.\nBay 04 roof is out of scope.\nBay 04 has 6 posts.\nDo not paint Bay 05.\n")
        found = self.context("Audit Bay 04.", "--source", "tasks", "--source", "documents")
        rows = {(row["text"], row["origin"], row["memory"], row.get("locator"), row.get("task")) for row in found["exclusions"]["items"]}
        self.assertEqual(rows, {
            ("underground parts", "task", "episodic", None, "text"),
            ("north wall", "task", "working", None, "list"), ("south wall", "task", "working", None, "list"),
            ("- Do not include the cellar of Bay 04.", "document", "semantic", "SITE.md#L1", None),
            ("Bay 04 roof is out of scope.", "document", "semantic", "SITE.md#L2", None)})
        [gap] = [row for row in found["gaps"] if row["field"] == "exclusions"]
        self.assertIn("excluded of task odd", gap["reason"])
        self.assertIn("roof", json.dumps(self.cli(*shlex.split(gap["search"])[1:], success=False)))

    def test_a_failure_gives_its_cause_and_the_stages_that_wait(self):
        with patch.object(sys, "stdin", io.StringIO("")):
            route = choose_route(self.store, [], {
                "measure": [], "design": ["measure"], "report": ["design"], "survey": []}, scope="Bay 04")
        ref = dict(route, stage_id="measure", authorization_event_id="none")
        with self.store.transaction() as state:
            for number, (ident, fields) in enumerate({
                    "stage": dict(status="BLOCKED", gap="limit, \u00e9paisseur 3 mm, has no source", stage_ref=ref),
                    "lost": dict(status="FAILED", gap="g", stage_ref=dict(ref, route_id="unknown")),
                    "silent": dict(status="FAILED"),
                    "private": dict(status="FAILED", gap="file /Users/example/a.txt is absent"),
                    "repaired": dict(status="VERIFIED", failed_attempts=[
                        dict(status="FAILED", failure_code="first", gap="first cause", time=1),
                        dict(status="FAILED", failure_code="second", gap="second cause", time=2)])}.items()):
                state["jobs"][ident] = dict(self.job(ident, scope=dict(object="Bay 04"), clock=number + 1), **fields)
        found = self.context("Audit Bay 04.")
        rows = {row["task"]: row for row in found["failures"]["items"]}
        self.assertEqual({ident: row["cause"] for ident, row in rows.items()}, {
            "stage": "limit, \u00e9paisseur 3 mm, has no source", "lost": "g", "silent": None, "private": None,
            "repaired": "second cause"})
        self.assertEqual((rows["stage"]["blocks"], rows["stage"]["independent"]), (["design", "report"], ["survey"]))
        self.assertNotIn("blocks", rows["lost"])
        self.assertIn("lost", self.gaps(found, "failures.blocks")[0])
        self.assertEqual({row["task"] for row in found["gaps"] if row["field"] == "failures.cause"}, {"silent", "private"})
        self.assertEqual((rows["repaired"]["status"], rows["repaired"]["failed_status"]), ("VERIFIED", "FAILED"))
        self.assertNotIn("/Users/example", json.dumps(found))

    def test_a_list_gives_200_items_the_total_and_the_command_for_all(self):
        self.journal_of(*((f"run-{number:03}", "Bay 04", "FAILED", {"exclusions": f"part {number}"}, {"gap": "g"})
                          for number in range(205)))
        first = self.cli("recall", "Audit Bay 04.")
        found = first["context"]
        for name in ("exclusions", "failures"):
            self.assertEqual((found[name]["total"], len(found[name]["items"])), (205, 200))
            everything = self.cli(*shlex.split(found[name]["more"])[1:])["context"][name]
            self.assertEqual((len(everything["items"]), "more" in everything), (205, False))
        self.assertEqual(self.cli(*shlex.split(first["next"])[1:])["context"], found)
        self.assertEqual(self.cli("recall", "Audit Bay 04.", "--after", "old:3", success=False)["context"], found)
        few = self.context("Audit Bay 04.", "--limit", "2")
        self.assertEqual((len(few["failures"]["items"]), few["failures"]["total"]), (2, 205))
        reply = self.hook("Audit Bay 04.")
        self.assertEqual(reply["recall_exclusions_omitted"] + len(reply["exclusions"]), 205)
        self.assertIn("eng_sk recall", reply["recall_next"])

    def test_the_hook_gives_exclusions_causes_and_roles(self):
        def hook_without_envelope(prompt):
            return self.read_hook_context(cli.invoke(
                self.store, SimpleNamespace(action="hook", hook_event=prompt_event(prompt))))

        self.journal_of(("one", "Bay 04", "FAILED", {"exclusions": "underground parts"}, {"gap": "photograph unreadable"}),
                        ("two", "Bay 04", "VERIFIED", {"exclusions": "underground parts"}, {}))
        for prompt in ("Audit Bay 04 again.", "The state of Bay 04 is unclear to me."):
            with self.subTest(prompt=prompt), patch.object(disclosure, "_runtime", side_effect=OSError):
                reply = hook_without_envelope(prompt)
                self.assertEqual(reply["exclusions"], ["underground parts"])
                self.assertNotIn("recall_exclusions_omitted", reply)
                rows = {row["reference"]["kind"]: row for row in reply["recall"]}
                self.assertEqual(rows["failure"]["cause"], "photograph unreadable")
                self.assertEqual({kind: row["memory"] for kind, row in rows.items()},
                                 {"failure": "episodic", "case-memory": "episodic", "working-state": "working"})
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            progressive = hook_without_envelope("Audit Bay 04 again.")
            self.assertEqual(progressive["exclusions"], ["underground parts"])
            self.assertTrue(progressive["more_references"])
            args = progressive["message_access"]["expand"]["arguments"]
            expanded = disclosure.recall(self.store, self.store.snapshot(), **dict(args, group="recall"))
            self.assertEqual(expanded["status"], "FOUND")
            failure, = [row["value"] for row in expanded["records"] if row["value"]["reference"]["kind"] == "failure"]
            self.assertEqual((failure["cause"], failure["memory"]), ("photograph unreadable", "episodic"))
        self.assertNotIn("exclusions", self.hook("Audit Bay 77 again."))
        long_cause = "y" * 5000
        self.journal_of(("long", "Bay 04", "FAILED", {"exclusions": ["x" * 5000, "roof"]}, {"gap": long_cause}))
        with patch.object(disclosure, "_runtime", side_effect=OSError):
            complete = hook_without_envelope("Audit Bay 04 again.")
        failure, = [row for row in complete["recall"] if row["reference"]["kind"] == "failure"]
        self.assertEqual(failure["cause"], long_cause[:300] + "...")
        reply = self.hook("Audit Bay 04 again.")
        self.assertEqual((reply["exclusions"], reply["recall_exclusions_omitted"]), (["roof"], 1))
        recovered = self.cli(*shlex.split(reply["recall_next"])[1:])["context"]
        self.assertEqual(recovered["failures"]["items"][0]["causes"][0]["cause"], long_cause)
        cli.control(self.store, "/eng_sk_hook off")
        self.assertEqual(self.hook("Audit Bay 04 again."), {})

    def test_each_reference_names_its_memory_role(self):
        self.assertEqual(set(operations.MEMORY_ROLES.values()), {"working", "episodic", "semantic", "procedural", "decision"})
        self.assertLessEqual(set(operations.RELATED_KINDS), operations.MEMORY_ROLES.keys())
        self.journal_of(("one", "Bay 04", "VERIFIED", {}, {}))
        self.approve("rule", conditions={"object": "Bay 04"}, purpose="audit")
        (self.project / "SITE.md").write_text("Bay 04 has 6 posts.\n")
        (self.project / "scripts").mkdir()
        (self.project / "scripts/bay_04.py").write_text("x = 1\n")
        page = self.cli("recall", "Audit Bay 04.", "--source", "tasks", "--source", "documents", "--source", "helpers")
        expected = {"decision-rule": "decision", "case-memory": "episodic", "working-state": "working",
                    "document": "semantic", "helper": "procedural"}
        self.assertEqual({row["reference"]["kind"]: row["memory"] for row in page["references"]}, expected)
        self.assertTrue(all(row["memory"] == "decision" for row in page["required"]))
        status = self.cli("status", "one", "--detail", "task")
        self.assertEqual({row["memory"] for row in status["references"]}, {"decision", "episodic", "working"})

    def test_an_old_journal_and_records_of_another_owner(self):
        state = self.journal_of(("mine", "Bay 04", "VERIFIED", {}, {}), ("theirs", "Bay 04", "FAILED", {}, {"gap": "hidden"}))
        state["jobs"]["theirs"]["actor"] = "another"
        old = dict(status="FAILED", session=None, operation="audit", request={"input": {"object": "Bay 04"}})
        state["jobs"] |= {"old": old, "broken": dict(old, request=[1])}
        for name in ("phase1", "decision_preferences", "conflict_events", "decision_goals"):
            state.pop(name, None)
        self.write(state)
        before = self.journal.read_bytes()
        reply = self.cli("recall", "Audit Bay 04.")
        found = reply["context"]
        self.assertEqual([row["task"] for row in found["failures"]["items"]], ["old"])
        self.assertEqual([row["task"] for row in found["earlier_work"]["items"]], ["mine"])
        self.assertEqual(reply["diagnostics"], ["malformed task record of task broken"])
        self.assertIn("malformed task record of task broken", self.gaps(found, "sources"))
        self.assertEqual(self.journal.read_bytes(), before)

    def test_a_source_without_a_search_gives_its_command(self):
        self.journal_of(("one", "Bay 04", "VERIFIED", {}, {}))
        (self.project / "BAD.md").write_bytes(b"\xff\xfe Bay 04")
        found = self.context("Audit Bay 04.")
        rows = {row["source"]: row for row in found["gaps"] if row["field"] == "sources"}
        self.assertEqual(set(rows), {"documents", "helpers", "procedures", "preferences", "knowledge"})
        found = self.cli(*shlex.split(rows["documents"]["search"])[1:])["context"]
        rows = {row["source"]: row for row in found["gaps"] if row["field"] == "sources"}
        self.assertIn("BAD.md", rows["documents"]["reason"])
        self.assertNotIn("search", rows["documents"])
        self.assertEqual(found["earlier_work"]["total"], 1)
