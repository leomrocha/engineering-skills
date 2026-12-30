"""Verify the shared Git service against disposable repositories."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import commit_service as service


class Fixture:
    def setUp(self):
        # The variables of the client that runs these tests mark no writer of a fixture.
        without = patch.dict("os.environ")
        without.start()
        self.addCleanup(without.stop)
        for name in service.AGENT_SIGNS:
            service.os.environ.pop(name, None)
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

    def ignored_files(self):
        """A repository with rules, one new ignored file on the disk and one ignored file that HEAD holds."""
        self.stage(".gitignore", "coverage/\n*.lock\n!/uv.lock\n")
        self.stage("old.lock", "1\n")
        self.git("commit", "-qm", "chore: add rules")
        self.write("part/coverage/a b.json", "{}\n")

    def install(self):
        self.assertEqual(service.install_commit_hook(self.root), dict(status="INSTALLED", warnings=[]))


class CommitServiceTest(Fixture, unittest.TestCase):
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
        # Python starts before the commit only for a new ignored file or a file with marks. A second writer has less time to interfere.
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

class HumanMarksTest(Fixture, unittest.TestCase):
    """The part HUMAN between the marks, the part SHARED around it, and the lines about them in the message."""

    block = "<!-- BEGIN HUMAN-ONLY -->\nText of a person\n<!-- END HUMAN-ONLY -->\n"
    text = block + "# Title\n\nGuidance\n"

    def setUp(self):
        super().setUp()
        self.stage("README.md", self.text)
        self.stage("notes.txt", "Notes\n" + self.block + "End\n")
        self.git("commit", "-qm", "docs(readme): add the texts")

    def agent(self, name="AI_AGENT"):
        return patch.dict("os.environ", {name: "1"})

    def lines(self, revision="HEAD"):
        """The lines about the parts in the message of a commit."""
        text = self.git("log", "-1", "--format=%B", revision)
        return [line for line in text.splitlines() if " MODIFIED: " in line or " LEFT OUT: " in line]

    def human(self, text="Next text"):
        return self.text.replace("Text of a person", text)

    def shared(self, text="Next guidance"):
        return self.text.replace("Guidance", text)

    def test_the_message_names_the_parts_that_a_person_and_an_agent_change(self):
        self.install()
        both = self.human().replace("Guidance", "Both")
        for text, line in ((self.human(), "HUMAN"), (self.text.replace("Text of a person", "Next text").replace("Guidance", "More"), "SHARED"),
                           (both.replace("Next text", "Third text"), "HUMAN, SHARED")):
            with self.subTest(line=line):
                self.stage("README.md", text)
                self.assertEqual(self.commit("-m", "docs(readme): change the text"), "")
                self.assertEqual(self.git("log", "-1", "--format=%B"), f"docs(readme): change the text\n\nREADME.md MODIFIED: {line}")
        self.assertEqual(len(self.git("log", "--format=%h", "--grep=MODIFIED: HUMAN").splitlines()), 2)
        self.stage("README.md", both.replace("Next text", "Third text").replace("Both", "Text of an agent"))
        with self.agent():
            self.assertIn("WARNING README.md: an agent changed the part SHARED", self.commit("-m", "docs(readme): change the text"))
        self.assertEqual(self.lines(), ["README.md MODIFIED: SHARED, by an agent"])

    def test_each_client_sign_marks_an_agent(self):
        self.assertFalse(service.by_agent())
        for name in service.AGENT_SIGNS:
            with self.subTest(name=name), self.agent(name):
                self.assertTrue(service.by_agent())
        with patch.dict("os.environ", AI_AGENT=""):
            self.assertFalse(service.by_agent())
        with service.as_agent():
            self.assertTrue(service.by_agent())
            self.assertFalse(set(service.AGENT_SIGNS) & set(service.os.environ))
        self.assertFalse(service.by_agent())

    def test_only_the_lines_about_the_parts_leave_a_message_the_same(self):
        issued = "fix(git): change the text\n\nBody"
        line = "\n\nREADME.md MODIFIED: SHARED, by an agent"
        for written, same in ((issued, True), (issued + line, True), (issued + "\n\nChecked-by: A" + line, False),
                              (issued + "\n\nREADME.md MODIFIED: all", False), (issued.replace("Body", "Text") + line, False)):
            with self.subTest(written=written):
                self.assertEqual(service.same_message(written, issued), same)

    def test_an_agent_change_of_the_human_part_stays_out_in_each_form_of_a_commit(self):
        self.install()
        message = ("-m", "docs(readme): change the text")
        for number, (form, options) in enumerate({"staged": message, "all": ("-a", *message), "files": (*message, "--", "owned.txt", "README.md"),
                                                  "amend": ("--amend", *message)}.items()):
            with self.subTest(form=form), self.agent():
                self.stage("owned.txt", f"{number}\n")
                self.stage("README.md", self.human(f"Agent {number}"))
                text = self.commit(*options)
                self.assertIn("WARNING README.md: left out of the commit.", text)
                self.assertIn("The change of the agent is still on the disk.", text)
                self.assertEqual(self.git("show", "HEAD:owned.txt"), str(number))
                self.assertEqual(self.git("show", "HEAD:README.md"), self.text.strip())
                self.assertEqual((self.root / "README.md").read_text(), self.human(f"Agent {number}"))
                self.assertEqual(self.lines(), ["README.md LEFT OUT: HUMAN, by an agent"])
                self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
                self.git("reset", "-q", "--hard")
        self.assertEqual([path.name for path in (self.root / ".git").glob("engineering-skills-left-out*")], [])

    def test_a_commit_of_an_agent_with_only_the_human_part_makes_no_commit(self):
        self.install()
        head = self.git("rev-parse", "HEAD")
        self.stage("README.md", self.human("Staged"))
        self.write("README.md", self.human("Disk"))
        with self.agent():
            text = self.commit("-m", "docs(readme): change the text", code=1)
        self.assertRegex(text, "NO COMMIT. An agent changed the part HUMAN of README.md, so no file is left for the commit.")
        self.assertIn("Staged", self.git("cat-file", "-p", text.partition("cat-file -p ")[2].split()[0]))
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual((self.root / "README.md").read_text(), self.human("Disk"))
        self.ignored_files()
        self.stage("README.md", self.human())
        self.stage("x.lock", "x\n")
        with self.agent():
            self.assertRegex(self.commit("-m", "docs: change", code=1), r"NO COMMIT. .gitignore names x.lock, and an agent changed the part HUMAN of README.md")

    def test_each_file_with_marks_gets_the_rule_and_a_file_without_them_does_not(self):
        self.install()
        with self.agent():
            self.stage("notes.txt", "Notes\n" + self.block.replace("person", "machine") + "End\n")
            self.stage("owned.txt", "The mark <!-- BEGIN HUMAN-ONLY --> inside a sentence\n")
            self.assertIn("notes.txt: left out", self.commit("-m", "docs: change the notes"))
            self.assertEqual(self.lines(), ["notes.txt LEFT OUT: HUMAN, by an agent"])
            self.git("reset", "-q", "--hard")
            self.stage("owned.txt", "First\n" + self.block)
            self.commit("-m", "docs: add a block to a file without marks")
            self.assertEqual(self.lines(), ["owned.txt MODIFIED: SHARED, by an agent"])
            self.stage("owned.txt", "First\n" + self.block + "\n" + self.block.replace("person", "team"))
            self.commit("-m", "docs: add a second block")
            self.assertEqual(self.lines(), ["owned.txt MODIFIED: SHARED, by an agent"])
            self.git("mv", "notes.txt", "moved.txt")
            self.assertIn("notes.txt: left out", self.commit("-m", "docs: move the notes"))
            self.assertIn("notes.txt", self.names())
        self.git("rm", "-qf", "notes.txt")
        self.commit("-m", "docs: remove the notes")
        self.assertEqual(self.lines(), ["notes.txt MODIFIED: HUMAN, SHARED"])
        self.stage("sibling.txt", "next\n")
        self.commit("-m", "docs: change the sibling")
        self.assertEqual(self.lines(), [])

    def test_an_agent_can_not_remove_or_move_a_mark(self):
        self.install()
        begin, end = service.MARKS
        rest = self.text.removeprefix(self.block)
        for reason, text in {"no begin": self.text.replace(begin + "\n", ""), "no marks": self.text.replace(begin + "\n", "").replace(end + "\n", ""),
                             "end below": self.text.replace(end + "\n", "") + end + "\n", "block below": rest + self.block,
                             "block below with a change": rest.replace("Guidance", "More") + self.block,
                             "other form": self.text.replace(begin, begin.lower()), "removed": rest,
                             "line ends": self.text.replace("\n", "\r\n")}.items():
            with self.subTest(reason=reason), self.agent():
                (self.root / "README.md").write_bytes(text.encode())
                self.git("add", "README.md")
                self.assertIn("README.md: left out", self.commit("-m", "docs(readme): change the text", code=1))
        self.git("reset", "-q", "--hard")
        with self.agent():
            for text in (self.text + "\n## More\n", "Line above\n" + self.text + "\n## More\n", self.text.removesuffix("\n")):
                with self.subTest(text=text):
                    self.stage("README.md", text)
                    self.commit("-m", "docs(readme): add guidance")
                    self.assertEqual(self.lines(), ["README.md MODIFIED: SHARED, by an agent"])

    def test_a_broken_pair_of_marks_gives_a_warning_and_stops_nothing(self):
        self.install()
        end = service.MARKS[1] + "\n"
        broken = self.text.replace(end, "")
        self.stage("README.md", broken)
        self.assertRegex(self.commit("-m", "docs(readme): remove a mark"), "WARNING README.md:1: .*no pair")
        self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN"])
        # The pair before the broken version gives the place of the part HUMAN.
        with self.agent():
            self.stage("README.md", broken.replace("Guidance", "More"))
            self.assertRegex(self.commit("-m", "docs(readme): change guidance"), "README.md:1: .*no pair")
            self.assertEqual(self.lines(), ["README.md MODIFIED: SHARED, by an agent"])
            self.stage("README.md", broken.replace("a person", "an agent"))
            self.assertRegex(self.commit("-m", "docs(readme): change the text", code=1), "README.md: left out")
            self.stage("owned.txt", "Text\n" + end)
            self.assertRegex(self.commit("-m", "docs: add half a pair"), "WARNING owned.txt:2: ")
            self.assertEqual(self.lines(), ["owned.txt MODIFIED: SHARED, by an agent"])

    def test_an_amended_commit_and_a_repeated_hook_hold_each_line_once(self):
        self.install()
        self.stage("README.md", self.human())
        self.commit("-m", "docs(readme): change the text")
        self.commit("--amend", "--no-edit")
        self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN"])
        self.commit("--amend", "-m", "docs(readme): another message with --amend here")
        self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN"])
        self.stage("README.md", self.human().replace("Guidance", "More"))
        self.git("config", "alias.again", "commit --amend --no-edit")
        self.assertEqual(subprocess.run(["git", "-C", str(self.root), "again", "-q"], capture_output=True).returncode, 0)
        self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN, SHARED"])
        self.stage("README.md", self.human().replace("Guidance", "Text of an agent"))
        with self.agent():
            self.commit("--amend", "--no-edit")
        self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN", "README.md MODIFIED: SHARED, by an agent"])
        self.stage("README.md", self.text)
        self.commit("--amend", "--no-edit", "--allow-empty")
        self.assertEqual(self.lines(), [])
        self.stage("README.md", self.human())
        message = self.write("message.txt", "docs(readme): change the text with --amend\n")
        for _ in range(2):
            service.check_hook(self.root, message)
            self.assertEqual(message.read_text(), "docs(readme): change the text with --amend\n\nREADME.md MODIFIED: HUMAN\n")

    def test_a_change_of_another_commit_is_no_change_of_the_agent(self):
        main = self.git("branch", "--show-current")
        self.git("checkout", "-q", "-b", "other")
        self.stage("README.md", self.human())
        self.stage("owned.txt", "other\n")
        self.git("commit", "-qm", "docs(readme): change the text\n\nREADME.md MODIFIED: HUMAN")
        self.git("checkout", "-q", main)
        self.stage("README.md", self.shared())
        self.stage("owned.txt", "main\n")
        self.git("commit", "-qm", "docs: change the main branch")
        self.install()
        head, joined = self.git("rev-parse", "HEAD"), self.shared().replace("Text of a person", "Next text")
        for command in (("merge", "-q", "other"), ("cherry-pick", "other")):
            # The commit holds the text of the merge, also when the agent writes its own text or drops the text of the other branch.
            for own in (joined, joined.replace("Next text", "Text of an agent"), self.shared()):
                with self.subTest(command=command, own=own), self.agent():
                    self.git("reset", "-q", "--hard", head)
                    subprocess.run(["git", "-C", str(self.root), *command], capture_output=True)
                    self.stage("owned.txt", "both\n")
                    self.stage("README.md", own)
                    text = self.commit("--no-edit")
                    self.assertEqual(self.git("show", "HEAD:README.md"), joined.strip())
                    self.assertEqual("The commit holds the text that Git gives for the merge" in text, own != joined)
                    self.assertEqual(self.lines(), ["README.md MODIFIED: HUMAN", *(["README.md LEFT OUT: HUMAN, by an agent"] if own != joined else [])])
                    self.assertEqual((self.root / "README.md").read_text(), own)
        with self.agent():      # A merge without a stop.
            self.git("reset", "-q", "--hard", head)
            self.stage("owned.txt", "original\n")
            self.git("commit", "-qm", "docs: take the text back")
            self.git("merge", "-q", "--no-edit", "other")
            self.assertEqual((self.git("show", "HEAD:README.md"), self.lines()), (joined.strip(), ["README.md MODIFIED: HUMAN"]))

    def branch(self, name, files, start="HEAD"):
        """Commit the files on a new branch and return to the present branch."""
        main = self.git("branch", "--show-current")
        self.git("checkout", "-q", "-b", name, start)
        for file, text in files.items():
            self.stage(file, text)
        self.git("commit", "-qm", f"docs: change the branch {name}")
        self.git("checkout", "-q", main)

    def merge(self, name="other"):
        subprocess.run(["git", "-C", str(self.root), "merge", "-q", "--no-commit", name], capture_output=True)

    def test_a_merge_warns_when_the_change_of_the_other_branch_is_absent(self):
        self.branch("other", {"README.md": self.human("Other text")})
        self.stage("README.md", self.human("Main text"))
        self.git("commit", "-qm", "docs: change the main branch")
        self.install()
        other = self.git("rev-parse", "--short=12", "other")
        for name, held, warning in (("Other text", "Other text", ""), ("Main text", "Main text", f"the change of the part HUMAN in commit {other} is absent"),
                                    ("Agent text", "Main text", f"The change of this file in commit {other} is absent")):
            with self.subTest(name=name), self.agent():
                self.merge()
                self.stage("README.md", self.human(name))
                text = self.commit("--no-edit")
                self.assertIn(warning, text)
                self.assertEqual(" is absent" in text, bool(warning))
                self.assertEqual(self.git("show", "HEAD:README.md"), self.human(held).strip())
                self.git("reset", "-q", "--hard", "HEAD^")

    def test_an_agent_can_not_change_the_marked_text_that_a_merge_brings(self):
        text = "First\n" + self.block
        self.branch("other", {"new.md": text, "owned.txt": "original\n" + self.block})
        self.stage("sibling.txt", "main\n")
        self.git("commit", "-qm", "docs: change the main branch")
        self.install()
        with self.agent():
            self.merge()
            for name in ("new.md", "owned.txt"):
                self.stage(name, (self.root / name).read_text().replace("person", "machine"))
            self.commit("--no-edit")
        self.assertEqual(self.git("show", "HEAD:new.md"), text.strip())
        self.assertEqual(self.git("show", "HEAD:owned.txt"), ("original\n" + self.block).strip())
        self.assertEqual([line for line in self.lines() if "LEFT OUT" in line],
                         ["new.md LEFT OUT: HUMAN, by an agent", "owned.txt LEFT OUT: HUMAN, by an agent"])

    def test_an_agent_brings_no_text_of_another_branch_without_a_merge(self):
        self.branch("old", {"owned.txt": "old\n"})
        self.branch("other", {"README.md": self.human("Other text")})
        self.stage("README.md", self.human("Newer text"))
        self.git("commit", "-qm", "docs(readme): change the text")
        self.install()
        with self.agent():
            self.stage("README.md", self.git("show", "old:README.md") + "\n")
            self.assertIn("README.md: left out", self.commit("-m", "docs(readme): take the old text", code=1))
            self.git("reset", "-q", "--hard")
            self.git("checkout", "other", "--", "README.md")
            self.assertIn("README.md: left out", self.commit("-m", "docs(readme): take the other text", code=1))
        self.assertEqual(self.git("show", "HEAD:README.md"), self.human("Newer text").strip())

    def test_the_index_keeps_no_change_that_stays_out_and_no_newer_change_leaves_it(self):
        self.install()
        self.write("README.md", self.human("Agent text"))
        self.write("owned.txt", "next\n")
        with self.agent():
            self.commit("-m", "docs: change the text", "--", "README.md", "owned.txt")
        self.stage("sibling.txt", "person\n")
        self.commit("-m", "docs: change the sibling")
        self.assertEqual((self.git("show", "HEAD:README.md"), self.lines()), (self.text.strip(), []))
        # A person stages another text during the commit of the agent.
        hook = self.write(".git/hooks/post-commit.project", "#!/bin/sh\ncp other.txt README.md\nenv -u GIT_INDEX_FILE git add README.md\n")
        hook.chmod(0o755)
        self.write("other.txt", self.human("Text of the person"))
        self.write("owned.txt", "last\n")
        with self.agent():
            self.commit("-m", "docs: change the text", "--", "README.md", "owned.txt")
        self.assertEqual(self.git("show", ":README.md"), self.human("Text of the person").strip())

    def test_a_left_out_file_that_is_absent_in_the_commit_leaves_the_index(self):
        self.install()
        self.write("new.md", self.block)
        self.git("add", "new.md")
        service._restore(self.root, {"new.md": "HEAD"})
        self.assertEqual((self.git("diff", "--cached", "--name-only"), (self.root / "new.md").exists()), ("", True))

    def test_a_reused_message_keeps_no_line_about_a_file_outside_the_commit(self):
        self.install()
        self.stage("README.md", self.human())
        self.commit("-m", "docs(readme): change the text")
        self.stage("owned.txt", "next\n")
        self.commit("-C", "HEAD")
        self.assertEqual(self.git("log", "-1", "--format=%B"), "docs(readme): change the text")

    def test_the_words_and_the_blank_lines_of_the_writer_stay(self):
        line = "README.md MODIFIED: HUMAN"
        for text, first in (("docs: a\n\n\nBody\n\n\n    indented", "docs: a\n\n\nBody\n\n\n    indented\n\n" + line),
                            ("docs: a\n\nBody\n\nReviewed-by: A\n  B", "docs: a\n\nBody\n\n" + line + "\n\nReviewed-by: A\n  B")):
            with self.subTest(text=text):
                self.assertEqual(service.add_lines(text, [line]), first)
                self.assertEqual(service.add_lines(first, [line]), first)
                self.assertEqual(service.add_lines(first, []), text)

    def test_an_older_branch_without_marks_opens_no_way_to_the_human_part(self):
        main = self.git("branch", "--show-current")
        self.git("checkout", "-q", "-b", "older", "HEAD^")
        self.stage("owned.txt", "older\n")
        self.git("commit", "-qm", "docs: change the older branch")
        self.git("checkout", "-q", main)
        self.install()
        for text in (self.text.removeprefix(self.block), self.human("Text of an agent")):
            with self.subTest(text=text), self.agent():
                subprocess.run(["git", "-C", str(self.root), "merge", "-q", "--no-commit", "older"], capture_output=True)
                self.stage("README.md", text)
                self.assertIn("README.md: left out", self.commit("--no-edit"))
                self.assertEqual(self.git("show", "HEAD:README.md"), self.text.strip())
                self.git("reset", "-q", "--hard", "HEAD^")

    def test_the_line_keeps_the_comments_the_trailers_and_an_empty_message(self):
        self.install()
        def edit(script, *options, code=0, number=[0]):
            number[0] += 1
            self.stage("README.md", self.human(f"Text {number[0]}"))
            with patch.dict("os.environ", GIT_EDITOR=script):
                self.commit(*options, code=code)
            return self.git("log", "-1", "--format=%B")
        write = "sh -c 'printf \"docs: change the text\\n\\nBody\\n\" | cat - \"$1\" > new.txt; cp new.txt \"$1\"' sh"
        expected = "docs: change the text\n\nBody\n\nREADME.md MODIFIED: HUMAN"
        self.assertEqual(edit(write), expected)
        self.assertEqual(edit(write, "-v"), expected)
        self.assertEqual(edit("true", "-m", "docs: change the text\n\nBody\n\nReviewed-by: A <a@example.test>"),
                         expected + "\n\nReviewed-by: A <a@example.test>")
        head = self.git("rev-parse", "HEAD")
        edit("true", code=1)            # A person stops the commit with an empty message.
        self.write("template.txt", "docs: \n\n# Reason\n")
        edit("true", "-t", "template.txt", code=1)
        self.git("config", "commit.template", "template.txt")
        edit("true", code=1)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_a_fault_of_the_marks_check_stops_no_commit(self):
        self.stage("README.md", self.human())
        message = self.write("message.txt", "docs: change the text\n")
        for check, *args in ((service.check_staged_hook,), (service.check_hook, self.root, message)):
            with self.subTest(check=check), self.agent(), patch.object(service, "own_changes", side_effect=OSError("fault")), \
                    patch.object(service.Path, "cwd", return_value=self.root), patch("sys.stderr") as shown:
                service._run_hook(check, *args)
                self.assertIn("The commit goes on", str(shown.write.call_args_list))
        self.assertEqual(message.read_text(), "docs: change the text\n")

    def test_the_commit_functions_follow_the_same_rule(self):
        self.write("README.md", self.human())
        self.write("owned.txt", "first\n")
        found, body = [], "docs(readme): change the text"
        with self.agent():
            head = service.commit_paths(self.root, ["README.md", "owned.txt"], body, warn=found.extend)
            self.assertEqual(self.git("show", "--format=", "--name-only", head), "owned.txt")
            self.assertEqual(self.lines(head), ["README.md LEFT OUT: HUMAN, by an agent"])
            self.assertEqual(len([row for row in found if row["file"] == "README.md"]), 1)
            with self.assertRaisesRegex(service.Refused, "no commit: an agent changed the part HUMAN of README.md"):
                service.commit_paths(self.root, ["README.md"], body, warn=list)
            self.stage("README.md", self.human())
            self.stage("owned.txt", "second\n")
            done = subprocess.run([sys.executable, "-B", service.__file__, "review", "--repo", ".", "--path", "README.md", "--path", "owned.txt"],
                                  cwd=self.root.resolve(), capture_output=True, text=True)
            review = json.loads(done.stdout)
            self.assertIn("README.md", done.stderr)
            done = subprocess.run([sys.executable, "-B", service.__file__, "commit", "--repo", ".", "--path", "README.md", "--path", "owned.txt",
                                   "--expect-head", review["base"], "--expect-index", review["staged_digest"], "--message-file",
                                   str(self.write("message.txt", body))], cwd=self.root.resolve(), capture_output=True, text=True)
            head = json.loads(done.stdout)["commit"]
            self.assertEqual((self.git("show", "--format=", "--name-only", head), self.lines(head)), ("owned.txt", ["README.md LEFT OUT: HUMAN, by an agent"]))
            self.write("README.md", self.shared())
            head = service.commit_paths(self.root, ["README.md"], body, warn=list)
            self.assertEqual(self.lines(head), ["README.md MODIFIED: SHARED, by an agent"])
            self.stage("README.md", self.human())
            found = []
            export = service.commit_branch(self.root, base="HEAD", branch="export", allowed=["README.md"], message=body, env={}, warn=found.extend)
            self.assertEqual((found[0]["file"], self.git("show", export + ":README.md")), ("README.md", self.human().strip()))
        head = service.commit_staged(self.root, service.review_index(self.root, allowed=["README.md"]), body)
        self.assertEqual(self.lines(head), ["README.md MODIFIED: HUMAN, SHARED"])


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
