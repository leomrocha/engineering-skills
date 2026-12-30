"""Give shell commands to the command hook as a client does, and read its reply."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from harness import command_check, command_hook
from installers.native.build import build, command_filter

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "harness/command_rules.json").read_bytes())
LOG = "_local/project-log/active.jsonl"
BASE = "kb/engineering/engineering.sqlite3"


class CommandHookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project, self.state = self.base / "project", self.base / "state"
        for name in (BASE, BASE + "-wal", LOG, "kb/build.py", "kb/__pycache__/build.pyc", "_local/notes.md", "docs/a.md",
                     "_local/benchmarks/cache/x.sqlite3", "tmp/copy/" + BASE, "tmp/copy/.git/HEAD", ".git/HEAD"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        self.other = self.base / "other"
        (self.other / ".git").mkdir(parents=True)

    def run_hook(self, command, client="claude", program=ROOT / "harness/command_hook.py", raw=None, env=(), **fields):
        event = dict(session_id="s-1", cwd=str(self.project), permission_mode="default", hook_event_name="PreToolUse",
                     tool_name="Bash", tool_input=dict(command=command))
        event.update(fields)
        variables = {key: value for key, value in os.environ.items() if not key.startswith("CLAUDE")}
        variables.update(XDG_STATE_HOME=str(self.state), **dict(env))
        return subprocess.run([sys.executable, "-I", "-S", "-B", str(program), client, str(self.project)],
                              input=json.dumps(event) if raw is None else raw, text=True, capture_output=True,
                              env=variables, timeout=60)

    def reply(self, *args, **fields):
        done = self.run_hook(*args, **fields)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout) if done.stdout else None

    def decision(self, *args, **fields):
        reply = self.reply(*args, **fields)
        if reply is None:
            return None, ""
        output = reply["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PreToolUse")
        if "additionalContext" in output:
            self.assertNotIn("permissionDecision", output)
            return "warn", output["additionalContext"]
        return output["permissionDecision"], output["permissionDecisionReason"]

    def names(self, command, folder=None, inside=True):
        found = command_check.check(RULES, command, str(self.project), str(folder or self.project), inside)
        event = json.dumps(dict(tool_input=dict(command=command))).encode()
        first = (ROOT / "harness/command_rules.json").read_bytes().split(b"\n", 2)[1]
        if found:
            self.assertTrue(command_hook.needed(event, first), command)
        return [rule["name"] for rule, _ in found]

    def test_the_first_line_of_the_rules_file_holds_the_words_of_each_rule(self):
        self.assertEqual(RULES["words"], "|".join("&".join(",".join(group) for group in groups)
                                                  for rule in RULES["rules"] for groups in rule["words"]))

    def test_the_shell_filter_selects_the_same_events_as_the_program(self):
        *lines, _ = command_filter(ROOT).splitlines()
        first = (ROOT / "harness/command_rules.json").read_bytes().split(b"\n", 2)[1]
        options = [option for rule in RULES["rules"] for option in rule["words"]]
        commands = [" ".join(group[-1] for group in option) for option in options]
        commands += [" ".join(group[0] for group in reversed(option)) for option in options]
        commands += ["ls -la", "git status", "push", "rm docs/a.md", "x > y", "python3 -m unittest", "x\n" * 9000]
        for command in commands:
            event = json.dumps(dict(tool_input=dict(command=command)))
            expected = "1" if command_hook.needed(event.encode(), first) else ""
            for text in (event + "\n", event, json.dumps(json.loads(event), indent=1)):
                with self.subTest(command[:40]):
                    done = subprocess.run(["/bin/sh", "-c", "\n".join([*lines, 'printf "$found"'])], input=text, text=True,
                                          capture_output=True, timeout=60)
                    self.assertEqual((done.stdout, done.stderr), (expected, ""))
        self.assertTrue(all(command_hook.needed(json.dumps(command).encode(), first) for command in commands[:2 * len(options)]))

    def test_each_command_of_a_rule_matches(self):
        cases = {
            "push": ["git push", "cd a && git push origin x", "git -C /x push", "x; FOO=1 git push", "ls\ngit push",
                     "true || git push", "a=$(git push)", "# don't\ngit push", "cat <<E | x\nt\nE\ngit push",
                     "env git push", "timeout 5 git push", "if true; then git push; fi", "sleep 1 & git push",
                     "(git push)", "git --no-pager push", "git -c a=b push", "cd /tmp && git push", "git --git-dir .git push",
                     "echo $((1<<3))\ngit push", "x=$(cat <<E\nit's\nE)\ngit push", "cat <<-E\n\tt\n\tE\ngit push",
                     "git commit -m \"a $(cat <<'E-2'\nsay \"x\nE-2\n) b\"; git push", "echo \"$(echo \")\") x\"; git push"],
            "sudo": ["sudo ls", "a | sudo tee f", "/usr/bin/sudo ls", "ls | xargs -0 sudo rm"],
            "pip": ["pip install x", "python3 -m pip install x", ".venv/bin/pip install x", "pip3 uninstall x"],
            "add-all": ["git add -A", "git add .", "git add -u && x", "git add -A >/dev/null 2>&1", "git add -v -A",
                        "git commit -am x", "git commit -q -a -m x", "git commit --all -m x"],
            "discard": ["git reset --hard", "git reset -q --hard HEAD~1", "git checkout -- docs/a.md", "git checkout .",
                        "git checkout HEAD -- docs/a.md", "git restore docs/a.md", "git clean -f", "git clean -fd",
                        "git stash", "git stash push -q docs", "git stash pop"],
            "branch": ["git worktree add ../w", "git checkout -b x", "git switch -c x"],
            "skip-hooks": ["git revert HEAD", "git revert --no-edit a..b", "git cherry-pick x", "git cherry-pick --skip",
                           "git am x.patch", "git am --continue", "git rebase main", "git rebase -i HEAD~2",
                           "git rebase --continue", "git commit --no-verify -m x", "git commit -m x --no-verify",
                           "git commit -n -m x", "git commit -qnm x", "git merge --no-verify x",
                           "git -c core.hooksPath=/dev/null commit -m x", "git -C . -c core.hookspath=x merge y",
                           "cd docs && git revert HEAD", "git pull --rebase", "git pull -r", "git pull -q -r origin main",
                           "git pull -qr", "git pull origin main --rebase", "git pull --rebase=merges",
                           "git pull --rebase --autostash && ls", "git -C . pull --rebase", "git pull --no-verify"],
        }
        for rule, commands in cases.items():
            for command in commands:
                with self.subTest(command):
                    self.assertEqual(self.names(command), [rule])

    def test_a_word_in_a_text_and_another_command_match_nothing(self):
        for command in ("grep 'a|git push' f", 'echo "run; git push"', "cat <<'E'\ngit push\nE", "# git push",
                        "git commit -m 'no git push'", "git commit -m \"$(cat <<'E'\nsay \"x\"\ngit push\nE\n)\"",
                        "grep -E 'commit|push|sudo' A.md", "uv pip install x", "uv sync", "git log --grep push",
                        "git add -- docs/a.md", "git add -u docs", "git commit --amend -m x", "git commit -m 'a -a'",
                        "git reset -q HEAD docs/a.md", "git restore --staged docs/a.md", "git checkout main",
                        "git clean -nfd", "git stash list", "git stash show", "git worktree list", "echo sudo", "git add -N .",
                        "cat <<'E-1'\ngit push\nE-1\nls", "cat << 'E.md'\nsudo x\nE.md", "cat <<\"A B\"\ngit push\nA B",
                        "cat <<\\E\ngit push\nE", "cat <<A <<B\ngit push\nA\nsudo x\nB\nls", "cat <<E\ngit push\n  E\nsudo x\nE",
                        "cat <<E\ngit push", "echo $'a\\'; sudo x'", "echo \"$(echo \"a b\") ; sudo x\"",
                        "git commit -m \"a $(cat <<'E-2'\nsay \"x; sudo y\"\nit's\nE-2\n) b\"; ls",
                        "case $c in ls|sudo) echo x;; esac", "git commit -m 'git revert --no-verify'", "echo git rebase main",
                        "cat <<'E'\ngit am x\nE", "git commit -mn", "git commit -m x && git log -n 2", "git merge -n x",
                        "git merge x", "git commit --no-edit", "git revert --abort", "git revert --quit",
                        "git revert --continue", "git revert --no-commit x", "git revert -n x", "git cherry-pick --abort",
                        "git cherry-pick --quit", "git cherry-pick --continue", "git cherry-pick -n x", "git rebase --abort",
                        "git rebase --quit", "git am --abort", "git am --show-current-patch", "git log --grep revert",
                        "git config core.hooksPath", "git log --grep=--no-verify",
                        "git pull", "git pull --no-rebase", "git pull --rebase=false", "git pull --rebase=no origin main",
                        "git pull -X ours", "git pull -Xours", "git pull --recurse-submodules", "git config pull.rebase true",
                        "git commit -m 'git pull --rebase'", "git pull && git log -r"):
            with self.subTest(command):
                self.assertEqual(self.names(command), [])

    def test_a_git_command_in_another_repository_gives_no_warning(self):
        for command in (f"cd {self.other} && git add -A", f"W={self.other}; cd $W; git stash", "cd tmp/copy; git add -A",
                        f"git -C {self.other} stash", "(cd tmp/copy && git reset --hard)", "cd $(mktemp -d); git add -A",
                        "W=$(mktemp -d); cd $W/a && git add .",
                        "for d in a b; do (cd $C/$d && git init -q && git add -A); done"):
            with self.subTest(command):
                self.assertEqual(self.names(command), [])
        self.assertEqual(self.names("git stash", self.other), [])
        self.assertEqual(self.names("git rebase main", self.other), [])
        self.assertEqual(self.names("cd tmp/copy && git commit -n -m x"), [])
        for command in ("(cd tmp/copy && ls); git stash", "cd docs; git stash", "cd $UNKNOWN_FOLDER; git stash"):
            with self.subTest(command):
                self.assertEqual(self.names(command), ["discard"])

    def test_a_session_of_another_project_has_no_rule(self):
        for command in ("git push", "sudo ls", "git add -A", "pip install x"):
            with self.subTest(command):
                self.assertEqual(self.names(command, self.other, inside=False), [])
        self.assertEqual(self.names(f"cd {self.project}; git push", self.other, inside=False), ["push"])
        self.assertEqual(self.names(f"rm {self.project / BASE}", self.other, inside=False), ["delete-db"])

    def test_the_loss_of_a_database_or_of_the_log_matches(self):
        for command in (f"rm {BASE}", f"rm -f x '{BASE}'", f"rm {BASE}-wal", "rm kb/*/*.sqlite3", "rm -rf kb/engineering",
                        "rm -r kb", "rm -rf _local", "rm -rf _local/project-log", f"rm {LOG}", "rm -rf .",
                        "cd kb/engineering && rm engineering.sqlite3", f"F={self.project}/{BASE}; rm \"$F\"",
                        f"mv {BASE} /tmp/x", "mv kb/engineering old", f"mv {BASE}{{,.old}}", f"mv new.db {BASE}", f"cp -f new.db {BASE}",
                        f"cp docs/engineering.sqlite3 kb/engineering 2>/dev/null; cp a/engineering.sqlite3 kb/engineering",
                        f"echo x > {BASE}", f": >| '{BASE}'", f"truncate -s 0 {LOG}", f"x | tee {BASE}", f"git rm {BASE}",
                        "git clean -fdx", "git clean -fdX _local", f"true &&\\\n rm \\\n {BASE}"):
            with self.subTest(command):
                self.assertIn("delete-db", self.names(command))

    def test_another_file_and_a_new_database_match_nothing(self):
        for command in ("rm docs/a.md", "rm kb/build.py", "rm -rf kb/__pycache__", "rm _local/notes.md", "rm kb/absent.db",
                        f"rm tmp/copy/{BASE}", f"cd tmp/copy && rm {BASE}", "rm -rf tmp/copy", "rm $UNKNOWN_FILE", "mv docs/{a,b}.md",
                        "rm _local/benchmarks/cache/x.sqlite3", f"cp {BASE} /tmp/x.sqlite3", f"cp {BASE} kb/new.sqlite3",
                        f"cp -n new.db {BASE}", f"sqlite3 {BASE} 'select 1' > out.txt 2>&1", f"echo 'rm {BASE}'",
                        f"echo x >> {LOG}", f"git rm --cached {BASE}", f"git add {BASE}", "git clean -ndx",
                        "git clean -fdx tmp/copy", f"rm docs/a.md # {BASE}", f"rm docs/a.md; ls {BASE}"):
            with self.subTest(command):
                self.assertNotIn("delete-db", self.names(command))

    def test_a_warning_lets_the_command_run_and_comes_one_time_for_each_agent(self):
        decision, text = self.decision("git stash")
        self.assertEqual(decision, "warn")
        for part in ("Other agents have open work in this folder", "git show COMMIT:PATH", "The command runs."):
            self.assertIn(part, text)
        self.assertEqual(self.decision("git stash"), (None, ""))
        self.assertEqual(self.decision("git stash", agent_id="a1")[0], "warn")
        self.assertEqual(self.decision("git stash", session_id="s-2")[0], "warn")

    def test_the_second_try_of_a_stop_asks_the_owner(self):
        for command, detail in (("git push", "Never push"), (f"rm {BASE}", str(self.project / BASE))):
            with self.subTest(command):
                decision, text = self.decision(command)
                self.assertEqual(decision, "deny")
                self.assertIn(detail, text)
                self.assertIn("run it once more", text)
                self.assertEqual([self.decision(command)[0] for _ in range(2)], ["ask", "ask"])

    def test_a_stop_without_a_person_who_can_answer_says_how_to_go_on(self):
        for fields in (dict(agent_id="a1"), dict(permission_mode="dontAsk"), dict(env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})):
            with self.subTest(fields):
                for _ in range(2):
                    decision, text = self.decision("git push", **fields)
                    self.assertEqual(decision, "deny")
                    self.assertIn("Go on with the other work. Name this command in your report", text)

    def test_the_reply_of_the_other_clients(self):
        self.assertEqual(set(self.reply("git stash", client="crush")), {"context"})
        self.assertEqual([self.reply("git push", client="crush")["decision"] for _ in range(2)], ["deny", "deny"])
        self.assertEqual(self.reply("git stash", client="pi", session_id="p")["decision"], "warn")
        self.assertEqual([self.reply("git push", client="pi", session_id="p", has_ui=True)["decision"] for _ in range(2)],
                         ["stop", "ask"])
        self.assertIn("Name this command", self.reply("git push", client="pi", session_id="p", has_ui=False)["text"])

    def test_two_processes_at_the_same_moment_give_one_warning(self):
        with ThreadPoolExecutor(8) as pool:
            found = list(pool.map(lambda _: self.decision("git stash")[0], range(8)))
        self.assertEqual(sorted(found, key=str), [None] * 7 + ["warn"])

    def test_the_file_off_turns_the_hook_off(self):
        folder = self.state / "engineering-skills/command-hook"
        folder.mkdir(parents=True)
        (folder / "off").touch()
        for command in ("git push", "git stash", f"rm {BASE}"):
            self.assertEqual(self.decision(command), (None, ""))
        (folder / "off").unlink()
        self.assertEqual(self.decision("git push")[0], "deny")

    def test_a_state_folder_that_takes_no_file_still_gives_a_way_on(self):
        self.state.write_text("a file, no folder")
        self.assertEqual([self.decision("git stash")[0] for _ in range(2)], ["warn", "warn"])
        self.assertEqual(self.decision("git push")[0], "ask")

    def test_a_long_command_ends_and_runs(self):
        for command in ("cd kb; rm x.txt; " * 6000, "git <<E\n" * 12500, "git '" * 20000, "rm kb " + "(" * 100000):
            with self.subTest(command[:20]):
                start = time.monotonic()
                self.assertEqual(self.run_hook(command).stdout, "")
                self.assertLess(time.monotonic() - start, 30)
        long = "cat > x <<'E'\n" + "rm a; it's kb\n" * 7000 + "E\n"
        self.assertEqual(self.names(long + "git push"), ["push"])
        self.assertEqual(self.names("cd docs; cd ..; " * 200 + f"rm {BASE}"), ["delete-db"])

    def test_a_damaged_filter_of_the_plugin_lets_the_command_run(self):
        build(self.base / "plugin", "claude", prompt_hook=True)
        plugin = self.base / "plugin/plugins/engineering-skills"
        [groups] = json.loads((plugin / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"]
        shells = [shell for shell in ("/bin/sh", "/bin/dash", "/bin/bash", "/bin/zsh") if os.path.exists(shell)]
        for text in ("case ( fi", "exit 2", None):
            if text is None:
                (plugin / "hooks/command_hook.sh").unlink()
            else:
                (plugin / "hooks/command_hook.sh").write_text(text)
            for shell in shells:
                with self.subTest((text, shell)):
                    done = subprocess.run([shell, "-c", groups["hooks"][0]["command"]], input="{}\n", text=True,
                                          capture_output=True, env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(plugin)), timeout=60)
                    self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_a_fault_lets_the_command_run(self):
        for raw in ("", "{ git push", "[] git push", '{"tool_input": "git push"}', '{"tool_input": {"command": ["git push"]}}'):
            with self.subTest(raw):
                done = self.run_hook("", raw=raw)
                self.assertEqual((done.returncode, done.stdout), (0, ""))
        for rules in (None, "{", '{\n"words": "git&push",\n"rules": 1}', '{\n"words": "git&push"}'):
            with self.subTest(rules):
                folder = Path(tempfile.mkdtemp(dir=self.base))
                for name in ("command_hook.py", "command_check.py"):
                    shutil.copyfile(ROOT / "harness" / name, folder / name)
                if rules:
                    (folder / "command_rules.json").write_text(rules)
                done = self.run_hook("git push", program=folder / "command_hook.py")
                self.assertEqual((done.returncode, done.stdout), (0, ""))
                self.assertIn("command hook: ", done.stderr)


if __name__ == "__main__":
    unittest.main()
