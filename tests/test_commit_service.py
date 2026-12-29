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
        self.git("add", "-f", name)

    def commit(self, *args, code=0, folder=None):
        """Run git commit as an agent does, and return its error output."""
        done = subprocess.run(["git", "-C", str(folder or self.root), "commit", "-q", *args], capture_output=True, text=True,
                              start_new_session=True)
        self.assertEqual(done.returncode, code, done.stderr)
        return done.stderr

    def names(self, revision="HEAD"):
        return self.git("ls-tree", "-r", "--name-only", revision).splitlines()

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

    def test_a_vague_subject_gives_a_warning_and_the_commit_goes_on(self):
        for kind, scope, what, checkpoint in (
                ("fix", "wave-11", "explain the test behavior", False),
                ("fix", "knowledge", "apply a verified improvement", False),
                ("chore", "git", "record the current state", True),
                ("fix", "git", "record an exact staged candidate", True)):
            with self.subTest(scope=scope, what=what):
                message = service.public_message(kind, scope, what)
                self.assertEqual(len(service.message_warnings(message, checkpoint=checkpoint)), 1)
        self.stage("owned.txt", "scoped work\n")
        candidate = service.review_index(self.root, allowed=["owned.txt"])
        found = []
        revision = service.commit_staged(self.root, candidate, "fix(git): make changes", warn=found.extend)
        self.assertEqual([row["file"] for row in found], ["commit message"])
        self.assertIn("concrete action", found[0]["reason"])
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)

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
        self.assertIn("concrete action", service.message_warnings(legacy)[0]["reason"])
        revert = service.file_change_message("revert", ["harness/dreamon_run.py"], "restore")
        self.assertEqual(revert.splitlines()[0], "revert(harness): restore prior DreamOn iteration and evidence recovery")
        exported = service.file_change_message("fix", ["docs/README.md"], "apply the selected change to")
        self.assertEqual(exported.splitlines()[0], "fix(docs): export corrections for README guidance")
        with self.assertRaises(service.Refused):
            service.file_change_message("fix", ["../private.md"], "correct")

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

    def test_an_export_branch_still_refuses_private_content(self):
        base, message = self.git("rev-parse", "HEAD"), "fix(git): export the corrected text"
        def export(names, text=message):
            return service.commit_branch(self.root, base=base, branch="export", allowed=names, message=text, env={})
        self.stage("owned.txt", "see " + "_local" + "/private.md\n")
        with self.assertRaisesRegex(service.Refused, "private reference or value: owned.txt:1$"):
            export(["owned.txt"])
        self.stage("owned.txt", "changed\n")
        with self.assertRaisesRegex(service.Refused, "private reference"):
            export(["owned.txt"], message + "\n\nRead " + "_local" + "/case.md")
        with self.assertRaisesRegex(service.Refused, "concrete action"):
            export(["owned.txt"], "fix(git): make changes")
        self.stage(".env.local", "A=b\n")
        with self.assertRaisesRegex(service.Refused, "private or invalid path"):
            export(["owned.txt", ".env.local"])
        self.git("reset", "-q", "--", ".env.local")
        self.stage(".gitignore", "*.lock\n")
        self.stage("data.lock", "")
        with self.assertRaisesRegex(service.Refused, "ignore rule.*data.lock"):
            export(["owned.txt", ".gitignore", "data.lock"])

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
        proof = "1" * 64
        body = "docs(git): document fixture\n\nArtifact: " + proof
        for text, reason in (("chore(git): record the redaction of " + "_local" + "/evidence.txt", "private reference"), (body, "unclassified")):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(service.Refused, reason):
                    service.validate_message(text, root=self.root)
                review, found = service.review_index(self.root, allowed=[], allow_empty=True), []
                revision = service.commit_staged(self.root, review, text, warn=found.extend)
                self.assertTrue([row for row in found if reason in row["reason"]], found)
                self.assertEqual(self.git("log", "-1", "--format=%B", revision), text)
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

    def ignored_files(self):
        """A repository with rules, one new ignored file on the disk and one ignored file that HEAD holds."""
        self.stage(".gitignore", "coverage/\n*.lock\n!/uv.lock\n")
        self.stage("old.lock", "1\n")
        self.git("commit", "-qm", "chore: add rules")
        self.write("part/coverage/a b.json", "{}\n")

    def test_the_commit_functions_leave_a_new_ignored_file_out(self):
        self.ignored_files()
        name = "part/coverage/a b.json"
        warning = f"WARNING {name}: left out of the commit. .gitignore names it. The file is still on the disk."
        self.write("owned.txt", "first\n")
        self.write("uv.lock", "version = 1\n")
        self.write("old.lock", "2\n")
        found = []
        service.commit_paths(self.root, ["owned.txt", name, "uv.lock", "old.lock"], "fix(git): change the text", warn=found.extend)
        self.assertEqual([service.warning_text(row) for row in found], [
            warning, "WARNING old.lock: .gitignore names it, and Git already holds it. The file stays in the commit."])
        self.assertEqual(self.names(), [".gitignore", "old.lock", "owned.txt", "sibling.txt", "uv.lock"])
        self.assertEqual(self.git("show", "HEAD:old.lock"), "2")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.stage("owned.txt", "second\n")
        self.git("add", "-f", name)
        review, found = service.review_index(self.root, allowed=["owned.txt", name]), []
        service.commit_staged(self.root, review, "fix(git): change the text again", warn=found.extend)
        self.assertEqual([service.warning_text(row) for row in found], [warning])
        self.assertEqual(self.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"), "owned.txt")
        self.assertEqual((self.root / name).read_text(), "{}\n")

    def test_only_ignored_files_make_no_commit(self):
        self.ignored_files()
        head, name = self.git("rev-parse", "HEAD"), "part/coverage/a b.json"
        with self.assertRaisesRegex(service.Refused, "no commit: .gitignore names each file.*a b.json"):
            service.commit_paths(self.root, [name], "fix(git): change the text", warn=list)
        self.git("add", "-f", name)
        review = service.review_index(self.root, allowed=[name])
        with self.assertRaisesRegex(service.Refused, "no commit: .gitignore names each file"):
            service.commit_staged(self.root, review, "fix(git): change the text", warn=list)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertTrue((self.root / name).is_file())

    def test_the_removal_of_an_ignored_file_passes(self):
        self.ignored_files()
        self.git("rm", "-q", "old.lock")
        found = []
        service.commit_staged(self.root, service.review_index(self.root, allowed=["old.lock"]), "fix(git): remove the lock file", warn=found.extend)
        self.assertEqual((found, "old.lock" in self.names()), ([], False))

    def test_a_private_file_or_line_stays_in_the_commit_with_a_warning(self):
        private = "_local" + "/private.md"
        self.stage(".env", "BENCH_DIR=benchmarks\n")
        self.stage("part/.env", "A=b\n")
        self.stage("owned.txt", f"++ see {private}\nplain\nsee {private}\n")
        found = []
        names = [".env", "owned.txt", "part/.env"]
        service.commit_staged(self.root, service.review_index(self.root, allowed=names), "fix(git): add the settings", warn=found.extend)
        self.assertEqual([(row["file"], row.get("lines")) for row in found], [(".env", None), ("part/.env", None), ("owned.txt", [1, 3])])
        self.assertNotIn(private, str(found))
        self.assertEqual(self.names(), [".env", "owned.txt", "part/.env", "sibling.txt"])
        self.write(".env", "BENCH_DIR=other\n")
        found.clear()
        service.commit_paths(self.root, [".env"], "fix(git): change the settings", warn=found.extend)
        self.assertEqual(found, [])

    def test_a_staged_edit_of_another_agent_stops_a_commit_of_the_same_file(self):
        self.stage("owned.txt", "staged by another agent\n")
        index = self.git("ls-files", "--stage")
        with self.assertRaisesRegex(service.Refused, "already have staged edits"):
            service.commit_paths(self.root, ["owned.txt"], "fix(git): change the text")
        self.assertEqual(self.git("ls-files", "--stage"), index)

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

    def install(self):
        self.assertEqual(service.install_commit_hook(self.root), dict(status="INSTALLED", warnings=[]))

    def test_protected_readme_in_normal_git_needs_a_local_terminal(self):
        self._readme_owner_baseline("Human introduction\n")
        self.install()
        self.stage("README.md", "An owner edit awaiting a terminal confirmation\n")
        base = self.git("rev-parse", "HEAD")
        index = self.git("ls-files", "--stage")
        self.assertIn("needs an interactive local terminal", self.commit("-m", "docs(readme): revise the introduction", code=1))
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
            with self.assertRaisesRegex(service.HookStop, "changed during the confirmation"):
                service.check_hook(self.root, message)
        self.assertEqual(self.git("diff", "--cached", "--name-only").splitlines(), ["README.md", "sibling.txt"])

    def test_the_hook_leaves_an_ignored_file_out_in_each_form_of_a_commit(self):
        self.ignored_files()
        self.install()
        self.assertEqual(service.install_commit_hook(self.root)["status"], "UNCHANGED")
        name, message = "x.lock", ("-m", "fix(git): change the text")
        warning = f"WARNING {name}: left out of the commit. .gitignore names it. The file is still on the disk"
        self.write(name, "x\n")
        forms = {"staged": (message, ""), "all": (("-a", *message), ""), "files": ((*message, "--", "owned.txt", name), name),
                 "amend": (("--amend", *message), "")}
        for number, (form, (options, staged)) in enumerate(forms.items()):
            with self.subTest(form=form):
                self.stage("owned.txt", f"{number}\n")
                self.git("add", "-f", name)
                self.assertEqual(self.commit(*options), warning + (" and in the index.\n" if staged else ".\n"))
                self.assertEqual(self.git("show", "HEAD:owned.txt"), str(number))
                self.assertNotIn(name, self.names())
                self.assertEqual(self.git("diff", "--cached", "--name-only"), staged)
                self.git("reset", "-q")
        tree = self.root / "linked"
        self.git("worktree", "add", "-q", str(tree))
        (tree / name).write_text("y\n")
        (tree / "owned.txt").write_text("linked\n")
        self.git("-C", str(tree), "add", "-f", name, "owned.txt")
        self.assertEqual(self.commit(*message, folder=tree), warning + ".\n")
        self.assertNotIn(name, self.names("linked"))
        self.assertEqual((tree / name).read_text(), "y\n")

    def test_the_hook_makes_no_empty_commit_for_ignored_files(self):
        self.ignored_files()
        self.install()
        head = self.git("rev-parse", "HEAD")
        self.stage("x.lock", "x\n")
        self.assertIn("NO COMMIT. .gitignore names each staged file", self.commit("-m", "fix(git): change the text", code=1))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain", "--", "x.lock")), (head, ""))
        self.git("add", "-f", "x.lock")
        self.commit("--amend", "-m", "chore: add the rules")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "chore: add the rules")
        self.stage("old.lock", "2\n")
        self.assertIn("The file stays in the commit", self.commit("-m", "fix(git): change the lock file"))
        self.assertEqual(self.git("show", "HEAD:old.lock"), "2")

    def test_the_hook_names_a_staged_content_that_the_disk_does_not_hold(self):
        self.ignored_files()
        self.install()
        self.stage("x.lock", "staged\n")
        self.write("x.lock", "disk\n")
        self.stage("owned.txt", "next\n")
        text = self.commit("-m", "fix(git): change the text")
        self.assertEqual(self.git("cat-file", "-p", text.partition("cat-file -p ")[2].split()[0]), "staged")
        self.assertEqual((self.root / "x.lock").read_text(), "disk\n")

    def test_the_hook_works_for_the_first_commit_and_keeps_a_file_of_a_merged_branch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            subprocess.run(["git", "init", "-q", folder], check=True)
            service.install_commit_hook(root)
            (root / ".gitignore").write_text("*.lock\n")
            (root / "a.lock").write_text("a\n")
            subprocess.run(["git", "-C", folder, "add", "-f", "."], check=True)
            with patch.dict("os.environ", GIT_AUTHOR_NAME="F", GIT_AUTHOR_EMAIL="f@example.test", GIT_COMMITTER_NAME="F",
                            GIT_COMMITTER_EMAIL="f@example.test"):
                self.assertIn("a.lock: left out", self.commit("-m", "feat: add the rules", folder=root))
        self.ignored_files()
        main = self.git("branch", "--show-current")
        self.git("checkout", "-q", "-b", "other")
        self.stage("owned.txt", "other\n")
        self.stage("other.lock", "other\n")
        self.git("commit", "-qm", "fix: change the other branch")
        self.git("checkout", "-q", main)
        self.stage("owned.txt", "main\n")
        self.git("commit", "-qm", "fix: change the main branch")
        self.install()
        subprocess.run(["git", "-C", str(self.root), "merge", "-q", "other"], capture_output=True)
        self.stage("owned.txt", "both\n")
        self.commit("--no-edit")
        self.assertIn("other.lock", self.names())

    def test_the_hook_warns_about_a_message_and_a_line_and_the_commit_goes_on(self):
        self.install()
        private = "_local" + "/case.md"
        for number, (message, reason) in enumerate((
                ("fix(git): describe scoped hook validation\n\nRead " + private, "private reference"),
                ("fix(git): describe scoped hook validation\n\nCo-authored-by: ChatGPT <fixture@example.test>", "authorship"),
                ("Merge branch trial", "conventional commit format"))):
            with self.subTest(message=message):
                self.stage("owned.txt", f"{number}\nRead {private}\n")
                text = self.commit("-m", message)
                self.assertRegex(text, "WARNING commit message: .*" + reason)
                self.assertEqual("WARNING owned.txt:2: " in text, number == 0)     # A later commit adds only line 1.
                self.assertNotIn(private, text)
                self.assertEqual(self.git("log", "-1", "--format=%B"), message)

    def test_a_fault_of_the_hook_stops_no_commit(self):
        self.ignored_files()
        self.install()
        for name in service.HOOKS:
            hook = self.root / ".git/hooks" / name
            hook.write_text(hook.read_text().replace("commit_service.py", "absent.py"))
        self.stage("owned.txt", "next\n")
        # Python starts before the commit only for a new ignored file or a README edit. A second writer has less time to interfere.
        text = self.commit("-m", "fix(git): change the text")
        self.assertEqual([line.split()[1] for line in text.splitlines() if line.startswith("WARNING")], ["post-commit"])
        self.stage("x.lock", "x\n")
        self.stage("README.md", "text\n")
        text = self.commit("-m", "fix(git): change the text again")
        self.assertEqual([line.split()[1] for line in text.splitlines() if line.startswith("WARNING")], list(service.HOOKS))
        self.assertEqual(self.git("show", "HEAD:owned.txt"), "next")
        with patch.object(service, "git", side_effect=OSError("no program git")), patch("sys.stderr") as shown:
            service._run_hook(service.check_staged_hook)
        self.assertIn("The commit goes on", str(shown.write.call_args_list))

    def test_the_hook_takes_out_thousands_of_files_and_a_file_beside_a_path_below_a_link(self):
        self.ignored_files()
        self.install()
        self.write("folder/x.txt", "x\n")
        self.git("add", "folder/x.txt")
        (self.root / "folder").rename(self.root / "moved")
        (self.root / "folder").symlink_to("moved")
        blob = self.git("rev-parse", "HEAD:owned.txt")
        # 3,000 names of 800 characters do not fit into the arguments of a command.
        rows = "".join(f"100644 {blob}\t{('d' * 199 + '/') * 4}{number}.lock\n" for number in range(3000))
        subprocess.run(["git", "-C", str(self.root), "update-index", "--add", "--index-info"], input=rows, text=True, check=True)
        text = self.commit("-m", "feat(git): add one file here")
        self.assertEqual(text.count("left out of the commit"), 3000)
        self.assertNotIn("fault", text)
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD"), "folder/x.txt")

    def test_a_merge_brings_a_readme_text_of_the_other_branch_without_a_question(self):
        self._readme_owner_baseline("Human introduction\n")
        main = self.git("branch", "--show-current")
        self.git("checkout", "-q", "-b", "other")
        self.stage("README.md", "Text of the owner\n")
        self.git("commit", "-qm", "docs(readme): revise the introduction")
        self.git("checkout", "-q", main)
        self.stage("owned.txt", "main\n")
        self.git("commit", "-qm", "fix: change the main branch")
        self.install()
        head = self.git("rev-parse", "HEAD")
        for options in ((), ("--no-commit",)):
            with self.subTest(options=options):
                self.git("reset", "-q", "--hard", head)
                subprocess.run(["git", "-C", str(self.root), "merge", "-q", "--no-edit", *options, "other"], capture_output=True, start_new_session=True)
                if options:
                    self.stage("README.md", "Text of an agent\n")
                    self.assertIn("README.md is in this commit", self.commit("--no-edit", code=1))
                    self.stage("README.md", "Text of the owner\n")
                    self.commit("--no-edit")
                self.assertEqual(self.git("show", "HEAD:README.md"), "Text of the owner")
                self.assertEqual(len(self.git("log", "-1", "--format=%P").split()), 2)

    def test_a_commit_of_another_writer_restarts_commit_paths(self):
        self.write("owned.txt", "own\n")
        self.write("sibling.txt", "sibling\n")
        original, calls = service.review_index, []
        def move_head(*args, **options):
            calls.append(1)
            if len(calls) == 1:         # Another writer commits after the read of HEAD.
                self.git("commit", "-qm", "fix(git): change the sibling", "--", "sibling.txt")
            return original(*args, **options)
        found = []
        with patch.object(service, "review_index", side_effect=move_head):
            head = service.commit_paths(self.root, ["owned.txt"], "fix(git): change the text\n\nRead _local" + "/x.md", warn=found.extend)
        self.assertEqual(self.git("log", "--format=%s", "-2", head).splitlines(), ["fix(git): change the text", "fix(git): change the sibling"])
        self.assertEqual(self.git("show", "--format=", "--name-only", head), "owned.txt")
        self.assertEqual((len(found), self.git("status", "--porcelain")), (1, ""))
        # Another writer commits directly after this commit: the reply names the own commit.
        self.write("owned.txt", "next\n")
        self.write("sibling.txt", "next\n")
        run = service.git
        def then_commit(root, *args, **options):
            result = run(root, *args, **options)
            if "--cleanup=verbatim" in args:
                self.git("commit", "-qm", "fix(git): change the sibling again", "--", "sibling.txt")
            return result
        with patch.object(service, "git", side_effect=then_commit):
            head = service.commit_paths(self.root, ["owned.txt"], "fix(git): change the text again")
        self.assertEqual(self.git("log", "-1", "--format=%s", head), "fix(git): change the text again")
        self.assertEqual(self.git("rev-parse", "HEAD^"), head)

    def test_a_locked_index_keeps_the_file_with_a_warning(self):
        self.ignored_files()
        self.stage("x.lock", "x\n")
        lock = self.write(".git/index.lock", "")
        with patch.object(service.time, "sleep"):
            rows, warnings, _ = service.take_out_ignored(self.root, "HEAD")
        lock.unlink()
        self.assertEqual(rows, [("A", "x.lock")])
        self.assertIn("Git could not take it out of the index", warnings[0]["reason"])

    def test_the_installer_keeps_and_runs_a_hook_of_the_project(self):
        self.ignored_files()
        for name in ("pre-commit", "commit-msg"):
            self.write(".git/hooks/" + name, f'#!/bin/sh\necho "project {name} $#" >&2\n[ ! -e stop ]\n').chmod(0o755)
        original = (self.root / ".git/hooks/pre-commit").read_bytes()
        self.install()
        self.assertEqual((self.root / ".git/hooks/pre-commit.project").read_bytes(), original)
        self.stage("owned.txt", "next\n")
        self.stage("x.lock", "x\n")
        text = self.commit("-m", "fix(git): change the text")
        self.assertEqual([line.partition(":")[0] for line in text.splitlines()], ["project pre-commit 0", "WARNING x.lock", "project commit-msg 1"])
        self.write("stop", "")
        self.stage("owned.txt", "stopped by the project\n")
        self.commit("-m", "fix(git): change the text", code=1)
        with self.assertRaises(service.Refused):
            service.commit_staged(self.root, service.review_index(self.root, allowed=["owned.txt"]), "fix(git): change the text")
        self.assertEqual(service.remove_commit_hook(self.root)["status"], "REMOVED")
        self.assertEqual((self.root / ".git/hooks/pre-commit").read_bytes(), original)
        self.assertFalse((self.root / ".git/hooks/pre-commit.project").exists())

    def test_the_installer_changes_nothing_when_it_cannot_combine_the_hooks(self):
        self.install()
        hooks = self.root / ".git/hooks"
        (hooks / "commit-msg").write_text("#!/bin/sh\nexit 0\n")
        (hooks / "commit-msg.project").write_text("#!/bin/sh\nexit 1\n")
        (hooks / "pre-commit").unlink()
        before = {path.name: path.read_bytes() for path in hooks.iterdir()}
        reply = service.install_commit_hook(self.root)
        self.assertEqual(reply["status"], "NOT_INSTALLED")
        self.assertIn("commit-msg.project both exist", reply["warnings"][0])
        self.assertEqual({path.name: path.read_bytes() for path in hooks.iterdir()}, before)

    def test_hook_install_leaves_a_custom_directory_unchanged(self):
        alternate = self.write("fixture-hooks/commit-msg", "#!/bin/sh\nexit 0\n")
        alternate.chmod(0o700)
        self.git("config", "--local", "core.hooksPath", "fixture-hooks")
        reply = service.install_commit_hook(self.root)
        self.assertEqual(reply["status"], "NOT_INSTALLED")
        self.assertIn("core.hooksPath names another hook folder", reply["warnings"][0])
        self.assertEqual(alternate.read_text(), "#!/bin/sh\nexit 0\n")
        self.assertEqual(self.git("config", "--local", "core.hooksPath"), "fixture-hooks")

    def test_shared_service_with_a_managed_hook_retains_explicit_public_artifact_pin(self):
        self.install()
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
