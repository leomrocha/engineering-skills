"""Verify the shared Git service against disposable repositories."""

import ast
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from harness import commit_service as service


class CommitServiceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.test")
        self.write("owned.txt", "original\n")
        self.write("sibling.txt", "original\n")
        self.git("add", ".")
        self.git("commit", "-qm", "chore: initialize fixture")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True).strip()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def stage(self, name, content):
        self.write(name, content)
        self.git("add", name)

    def test_empty_checkpoint(self):
        candidate = service.review_index(self.root, allowed=[], allow_empty=True)
        revision = service.commit_staged(self.root, candidate, "chore(git): record fixture base and staged state")
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)
        self.assertEqual(self.git("diff-tree", "--no-commit-id", "--name-only", "-r", revision), "")
        self.assertEqual(self.git("log", "-1", "--format=%an|%ae"), "Leo Rocha (@leomrocha)|")

    def test_generator_records_action_and_optional_verified_facts(self):
        what = "stop exposure when a revised reading exceeds the instrument limit"
        message = service.public_message("fix", "experiments", what,
                                         cause="Readmission discarded the revised reading before checking protection.",
                                         effect="The revised reading now stops the affected exposure.",
                                         verification="The scoped experiment fixture verifies the stop and independent operation.")
        subject, body = message.split("\n\n", 1)
        self.assertEqual(subject, f"fix(experiments): {what}")
        self.assertGreater(len(subject), 72)
        self.assertIn("Readmission discarded the revised reading", body)
        self.assertIn("independent operation", body)
        self.stage("owned.txt", "verified example\n")
        candidate = service.review_index(self.root, allowed=["owned.txt"])
        revision = service.commit_staged(self.root, candidate, message)
        self.assertEqual(self.git("log", "-1", "--format=%B", revision), message)

    def test_generator_rejects_vague_results_and_false_checkpoints(self):
        for kind, scope, what, checkpoint in (
                ("fix", "wave-11", "explain the test behavior", False),
                ("fix", "knowledge", "apply a verified improvement", False),
                ("chore", "git", "record the current state", True),
                ("fix", "git", "record an exact staged candidate", True)):
            with self.subTest(scope=scope, what=what), self.assertRaises(service.Refused):
                service.public_message(kind, scope, what, checkpoint=checkpoint)
        self.stage("owned.txt", "scoped work\n")
        candidate = service.review_index(self.root, allowed=["owned.txt"])
        with self.assertRaisesRegex(service.Refused, "concrete action"):
            service.commit_staged(self.root, candidate, "fix(git): make changes")
        self.assertEqual(self.git("rev-parse", "HEAD"), candidate.base)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "owned.txt")

    def test_a_document_beside_a_program_leaves_the_program_in_the_subject(self):
        files = ["harness/benchmark/README.md", "harness/benchmark/suites/limits.py", "tests/test_benchmark.py"]
        self.assertEqual(service.file_change_message("fix", files, "correct").splitlines()[0], "fix(harness): repair limits")
        self.assertEqual(service.file_change_message("fix", files[:1], "correct").splitlines()[0], "fix(harness): repair README guidance")

    def test_automated_message_names_files_without_proposal_or_hash_material(self):
        message = service.file_change_message("fix", ["harness/operations.py", "tests/test_scope.py"], "correct",
                                              verification="The scoped candidate passed its observed checks.")
        self.assertEqual(message.splitlines()[0], "fix(harness): repair request execution and recovery")
        self.assertIn("- tests/test_scope.py", message)
        legacy = service.legacy_file_change_message("fix", ["harness/operations.py", "tests/test_scope.py"], "correct")
        self.assertEqual(legacy.splitlines()[0], "fix(harness): correct harness/operations.py and 1 other file")
        with self.assertRaisesRegex(service.Refused, "concrete action"):
            service.public_message("fix", "harness", "correct harness/operations.py and 1 other file")
        revert = service.file_change_message("revert", ["harness/dreamon_run.py"], "restore")
        self.assertEqual(revert.splitlines()[0], "revert(harness): restore prior DreamOn iteration and evidence recovery")
        exported = service.file_change_message("fix", ["docs/README.md"], "apply the selected change to")
        self.assertEqual(exported.splitlines()[0], "fix(docs): export corrections for README guidance")
        with self.assertRaises(service.Refused):
            service.file_change_message("fix", ["_local" + "/private.md"], "correct")

    def test_export_branch_uses_canonical_actor_and_accepts_exact_legacy_retry(self):
        self.stage("owned.txt", "authorized\n")
        base = self.git("rev-parse", "HEAD")
        tree = self.git("write-tree")
        file = ["owned.txt"]
        message = service.file_change_message("fix", file, "apply the selected change to")
        env = dict(GIT_AUTHOR_NAME="injected", GIT_AUTHOR_EMAIL="invalid@example.org",
                   GIT_COMMITTER_NAME="injected", GIT_COMMITTER_EMAIL="invalid@example.org")
        commit = service.commit_branch(self.root, base=base, branch="safe-export", allowed=file,
                                       message=message, env=env)
        self.assertEqual(self.git("show", "-s", "--format=%an|%ae|%cn|%ce", commit),
                         f"{service.ACTOR}||{service.ACTOR}|")
        self.assertEqual(self.git("rev-parse", "HEAD"), base)
        legacy = service.legacy_file_change_message("fix", file, "apply the selected change to")
        previous = self.git("commit-tree", tree, "-p", base, "-m", legacy)
        self.git("update-ref", "refs/heads/legacy-export", previous)
        self.assertEqual(service.commit_branch(self.root, base=base, branch="legacy-export", allowed=file,
                                               message=message, env=env, legacy_message=legacy), previous)
        with self.assertRaisesRegex(service.Refused, "another candidate"):
            service.commit_branch(self.root, base=base, branch="legacy-export", allowed=file,
                                  message=message, env=env, legacy_message="fix(source): different method")

    def test_selected_commit_preserves_unrelated_staging(self):
        self.write("owned.txt", "authorized\n")
        self.stage("sibling.txt", "preserve\n")
        revision = service.commit_paths(self.root, ["owned.txt"], "fix(git): preserve staged sibling")
        self.assertEqual(self.git("show", revision + ":owned.txt"), "authorized")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "sibling.txt")
        self.assertEqual(self.git("show", ":sibling.txt"), "preserve")

    def test_staged_candidate_and_annotated_tag(self):
        self.stage("owned.txt", "authorized\n")
        review = service.review_index(self.root, allowed=["owned.txt"])
        revision = service.commit_staged(self.root, review, "docs(git): explain the procedure")
        service.create_tag(self.root, "fixture-v1", revision, message="Fixture release")
        self.assertEqual(self.git("rev-parse", "fixture-v1^{}"), revision)
        self.assertEqual(self.git("for-each-ref", "--format=%(contents)", "refs/tags/fixture-v1"), "Fixture release")

    def test_private_message_and_unclassified_digest(self):
        review = service.review_index(self.root, allowed=[], allow_empty=True)
        private = "_local" + "/evidence.txt"
        with self.assertRaisesRegex(service.Refused, "private reference"):
            service.commit_staged(self.root, review, "fix(git): redact " + private)
        proof = "1" * 64
        body = "docs(git): document fixture\n\nArtifact: " + proof
        with self.assertRaisesRegex(service.Refused, "unclassified"):
            service.commit_staged(self.root, review, body)
        self.assertEqual(self.git("rev-parse", "HEAD"), review.base)
        self.assertEqual(service.validate_message(body, public_ids=[proof]), body)

    def test_the_documented_settings_paths_are_public_and_each_other_path_stays_private(self):
        for name in ("storage.json", "workspace.json"):
            with self.subTest(name=name):
                self.public_path(name)

    def public_path(self, name):
        folder = ".engineering-skills"
        path = f"{folder}/{name}"
        self.assertFalse(service.private(f"Read `{path}`."))
        self.stage("owned.txt", f"Read `{path}`.\nThe file is {path}.\n")
        service.review_index(self.root, allowed=["owned.txt"])
        service.validate_message(f"docs(storage): describe {path}", root=self.root)
        for text in (folder + "/private/a.json", folder + "/binding.json", path + ".bak", path + "/a", path + "-old", path + "../a",
                     "_local/" + name, f"{path} and {folder}/data.json", "/Users/sample/" + path,
                     f"{path} {self.root}/a", f"{path} AKIA" + "A" * 16):
            with self.subTest(text=text), self.assertRaisesRegex(service.Refused, "private reference"):
                service.validate_message("docs(storage): describe " + text, root=self.root)

    def test_a_forced_ignored_file_stops_the_commit_and_its_removal_passes(self):
        self.stage(".gitignore", "coverage/\n*.lock\n!/uv.lock\n")
        self.git("commit", "-qm", "chore: add rules")
        self.write("part/coverage/a b.json", "{}\n")
        self.git("add", "-f", "part/coverage/a b.json")
        with self.assertRaisesRegex(service.Refused, "ignore rule.*part/coverage/a b.json"):
            service.review_index(self.root, allowed=["part/coverage/a b.json"])
        with self.assertRaisesRegex(service.Refused, "ignore rule"):
            self.git("reset", "-q")
            self.write("data.sqlite3.lock", "")
            self.git("add", "-f", "data.sqlite3.lock")
            service.review_index(self.root, allowed=["data.sqlite3.lock"])
        self.git("reset", "-q")
        self.stage("uv.lock", "version = 1\n")
        self.assertEqual(service.review_index(self.root, allowed=["uv.lock"]).paths, ("uv.lock",))
        self.git("add", "-f", "part/coverage/a b.json")
        self.git("commit", "-qm", "chore: add an ignored file")
        self.git("rm", "-q", "part/coverage/a b.json")
        service.review_index(self.root, allowed=["part/coverage/a b.json"])

    def test_only_a_tracked_settings_file_at_the_top_passes(self):
        self.stage(".env", "BENCH_DIR=benchmarks\n")
        with self.assertRaisesRegex(service.Refused, "does not track .env"):
            service.review_index(self.root, allowed=[".env"])
        self.git("commit", "-qm", "chore: add settings")
        self.stage(".env", "BENCH_DIR=other\n")
        self.assertEqual(service.review_index(self.root, allowed=[".env"]).paths, (".env",))
        self.stage(".env", "BENCH_DIR=" + "_local" + "/other\n")
        with self.assertRaisesRegex(service.Refused, "private reference"):
            service.review_index(self.root, allowed=[".env"])
        self.git("reset", "-q", "--hard")
        for name in (".env.local", "part/.env"):
            self.stage(name, "A=b\n")
            with self.subTest(name=name), self.assertRaisesRegex(service.Refused, "private or invalid path"):
                service.review_index(self.root, allowed=[name])
            self.git("reset", "-q", "--hard")

    def test_private_candidate_preserves_index(self):
        self.stage("owned.txt", "++ see " + "_local" + "/private.md\n")
        before = self.git("ls-files", "--stage")
        with self.assertRaisesRegex(service.Refused, "private reference or value: owned.txt:1$"):
            service.review_index(self.root, allowed=["owned.txt"])
        self.assertEqual(self.git("ls-files", "--stage"), before)

    def test_stale_review_and_unrelated_paths(self):
        self.stage("owned.txt", "first candidate\n")
        review = service.review_index(self.root, allowed=["owned.txt"])
        self.stage("owned.txt", "a different candidate\n")
        with self.assertRaisesRegex(service.Refused, "changed since review"):
            service.commit_staged(self.root, review, "fix(git): check the staged candidate")
        self.stage("sibling.txt", "unrelated\n")
        with self.assertRaisesRegex(service.Refused, "approved paths"):
            service.review_index(self.root, allowed=["owned.txt"])
        self.assertEqual(self.git("rev-parse", "HEAD"), review.base)

    def test_original_commit_message_hook_runs_but_cannot_replace_review(self):
        self.stage("owned.txt", "approved\n")
        hook = self.write(".git/hooks/commit-msg", '#!/bin/sh\nprintf "changed by hook\\n" >> "$1"\n')
        hook.chmod(0o700)
        review = service.review_index(self.root, allowed=["owned.txt"])
        with self.assertRaises(service.Refused):
            service.commit_staged(self.root, review, "fix(git): validate the final message")
        self.assertEqual(self.git("rev-parse", "HEAD"), review.base)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "owned.txt")
        self.assertIn("changed by hook", hook.read_text(encoding="utf-8"))

    def _ship_local_commit_guard(self):
        for name in ("commit_service.py", "release_checks.py"):
            original = Path(service.__file__).with_name(name)
            self.write("harness/" + name, original.read_text(encoding="utf-8"))
            self.git("add", "harness/" + name)
        self.git("commit", "-qm", "chore(git): record the local guard baseline")

    def test_protected_readme_in_normal_git_needs_a_local_terminal(self):
        self._readme_owner_baseline("Human introduction\n")
        self._ship_local_commit_guard()
        self.assertEqual(service.install_commit_hook(self.root), "INSTALLED")
        self.stage("README.md", "An owner edit awaiting a terminal confirmation\n")
        base = self.git("rev-parse", "HEAD")
        index = self.git("ls-files", "--stage")
        result = subprocess.run(["git", "-C", str(self.root), "commit", "-m", "docs(readme): revise the introduction"],
                                capture_output=True, text=True, start_new_session=True)
        self.assertIn("needs an interactive local terminal", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), base)
        self.assertEqual(self.git("ls-files", "--stage"), index)

    def test_protected_readme_confirmation_pins_the_index_and_message(self):
        self._readme_owner_baseline("Human introduction\n")
        self.stage("README.md", "Exact human edit\n")
        message = self.write("message.txt", "docs(readme): revise the introduction\n")
        with patch.object(service, "_confirm_readme_owner") as confirm:
            service.check_hook(self.root, message)
            self.assertTrue(confirm.call_args.args[0].startswith("approve "))
            confirm.assert_called_once()
        def concurrent_edit(_):
            self.stage("sibling.txt", "Changed after confirmation started\n")
        with patch.object(service, "_confirm_readme_owner", side_effect=concurrent_edit):
            with self.assertRaisesRegex(service.Refused, "staged paths differ"):
                service.check_hook(self.root, message)
        self.assertEqual(self.git("diff", "--cached", "--name-only").splitlines(), ["README.md", "sibling.txt"])

    def test_installed_hook_checks_the_final_message_and_preserves_a_failed_index(self):
        self._ship_local_commit_guard()
        self.assertEqual(service.install_commit_hook(self.root), "INSTALLED")
        self.assertEqual(service.install_commit_hook(self.root), "UNCHANGED")
        self.stage("owned.txt", "approved\n")
        before = self.git("rev-parse", "HEAD")
        before_index = self.git("ls-files", "--stage")
        for message in ("fix(git): describe scoped hook validation\n\nRead " + "_local" + "/case.md",
                        "fix(git): describe scoped hook validation\n\nCo-authored-by: ChatGPT <fixture@example.test>",
                        "Merge branch trial"):
            with self.subTest(message=message):
                result = subprocess.run(["git", "-C", str(self.root), "commit", "-m", message],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.git("rev-parse", "HEAD"), before)
                self.assertEqual(self.git("ls-files", "--stage"), before_index)
        self.git("commit", "-m", "fix(git): describe scoped hook validation")
        self.assertEqual(self.git("show", "HEAD:owned.txt"), "approved")

    def test_installed_hook_checks_new_staged_references_and_preserves_a_prior_hook(self):
        prior = self.write(".git/hooks/commit-msg", "#!/bin/sh\nexit 0\n")
        prior.chmod(0o700)
        original = prior.read_bytes()
        with self.assertRaisesRegex(service.Refused, "an existing commit message hook is preserved"):
            service.install_commit_hook(self.root)
        self.assertEqual(prior.read_bytes(), original)
        prior.unlink()
        self._ship_local_commit_guard()
        self.assertEqual(service.install_commit_hook(self.root), "INSTALLED")
        self.stage("owned.txt", "Read " + "_local" + "/case.md\n")
        revision = self.git("rev-parse", "HEAD")
        index = self.git("ls-files", "--stage")
        result = subprocess.run(["git", "-C", str(self.root), "commit", "-m", "fix(git): keep scoped content"],
                                capture_output=True, text=True)
        self.assertIn("staged candidate contains a private reference", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)
        self.assertEqual(self.git("ls-files", "--stage"), index)

    def test_hook_install_leaves_a_custom_directory_unchanged(self):
        alternate = self.write("fixture-hooks/commit-msg", "#!/bin/sh\nexit 0\n")
        alternate.chmod(0o700)
        self.git("config", "--local", "core.hooksPath", "fixture-hooks")
        with self.assertRaisesRegex(service.Refused, "custom, linked or unavailable"):
            service.install_commit_hook(self.root)
        self.assertEqual(alternate.read_text(), "#!/bin/sh\nexit 0\n")
        self.assertEqual(self.git("config", "--local", "core.hooksPath"), "fixture-hooks")

    def test_shared_service_with_a_managed_hook_retains_explicit_public_artifact_pin(self):
        self.assertEqual(service.install_commit_hook(self.root), "INSTALLED")
        self.stage("owned.txt", "published artifact\n")
        candidate = service.review_index(self.root, allowed=["owned.txt"])
        public_sha = "a" * 64
        value = "docs(git): publish an artifact digest\n\nArtifact: " + public_sha
        revision = service.commit_staged(self.root, candidate, value, public_ids=[public_sha])
        self.assertEqual(self.git("log", "-1", "--format=%B", revision), value)

    def test_void_candidate_retry_creates_one_commit(self):
        review = service.review_index(self.root, allowed=[], allow_empty=True)
        revision = service.commit_staged(self.root, review, "chore(git): record fixture base and staged state")
        with self.assertRaisesRegex(service.Refused, "changed since review"):
            service.commit_staged(self.root, review, "chore(git): record fixture base and staged state")
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)


    def _readme_owner_baseline(self, text):
        self.write("README.md", text)
        self.write("engineering-package.json", json.dumps({"id": "engineering-skills"}))
        self.git("add", "README.md", "engineering-package.json")
        self.git("commit", "-qm", "docs(readme): establish owner baseline")

    def _approve_readme(self, baseline, editable):
        folder = self.root / ".engineering-skills"
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / "readme-edit-approval.json"
        path.write_text(json.dumps({"version": 1, "baseline_sha256": hashlib.sha256(baseline.encode()).hexdigest(),
                                    "sections": {"setup": "## Setup", "reference": "## Reference"},
                                    "editable": editable}))
        path.chmod(0o600)
        return path

    def test_root_readme_without_owner_markers_pauses_only_its_candidate(self):
        original = "Human opening\n"
        self._readme_owner_baseline(original)
        self.stage("README.md", "Agent change\n")
        with self.assertRaisesRegex(service.ReadmeOwnerRequired, "protects the entire README") as refused:
            service.review_index(self.root, allowed=["README.md"])
        pair = refused.exception.pair
        human = service.review_index(self.root, allowed=["README.md"], owner_readme=pair)
        self.assertEqual(human.paths, ("README.md",))
        with self.assertRaises(service.ReadmeOwnerRequired):
            service.commit_staged(self.root, human, "docs(readme): change the protected introduction")
        self.assertEqual(self.git("show", "HEAD:README.md"), original.strip())
        self.git("restore", "--staged", "--", "README.md")
        self.stage("owned.txt", "Independent guidance\n")
        self.assertEqual(service.review_index(self.root, allowed=["owned.txt"]).paths, ("owned.txt",))

    def test_readme_approval_limits_exact_staged_bytes_and_rechecks_at_commit(self):
        baseline = ("<!-- BEGIN HUMAN-ONLY -->\nOpening\n<!-- END HUMAN-ONLY -->\n"
                    "<!-- BEGIN AGENT-EDITABLE id=setup -->\n## Setup\nOriginal setup\n"
                    "<!-- END AGENT-EDITABLE id=setup -->\n"
                    "<!-- BEGIN AGENT-EDITABLE id=reference -->\n## Reference\nOriginal reference\n"
                    "<!-- END AGENT-EDITABLE id=reference -->\n")
        self._readme_owner_baseline(baseline)
        approval = self._approve_readme(baseline, ["setup"])
        self.stage("README.md", baseline.replace("Original setup", "Updated setup\nSecond step"))
        checked = service.review_index(self.root, allowed=["README.md"])
        before = self.git("rev-parse", "HEAD")
        # A concurrent owner revision of the approval retires the saved candidate, even with the same edit scope.
        approval.write_text(approval.read_text() + "\n")
        with self.assertRaisesRegex(service.Refused, "staged candidate changed"):
            service.commit_staged(self.root, checked, "docs(readme): update setup steps")
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        for text, reason in (
                (baseline.replace("Opening", "Changed opening"), "protected content"),
                (baseline.replace("Original reference", "Out of scope"), "approved section scope"),
                (baseline.replace("id=setup", "id=reference"), "repeat or overlap"),
                (baseline.replace("## Setup", "## Relocated setup"), "heading or identity"),
                (baseline.replace("Original setup\n", "Changed\r\n"), "line endings"),
                (baseline.replace("<!-- BEGIN HUMAN-ONLY -->", "<!-- Begin HUMAN-ONLY -->"), "malformed")):
            with self.subTest(reason=reason):
                self.stage("README.md", text)
                with self.assertRaisesRegex(service.Refused, reason):
                    service.review_index(self.root, allowed=["README.md"])
        self._approve_readme(baseline, ["reference"])
        self.stage("README.md", baseline.replace("Original reference", "Updated reference"))
        self.assertEqual(service.review_index(self.root, allowed=["README.md"]).paths, ("README.md",))

class SingleGitWriterTest(unittest.TestCase):
    def test_existing_production_adapters_do_not_write_git_objects_directly(self):
        root = Path(__file__).resolve().parents[1]
        writers = (
            'kb/improve.py', 'harness/dreamon_effect.py', 'kb/engine_loop.py',
            'scripts/part_end.py', 'skills/verified-improvement/share.py',
            'tools/improvement-loop/launcher_phase_git.py',
        )
        for path in writers:
            with self.subTest(path=path):
                tree = ast.parse((root / path).read_text(encoding='utf-8'))
                for call in (item for item in ast.walk(tree) if isinstance(item, ast.Call) and item.args):
                    arguments = None
                    if isinstance(call.func, ast.Name) and call.func.id == 'git':
                        arguments = call.args[1:]
                    elif isinstance(call.args[0], (ast.List, ast.Tuple)):
                        first, *rest = call.args[0].elts or [None]
                        if isinstance(first, ast.Constant) and first.value == 'git':
                            arguments = rest
                    if arguments is None:
                        continue
                    words = [item.value for item in arguments if isinstance(item, ast.Constant) and isinstance(item.value, str)]
                    while words[:1] == ['-c']:
                        words = words[2:]
                    if words[:1] == ['--literal-pathspecs']:
                        words = words[1:]
                    if words[:1] == ['revert']:
                        self.assertIn('--no-commit', words, (path, call.lineno))
                    else:
                        self.assertFalse(words and words[0] in ('commit', 'commit-tree', 'tag'), (path, call.lineno))

    def test_release_description_accepts_public_version_label(self):
        self.assertEqual(service.public_message('chore', 'release', 'prepare version 0.6.023'),
                         'chore(release): prepare version 0.6.023')
