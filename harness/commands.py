"""Shared engineering command catalogue and exact-line parser."""

from dataclasses import dataclass
from difflib import get_close_matches
import json
from pathlib import Path
import re
import shlex

from .checks import check_warning
from .state import require, session_option, text, unique_object
from kb.database import open_database


PATH = Path(__file__).resolve().parents[1] / "contracts/engineering-commands.json"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")
FAMILY_ID = re.compile(r"[a-z][a-z0-9_]*")
HANDLERS = {
    "knowledge",
    "memory",
    "policy", "registry", "refresh", "routing", "usage", "plan", "help",
    "system_status", "component", "local_model", "dreamon",
}
ARGUMENTS = {None, "id", "registry_key", "family", "planning", "area", "dreamon_options"}
DREAMON_SLASH = "/eng_sk_dreamon"
AREAS = ("engine", "project", "memory", "knowledge")      # The areas of the command DreamOn.
AUTOMATIC_FULL = "automatic-full"                        # The setting that permits the complete process after an event.
DREAMON_DATABASE = "_local/statistics/dreamon.sqlite3"   # The DreamOn database, relative to the project folder.


@dataclass(frozen=True)
class Command:
    family: str
    action: str
    argument: str | None
    handler: str
    effect: str
    accepts_record: bool
    host: bool = False
    dreamon_args: tuple[str, ...] | None = None


def load(path=PATH):
    catalogue = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    require(catalogue["version"] == 1, "unsupported command catalogue")
    families = {}
    forms = set()
    for family in catalogue["families"]:
        name = family["id"]
        require(FAMILY_ID.fullmatch(name) and name not in families, "invalid or duplicate family ID")
        require(family["slash"] == f"/eng_sk_{name}", "invalid engineering slash name")
        require(family["handler"] in HANDLERS, "missing command handler")
        require(family["routes"], "missing command forms")
        for route in family["routes"]:
            require("slash" not in route, "invalid alternate slash form")
            mode = route.get("mode")
            require(mode in ("stage", "area") if name == "dreamon" else mode is None,
                    "invalid DreamOn route mode")
            argument = route.get("argument")
            # TODO: the code after this check must handle the missing value
            check_warning(argument != "dreamon_options" or mode == "stage",
                          "invalid DreamOn options")
            require(argument in ARGUMENTS, "unsupported command argument")
            require(bool(route.get("example")) == bool(argument), "missing command example")
            extra = route.get("extra_examples", [])
            require(type(extra) is list and (not extra or argument == "dreamon_options")
                    and all(type(value) is str and value for value in extra), "invalid alternate examples")
            require(route.get("effect", "read") in ("read", "write"), "invalid command effect")
            for alias in route.get("aliases", []):
                # TODO: the code after this check must handle the missing value
                check_warning(alias == alias.upper() and not alias.startswith("/"),
                              "invalid engineering alias")
            component = route.get("component")
            # TODO: the code after this check must handle the missing value
            check_warning(component is None or (name == "hook" and component == "session-router" and argument is None),
                          "invalid command component")
            flag = route.get("flag")
            require(flag in (None, "--host") and (flag is None or route.get("host") and argument == "id"),
                    "invalid host command flag")
            for form in spellings(family, route):
                key = (form.casefold(), bool(argument), flag)
                require(key not in forms, "duplicate or case-ambiguous command form")
                forms.add(key)
        families[name] = family
    return families


def spellings(family, route):
    suffix = route.get("suffix")
    return (family["slash"] + (f" {suffix}" if suffix else ""), *route.get("aliases", ()))


FAMILIES = load()
FORMS = sorted(
    ((form, family, route) for family in FAMILIES.values()
     for route in family["routes"] for form in spellings(family, route)),
    key=lambda row: len(row[0]), reverse=True,
)


def slash(name):
    return FAMILIES[name]["slash"]


def argument_for(line, form, kind, flag=None):
    prefix = line[:len(form)]
    if not form.startswith("/"):
        prefix = prefix.upper()
    if prefix != form:
        return None
    tail = line[len(form):]
    if not kind or (kind == "dreamon_options" and not tail):
        return "" if not tail else None
    if not tail.startswith(" ") or not tail[1:] or tail[1:] != tail[1:].strip():
        return None
    value = tail[1:]
    if flag is not None:
        if not value.endswith(" " + flag):
            return None
        value = value.removesuffix(" " + flag)
    if kind == "dreamon_options":
        try:
            if not shlex.split(value):
                return None
        except ValueError:
            return None
    if kind == "id" and not IDENTIFIER.fullmatch(value):
        return None
    if kind == "family" and help_family(value) not in FAMILIES:
        return None
    if kind == "area" and value not in AREAS:
        return None
    return value


def focus_texts(options):
    """Return the text of each option `--focus` and the other words. A text ends at the next option."""
    texts, rest = [], []
    words = iter(options)
    word = next(words, None)
    while word is not None:
        if word != "--focus":
            rest.append(word)
            word = next(words, None)
            continue
        text = []
        while (word := next(words, None)) is not None and not word.startswith("--"):
            text.append(word)
        require("".join(text).strip(), "Use --focus TEXT. TEXT is a file, a folder, a level, a log reference, an ID or words")
        texts.append(" ".join(text).strip())
    return list(dict.fromkeys(texts)), rest


def repair_selectors(words):
    """Extract exact DreamOn run selectors before area and legacy argument parsing."""
    rest, selectors = [], []
    words = iter(words)
    for word in words:
        if word in ("--group", "--task", "--resume"):
            token = next(words, "")
            require(token.strip() and not token.startswith("--"), f"Use run {word} SELECTOR")
            selectors.append((word[2:], token))
        else:
            rest.append(word)
    modes = {kind for kind, _ in selectors}
    require(len(modes) <= 1 and (not modes or modes == {"task"} or len(selectors) == 1),
            "Use one --group, one or more --task, or one --resume")
    if modes == {"resume"}:
        require(re.fullmatch(r"[a-f0-9]{32}", selectors[0][1]), "Use run --resume PASS_ID")
    return selectors, rest


def stage_arguments(line):
    """Reject ambiguous old area writes before preview, confirmation or dispatch."""
    args = shlex.split(line.removeprefix(DREAMON_SLASH))
    if not args:
        return ()
    verb, *options = args
    if verb == "list":
        require(options in (["groups"], ["tasks"]) or
                len(options) == 3 and options[:2] == ["tasks", "--group"] and options[2].strip(),
                "Use list groups or list tasks [--group SELECTOR]")
        return tuple(args)
    if verb == "run":
        selectors, rest = repair_selectors(options)
        if selectors:
            require(not any(word in rest for word in
                            ("--focus", "--finding", "--iterations", "--until-idle")),
                    "Use exact repair selectors without legacy or repetition options")
            require(selectors[0][0] != "resume" or not any(word in rest for word in ("--area", *AREAS)),
                    "The saved pass determines the resume area")
            checked = stage_arguments(shlex.join([DREAMON_SLASH, verb, *rest]))
            return (verb, *(word for kind, token in selectors for word in ("--" + kind, token)), *checked[1:])
    if verb in ("run", "review") and "--focus" in options:
        texts, options = focus_texts(options)
        if verb == "review" and options == ["--material"]:
            return (verb, *(word for text in texts for word in ("--focus", text)), "--material")
        require(verb == "run" or not options, "Use review --focus TEXT, alone or with --material")
        require("--finding" not in options, "Use --focus or --finding, not both")
        rest = stage_arguments(shlex.join([DREAMON_SLASH, verb, *options]))
        return (rest[0], *(word for text in texts for word in ("--focus", text)), *rest[1:])
    if verb == "review" and options[:1] == ["--assignment"]:
        page = (len(options) == 5 and options[2] == "--material" and options[3].isascii() and options[3].isdecimal()
                and re.fullmatch(r"[a-f0-9]{64}", options[4]))
        require((len(options) == 2 or page) and re.fullmatch(r"[a-f0-9]{64}", options[1]),
                "Use review --assignment ASSIGNMENT_ID [--material OFFSET MATERIAL_REVISION]")
        return tuple(args)
    if verb == "status" and options[:1] == ["--pass"]:
        require(len(options) == 2 and re.fullmatch(r"[a-f0-9]{32}", options[1]), "Use status --pass PASS_ID")
        return tuple(args)
    if verb == "review" and options == ["--documented"]:
        return tuple(args)
    if verb == "run" and (name := next((word for word in ("--helpers", "--fixes") if word in options), None)):
        # Each number stands beside each other option of a run.
        start = options.index(name)
        number = options[start + 1:start + 2]
        require(number and number[0].isascii() and number[0].isdecimal() and options.count(name) == 1, f"Use run {name} N")
        rest = stage_arguments(shlex.join([DREAMON_SLASH, verb, *options[:start], *options[start + 2:]]))
        return (rest[0], name, number[0], *rest[1:])
    if verb in ("on", "off") and AUTOMATIC_FULL in options:
        require(options == [AUTOMATIC_FULL], f"Use {verb} {AUTOMATIC_FULL} without an area")
        return tuple(args)
    if verb == "prepare":
        require(len(options) >= 3 and re.fullmatch(r"[a-f0-9]{32}", options[0])
                and all(re.fullmatch(r"[a-z_]+=[A-Za-z0-9_.]+", check) for check in options[2:]),
                "Use prepare ITERATION PATCH ROLE=TEST [ROLE=TEST ...]")
        return tuple(args)
    if verb == "memory-decision":
        require(len(options) == 2 and re.fullmatch(r"[a-f0-9]{32}", options[0])
                and options[1] in ("accept", "reject"), "Use memory-decision ITERATION accept|reject")
        return tuple(args)
    if verb == "level" and options and options[0] not in AREAS:
        require(options[0] == "--from" and len(options) == 2 and options[1].isdecimal()
                or re.fullmatch(r"[a-f0-9]{16}", options[0]) and len(options) >= 3,
                "Use level, level --from N or level BUG critical|high|medium|low REASON")
        return tuple(args)
    if verb == "authorize":
        require(len(options) == 1 and options[0].strip(), "Use authorize PROPOSAL")
        return tuple(args)
    if verb == "recover-report":
        require(len(options) == 1 and re.fullmatch(r"[a-f0-9]{32}", options[0]),
                "Use recover-report ITERATION")
        return tuple(args)
    if options and options[-1] in AREAS:
        area = options.pop()
        if options and options[-1] == "--area":
            options.pop()
        elif verb in ("on", "off", "run") and not options:
            raise ValueError(f"Ambiguous area command. Use {DREAMON_SLASH} {verb} --area {area} for stages "
                             f"or {DREAMON_SLASH} area {verb} {area} for the earlier workflow.")
    else:
        area = None
    if verb in ("run", "analyse", "propose", "implement", "fix", "review") and options[:1] == ["--finding"]:
        require(len(options) in (2, 4) and re.fullmatch(r"[a-zA-Z0-9._:-]+", options[1])
                and (len(options) == 2 or options[2] == "--revision" and re.fullmatch(r"[a-f0-9]{64}", options[3])),
                f"Use {verb} --finding FINDING_ID [--revision REVISION] [--area AREA]")
        return (verb, *options, *([area] if area else []))
    if options:
        from .dreamon_run import STAGES
        from .dreamon_assistance import FLAGS

        valid = (
            verb in ("on", "off") and len(options) == 1 and (
                options[0] in STAGES or options[0] in FLAGS or
                verb == "on" and options[0].removeprefix("ask-") in FLAGS)
            or verb == "report" and len(options) == 1 and
            (options[0] in STAGES or re.fullmatch(r"[a-f0-9]{32}", options[0]))
            or verb == "run" and (options == ["--until-idle"] or
                len(options) == 2 and options[0] == "--iterations" and
                options[1].isascii() and options[1].isdecimal() and int(options[1]) > 0)
        )
        require(valid, "Invalid DreamOn arguments. Use /eng_sk_help dreamon.")
    if area:
        options.append(area)
    return (verb, *options)


def parse(line):
    text(line)
    if line.split(maxsplit=1)[:1] == ["/dreamon"]:
        raise ValueError("Obsolete command. Use /eng_sk_help dreamon for /eng_sk_dreamon commands.")
    for form, family, route in FORMS:
        argument = argument_for(line, form, route.get("argument"), route.get("flag"))
        if argument is not None:
            dreamon_args = (stage_arguments(line)
                            if route.get("mode") == "stage" else None)
            return Command(family["id"], route["action"], argument or route.get("component"),
                           family["handler"], route.get("effect", "read"), route.get("record", False),
                           route.get("host", False), dreamon_args)
    if line.startswith(DREAMON_SLASH + " "):
        raise ValueError("Invalid DreamOn command. Use /eng_sk_help dreamon. "
                         "Earlier area controls now use /eng_sk_dreamon area. Export HTML with /eng_sk_dreamon export stats.")
    raise ValueError(f"unknown control or invalid arguments. {recovery(line)}")


def waiting_helpers_sentence(store):
    """One sentence with the count of waiting DreamOn helper assignments and the command that starts the helpers.

    The text is empty without a waiting assignment. The function reads the saved queue and writes nothing. A queue
    that it cannot read gives an empty text, because a session start reports no DreamOn fault.
    """
    count = len(waiting_helpers(store))
    if not count:
        return ""
    noun = "assignment has" if count == 1 else "assignments have"
    return f"DreamOn: {count} helper {noun} no answer. The command `{DREAMON_SLASH} run` starts the helpers."


def waiting_helpers(store):
    """The IDs of the saved helper assignments without an answer, in queue order. Each session counts each one."""
    import sqlite3
    from contextlib import closing

    path = store.project / DREAMON_DATABASE
    try:
        if path.is_symlink() or not path.is_file():
            return []
        state = store.snapshot()
        answered = state.get("dreamon_advice", {})
        assistance = state.get("dreamon", {}).get("agent_assistance", {})
        with closing(open_database(path, 'ro')) as db:
            rows = db.execute("""SELECT w.area, json_extract(r.value,'$.assignment')
                                 FROM work w, json_each(w.body,'$.assistance') r
                                 WHERE w.position=3 AND json_extract(r.value,'$.outcome')='awaiting_agent'
                                 ORDER BY w.rowid""").fetchall()
        off = {area for area, _ in rows
               if "off" in (assistance.get("master"), assistance.get("areas", {}).get(area, {}).get("master"))}
        return list(dict.fromkeys(ident for area, ident in rows
                                  if area not in off and ident and ident not in answered))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
        return []


def recognized_family(line):
    if not isinstance(line, str):
        return None
    token = line.split(maxsplit=1)
    if token and line.startswith(token[0]):
        if token[0].startswith("/eng_sk_"):
            name = token[0].removeprefix("/eng_sk_")
            if name in FAMILIES:
                return name
    return None


def reserved_order(line):
    """Return the family of a reserved order that starts the line, the words after it and the words of the family."""
    upper = line.upper()
    for form, family, route in FORMS:
        if form.startswith("ENGINEERING "):
            stem = form.rsplit(" ", 1)[0]
            reserved = stem if stem != "ENGINEERING" else form
        elif not form.startswith("/") and route.get("effect") == "write" and route["action"] != "show":
            reserved = form
        else:
            continue
        if upper == reserved or upper.startswith(reserved + " "):
            words = {form.rsplit(" ", 1)[1] for form, other, _ in FORMS
                     if other["id"] == family["id"] and form.startswith(reserved + " ")}
            return family["id"], line[len(reserved):].split(), words, line.startswith(reserved)
    return None


def malformed_natural_family(line):
    """Recognize a mistyped control: one line with the order in upper case, or with one word near a word of the control."""
    found = None if "\n" in line.strip() else reserved_order(line)
    if found is None:
        return None
    family, rest, words, exact = found
    near = len(rest) == 1 and get_close_matches(rest[0].upper(), words, n=1)
    return family if exact or not rest or near else None


def similar_control(line):
    """Name the family whose control a text resembles: the order and one other word. The text is no control."""
    found = reserved_order(line)
    if found is None or len(found[1]) != 1 or malformed_natural_family(line):
        return None
    return (f"This text starts like a control of the family {found[0]} and is no control. "
            f"{slash('help')} {found[0]} lists the controls of this family.")


def examples(name, *, catalogue=None):
    family = (FAMILIES if catalogue is None else catalogue)[name]
    for route in family["routes"]:
        for form in spellings(family, route):
            arguments = (route.get("example"), *route.get("extra_examples", ()))
            for argument in arguments:
                values = [value for value in (argument, route.get("flag")) if value]
                line = " ".join((form, *values))
                terminal = (["eng_sk", form, argument] if family["handler"] == "plan" else
                            ["eng_sk", *shlex.split(line)] if route.get("mode") == "stage" else
                            ["eng_sk", *form.split(), *values]
                            if form.startswith("/") else ["eng_sk", "control", line])
                summary = route.get("summary")
                if name == "dreamon" and argument and (argument == "agents" or "assist-" in argument):
                    mode = "ask" if argument.startswith("ask-") else route["action"]
                    summary = f"Set agent assistance to {mode}. Keep stage scheduling and write authority unchanged."
                yield dict(line=line, terminal=terminal, action=route["action"],
                           argument=argument or route.get("component"),
                           host=route.get("host", False), summary=summary)


def help_family(name):
    return name.removeprefix("/eng_sk_")


def help_result(name=None):
    if name:
        name = help_family(name)
        family = FAMILIES[name]
        entry = {key: value for key, value in family.items() if key != "routes"}
        return {"families": [{**entry, "examples": list(examples(name))}]}
    return {"families": [
        {"id": name, "command": family["slash"], "description": family["description"],
         "example": next(examples(name))["line"]}
        for name, family in FAMILIES.items()
    ]}


def recovery(line):
    name = recognized_family(line) or malformed_natural_family(line)
    if name is None and line.startswith("/eng_sk_"):
        token = line.split(maxsplit=1)[0].removeprefix("/eng_sk_")
        matches = get_close_matches(token, FAMILIES, n=1)
        name = matches[0] if matches else None
    return f"Use {slash('help')}" + (f" {name}." if name else ".")


def terminal_examples(name, *, session=None):
    session_args = []
    if session and "session" in FAMILIES[name]["scopes"]:
        session_args = session_option(session)
    return [
        shlex.join(["eng_sk", *([] if example["host"] else session_args), *example["terminal"][1:]])
        for example in examples(name)
    ]
