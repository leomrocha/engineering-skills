"""Atomic, user-private state for one project. Workers never receive this directory."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import stat
from pathlib import Path
import tempfile
import unicodedata


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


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


def text(value):
    require(
        isinstance(value, str) and value.strip() and value.isprintable(),
        "expected text",
    )
    return value


def private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.stat()
    require(
        path.resolve() == path and st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "state directory must be direct and owner-private",
    )
    return path


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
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


def stage_publication(path, data):
    """Write and sync a private candidate on the target filesystem."""
    fd, name = tempfile.mkstemp(prefix=".eng-sk-", suffix=".pending", dir=path.parent)
    candidate = Path(name)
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
    name = Path(text(receipt["candidate"]))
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
)


def project_binding(directory):
    directory = Path(directory).resolve(strict=True)
    for project in (directory, *directory.parents):
        binding = project / ".engineering-skills/binding.json"
        if binding.exists() or binding.is_symlink():
            require(binding.resolve() == binding and binding.is_file(), "ambiguous project binding")
            return binding
    return None


def project_root():
    declared = os.environ.get("ENGINEERING_SKILLS_BINDING")
    actual = project_binding(Path.cwd())
    if declared:
        explicit = Path(declared)
        require(explicit.is_absolute() and project_binding(explicit.parent.parent) == explicit
                and (actual is None or actual == explicit), "ambiguous project binding")
        actual = explicit
    if actual:
        data = json.loads(actual.read_bytes())
        relative = Path(data["runtime_path"])
        project = actual.parent.parent
        runtime = (project / relative).resolve()
        runner = actual.with_name("run.py")
        require(data.get("scope") == "project" and data.get("code_binding_version") == 1
                and not relative.is_absolute() and ".." not in relative.parts
                and runtime.is_relative_to(project), "invalid project runtime binding")
        require(runner.resolve() == runner and runner.is_file()
                and digest(runner.read_bytes()) == data.get("runtime_helper_sha256"),
                "unverified project runtime helper")
        require(not declared or os.environ.get("ENGINEERING_SKILLS_RUNTIME") == str(runtime),
                "project runtime identity mismatch")
        require(json.loads((runtime / "engineering-package.json").read_bytes())["version"]
                == data["package_version"], "project runtime version mismatch")
    return actual.parent.parent if actual else Path.cwd().resolve(strict=True)


class Store:
    def __init__(self, project=None, session=None):
        self.project = Path(project).resolve(strict=True) if project is not None else project_root()
        require(self.project.is_dir(), "choose a project directory")
        if session is not None:
            text(session)
        self.actor = str(os.getuid())
        self.session = session
        self.key = digest([self.actor, str(self.project)])
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        require(base.is_absolute(), "use an absolute state directory")
        self.base = base / "engineering-skills" / self.key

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
        )

    def read_state(self):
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
    def transaction(self):
        private(self.base)
        fd = os.open(
            self.base / "state.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = self.base / "state.json"
            state = self.read_state()
            before = digest(state)
            for key in STAGE_JOURNAL:
                state.setdefault(key, {})
            yield state
            if digest(state) != before:
                data = encode(state)
                try:
                    save(path, data)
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


def functional_context(request, sources=(), required=()):
    """Compose explicit functional conditions and source conflicts without inference."""
    identity_keys = {"function", "occurrence", "interface"}
    request_conditions = request.get("conditions", {})
    keys = set(required) | identity_keys
    if isinstance(request_conditions, dict):
        keys.update(request_conditions)
    for _, values in sources:
        if isinstance(values, dict) and isinstance(values.get("conditions"), dict):
            keys.update(values["conditions"])
    keys = tuple(sorted(keys))
    candidates = {key: [] for key in keys}
    for label, values in [("request.conditions", request.get("conditions", {})),
                          ("request.input", request.get("input", {})), *sources]:
        if not isinstance(values, dict):
            continue
        nested = values.get("conditions") if isinstance(values.get("conditions"), dict) else {}
        for key in keys:
            value = values.get(key, nested.get(key))
            if value is not None and type(value) in (str, int, float, bool):
                candidates[key].append(dict(value=value, source=label))
    conditions, competing, references = {}, {}, []
    for key, rows in candidates.items():
        distinct = {encode(row["value"]) for row in rows}
        if len(distinct) == 1:
            conditions[key] = rows[0]["value"]
            references.extend(dict(field=key, source=row["source"]) for row in rows)
        elif len(distinct) > 1:
            competing[key] = rows
    missing = sorted(key for key in required if key not in conditions)
    return dict(conditions=conditions, sources=references, competing=competing, missing=missing)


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
