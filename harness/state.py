"""Atomic, user-private state for one project. Workers never receive this directory."""

from collections import namedtuple
from contextlib import contextmanager
import fcntl
from functools import lru_cache
import hashlib
from itertools import groupby
import json
import os
import re
import shlex
import stat
from pathlib import Path
import sys
import tempfile
import time
import unicodedata

from .checks import check_warning, require
from kb.database import open_database


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate object field: {key}")
        result[key] = value
    return result


def encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode()


def digest(value):
    return hashlib.sha256(
        value if isinstance(value, bytes) else encode(value)
    ).hexdigest()


def printable(value):
    """True for a text without control characters and line breaks. Each space of Unicode counts as printable."""
    return type(value) is str and all(char.isprintable() or unicodedata.category(char) == "Zs" for char in value)


def text(value, strict=False):
    """Return a text without control characters. An ID, a path or another key is strict: it holds no special space."""
    require(isinstance(value, str) and value.strip() and (value.isprintable() if strict else printable(value)),
            "expected text")
    return value


# The name of an access value with its value, for example `api_key=...`, `"client_secret": "..."` or `Authorization: Basic ...`.
ACCESS_VALUE = re.compile(
    r"(?:token|pass(?:word|wd|phrase)|\bpwd|(?:db|user)_?pass|mot de passe|secret|credentials?|bearer"
    r"|(?:api|access|private|secret|auth|encryption|signing)[ _-]?key)[\\\"']*\s*[=:]\s*[\\\"']*[^\s\\\"',;]"
    r"|\b(?:proxy-)?authorization[\\\"']*\s*[=:]\s*[\\\"']*(?:basic|bearer|digest|token)\s+\S|\bbearer\s+\S"
    r"|\b(?:sk|pk|rk)-[a-z0-9_-]*[a-z0-9]{6}|\b(?:gh[opsu]|github_pat|glpat|xox[abprs])[_-][a-z0-9]{6}", re.I)


def private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.stat()
    require(
        path.resolve() == path and st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "state directory must be direct and owner-private",
    )
    return path


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def remove_stopped_writes(path):
    """Remove each temporary file that `save` left for this path. The caller holds the lock of the path, so its writer ended."""
    for left in path.parent.glob(f".{path.name}.*.tmp"):
        try:
            info = left.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1:
                left.unlink()
        except OSError:
            continue  # The file stays. It has no effect on the journal.


def candidate_name(claim):
    """The name of the output candidate of one claim. A recovery finds the file from the claim in the journal."""
    return f".eng-sk-{claim[:24]}.pending"


def stage_publication(path, data, claim=None):
    """Write and sync a private candidate on the target filesystem."""
    if claim is None:
        fd, name = tempfile.mkstemp(prefix=".eng-sk-", suffix=".pending", dir=path.parent)
        candidate = Path(name)
    else:
        candidate = path.with_name(candidate_name(claim))
        fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
        return dict(candidate=candidate.name, device=info.st_dev, inode=info.st_ino,
                    digest=digest(data))
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise


def remove_candidate(path, claim):
    """Remove the candidate that an ended run of this claim left beside its target. Return its name, or None."""
    candidate = path.with_name(candidate_name(claim))
    try:
        info = candidate.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        return None
    candidate.unlink()
    return candidate.name


def publication_matches(path, receipt):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        return (stat.S_ISREG(info.st_mode) and info.st_dev == receipt["device"]
                and info.st_ino == receipt["inode"] and digest(stream.read()) == receipt["digest"])


def publish_candidate(path, receipt):
    name = Path(text(receipt["candidate"], strict=True))
    require(name.name == str(name) and name.name.startswith(".eng-sk-") and name.suffix == ".pending",
            "invalid prepared publication locator")
    candidate = path.with_name(name.name)
    require(publication_matches(candidate, receipt), "prepared output file missing or changed")
    os.replace(candidate, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


STAGE_JOURNAL = (
    "decision_routes",
    "decision_active",
    "decision_events",
    "stage_handoffs",
    "stage_results",
    "conflict_events",
    "decision_preferences",
    "decision_rules",
    "decision_goals",
    "goal_revisions",
    "goal_transitions",
    "goal_deliveries",
    "decision_records",
    "reported_work",
)


def project_binding(directory):
    directory = Path(directory).resolve(strict=True)
    for project in (directory, *directory.parents):
        binding = project / ".engineering-skills/binding.json"
        if binding.exists() or binding.is_symlink():
            require(binding.resolve() == binding and binding.is_file(), "ambiguous project binding")
            return binding
    return None


# The fields of a binding that select and check the runtime, with their types.
BINDING_FIELDS = dict(package_version=str, runtime_path=str, code_binding_version=int, runtime_helper_sha256=str, scope=str,
                      code_sha256=dict)
BINDER = "installers/multiclient/adapter/bind_runtime.py"


def binding_damage(binding, without=()):
    """The damage of a binding file with the command that writes it again, or an empty text. without: fields that the caller never needs.

    A folder without a binding and without run.py belongs to no bound project. A binding of a package before the code binding
    names its database and no code_binding_version, and its own runtime checks it."""
    data = None
    try:
        data = json.loads(binding.read_bytes())
    except FileNotFoundError:
        damage = "the file is absent" if binding.with_name("run.py").is_file() else ""
    except (OSError, ValueError, RecursionError) as error:
        damage = f"no program can read the file as JSON: {error}"
    else:
        if not isinstance(data, dict):
            damage = "the file holds no JSON object"
        elif "code_binding_version" not in data and data.keys() & {"installed_kb_sha256", "database_sha256"}:
            damage = ""
        else:       # an earlier installer wrote no code_sha256
            damage = ", ".join(f"the field {name} {'has a wrong type' if name in data else 'is absent'}"
                               for name, kind in BINDING_FIELDS.items() if name not in without and type(data.get(name, {})) is not kind)
    return f"{binding}: {damage}. {binding_command(binding, data)}" if damage else ""


def binding_command(binding, data):
    """The sentences with the command that writes a binding again. They choose a version only when the file or the folder proves it.

    installers/*/adapter/run.py stand alone in a project and give the same command."""
    runtimes = sorted((path for path in binding.with_name("runtime").glob("*") if (path / BINDER).is_file()),
                      key=lambda path: path.stat().st_mtime)
    recorded = data.get("runtime_path") if isinstance(data, dict) else None
    proved = [path for path in runtimes if f".engineering-skills/runtime/{path.name}" == recorded] or runtimes
    name = proved[0].name if len(proved) == 1 else "VERSION"
    runtime = f".engineering-skills/runtime/{name}" if runtimes else str(Path(__file__).resolve().parents[1])
    kept = f".engineering-skills/replaced-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    files = [f".engineering-skills/{path.name}" for path in (binding, binding.with_name("run.py")) if path.is_file()]
    command = " && ".join([shlex.join(["cd", str(binding.parent.parent)]), shlex.join(["mkdir", kept]), shlex.join(["mv", *files, kept]),
                           shlex.join([sys.executable, "-B", f"{runtime}/{BINDER}", "--project", ".", "--runtime", runtime])])
    choice = "" if name != "VERSION" else (
        f"VERSION in the command is the runtime of this project. The binding does not name it, and {len(runtimes)} runtimes stand in "
        f"{binding.with_name('runtime')}. The newest one is {runtimes[-1].name}. " if runtimes else
        f"No runtime stands in {binding.with_name('runtime')}, so the command installs the package of this program. ")
    return f"{choice}This command keeps the present files in {kept} and writes binding.json again: {command}"


def damaged_binding(directory):
    """The binding with damage that belongs to the project of a folder, or None. An absent binding belongs to the folder of run.py."""
    directory = Path(directory).resolve(strict=True)
    actual = project_binding(directory)
    places = [actual] if actual else [folder / ".engineering-skills/binding.json" for folder in (directory, *directory.parents)]
    return next((place for place in places if binding_damage(place)), None)


def project_root():
    declared = os.environ.get("ENGINEERING_SKILLS_BINDING")
    here = Path.cwd().resolve(strict=True)
    actual = project_binding(here)
    if declared:
        explicit = Path(declared)
        require(explicit.is_absolute() and project_binding(explicit.parent.parent) == explicit
                and (actual is None or actual == explicit), "ambiguous project binding")
        actual = explicit
    actual = actual or damaged_binding(here)
    if actual is None:
        return here
    project = actual.parent.parent
    needed = binding_damage(actual, without=("scope",))
    # A process of the bound runtime needs these fields. Another package needs the folder of the project only.
    require(not (declared and needed), needed)
    damage = binding_damage(actual)
    check_warning(not damage, damage)
    if needed:
        return project
    data = json.loads(actual.read_bytes())
    relative = Path(data["runtime_path"])
    runtime = (project / relative).resolve()
    runner = actual.with_name("run.py")
    require((damage or data.get("scope") == "project") and data.get("code_binding_version") == 1
            and not relative.is_absolute() and ".." not in relative.parts
            and runtime.is_relative_to(project), "invalid project runtime binding")
    verified = runner.resolve() == runner and runner.is_file() and digest(runner.read_bytes()) == data.get("runtime_helper_sha256")
    require(verified, verified or f"unverified project runtime helper {runner}. {binding_command(actual, data)}")
    require(not declared or os.environ.get("ENGINEERING_SKILLS_RUNTIME") == str(runtime),
            "project runtime identity mismatch")
    # TODO: the code after this check must handle the missing value
    check_warning(json.loads((runtime / "engineering-package.json").read_bytes())["version"]
                  == data["package_version"], "project runtime version mismatch")
    return project


# The variable that gives the path of the workspace settings of a project, and its default value.
SETTINGS_VARIABLE, SETTINGS_FILE = "ENGINEERING_SKILLS_WORKSPACE_FILE", ".engineering-skills/workspace.json"
BOARD = "board-cache.json"      # the copy of the board of a workspace, in the private folder of a Store
_NAMED = set()                  # the absent settings files that this process already named


def settings_file(project):
    """The path of the workspace settings of a project. A relative path starts at the project."""
    return Path(project) / Path(os.environ.get(SETTINGS_VARIABLE) or SETTINGS_FILE).expanduser()


def settings_name(project):
    """The path of settings_file for a text: relative for a file inside the project."""
    path = settings_file(project)
    return str(path.relative_to(project) if path.is_relative_to(project) else path)


_LOCAL_ONLY = 0     # a count for the process: a hook can read the state in more than one thread


@contextmanager
def local_only():
    """Ask no server for the work state inside this block. A hook waits for no server, and its change stays in the local file."""
    global _LOCAL_ONLY
    _LOCAL_ONLY += 1
    try:
        yield
    finally:
        _LOCAL_ONLY -= 1


def asks_server():
    return not _LOCAL_ONLY


def state_connection(base, name, *, write=False, timeout=60):
    """A connection to one SQLite state file in the private folder of a Store, or None for a read of an absent file.

    A file of the owner that another user can read gets the rights 0600 and a warning, and the work goes on."""
    path = base / name
    if write:
        private(base)
        os.close(os.open(path, os.O_CREAT | os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600))
    elif not os.path.lexists(path):
        return None
    folder, info = base.stat(), path.lstat()
    rights = stat.S_IMODE(info.st_mode)
    require(path.parent.resolve() == base and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and all(row.st_uid == os.getuid() for row in (folder, info)) and not folder.st_mode & 0o077,
            f"a state file must be direct and owner-private: {name} has the rights {rights:04o}, "
            f"its folder has {stat.S_IMODE(folder.st_mode):04o}")
    if rights & 0o077:
        path.chmod(0o600)       # The folder of the owner is private, so no other user can replace the file here.
        check_warning(False, f"the state file {name} had the rights {rights:04o}. It has 0600 now")
    return open_database(path, 'rw' if write else 'ro', wait=timeout)


@contextmanager
def state_database(base, name, **options):
    """state_connection for one block. The caller commits."""
    db = state_connection(base, name, **options)
    try:
        yield db
    finally:
        if db is not None:
            db.close()


class Store:
    """The interface of the work state: read_state, snapshot, transaction, hold_claims, history and mark. The function
    state_connection opens each state file of SQLite.

    The state stands in the file state.json. With `work_state` `postgresql` in the file of settings_file, the class WorkState
    of harness/workspace.py keeps the tasks, decisions and goals on the server, and the file keeps the settings and each private record.
    """

    def __init__(self, project=None, session=None):
        self.project = Path(project).resolve(strict=True) if project is not None else project_root()
        require(self.project.is_dir(), "choose a project directory")
        if session is not None:
            text(session, strict=True)
        self.actor = str(os.getuid())
        self.session = session
        self.key = digest([self.actor, str(self.project)])
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        require(base.is_absolute(), "use an absolute state directory")
        self.base = base / "engineering-skills" / self.key
        self._work = None

    def empty(self):
        return dict(
            version=1,
            preferences={},
            sessions={},
            providers={},
            services={},
            models={},
            attempts={},
            active={},
            history=[],
            stages={},
            jobs={},
            quarantine=[],
            confirmations={},
            generation=0,
            events=[],
            budget={},
            conflict_events={},
            decision_preferences={},
            decision_rules={},
            decision_goals={},
            decision_records={},
            reported_work={},
        )

    def work(self):
        """The server form of this project, or None for a project whose work state stands in the file."""
        path = settings_file(self.project)
        try:
            info = os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            self.forget_board()
            if os.environ.get(SETTINGS_VARIABLE) and asks_server() and path not in _NAMED:
                _NAMED.add(path)
                print(f"work state: {SETTINGS_VARIABLE} names no file: {settings_name(self.project)}. This command uses state.json and no workspace",
                      file=sys.stderr, flush=True)
            return None
        stamp = path, info.st_ino, info.st_mtime_ns, info.st_size
        if self._work is None or self._work[0] != stamp:
            from . import workspace

            self._work = stamp, workspace.WorkState.of(self)
        return self._work[1]

    def forget_board(self):
        """Remove the shared rows from this computer. The own work state stays."""
        try:
            (self.base / BOARD).unlink(missing_ok=True)
        except OSError as error:
            print(f"work state: the copy of the board stays on this computer ({type(error).__name__})", file=sys.stderr, flush=True)

    def read_state(self):
        try:
            work = self.work()
        except ImportError:     # the hook package of a client holds no harness/workspace.py: the file gives the settings
            return dict(self.empty(), **self.read_file())
        return self.read_file() if work is None else work.read()

    def history(self, kind=None, ident=None, limit=1000):
        """The changes of the records of this project. The file form keeps the present records only."""
        work = self.work()
        return dict(kept=False, rows=[], total=None, reason="state.json keeps no list of changes") if work is None else work.history(kind, ident, limit)

    def mark(self):
        """A value that changes with each change of the state. An absent state raises FileNotFoundError."""
        work = self.work()
        return self.file_mark() if work is None else work.mark()

    def file_mark(self):
        info = os.stat(self.base / "state.json")
        return info.st_ino, info.st_mtime_ns

    def read_file(self):
        path = self.base / "state.json"
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            require(not self.base.is_symlink(), "invalid state directory")
            return self.empty()
        with os.fdopen(fd, "rb") as stream:
            directory = self.base.stat()
            journal = os.fstat(stream.fileno())
            require(
                self.base.resolve() == self.base
                and stat.S_ISREG(journal.st_mode)
                and all(item.st_uid == os.getuid() and not item.st_mode & 0o077
                        for item in (directory, journal)),
                "state must be direct and owner-private",
            )
            state = json.load(stream, object_pairs_hook=unique_object)
        require(state["version"] == 1, "unsupported journal version")
        return state

    def snapshot(self):
        """Read a complete journal revision without creating or migrating state files."""
        state = self.read_state()
        for key in STAGE_JOURNAL:
            state.setdefault(key, {})
        return state

    @contextmanager
    def hold_claims(self):
        """Lock one file for each claim of this process. The system frees the lock when the process ends, also after a kill."""
        held = []

        def take(claim):
            private(self.base)
            private(self.base / "claims")
            path = self.base / "claims" / f"{claim}.lock"
            stream = open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+")
            held.append((path, stream))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)

        try:
            yield take
        finally:
            for path, stream in held:
                path.unlink(missing_ok=True)
                stream.close()

    def claim_state(self, job):
        """Return RUNNING while the process of a claim works and ENDED after its end.

        UNKNOWN names a claim of an earlier version: it stores no process.
        """
        if not job.get("runner_process"):
            return "UNKNOWN"
        try:
            fd = os.open(self.base / "claims" / f"{job['claim']}.lock", os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return "ENDED"
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return "ENDED"
        except BlockingIOError:
            return "RUNNING"
        finally:
            os.close(fd)

    def remove_ended_claims(self):
        """Remove each lock file that no process holds. A run takes its lock inside a transaction, so none is half made."""
        for path in (self.base / "claims").glob("*.lock"):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    info = os.fstat(fd)
                    if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1:
                        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        path.unlink()
                finally:
                    os.close(fd)
            except OSError:
                continue  # A process holds the lock, or the file is no lock file of this user.

    @contextmanager
    def lock(self, name="state.lock"):
        private(self.base)
        fd = os.open(self.base / name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield

    @contextmanager
    def transaction(self):
        if (work := self.work()) is not None:
            with work.transaction() as state:
                yield state
            return
        with self.lock():
            remove_stopped_writes(self.base / "state.json")
            self.remove_ended_claims()
            state = self.read_file()
            before = digest(state)
            for key in STAGE_JOURNAL:
                state.setdefault(key, {})
            yield state
            if digest(state) != before:
                self.write_file(state)

    def write_file(self, state):
        data = encode(state)
        try:
            save(self.base / "state.json", data)
        except OSError as error:
            error.journal_write = True
            raise


RECALL_KEYS = ("object", "purpose", "stage", "input_revision")
RECALL_CONTEXT_KEYS = ("function", "occurrence", "interface")


def prose_key(value):
    """Match human labels for discovery only. Never normalize a pin, permission or quantity."""
    return unicodedata.normalize("NFC", value.casefold()) if isinstance(value, str) else None


def recall_scope(data, *, purpose=None, stage=None, revision=None):
    """Select the identity fields of a task, without interpreting its title."""
    result = dict(object=data.get("object"), purpose=data.get("purpose", purpose),
                  stage=data.get("stage", stage), input_revision=data.get("input_revision", revision))
    result.update(recall_metadata(data, RECALL_CONTEXT_KEYS))
    return result


def condition_text(value):
    """The value of a condition as text. A quantity shows its unit, and an absent unit has a name."""
    if type(value) is dict and value.keys() == {"value", "unit"}:
        return f"{value['value']} {value['unit'] or '(unit not stated)'}"
    return str(value)


def functional_context(request, sources=(), required=(), differing=()):
    """Compose explicit functional conditions and source conflicts without inference.

    `differing` holds rows with `field`, `value` and `source` of records that serve another condition. The request keeps
    its value, and `competing` names both values with their sources. Two values agree when they are the same number or
    the same quantity: 20 and 20.0, or 5 kN and 5000 N. `unread` names each value that is no text, number, truth value
    or object with `value` and `unit`.
    """
    from . import operations  # noqa: F401  the import puts the folder kb/ on the module path
    from units import equal_values

    identity_keys = {"function", "occurrence", "interface"}
    request_conditions = request.get("conditions", {})
    keys = set(required) | identity_keys
    if isinstance(request_conditions, dict):
        keys.update(request_conditions)
    for _, values in sources:
        if isinstance(values, dict) and isinstance(values.get("conditions"), dict):
            keys.update(values["conditions"])
    keys = tuple(sorted(keys))
    candidates, unread = {key: [] for key in keys}, []
    for label, values in [("request.conditions", request.get("conditions", {})),
                          ("request.input", request.get("input", {})), *sources]:
        if not isinstance(values, dict):
            continue
        nested = values.get("conditions") if isinstance(values.get("conditions"), dict) else {}
        for key in keys:
            value = values.get(key, nested.get(key))
            if type(value) in (str, int, float, bool) or type(value) is dict and value.keys() == {"value", "unit"}:
                candidates[key].append(dict(value=value, source=label))
            elif value is not None:
                unread.append(dict(field=key, source=label, reason="unsupported value type"))
    conditions, competing, references = {}, {}, []
    for key, rows in candidates.items():
        if rows and all(equal_values(rows[0]["value"], row["value"]) for row in rows[1:]):
            conditions[key] = rows[0]["value"]
            references.extend(dict(field=key, source=row["source"]) for row in rows)
        elif rows:
            competing[key] = rows
    for row in differing:
        key = row["field"]
        competing.setdefault(key, list(candidates.get(key, ()))).append(dict(value=row["value"], source=row["source"]))
    missing = sorted(key for key in required if key not in conditions)
    return dict(conditions=conditions, sources=references, competing=competing, missing=missing,
                **(dict(unread=unread) if unread else {}))


def session_option(session):
    """Return the words that select a session in a command. A name such as `-x` needs the form with `=`."""
    if not session:
        return []
    return [f"--session={session}"] if session.startswith("-") else ["--session", session]


def recall_metadata(value, keys):
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in keys if key in value and
            (value[key] is None or type(value[key]) in (str, int, float, bool))}


def reference_identity(kind, ident, revision, original):
    return dict(kind=kind, id=ident, revision=revision, digest=digest(original))


def recall_pointer_key(ref):
    return digest([ref["kind"], ref["id"], ref["revision"]])


def recall_namespace(state):
    optional = state.get("phase1", {"version": 1, "references": {}})
    if (type(optional) is not dict or type(optional.get("version")) is not int
            or optional["version"] != 1 or type(optional.get("references")) is not dict):
        return {}, "unsupported or malformed phase1 references"
    return optional["references"], None


def store_reference(store, state, ref, original, scope, source):
    """Register one verified local pointer within a caller's existing transaction."""
    require(ref == reference_identity(ref["kind"], ref["id"], ref["revision"], original),
            "original reference digest differs")
    refs, error = recall_namespace(state)
    require(error is None, error)
    key = recall_pointer_key(ref)
    pointer = dict(reference=ref, project=store.key, session=store.session,
                   scope=recall_metadata(scope, RECALL_KEYS), source=source)
    if key in refs:
        require(refs[key] == pointer, "local reference identity conflict")
    else:
        state.setdefault("phase1", {"version": 1, "references": {}})["references"][key] = pointer
    return pointer


# Words that carry the grammar, the courtesy or the action of a request. They identify no object.
FUNCTION_WORDS = frozenset("""
a about after again all already also an and any are as at be because been before both but by can check compare continue
correct could did discuss do does done each examine execute explain find finish fix for from get give had has have help
here how i if in inspect into is it its last let look made make me more my need new no not now of off on once one only
open or our out over plan please prepare previous propose read redo repair resume retry review same search see should
show so solve some start still tell than that the their them then there these they this those to too try under until up
update us use verify was we were what when where which why will with work would you your
bonjour bonsoir evening good hello hey hi merci morning non ok okay oui salut thank thanks yes
au aussi autre aux avec avons c ce cela ces cet cette chercher comment comparer corrige corriger d dans de des deux du
elle en encore est et etait examine examiner expliquer faire fait faut il j je l la le les leur lire mais me mes mon
montre montrer n ne nos notre nous on ou ouvrir par pas plus pour pourquoi prepare preparer qu quand que quel quelle qui
refaire regarde regarder reprendre reprends revoir s sa sans ses si son sont sur t ta te tes toi ton tous tout tu un une
verifie verifier vers vos votre vous y
""".split())
# Words that name a discipline, a representation or a kind of work. Alone they do not separate two objects.
GENERIC_WORDS = frozenset("""
analysis analyse architectural architecture audit cad calculation calcul conception correction defect design dessin
drawing electrical electrique engineer engineering error execution failed failure file geometry ifc investigation issue
maquette mechanical mecanique model modele problem probleme procedure project projet reconstruction report
rapport result reviewer simulation software status step structural structurel structure system systeme task tache test
""".split())
# A number after one of these words names a state of an object, not another object.
STATE_WORDS = frozenset("attempt edition essai etape page rev revision run step v version".split())
LABEL_WORDS = frozenset("n nr no nos num number numbers numero numeros nummer".split())
RANGE_WORDS = frozenset("a au bis through thru to \u5230 \u81f3".split())
LIMIT_WORDS = frozenset("between de entre from von zwischen".split())
JOINING_WORDS = LIMIT_WORDS | frozenset("also and as et maybe or ou perhaps plus possibly then to und well \u53ca \u548c \u6216 \u4e0e \u8207".split())
RANGE_SIGNS = frozenset(("-", "..", "...", "~"))
DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-") | {0x2044: "/"}
NUMBER = re.compile(r"(?:(?<![^\s(=,;:])-)?\d+(?:[.,:/\-]\d+)*")
DATE = re.compile(r"\d{4}([-/])\d{1,2}\1\d{1,2}|\d{1,2}([-/])\d{1,2}\2\d{4}")
# A sign after a number that makes it a designation: 3\u53f7 is "number 3".
COUNTERS = frozenset("\u53f7\u865f\u756a\ud638\ubc88")
# An IPv4 address is one word: its four numbers name nothing alone. A letter can touch it: `v1.2.3.4`, `10.0.0.7\u4e0a`.
ADDRESS = r"(?<![\d.])(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9]?[0-9])\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9]?[0-9])(?!\d|\.\d)"
ObjectTerm = namedtuple("ObjectTerm", "text gap script number")
# `basis` tells how a number belongs to the word when it does not follow the word directly.
Identifier = namedtuple("Identifier", "word number suffix code basis span source")


def _script(char):
    """Return the group of a letter: a script without spaces between words keeps its own group."""
    if not (char.isalpha() or unicodedata.category(char)[0] == "M"):
        return None
    code = ord(char)
    if 0x3040 <= code <= 0x309F:
        return "hiragana"
    if 0x30A0 <= code <= 0x30FF or 0x31F0 <= code <= 0x31FF:
        return "katakana"
    if 0x3005 <= code <= 0x3007 or 0x3400 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0x20000 <= code <= 0x3FFFF:
        return "han"
    if 0x0E00 <= code <= 0x0EFF or 0x1000 <= code <= 0x109F or 0x1780 <= code <= 0x17FF or 0xAC00 <= code <= 0xD7AF:
        return "unspaced"
    return "word"


def search_key(value):
    """Fold letter case, width, accents and dashes for a comparison of words. The caller keeps the source spelling."""
    key = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", value).translate(DASHES).casefold())
    return unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", key))


def object_terms(value):
    """Split a text into search terms. The caller keeps the source spelling; no term replaces it."""
    key = search_key(value)
    terms, last = [], 0

    def add(text, start, script, number=False):
        nonlocal last
        terms.append(ObjectTerm(text, key[last:start], script, number))
        last = start + len(raw)

    def words(start, end):
        nonlocal raw
        for script, group in groupby(range(start, end), key=lambda index: _script(key[index])):
            span = list(group)
            raw = key[span[0]:span[-1] + 1]
            begin = span[0]
            if begin == start and start and key[start - 1].isdecimal() and raw[0] in COUNTERS and len(raw) > 1:
                rest, raw = raw[1:], raw[0]
                add(raw, begin, script)
                begin, raw = begin + 1, rest
            if script and not (script == "hiragana" and len(raw) == 1):
                add(raw, begin, script)

    raw, position = "", 0
    for found in NUMBER.finditer(key):
        words(position, found.start())
        raw = found[0]
        # 04 and 4 agree. A sign or a separator inside the number stays: 1.5 and 1-5 differ.
        plain = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in raw)
        plain = re.sub(r"(?<![\d.,:])0+(?=\d)", "", plain)
        add(plain, found.start(), "number", True)
        position = found.end()
    words(position, len(key))
    return terms


def _decimals(number):
    """Return the spellings of one number: 1,5 can mean 1.5, and 1,000 can mean 1000."""
    result = {number}
    if re.fullmatch(r"-?\d+,\d+", number):
        result.add(number.replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", number):
        result.add(number.replace(",", ""))
    return result


def _whole(number):
    return int(number) if number.isdecimal() and len(number) <= 18 else None


@lru_cache(maxsize=4096)
def _readings(number):
    """Return the values and the ranges that a written number can mean: 4/5, 4,5 and 4-6 can name several objects."""
    values, spans = _decimals(number), []
    sign = next((sign for sign in ",/-" if sign in number), None)
    if sign and not number.startswith("-") and not DATE.fullmatch(number):
        parts = [part.lstrip("0") or "0" if part.isdecimal() else part for part in number.split(sign)]
        for part in parts:
            more, ranges = _readings(part)
            values |= more
            spans += ranges
        ends = [_whole(part) for part in parts]
        if sign == "-" and len(parts) == 2 and None not in ends and ends[0] < ends[1]:
            spans.append(tuple(ends))
    return frozenset(values), tuple(spans)


def _same_number(left, right):
    """True when two identifiers can mean one number. The caller names a difference in the spelling."""
    if left.number == right.number:
        return True
    # An address with a port or a prefix length names the address too: 10.0.0.7:8080 and 10.0.0.7/24. Two ports differ.
    if any(re.fullmatch(ADDRESS, one.number) and other.number.startswith((one.number + ":", one.number + "/"))
           for one, other in ((left, right), (right, left))):
        return True
    (values, spans), (others, ranges) = (
        (frozenset(), (row.span,)) if row.span else _readings(row.number) for row in (left, right))

    def inside(numbers, limits):
        return limits and any(low <= value <= high for value in map(_whole, numbers) if value is not None
                              for low, high in limits)

    return bool(values & others or inside(values, ranges) or inside(others, spans)
                or any(low <= end and start <= high for low, high in spans for start, end in ranges))


def _identifiers(terms):
    """Return each number with the name of its object.

    Bay 04 gives a name with a number. P-101A gives a code: its letters name no object without the number.
    A list and a range give each number that they hold: "bays 1, 2 and 3", "bays 4 to 6".
    """
    result = []

    def suffix_at(index):
        term = terms[index] if 0 < index < len(terms) else None
        return term.text if (term and term.gap == "" and terms[index - 1].number and term.script == "word"
                             and len(term.text) <= 2) else ""

    def numeric(index):
        """The term is a number, or the letter or the counter that ends one."""
        return index >= 0 and (terms[index].number or bool(suffix_at(index)) or (
            index > 0 and terms[index].text in COUNTERS and terms[index].gap == "" and terms[index - 1].number))

    def joins(index):
        return numeric(index - 1) and (terms[index].text in JOINING_WORDS or terms[index].text in RANGE_WORDS)

    def low_end(index, word, direct):
        """Return the position of the first number when a range ends at this number."""
        second = index
        if index and (terms[index - 1].text == word or terms[index - 1].text in LABEL_WORDS):
            second -= 1
        low = None
        if numeric(second - 1) and terms[second].gap.strip() in RANGE_SIGNS and not (direct and second == index):
            low = second - 1
        elif second > 1 and numeric(second - 2):
            joint, first = terms[second - 1].text, second - 2 if terms[second - 2].number else second - 3
            before = first - 1
            if before > 0 and terms[before].text == word:
                before -= 1
            if joint in RANGE_WORDS or joint in {"and", "et", "und"} and before >= 0 and (
                    terms[before].text in {"between", "entre", "zwischen"}):
                low = first
        return low if low is None or terms[low].number else low - 1

    # The position of the word before each run of numbers and joining words.
    heads = [-1]
    for index, term in enumerate(terms):
        skipped = numeric(index) or joins(index) or term.text in LABEL_WORDS or term.text in JOINING_WORDS
        heads.append(heads[-1] if skipped else index)
        if not term.number:
            continue
        suffix, previous = suffix_at(index + 1), index - 1
        word, code, basis = None, False, ""
        direct = previous >= 0 and not terms[previous].number and term.gap in {"", "-", "_"} and not joins(previous)
        if direct:
            word, code = terms[previous].text, len(terms[previous].text) <= 3
        else:
            previous = heads[index]
            if previous >= 0 and terms[previous].text not in FUNCTION_WORDS:
                word = terms[previous].text
                # In "bay 04, 2 defects" the number 2 can also count defects. The reason of the match names the list.
                basis = "list" if previous < index - 1 and numeric(index - 1) else ""
        # v3 is a version. V-3 is a code.
        if word and (word not in STATE_WORDS or word == "v" and term.gap == "-"):
            result.append(Identifier(word, term.text, suffix, code, basis, None, frozenset({term.text})))
            low = low_end(index, word, direct)
            ends = (None, None) if low is None else (_whole(terms[low].text), _whole(term.text))
            if None not in ends and ends[0] < ends[1]:
                result.append(Identifier(word, f"{ends[0]} to {ends[1]}", "", code, "range", ends,
                                         frozenset(row.text for row in terms[low:index + 1])))
        # The number can stand before the name: "3\u53f7\u6c34\u6cf5" and "\u6c34\u6cf53\u53f7" name one pump.
        after = index + 1
        counter = after < len(terms) and terms[after].text in COUNTERS and numeric(after)
        after += counter
        if (counter or index and terms[index - 1].text.endswith("\u7b2c")) and after < len(terms) and (
                terms[after].script not in {"word", "number"} and terms[after].gap.strip() == ""):
            result.append(Identifier(terms[after].text, term.text, "", False, "order" if word else "", None,
                                     frozenset({term.text})))
    return result


def _word_forms(word):
    return {word} | {word[:-len(ending)] for ending, least in
                     (("s", 3), ("es", 4), ("ed", 4), ("ing", 4), ("ion", 5), ("e", 5))
                     if word.endswith(ending) and len(word) - len(ending) >= least}


def _one_edit(left, right):
    """One insertion, deletion, replacement or exchange of two neighbours separates the words."""
    if len(left) > len(right):
        left, right = right, left
    if len(right) < 5 or len(left) < 4 or len(right) - len(left) > 1:
        return False
    at = next((index for index, pair in enumerate(zip(left, right)) if pair[0] != pair[1]), len(left))
    if len(left) < len(right):
        return left[at:] == right[at + 1:]
    return left[at + 1:] == right[at + 1:] or (
        left[at:at + 2] == right[at:at + 2][::-1] and left[at + 2:] == right[at + 2:])


def names_object(clauses, ignored=FUNCTION_WORDS):
    """A request can name an object when one word is more than grammar, courtesy or action."""
    return any(term.text not in ignored for clause in clauses for term in object_terms(clause))


RESTRICTED = 5
NAMED = "the request names the object"


class RelatedObjects(dict):
    """Give the match of each recorded object with one request. The first read of an object computes its match.

    `subjects` holds the clauses without their restrictions, when a clause has one.
    """

    def __init__(self, clauses, originals=(), subjects=None):
        super().__init__()
        self.subject = None if subjects is None else RelatedObjects(subjects)
        self.clauses = clauses
        self._quantities = None
        self.terms = [object_terms(clause) for clause in clauses]
        self.identifiers = [row for terms in self.terms for row in _identifiers(terms)]
        self.words = {term.text: term for terms in self.terms for term in terms}
        self.forms = {}
        for text, term in self.words.items():
            if term.script == "word":
                for form in _word_forms(text):
                    self.forms.setdefault(form, set()).add(text)
        self.same = {tuple(term.text for term in object_terms(text))
                     for text in (*clauses, *originals, ". ".join(originals))} - {()}
        self.agreement = {}
        self.used = set()
        self.recorded = set()

    def agree(self, term):
        """Return the agreeing terms of the request and True when they agree by spelling only."""
        key = (term.text, term.script)
        if key not in self.agreement:
            found, close = set(), False
            if term.text in self.words:
                found = {term.text}
            elif term.script == "word":
                found = set().union(*(self.forms.get(form, ()) for form in _word_forms(term.text)))
                if not found:
                    found = {text for text, other in self.words.items()
                             if other.script == "word" and _one_edit(term.text, text)}
                    close = bool(found)
            elif not term.number and len(term.text) > 1:
                found = {text for text, other in self.words.items()
                         if other.script == term.script and term.text in text}
            elif term.number:
                found = {text for text, other in self.words.items()
                         if other.number and _decimals(text) & _decimals(term.text)}
            self.agreement[key] = found, close
        return self.agreement[key]

    def incomplete_name(self, recorded):
        """Return the reason that one common word gives no complete name, or None.

        The record "task recall" gives a request on the part "su-02-recall-replies" the word "recall" alone. The word "task" is
        general, and the request names another object with a number.
        """
        terms = [term for term in object_terms(recorded) if term.number or term.text not in FUNCTION_WORDS]
        kept = [term.text for term in terms if term.text not in GENERIC_WORDS]
        absent = [term.text for term in terms if term.text in GENERIC_WORDS and not self.agree(term)[0]]
        if len(kept) != 1 or not absent or _identifiers(terms):
            return None
        words = set().union(*(self.agree(term)[0] | {term.text} for term in terms))
        others = [f"{row.word} {row.number}{row.suffix}" for row in self.identifiers if row.word not in words and row.basis != "range"]
        return f"the request names {kept[0]} and does not give {', '.join(absent)}; the request names " + ", ".join(
            dict.fromkeys(others)) + ", and the record does not" if others else None

    def quantities(self):
        """Preserve the case of the original request when a shorter command would change a unit."""
        if self._quantities is None:
            from . import operations  # noqa: F401  the import puts the folder kb/ on the module path
            from catalog_ranking import asked

            self._quantities = asked(" ".join(self.clauses))
        return self._quantities

    def unit_match(self, recorded, result):
        """Use the catalogue interpretation after lexical matching. A case alternative grants no exact match."""
        if not self.quantities():
            return result
        from catalog_ranking import SYMBOL, judge, unit_key, unit_name

        matches = [(key, *judge([quantity], recorded)) for quantity in self.quantities() for key in [quantity[1]]]
        warnings = list(dict.fromkeys(text for _, _, notes in matches for text in notes))
        names = [f"{key} ({unit_name(key)})" for key, exact, _ in matches if exact and unit_name(key)]
        if not names and not warnings:
            return result
        if not result:
            # Retry a literal unit alias only when the rest of the name agrees. Keep the original text.
            def canonical(text):
                return search_key(SYMBOL.sub(lambda found: unit_key(found[0]), text))

            if canonical(recorded) not in map(canonical, self.clauses):
                return None
            result = dict(rank=0, reason="same object with a unit alias", terms=[term.text for term in object_terms(recorded)])
        if warnings:
            return dict(result, rank=max(2, result["rank"]), reason="Possible unit interpretation. " + " ".join(warnings))
        return dict(result, reason=result["reason"] + ". Unit interpretation: " + ", ".join(dict.fromkeys(names)))

    def __missing__(self, recorded):
        result = self.unit_match(recorded, self.match(recorded)) if type(recorded) is str else None
        if result and result["rank"] == 1 and (reason := self.incomplete_name(recorded)):
            result = dict(result, rank=3, reason=reason)
        if result and result["rank"] and self.subject is not None:
            detail = result["reason"].removeprefix(NAMED)
            result = self.subject[recorded] or dict(result, rank=RESTRICTED, reason=f"{NAMED} only in a restriction" + (
                "; " * (not detail.startswith(";")) + detail if detail else ""))
        self[recorded] = result
        return result

    def match(self, recorded):
        terms = object_terms(recorded)
        if not terms:
            return None
        if tuple(term.text for term in terms) in self.same:
            self.used.update(term.text for term in terms)
            return dict(rank=0, reason="same object", terms=[term.text for term in terms])
        # The last letter of "Tower A" is a designation and not an article.
        named = [term for index, term in enumerate(terms) if term.number or term.text not in FUNCTION_WORDS
                 or len(term.text) == 1 and 0 < index == len(terms) - 1]
        core = [term for term in named if term.text not in GENERIC_WORDS]
        if all(term.number for term in core):
            core = named
        if all(term.number for term in core):
            core = terms
        shared, different, codes, notes = [], [], set(), []
        for row in _identifiers(terms):
            codes.update({row.word, row.suffix} if row.code else {row.suffix})
            script = next(term.script for term in terms if term.text == row.word)
            names = self.agree(ObjectTerm(row.word, "", script, False))[0]
            others = [other for other in self.identifiers if other.word in names]
            label = f"{row.word} {row.number}{row.suffix}"
            same = [other for other in others if (other.suffix == row.suffix or not other.suffix or not row.suffix)
                    and _same_number(other, row)]
            if same:
                self.recorded.update(same)
                best = min(same, key=lambda other: (other.number != row.number, bool(other.basis)))
                shared.append((label, names | best.source))
                if best.number != row.number:
                    notes.append(f"the request gives {best.number} and the record gives {row.number}")
                elif "list" in (best.basis, row.basis):
                    notes.append(f"number {row.number} read from a list")
            elif others and not row.basis:
                different.append(label)
        # Another number after the same word names another object, unless a second identifier agrees.
        if different and not shared:
            return None
        found = {term.text: self.agree(term) for term in core}
        agreed = [text for text, (names, _) in found.items() if names]
        notes += [f"the request gives {min(found[term.text][0])} and the record gives {term.text}" for term in core
                  if term.number and found[term.text][0] and term.text not in found[term.text][0]]
        words = [term.text for term in core
                 if not term.number and term.text not in codes and (len(term.text) > 1 or term.script != "word")]
        common = [text for text in agreed if text in words]
        if not different and len(agreed) == len(found):
            rank, reason, basis = 1, NAMED, agreed
        elif shared:
            rank, basis = 2, [text for text, _ in shared]
            reason = "shared identifier " + ", ".join(basis)
            if different:
                reason += "; the request names another number than " + ", ".join(different)
        elif common and len(common) == len(words) and not GENERIC_WORDS.issuperset(words):
            rank, basis = 3, common
            missing = [text for text in found if text not in agreed]
            reason = f"the request names {', '.join(common)} and does not give {', '.join(missing)}"
        elif len(common) >= 2 and 2 * len(common) >= len(set(words)) and not (
                self.identifiers and _identifiers(terms)):
            rank, reason, basis = 4, "shared words: " + ", ".join(common), common
        else:
            return None
        close = [text for text in agreed if found[text][1]]
        if close:
            reason += "; similar spelling only: " + ", ".join(close)
        for note in dict.fromkeys(notes):
            reason += "; " + note
        self.used.update(*(found[text][0] for text in agreed), *(names for _, names in shared))
        return dict(rank=rank, reason=reason, terms=basis)

    def short_text(self):
        """Return the terms of the request that gave the matches, in their order."""
        parts = []
        for terms in self.terms:
            for index, term in enumerate(terms):
                suffix = index and terms[index - 1].number and term.gap == "" and terms[index - 1].text in self.used
                if term.text in self.used or suffix:
                    near = parts and index and terms[index - 1].text in self.used
                    sign = near and term.gap.strip() in RANGE_SIGNS
                    parts.append((term.gap if near and term.gap in {"", "-"} or sign else " ") + term.text)
        return "".join(parts).strip()


def object_match(recorded, request):
    """Compare a recorded object with a request: None, or the reason and the terms of the match."""
    return RelatedObjects([request], [request])[recorded]


# A letter, or a sign outside ASCII that is no space: the vowel signs of Hindi and the points of Hebrew are no `\w`.
# A part can hold more than one word. `object_terms` separates them.
PASSAGE_WORD = re.compile(ADDRESS + r"|(?:[^\W\d_]|[^\x00-\x7f\w\s])+|\d+")


class PassageMatch:
    """Find the object of a request in passages of text and in names of files or functions.

    A request holds more words than a file name, and a passage holds more words than a request. The comparison
    runs in both directions and keeps the better rank. The rank gives an order and drops no match.
    """

    def __init__(self, clauses):
        named = [clause for clause in clauses if names_object([clause], FUNCTION_WORDS | GENERIC_WORDS)]
        self.clauses = named or [clause for clause in clauses if names_object([clause])]
        self.request = RelatedObjects(self.clauses)
        terms = [term for clause in self.clauses for term in object_terms(clause) if term.text not in FUNCTION_WORDS]
        words = [term for term in terms if not term.number]
        words = [term for term in words if term.text not in GENERIC_WORDS] or words or terms
        self.words = {term.text for term in words if not term.number}
        self.runs = {term.text for term in words if term.script not in {"word", "number"}}
        self.numbers = {part.lstrip("0") for term in words if term.number for part in re.findall(r"\d+", term.text)}
        self.known = {}

    def candidate(self, passage):
        """True when a passage holds a word that can name the object. A cheap test before the full comparison."""
        words = set(PASSAGE_WORD.findall(search_key(passage)))
        for word in words:
            if word in self.known:
                continue
            if word.isdecimal():
                self.known[word] = "".join(str(unicodedata.decimal(char)) for char in word).lstrip("0") in self.numbers
            elif word[0].isdecimal():
                self.known[word] = any(part.lstrip("0") in self.numbers for part in word.split("."))
            else:
                self.known[word] = any(
                    self.request.agree(term)[0] & self.words or any(term.text in run or run in term.text for run in self.runs)
                    for term in object_terms(word))
        return any(self.known[word] for word in words)

    def __call__(self, passage):
        """Return the best match of one passage, or None."""
        if not self.clauses or not self.candidate(passage):
            return None
        found = [self.request.match(passage)]
        if found[0] and found[0]["rank"] == 1:
            # A line such as "conveyor" holds words of the request and not its complete name.
            found[0]["rank"] = 3
        text = RelatedObjects([passage], [passage])
        for number, clause in enumerate([". ".join(self.clauses), *(self.clauses if len(self.clauses) > 1 else ())]):
            if match := text.match(clause):
                # The passage has the place of the request here, so the two names in the reason change their places.
                reason = re.sub("the (request|record)", lambda word: "the record" if word[1] == "request" else
                                "the request", match["reason"])
                if number:
                    match["rank"], reason = max(match["rank"], RESTRICTED - 1), "one sentence of the request: " + reason
                found.append(dict(match, reason=reason))
        return min((match for match in found if match), key=lambda match: match["rank"], default=None)
