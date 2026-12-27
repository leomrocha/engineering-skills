"""Verify the shared Git service against disposable repositories."""

import ast
from pathlib import Path
import subprocess
import tempfile
import unittest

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
        revision = service.commit_staged(self.root, candidate, "chore(git): checkpoint fixture")
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)
        self.assertEqual(self.git("diff-tree", "--no-commit-id", "--name-only", "-r", revision), "")
        self.assertEqual(self.git("log", "-1", "--format=%an|%ae"), "Leo Rocha (@leomrocha)|")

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

    def test_private_candidate_preserves_index(self):
        self.stage("owned.txt", "++ see " + "_local" + "/private.md\n")
        before = self.git("ls-files", "--stage")
        with self.assertRaisesRegex(service.Refused, "private reference"):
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

    def test_void_candidate_retry_creates_one_commit(self):
        review = service.review_index(self.root, allowed=[], allow_empty=True)
        revision = service.commit_staged(self.root, review, "chore(git): checkpoint fixture")
        with self.assertRaisesRegex(service.Refused, "changed since review"):
            service.commit_staged(self.root, review, "chore(git): checkpoint fixture")
        self.assertEqual(self.git("rev-parse", "HEAD"), revision)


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
