"""Check one shell command of an agent before it runs: a warning, a stop, or no output.

command_hook.py CLIENT PROJECT, with the event of the client on standard input. CLIENT is claude, crush or pi.
The rules stand in command_rules.json beside this file. They apply to the work in PROJECT.
The file STATE/command-hook/off turns the hook off. STATE is ENGINEERING_SKILLS_STATE or _local/state of PROJECT.
The hook finds mistakes. It is no security barrier: it does not read `bash -c "..."`, a script or a command of `ssh`.
A fault of the hook gives no output and exit code 0, and the command runs.
"""

import sys


def needed(data, first):
    """True when the event holds the words of a rule. `first` is the first line of the rules file.

    `|` separates two alternatives, `&` two groups, and `,` two words. An alternative needs one word of each group.
    Most commands end here. The modules `json` and `re` take more time than this test."""
    return any(all(any(word in data for word in group.split(b",")) for group in rule.split(b"&"))
               for rule in first.split(b'"')[3].split(b"|"))


def main(client, project):
    data = sys.stdin.buffer.read()
    folder = __file__.rpartition("/")[0]
    with open(folder + "/command_rules.json", "rb") as file:
        rules = file.read()
    if needed(data, rules.split(b"\n", 2)[1]):
        sys.path.append(folder)
        import command_check

        command_check.run(data, rules, client, project)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as error:  # The command runs, also after a fault of this program.
        sys.stderr.write(f"command hook: {type(error).__name__}: {error}\n")
