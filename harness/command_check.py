"""Rules of the command hook: read one shell command, and find the rules that it matches.

command_hook.py starts this module for a command that holds the words of a rule. The rules stand in command_rules.json.
"""

import bisect
import json
import os
import re
import shlex
import signal
import sys

SECONDS = 3  # Time limit of one check. After it the program ends without an answer, and the command runs.
FILLED = "~"  # Stands for each character of a quoted text, a comment and a here-document. The positions stay the same.


# The parts of a command that end or hide a text: in the code of the shell, and between double quotes.
IN_CODE = re.compile(r"""(?<![^\s;&|(])\#[^\n]*|\\[\s\S]|\$'(?:\\[\s\S]|[^'\\])*'|'[^']*'|["()\n]|<<<"""
                     r"""|<<(-?)[ \t]*((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|()<>'"\\])+)""")
IN_QUOTES = re.compile(r'\\[\s\S]|\$\(|"')


def mask(command):
    """Return the command with FILLED in each text that the shell does not run. Each character keeps its position."""
    parts, end, position = [], 0, 0
    nested = []  # The open double quote, and each open bracket and quote inside it.
    waiting = []  # The here-documents that start after the end of this line.

    def fill(start, stop, char=FILLED):
        nonlocal end
        if not nested:
            parts.append(command[end:start] + char * (stop - start))
            end = stop

    while found := (IN_QUOTES if nested and nested[-1] == '"' else IN_CODE).search(command, position):
        token, start, position = found[0], found.start(), found.end()
        if token == '"':
            if nested and nested[-1] == '"':
                nested.pop()
                fill(opened + 1, start)
            else:
                opened = opened if nested else start
                nested.append('"')
        elif token in ("(", "$("):
            if nested:
                nested.append("(")
        elif token == ")":
            if nested:
                nested.pop()
        elif token == "\n":
            for tabs, name in waiting:
                last = re.compile(("^\t*" if tabs else "^") + re.escape(name) + r"(?=[ \t]*\)|\n|\Z)", re.M).search(command, position)
                position = last.end() if last else len(command)
            waiting.clear()
            fill(start + 1, position)
        elif token.startswith("<<"):
            # `$((1 << 2))` shifts a number.
            if token != "<<<" and command.rfind("((", 0, start) <= command.rfind("))", 0, start):
                waiting.append((found[1], re.sub(r"\\(.)|['\"]", r"\1", found[2])))
        elif nested and nested[-1] == '"':
            continue
        elif token[0] == "#" or token == "\\\n":
            fill(start, position, " ")
        elif token[0] == "\\":
            fill(start, position)
        else:
            fill(command.index("'", start) + 1, position - 1)
    if nested:  # The shell does not run a command with an open quote.
        nested.clear()
        fill(opened + 1, len(command))
    return "".join(parts) + command[end:]


def words(text):
    """Return the words of one simple command as the shell reads them, or no word for an unreadable text."""
    try:
        return shlex.split(text)
    except ValueError:
        return []


class Place:
    """Folders of one command: the folder where it runs, and the project that the rules protect."""

    def __init__(self, project, folder, databases):
        self.project = os.path.realpath(project)
        self.folder, self.databases = os.path.realpath(folder), re.compile(databases)

    def inside(self, path):
        return path == self.project or path.startswith(self.project + "/")

    def path(self, text, folder, values):
        """Return the full path of a word, or None when the text of the command does not give it."""
        if text == "-":
            return None
        text = re.sub(r"\$(?:(\w+)|\{(\w+)\})", lambda name: values.get(name[1] or name[2], "$"), text)
        if "$" in text or "`" in text:
            return None
        text = os.path.expanduser(text)
        if not text.startswith("/"):
            if folder is None:
                return None
            text = folder + "/" + text
        text = os.path.normpath(text)
        # A link in the last part is the target of the command itself.
        return os.path.join(os.path.realpath(os.path.dirname(text)), os.path.basename(text))

    def steps(self, command, masked):
        """Return the positions where the folder or a value changes, and the (folder, values) from each position on.

        One pass reads the command, so the time of a long command grows with its length."""
        folder, values, outer = self.folder, dict(os.environ, PWD=self.folder), []
        positions, states = [0], [(folder, values)]
        parts = re.compile(r"(?P<bracket>[()])|(?<![^;&|(\n])[ \t]*(?:export[ \t]+)?"
                           r"(?:cd[ \t]+(?:--[ \t]+)?(?P<cd>[^\s;&|)]+)|(?P<name>\w+)=(?P<value>[^\s;&|)]*))")
        for step in parts.finditer(masked):
            if step["bracket"] == "(":
                outer.append((folder, values))
                continue
            if step["bracket"]:  # A `cd` between brackets ends with its brackets.
                if not outer:
                    continue
                folder, values = outer.pop()
            else:
                part = "cd" if step["cd"] else "value"
                text = command[step.start(part):step.end(part)]
                word = (words(text) or [""])[0]
                value = self.path(word, folder, values)
                if "mktemp" in text:
                    value = "/mktemp"  # A new folder outside the project. It does not exist yet.
                elif part == "value" and word[:1] not in ("/", "~", "$", "`"):
                    value = word
                if part == "cd":
                    folder = value
                else:
                    values = {**values, step["name"]: value or "$"}
            positions.append(step.end())
            states.append((folder, values))
        return positions, states

    def shared(self, folder):
        """True when Git in this folder works on the project itself. An unknown folder counts as the folder of the project."""
        if folder is None:
            return True
        if not os.path.isdir(folder):
            return False
        while folder != "/" and not os.path.lexists(folder + "/.git"):
            folder = os.path.dirname(folder)
        return folder == self.project

    def protected(self, path, recursive=False):
        """Return the protected file or folder that a deletion of this path removes, or None."""
        if path is None:
            return None
        import glob

        for found in (glob.glob(path) if re.search(r"[*?\[]", path) else [path]):
            if self.inside(found) and self.databases.search(found[len(self.project) + 1:]):
                return found if os.path.lexists(found) else None
            if not recursive or not os.path.isdir(found):
                continue
            if (self.project + "/").startswith(found.rstrip("/") + "/"):
                return found
            if self.inside(found):
                for name in ("", *os.listdir(found)):
                    inner = (found + "/" + name).rstrip("/")[len(self.project) + 1:]
                    if inner in ("kb", "_local") or self.databases.search(inner):
                        return found
        return None

    def lost(self, text, folder, values):
        """Return the protected file that one simple command deletes, moves or overwrites, or None."""
        found = words(text)
        if not found:
            return None
        program, rest = os.path.basename(found[0]), found[1:]
        if program == "git":
            while rest and rest[0].startswith("-"):
                if rest[0] == "-C" and len(rest) > 1:
                    folder = self.path(rest[1], folder, values)
                rest = rest[2 if rest[0] in ("-C", "-c") else 1:]
            program, rest = "git " + (rest[0] if rest else ""), rest[1:]
        end = rest.index("--") if "--" in rest else len(rest)
        options = [word for word in rest[:end] if word.startswith("-") and word != "-"]
        names = [word for word in rest[:end] if word not in options] + rest[end + 1:]
        letters = "".join(word[1:] for word in options if not word.startswith("--"))
        for name in names:  # `mv FILE{,.old}` names two files.
            brace = re.fullmatch(r"([^{}]*)\{([^{}]*,[^{}]*)\}([^{}]*)", name)
            if brace:
                place = names.index(name)
                names[place:place + 1] = [brace[1] + part + brace[3] for part in brace[2].split(",")]
        paths = [self.path(name, folder, values) for name in names]
        if program in ("rm", "unlink", "shred", "truncate", "git rm"):
            if "--cached" in options:
                return None
            recursive = "r" in letters.lower() or "--recursive" in options
            return next(filter(None, (self.protected(path, recursive) for path in paths)), None)
        if program == "git clean":
            # -x and -X also delete the files that .gitignore names. The log and a database can be such files.
            if not re.search("[xX]", letters) or "n" in letters or "--dry-run" in options or not self.shared(folder):
                return None
            return next(filter(None, (self.protected(path, True) for path in paths or [folder])), None)
        if program == "tee":
            return None if "a" in letters or "--append" in options else next(filter(None, map(self.protected, paths)), None)
        if program not in ("mv", "cp", "git mv") or len(paths) < 2:
            return None
        *sources, target = paths
        if program != "cp":
            moved = next(filter(None, (self.protected(path, True) for path in sources)), None)
            if moved:
                return moved
        if target is None or "n" in letters or "--no-clobber" in options:
            return None
        if os.path.isdir(target):
            return next(filter(None, (self.protected(target + "/" + os.path.basename(path))
                                      for path in sources if path)), None)
        return self.protected(target)


def check(rules, command, project, folder, session_inside):
    """Return (rule, detail) of each rule that the command matches."""
    place, masked, found = Place(project, folder, rules["databases"]), mask(command), []
    positions, states = place.steps(command, masked)
    for rule in rules["rules"]:
        if not any(all(any(word in command for word in group) for group in groups) for groups in rule["words"]):
            continue
        pattern = rule["pattern"].replace("<git>", rules["git"]).replace("<start>", rules["start"])
        for match in re.finditer(pattern, masked):
            where, values = states[bisect.bisect_right(positions, match.start()) - 1]
            detail = ""
            if rule["applies"] == "data":
                name = "target" if match["target"] else "command"
                # A comment and the end of a continued line are no words.
                text = "".join(" " if shown == " " else char
                               for shown, char in zip(match[name], command[match.start(name):]))
                detail = (place.protected(place.path((words(text) or [""])[0], where, values)) if name == "target"
                          else place.lost(text, where, values))
                if not detail:
                    continue
            else:
                for own in re.finditer(r"[ \t]-C[ \t]+(\S+)", match[0]):
                    start, end = (match.start() + edge for edge in own.span(1))
                    where = place.path((words(command[start:end]) or [""])[0], where, values)
                if rule["applies"] == "session":
                    applies = session_inside or where and place.inside(where)
                else:
                    # A command that makes its own repository works on a copy, also in a folder that the text does not give.
                    copy = not where and re.search(r"\bgit[ \t](?:[^\n;&|]*[ \t])?init\b", masked[:match.start()])
                    applies = place.shared(where) if where or session_inside and not copy else False
                if not applies:
                    continue
            found.append((rule, detail))
            break
    return found


def state_folder(project):
    return os.path.join(project, os.environ.get("ENGINEERING_SKILLS_STATE", "_local/state"), "command-hook")


def first(folder, session, agent, rule):
    """True for the first message of a rule in a session for one agent. None when the hook cannot store it.

    The creation of the file is one step of the file system, so two processes at the same moment give one True."""
    try:
        if not os.path.lexists(os.path.dirname(folder)):    # The state folder needs owner rights.
            os.makedirs(os.path.dirname(folder), mode=0o700, exist_ok=True)
        folder += "/" + re.sub(r"[^\w-]", "_", session)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.close(os.open(folder + "/" + re.sub(r"[^\w-]", "_", agent or "main") + "." + rule,
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except FileExistsError:
        return False
    except OSError:
        return None


def message(kind, rule, detail, ending):
    return " ".join(part for part in (f"{kind} of the command hook, rule `{rule['name']}`: {rule['text']}",
                                      f"Path: {detail}." if detail else "", rule["instead"], ending) if part)


def answer(client, event, project, rules):
    """Return (decision, text): `stop`, `ask` or `warn`. None lets the command run without a text."""
    command = (event.get("tool_input") or {}).get("command")
    folder = event.get("cwd") or os.getcwd()
    if not isinstance(command, str):
        return None
    root = os.path.realpath(project)
    session_inside = any(name and (os.path.realpath(name) + "/").startswith(root + "/")
                         for name in (folder, os.environ.get("CLAUDE_PROJECT_DIR")))
    found = check(rules, command, project, folder, session_inside)
    if not found:
        return None
    state, session, agent = state_folder(root), str(event.get("session_id") or "none"), event.get("agent_id")
    if os.path.lexists(state + "/off"):
        return None
    for rule, detail in found:
        if rule["action"] != "stop":
            continue
        # Nobody can answer a question of a subagent, of a print run and of a client without a question.
        asks = not (agent or client == "crush" or event.get("permission_mode") == "dontAsk"
                    or event.get("has_ui") is False or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli")
        if not asks:
            return "stop", message("STOP", rule, detail, rules["final"])
        if first(state, session, agent, rule["name"]):
            return "stop", message("STOP", rule, detail, rules["again"])
        # Also without a stored first try: a stop that repeats for ever gives no way on.
        return "ask", message("QUESTION", rule, detail, rules["question"])
    texts = [message("WARNING", rule, detail, rules["goes_on"]) for rule, detail in found
             if first(state, session, agent, rule["name"]) is not False]
    return ("warn", "\n".join(texts)) if texts else None


def reply(client, decision, text):
    """Return the output that the client reads."""
    if client == "claude":
        fields = dict(additionalContext=text) if decision == "warn" else dict(
            permissionDecision={"stop": "deny", "ask": "ask"}[decision], permissionDecisionReason=text)
        return dict(hookSpecificOutput=dict(hookEventName="PreToolUse", **fields))
    if client == "crush":
        return dict(context=text) if decision == "warn" else dict(decision="deny", reason=text)
    return dict(decision=decision, text=text)


def run(data, rules, client, project):
    if hasattr(signal, "alarm"):
        signal.alarm(SECONDS)
    found = answer(client, json.loads(data), project, json.loads(rules))
    if found:
        sys.stdout.write(json.dumps(reply(client, *found)))
