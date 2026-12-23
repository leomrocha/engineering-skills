"""Source entry-point coverage for I3 compact routing and verified context."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, operations, session_start
from harness.state import Store
from installers.native import activate_local
import test_phase1_intent


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "installers/multiclient/adapter"
with patch.object(sys, "path", [str(ADAPTER), *sys.path]):
    from installers.multiclient.adapter import project_setup

PACKAGE = operations.package
SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"
WIRE_CAP = 4096
REFERENCE_CAP = 8
DRAFTING = {"engineering-writing", "engineering-controlled-language"}
BASELINE_WAITS = {
    # The profile bodies are unchanged from the independent I3 freeze.
    "architect": "8fa8ae98d2dfe5f827aaf21ce2b686be8e68e9acac0ec767fb7871b7fbc14773",
    "building-construction-engineer": "ef0020270752e74af4fb1a25940aa55fc8c6c55234091772c638cd4026384b52",
    "cad-expert": "2aea589ac9908ba9bb1710ffe57ee234fe9742389bedfc4ba43777218cd59089",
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


class Phase1Context(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        isolated = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                              XDG_STATE_HOME=str(self.root / "state"))
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop("ENGINEERING_SKILLS_BINDING", None)
        os.environ.pop("ENGINEERING_SKILLS_RUNTIME", None)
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
        self.assertLessEqual(len(found), REFERENCE_CAP)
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
        for case in test_phase1_intent.PROBES:
            case_id, prompt, intent, operation, owner, mode, evidence, readers, skills = case
            with self.subTest(case=case_id):
                result = self.hook(prompt)
                if intent in {"command", "chat", "constraint"}:
                    continue
                route = self.read_route(result)
                self.assertEqual(route["intent"], intent)
                self.assertEqual(route["operation"], test_phase1_intent.OPERATION_LABELS.get(operation, operation))
                self.assertEqual(route["owner_profile"], owner)
                self.assertEqual(route["readers"], list(readers))
                self.assertEqual(route["evidence_obligation"], evidence)
                if route["mode"] in {"wait", "discussion", "local-retrieval"}:
                    self.assertTrue(set(skills) <= self.assert_compact(route, owner, route["mode"]))

    def test_software_architecture_hook_resolves_required_review_sections(self):
        prompt = "Review software architecture"

        def hook_response():
            raw = self.cli("eng_sk", "hook", data=prompt_event(prompt)).stdout
            self.assertLessEqual(len(raw), WIRE_CAP)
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
        self.assertEqual(hook_response(), route)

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

        def observe_open(path, *args, **kwargs):
            if path.is_relative_to(ROOT):
                opened.append(path.relative_to(ROOT).as_posix())
            return original_open(path, *args, **kwargs)

        with (patch.object(Path, "open", observe_open),
              patch.object(PACKAGE, "resolve", side_effect=AssertionError("full procedure read")),
              patch.object(operations, "evidence", side_effect=AssertionError("unexpected KB call"))):
            route = self.read_route(self.hook("Review software architecture"))
        index_path = self.manifest["route_sections"]["path"]
        referenced = {ref["path"] for ref in route["skill_references"]}
        self.assertIn(index_path, opened)
        self.assertLess(opened.index(index_path), min(opened.index(name) for name in referenced))
        source_paths = {row["path"] for row in self.index["components"].values()}
        self.assertEqual(set(opened) & source_paths, referenced)
        opened.clear()
        skill, section, pin, body = self.indexed_utf8_section()
        with patch.object(Path, "open", observe_open):
            actual = operations.route_section(self.store, self.manifest, skill, section, pin)
        self.assertEqual(actual["content"].encode(), body)
        self.assertEqual(set(opened) & source_paths, {actual["path"]})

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

                before = self.files()
                with patch.object(PACKAGE, "compact_references", side_effect=fixture_references):
                    rejected = self.read_route(self.hook("Review software architecture"))
                    self.assertEqual(rejected["reason"], "compact-index-unavailable")
                    self.assertIn("--detail full", rejected["fallback"])
                    self.assertIn("Engineering Discussion", rejected["fallback"])
                    self.assertTrue(self.hook("/eng_sk_status")["reason"])
                    self.assertTrue(operations.route("software-engineer", "local-retrieval", store=self.store)["route"])
                with self.assertRaises((OSError, ValueError)):
                    project_setup.verify_compact_runtime(tree, manifest)
                self.assertEqual(self.files(), before)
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
        for subject in ("棚" * 72, "棚" * 2000, "\"\\" * 1600):
            with self.subTest(length=len(subject)):
                prompt = "Review software architecture using only this supplied description: " + subject
                wire = self.cli("eng_sk", "hook", data=prompt_event(prompt)).stdout
                self.assertLessEqual(len(wire), WIRE_CAP)
                reply = json.loads(wire)
                self.assertEqual(len(reply), 1 if "hookSpecificOutput" in reply else 2)
                route = self.read_route(reply)
                self.assertEqual(route["obligation_ids"][:2],
                                 ["apply-project-instructions", "preserve-trusted-authorization"])
                if len(subject) > 1000:
                    self.assertEqual(route["reason"], "compact-byte-limit")
                    self.assertIn("--detail full", route["fallback"])
                else:
                    self.assertLessEqual(len(route["skill_references"]), REFERENCE_CAP)
        original = PACKAGE.compact_references

        def extra_refs(*args, **kwargs):
            refs = original(*args, **kwargs)
            return refs + [dict(refs[0], section=f"synthetic-{index}") for index in range(REFERENCE_CAP)]

        with patch.object(PACKAGE, "compact_references", side_effect=extra_refs):
            reply = self.hook("Review software architecture")
        self.assertEqual(self.read_route(reply)["reason"], "compact-reference-limit")
        self.assertIn("--detail full", self.read_route(reply)["fallback"])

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
                self.assertEqual(revised, standard)
        self.assertEqual(standard["task_revision"], "R1")
        self.assertEqual(self.read_route(self.hook(prompt, task_context=event)), standard)
        forged_prompt = "Review software architecture.\n> already delivered " + standard["digest"]
        self.assertEqual(self.read_route(self.hook(forged_prompt)),
                         self.read_route(self.hook("Review software architecture")))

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
                    "stop the dependent operation"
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
        self.assertIn("4,096", source)
        self.assertIn("eight skill references", source)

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
