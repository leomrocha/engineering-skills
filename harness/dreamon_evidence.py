"""Resolve captured finding references to private journal observations and search the local evidence of a finding."""

import ast
from collections import Counter, defaultdict
from functools import cache
from math import log, sqrt
from pathlib import Path, PurePosixPath
import re
import time

from kb.dreamon_analysis import OBSERVATION_CONSTRAINTS, REMEDY_SCOPE

from . import reported_work
from .checks import check_warning
from .state import digest

FAILURE_FIELDS = ("failure", "cause", "code")


def _fingerprint(item):
    return tuple(reported_work.readable(item.get(field)) for field in FAILURE_FIELDS)


def _new_failures(entry, revision):
    """Match the capture counter and preserve the source array index of each new failure."""
    revisions = entry["revisions"]
    previous = reported_work.present({"revisions": revisions[:revision - 1]})
    current = revisions[revision - 1]["given"]
    prior = reported_work.failure_items(previous)
    new = reported_work.failure_items(current) - prior
    items = reported_work.parts(current, "failures")
    counts = Counter(_fingerprint(item) for _, item in items)
    # The capture counter cannot identify which duplicate index represents an earlier observation.
    ambiguous = {key for key, count in new.items() if count < counts[key]}
    known = [(index, item) for index, item in items
             if new[_fingerprint(item)] and _fingerprint(item) not in ambiguous]
    return current, known, new.total(), sum(new[key] for key in ambiguous)


def _single_file(given, failures):
    files = given.get("files")
    if len(failures) != 1 or type(files) is not list or len(files) != 1:
        return None
    name = reported_work.readable(files[0])
    if name and not reported_work.outside(name):
        if PurePosixPath(name).name and "\\" not in name:
            return name
    return None


def _observation(store, ident, revision, index, ref, event, item, given, component):
    from .engineering_review import project_evidence

    read = reported_work.readable
    correction = read(item.get("correction"))
    scope = dict(requirement=None, revision=None, component=component, conditions=None)
    links = item.get("scope")
    unknown = []
    if type(links) is dict and project_evidence(links, texts=False) is not None:
        for field, value in links.items():
            if field in ("private", "permitted"):
                continue
            try:
                scope.update(_review_scope({field: value}))
            except ValueError:
                unknown.append(field)
                if field == "constraints":
                    visible = project_evidence({field: value}, texts=False).get(field)
                    if visible and visible != value:
                        scope[field] = visible
    elif links is not None:
        unknown.append("scope")
    scope_gap = dict(scope_gap="observation scope contains unverified constraints",
                     unknown_scope_constraints=unknown) if unknown else {}
    evidence = [ref, event] if ref else [f"journal:{ident}@{revision}#{index}"]
    conflicts = _constraint_conflicts(scope, evidence, "observation")
    return dict(
        id="observation:" + digest([store.key, ident, revision, index]),
        source=dict(project=store.key, record_id=ident, revision=revision, observation_index=index, log_ref=ref),
        evidence=evidence,
        statement=read(item.get("failure")), reported_cause=read(item.get("cause")), code=read(item.get("code")),
        prior_remedy=dict(claim=correction, scope=dict(scope)) if correction else None,
        scope=scope, verification_receipts=[], correction_status="reported" if correction else "missing",
        target=None, commit=read(given.get("commit")), time=read(item.get("time")),
        source_status="resolved" if ref else "unresolved", authority="NONE", **scope_gap,
        **({"scope_conflicts": conflicts} if conflicts else {}),
    )


def enrich(store, row, state):
    """Return the trusted source row with its exact, owner-owned observations when available."""
    observations, seen, gaps = [], set(), []
    links = row.get("journal") or ()
    for link in links:
        ref = link.get("log_ref")
        if not ref:
            continue
        ident, revision = link.get("request"), link.get("revision")
        try:
            if type(ident) is not str or type(revision) is not int or revision < 1:
                raise ValueError("invalid journal revision link")
            event = reported_work.event_key(store, ident, revision)
            if (ref not in row.get("refs", ()) or event not in row.get("evidence", ())
                    or event != link.get("event_id", event)):
                raise ValueError("journal link has no matching capture event")
            entry = reported_work.check_entry(reported_work.entries(state).get(ident))
            if not reported_work.owned(store, entry) or revision > len(entry["revisions"]):
                raise ValueError("foreign or stale journal revision")
            if event in seen:
                continue
            given, failures, total, ambiguous = _new_failures(entry, revision)
            count = link.get("capture_count")
            if count is not None and (type(count) is not int or count != total):
                raise ValueError("capture count differs from the journal revision")
            if not total:
                raise ValueError("journal revision has no new failures")
            seen.add(event)
            if ambiguous:
                gaps.append(dict(log_ref=ref, count=ambiguous, reason="ambiguous failure indexes in journal revision"))
            component = _single_file(given, reported_work.parts(given, "failures"))
            observations.extend(_observation(store, ident, revision, index, ref, event, item, given, component)
                                for index, item in failures)
        except (ValueError, KeyError, TypeError) as error:
            gaps.append(dict(log_ref=ref, reason=str(error)))
    gaps.extend(dict(log_ref=ref, reason="missing or conflicting owned journal revision")
                for ref in row.get("unresolved_journal_refs", ()))
    if observations or gaps:
        return dict(row, observations=observations, observation_gaps=gaps)
    return row


REVIEW_FIELDS = {"observation_id", "evidence", "scope", "remedy_scope", "verification_receipts"}
SCOPE_FIELDS = frozenset((*REMEDY_SCOPE, *OBSERVATION_CONSTRAINTS))
RESULTS = ("PASS", "FAIL", "CONFLICT", "INCONCLUSIVE", "UNKNOWN")


def _review_scope(value):
    from .engineering_review import project_evidence

    if type(value) is not dict or value.keys() - SCOPE_FIELDS:
        raise ValueError("invalid observation review scope")
    if project_evidence(value, texts=False) != value:
        raise ValueError("observation review scope contains restricted evidence")
    constraints = value.get("constraints")
    if constraints is not None and type(constraints) not in (str, dict, list):
        raise ValueError("observation constraints need text, an object or an array")
    for field in ("requirement", "revision", "component"):
        if value.get(field) is not None and not reported_work.readable(value[field]):
            check_warning(False, "invalid observation review scope identity")
            raise ValueError(f"invalid observation scope identity: {field}")
    return value


def _constraint_conflicts(scope, evidence, basis):
    """Retain disagreements when the scope names the same constraint twice."""
    constraints = scope.get("constraints")
    if not isinstance(constraints, dict):
        return []
    return [dict(field=field, source=scope[field], review=constraints[field], basis=basis, evidence=evidence)
            for field in OBSERVATION_CONSTRAINTS if field != "constraints" and scope.get(field) is not None
            and constraints.get(field) is not None and scope[field] != constraints[field]]


def _review_evidence(value):
    references = value if type(value) is list else [value]
    if not references or any(not reported_work.readable(ref) or ref != ref.strip()
                             or reported_work.outside(ref) or "://" in ref or "\\" in ref for ref in references):
        raise ValueError("invalid local observation review evidence locator")
    return list(dict.fromkeys(references))


def _merge_review_scope(original, additions, evidence, basis):
    scope = dict(original)
    conflicts = []
    for field, value in additions.items():
        if value is None:
            continue
        if scope.get(field) is None:
            scope[field] = value
        elif scope[field] != value:
            conflicts.append(dict(field=field, source=scope[field], review=value, basis=basis, evidence=evidence))
    if scope != original:
        conflicts.extend(_constraint_conflicts(scope, evidence, basis))
    return scope, conflicts


def _apply_review(observation, review):
    evidence = _review_evidence(review.get("evidence"))
    additions = _review_scope(review.get("scope", {}))
    scope, conflicts = _merge_review_scope(observation["scope"], additions, evidence, "observation")
    conflicts = [*observation.get("scope_conflicts", []), *conflicts]
    prior = observation["prior_remedy"]
    if "remedy_scope" in review:
        if prior is None:
            raise ValueError("observation review has no reported remedy to scope")
        remedy_scope, differences = _merge_review_scope(
            prior["scope"], _review_scope(review["remedy_scope"]), evidence, "remedy"
        )
        prior = dict(prior, scope=remedy_scope)
        conflicts.extend(differences)
    receipts = list(observation["verification_receipts"])
    supplied = review.get("verification_receipts", [])
    if type(supplied) is not list:
        raise ValueError("invalid observation verification receipts")
    for value in supplied:
        if (type(value) is not dict or value.keys() != {"scope", "evidence", "result"}
                or value["result"] not in RESULTS):
            raise ValueError("invalid observation verification receipt")
        receipt = dict(scope=_review_scope(value["scope"]), evidence=_review_evidence(value["evidence"]),
                       result=value["result"])
        if receipt not in receipts:
            receipts.append(receipt)
    return dict(observation, scope=scope, prior_remedy=prior, verification_receipts=receipts,
                scope_conflicts=conflicts, review_evidence=evidence)


def apply_reviews(source, reviews, *, strict=True):
    """Attach private observation evidence from a caller-validated investigation revision."""
    if type(reviews) is not list:
        raise ValueError("invalid observation reviews")
    observations = source.get("observations", [])
    by_id = {row["id"]: row for row in observations}
    counts = Counter(review["observation_id"] for review in reviews
                     if isinstance(review, dict) and isinstance(review.get("observation_id"), str))
    applied, errors = {}, []
    for index, review in enumerate(reviews):
        ident = review.get("observation_id") if isinstance(review, dict) else None
        try:
            if (not isinstance(ident, str) or review.keys() - REVIEW_FIELDS
                    or ident not in by_id or counts[ident] != 1):
                raise ValueError("unknown or duplicate observation review")
            applied[ident] = _apply_review(by_id[ident], review)
        except ValueError as error:
            if strict:
                raise
            errors.append(dict(observation_id=ident if isinstance(ident, str) else None,
                               review_index=index, reason=str(error)))
    if applied:
        source["observations"] = [applied.get(row["id"], row) for row in observations]
    if errors:
        source["observation_review_gaps"] = errors
    return source


def unlinked_observations(store, state, covered):
    """Read each unlinked owned report index without manufacturing a project log reference."""
    from . import policy

    entries = reported_work.entries(state)
    if not entries:
        return
    access = policy.resolve(store, state)
    if not access["harness"] or "local" not in access["locations"]:
        return
    for ident, entry in entries.items():
        if not isinstance(entry, dict) or not reported_work.owned(store, entry):
            continue
        try:
            entry = reported_work.check_entry(entry)
        except (ValueError, KeyError, TypeError):
            continue
        for revision in range(1, len(entry["revisions"]) + 1):
            given, failures, _, ambiguous = _new_failures(entry, revision)
            reported = reported_work.parts(given, "failures")
            component = _single_file(given, reported)
            known = {index for index, _ in failures}
            candidates = list(failures)
            if ambiguous:
                previous = reported_work.present({"revisions": entry["revisions"][:revision - 1]})
                changes = reported_work.failure_items(given) - reported_work.failure_items(previous)
                candidates += [(index, item) for index, item in reported
                               if index not in known and changes[_fingerprint(item)]]
            for index, item in candidates:
                observation = _observation(store, ident, revision, index, None, None, item, given, component)
                if index not in known:
                    observation["scope_gap"] = "the capture count cannot distinguish identical report indexes"
                if observation["id"] not in covered:
                    yield observation


def observe_check(store, observation_id, scope, item, ticket_id, run_id, operation, *, permit=None):
    """Only trusted host code supplies the callable and independent test inventory."""
    from . import software_checks, policy
    from .engineering_review import project_evidence
    from .state import require
    _review_scope(scope)
    require(all(scope.get(k) for k in REMEDY_SCOPE) and observation_id and
            scope["revision"] == item["software"]["revision"] and
            scope["requirement"] == item["requirement"] and
            scope["component"] == item["subject"] and
            scope["conditions"] == item["conditions"] and
            scope.get("constraints") == item.get("constraints") and
            scope.get("dependencies") == item["software"].get("dependencies"), "wrong check scope")
    def owner(state):
        allowed = policy.resolve(store, state)
        require(allowed["harness"] and "local" in allowed["locations"], "local check unavailable")
        require(permit is None or permit() is None, "current policy denies the check")
        return [store.key, store.actor, store.session]
    principal = owner(store.snapshot())
    ticket, = [t for t in item["software"]["tickets"] if t["id"] == ticket_id]
    record = dict(version=1, principal=principal, observation=observation_id, scope=scope,
                  expected=ticket["expected"], producer="software_checks.observe",
                  operation=ticket["test"], run=run_id, ticket=ticket_id)
    require(project_evidence(record, texts=False) == record, "check registration contains restricted evidence")
    key = digest(record)
    with store.transaction() as state:
        require(owner(state) == principal, "check owner changed")
        checks = state.setdefault("dreamon_checks", {})
        require(key not in checks, "check already registered")
        checks[key] = record
    require(owner(store.snapshot()) == principal, "check owner changed")
    result = software_checks.observe(item, ticket_id, run_id, key, operation)
    if project_evidence(result, texts=False) != result:
        result = {k: v for k, v in result.items() if k not in ("actual", "reason", "receipt")}
        result.update(state="withheld", reason="execution evidence unavailable")
        result["receipt"] = digest(result)
    with store.transaction() as state:
        require(owner(state) == principal and state["dreamon_checks"][key] == record,
                "check registration changed")
        state["dreamon_checks"][key] = dict(record, execution=result)
    return key


def registered_checks(store, state, observation_id=None):
    """Read owner registrations and isolate invalid records from unrelated checks."""
    from .engineering_review import project_evidence
    from . import policy

    keys = {"version", "principal", "observation", "scope", "expected", "producer", "operation", "run", "ticket"}
    checks = state.get("dreamon_checks", {})
    if not checks or not isinstance(checks, dict):
        return
    allowed = policy.resolve(store, state)
    if not allowed["harness"] or "local" not in allowed["locations"]:
        return
    for key, entry in checks.items():
        if (not isinstance(entry, dict) or (observation_id is not None
                and entry.get("observation") != observation_id)):
            continue
        try:
            proof = {k: v for k, v in entry.items() if k != "execution"}
            if (proof.keys() != keys or entry["principal"] != [store.key, store.actor, store.session]
                    or entry["producer"] != "software_checks.observe" or type(entry["version"]) is not int
                    or entry["version"] != 1 or project_evidence(proof, texts=False) != proof or digest(proof) != key):
                continue
            scope = _review_scope(entry["scope"])
            if not all(scope.get(k) for k in REMEDY_SCOPE):
                continue
            if "execution" in entry:
                execution = entry["execution"]
                if (not isinstance(execution, dict) or execution.get("evidence") != key
                        or project_evidence(execution, texts=False) != execution
                        or execution.get("receipt") != digest({k: v for k, v in execution.items() if k != "receipt"})
                        or execution.get("test") != entry["operation"] or execution.get("ticket") != entry["ticket"]
                        or execution.get("run") != entry["run"] or execution.get("revision") != scope["revision"]
                        or execution.get("state") not in ("ran", "error", "skipped", "withheld")):
                    continue
        except (ValueError, KeyError, TypeError):
            continue
        yield key, entry


def resolve_checks(store, state, observation):
    """Derive results from the owner's registration and final reviewed scope."""
    for key, entry in registered_checks(store, state, observation["id"]):
        execution = entry.get("execution")
        if execution is None:
            continue
        outcome = "UNDETERMINED"
        if execution.get("state") == "ran" and "actual" in execution:
            outcome = "PASS" if digest(execution["actual"]) == digest(entry["expected"]) else "FAIL"
        elif execution.get("state") == "error":
            outcome = "FAIL"
        elif execution.get("state") == "withheld":
            outcome = "UNKNOWN"
        scope = entry["scope"]
        props = dict(origin=entry["producer"], origin_verification="owner registration",
                     integrity_verification="registration and execution digests", traceability=key,
                     applicability="MATCH" if scope == observation["scope"]
                     and not observation.get("unknown_scope_constraints") else "UNKNOWN",
                     revision_compatibility=scope["revision"] == observation["scope"].get("revision"),
                     validity="NO_DATE_IN_QUESTION", independence="UNKNOWN",
                     completeness="COMPLETE" if outcome in ("PASS", "FAIL") else "INCOMPLETE",
                     verification_result=outcome, confidence=None)
        yield dict(scope=scope, evidence=[key], result=outcome, properties=props,
                   method=entry["operation"], run=entry["run"], observation_id=observation["id"])


def finalize_checks(store, state, source):
    """Attach independent proof after applying the review of the original evidence."""
    if not source.get("observations"):
        return source
    observations = []
    for row in source["observations"]:
        reported = [receipt for receipt in row.get("verification_receipts", [])
                    if isinstance(receipt, dict) and "properties" not in receipt]
        observations.append(dict(row, verification_receipts=[*reported, *resolve_checks(store, state, row)]))
    return dict(source, observations=observations)


def verify_route_observations(store, row, *, permit=None):
    """Run the registered package verifier once when the reviewed duty exactly matches."""
    from .software_checks import route_inventory_check
    from scripts import package

    observations = [observation for observation in row.get("observations", ())
                    if observation.get("prior_remedy") and not observation.get("scope_conflicts")
                    and not observation.get("unknown_scope_constraints")
                    and observation.get("scope", {}).get("component") == package.ROUTE_SECTIONS]
    if not observations or (permit is not None and permit() is not None):
        return []
    try:
        scope, item, ticket_id, operation = route_inventory_check(store)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    receipts = []
    for observation in observations:
        if scope != observation["scope"] or scope != observation["prior_remedy"].get("scope"):
            continue
        ident = observation["id"]
        if any(record["scope"] == scope for _, record in registered_checks(store, store.snapshot(), ident)):
            continue
        run = digest([ident, scope, ticket_id])
        receipts.append(observe_check(store, ident, scope, item, ticket_id, run, operation, permit=permit))
    return receipts


# Default limits of one search reply. Each reply states the total and how to get the rest. A caller can give None for
# no limit.
SHOWN = 100
STORED = 10     # The database keeps the first locators and the total. The packet of an assignment lists the sources.
CONTEXT_LINES = 20
PROBABLE_TESTS = 5      # A finding shows this number of tests. The field `tests` names the other tests of its files.
FILE_FINDINGS = 40      # A file with more findings joins none of them. The function or the report then decides.
KNOWLEDGE_SECONDS = 10**7     # No limit of this package. A limit of the caller replaces this number.
RECORD_REF = re.compile(r"(?:log:)?([1-9][0-9]*):([1-9][0-9]*)")
COMMIT_REF = re.compile(r"commit:([0-9a-f]{7,64})")
KNOWLEDGE_REF = re.compile(r"knowledge:([^:\s]+):([a-z_]+):(\S+)")
FILE_REF = re.compile(r"(.+?)(?::([1-9][0-9]*)|#([1-9][0-9]*))?")
NAMED_FILE = re.compile(r"(?<![\w./~-])((?:[\w.-]+/)*[\w-][\w.-]*\.[A-Za-z][\w]*|(?:[\w.-]+/)+[\w.-]+)(?:[:#]([1-9][0-9]*))?")
NAMED_CODE = re.compile(r"(?<![\w./-])[A-Za-z_]\w*(?:[._]\w+)+(?![\w/])")
CODE_PLACE = re.compile(NAMED_FILE.pattern + r"(?:\s*\(([^)]*)\))?")      # A file, its line and its functions in brackets.
WORD = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+")      # A part of a name such as `read_limit` or `ReadLimit` is a word.
BLOCK = re.compile(r"^([ \t]*)(?:async )?(def|class) (\w+)", re.M)
SEGMENT = re.compile(r"segment-([0-9]{8})\.jsonl")
RECORD_TEXT = ("subject", "text", "first_failing_step", "expected_behavior", "cause", "repair", "signal", "outcome",
               "component", "case", "same_cause_as")
FACT = ("subject", "predicate", "object")
# An identifier that a program generated. A plain number can separate two causes, so it stays in the text.
GENERATED_ID = re.compile(r"\S*(?<![0-9A-Za-z])(?=[0-9a-f-]*\d)[0-9a-f]{8}[0-9a-f-]*(?![0-9A-Za-z])\S*")
# The name of a check and its item: one word, or the start of a JSON list or object. The log cuts a long item.
CHECKED_ITEM = re.compile(r'(\w+(?:\.\w+)+): (?:\S+|[\[{]["\d\[{].*)', re.DOTALL)
MESSAGE = re.compile(r"observer for \S+ reports|^The writer reported|^A user message gives the signals")     # It states no cause.
UNKNOWN_CAUSE = re.compile(r"observer for \S+ reports \w+\. Evidence event")     # The text states no cause.
# A sentence of a workflow report about a check that did not run, or a question or a tag for the owner. It states no bug.
NOTE = re.compile(
    r"Did not run: [^.]*\.?|[^.:]*: (?:did not run|not (?:run|verified|measured)(?: by me)?)\.?|(?:Owner question|Tag): .*"
    r"|Not (?:verified|measured|run|repeated)(?: again)?(?: by (?:me|this (?:check|stage)))?: [^.]*\.?"
    r"|[^.:;]*\b(?:suites?|tests?|cases?|checks?|comparisons?|measurements?|benchmarks?|modules|Linux|client|session|provider)\b"
    r"[^.:;,]* (?:did not run|(?:was|were) not (?:run|repeated|measured))(?: (?:in|on|with|by|again|after|before)\b[^.:;]*)?\.?",
    re.IGNORECASE)
CLOSED_FOLDERS = {"..", ".git", ".engineering-skills", ".agents", ".codex"}


def flat(value):
    return " ".join(value.split())


@cache
def _stem(word):
    return re.sub(r"(ing|ed|es|s)$", "", word.lower())


def word_counts(text):
    """Count the words of a text without their endings."""
    found = Counter()
    for word, count in Counter(WORD.findall(text)).items():
        if len(word) > 2:
            found[_stem(word)] += count
    return found


def is_test(name):
    return re.fullmatch(r"test_.+|.+[_.]test\.\w+", PurePosixPath(name).name) is not None


def quote_gap(quote, original=None):
    """Return the reason that a quote cannot identify a passage, or None."""
    if not isinstance(quote, str) or not quote.strip():
        return "the field gives no quoted text"
    text = flat(quote)
    if len(re.findall(r"[^\W_]", text)) < 3 or len(text) < 12 and text != flat(original or ""):
        return "the quoted text is too short to identify a passage"
    return None


class ProjectLog:
    """One read of the project log with its records by reference and by case."""

    def __init__(self, store):
        from . import dreamon

        self.diagnostics = []
        with dreamon.open_log(store) as (book, log):
            self.records = dict(log.after(None, diagnostics=self.diagnostics))
        self.gaps = [(book.position(row["first"]), book.position(row["last"]), row)
                     for row in self.diagnostics if row["state"] == "pending"]

        self.cases = defaultdict(list)
        for ref, record in self.records.items():
            if isinstance(record.get("case"), str):
                self.cases[record["case"]].append(ref)

    def gap_at(self, ref):
        position = tuple(map(int, ref.split(":")))
        return next((row for start, end, row in self.gaps if start <= position <= end), None)

    def linked(self, own):
        """Return the records that the given records name, and the records of the same cases."""
        found, waiting = {}, list(own)
        while waiting:
            ref = waiting.pop()
            record = self.records.get(ref)
            if ref in found or record is None:
                continue
            found[ref] = record
            links = record.get("refs") if isinstance(record.get("refs"), dict) else {}
            waiting.extend(name for name in (links.get("previous"),) if isinstance(name, str))
            named = links.get("sources")
            for case in (record.get("case"), record.get("same_cause_as"), *(named if isinstance(named, list) else ())):
                if isinstance(case, str):
                    waiting.extend(self.cases.get(case, ()))
        order = {ref: tuple(map(int, ref.split(":"))) for ref in found}
        return {ref: found[ref] for ref in sorted(found, key=order.get)}


def record_text(record):
    return "\n".join(f"{name}: {record[name]}" for name in RECORD_TEXT if isinstance(record.get(name), str))


class LocalSearch:
    """Search the local sources of one project. One instance reads each file, history and log once."""

    def __init__(self, store, *, knowledge_seconds=KNOWLEDGE_SECONDS):
        self.store = store
        self.knowledge_left = knowledge_seconds
        self.stopped = None         # A DreamOn run gives the function that reads its stop order.
        self.knowledge = {}
        self.texts, self.histories, self.test_lines, self.deletions = {}, {}, {}, {}
        self._log = self._log_key = self._tracked = self._git_key = self._git_folder = self._programs = self._all_tests = None
        self.definitions = {}

    # Sources

    def log(self):
        """Read the project log again only after a change of its state file."""
        from . import dreamon

        info = (dreamon.log_folder(self.store) / "state.json").stat()
        key = (info.st_ino, info.st_mtime_ns, info.st_size)
        if key != self._log_key or self._log.gaps:
            self._log, self._log_key = ProjectLog(self.store), key
        return self._log

    def git(self, *words):
        from . import dreamon

        done = dreamon.git(self.store, "-c", "core.quotepath=off", *words)
        return done.stdout if done.returncode == 0 else None

    def tracked(self):
        """Return the files that Git tracks, or None outside a repository."""
        from . import dreamon

        if not (self.store.project / ".git").exists():
            return None
        if self._git_folder is None:
            found = self.git("rev-parse", "--absolute-git-dir") if dreamon.is_repository(self.store) else None
            if found is None:
                return None
            self._git_folder = Path(found.strip())
        folder, key = self._git_folder, []
        for name in ("index", "HEAD", "logs/HEAD"):
            try:
                key.append((folder / name).stat().st_mtime_ns)
            except OSError:
                key.append(None)
        if self._git_key != key:
            self._git_key, self.histories, self.test_lines, self.deletions = key, {}, {}, {}
            names = self.git("ls-files", "-z")
            self._tracked = None if names is None else frozenset(filter(None, names.split("\0")))
        return self._tracked

    def text(self, name):
        """Return the text of one project file, or None. A file with a NUL byte in its first bytes is a database or another data
        file and holds no text. The caller checks the permission."""
        path = self.store.project / name
        try:
            info = path.stat()
            if path.resolve() != path or not path.is_file():
                return None
            key = (info.st_ino, info.st_mtime_ns, info.st_size)
            if self.texts.get(name, (None,))[0] != key:
                with path.open("rb") as file:
                    first = file.read(8192)
                    self.texts[name] = key, None if b"\0" in first else (first + file.read()).decode("utf-8", errors="replace")
        except OSError:
            return None
        return self.texts[name][1]

    def private_place(self, name):
        # A file system without case distinction opens the same file for each form of the name.
        return "_local" in PurePosixPath(name.casefold()).parts

    def closed(self, name):
        parts = PurePosixPath(name.casefold()).parts
        return (not parts or PurePosixPath(name).is_absolute() or reported_work.outside(name)
                or bool(CLOSED_FOLDERS.intersection(parts)))

    # Records of one finding

    def own_refs(self, row):
        """Return the log references that the finding itself holds."""
        return list(dict.fromkeys(value for name in ("refs", "evidence") for value in row.get(name) or ()
                                  if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", value)))

    def report_refs(self, row):
        """Return the distinct log references of the finding and its linked reports."""
        return list(dict.fromkeys([*self.own_refs(row), *self.own_refs(dict(refs=row.get("same_bug")))]))

    def records(self, row):
        """Return the log records of the finding, of the other reports of its bug and of the same cases."""
        refs = self.report_refs(row)
        return self.log().linked(refs) if refs else {}

    def named_files(self, row, records=None):
        """Return the project files that the finding and its records name, with each named line."""
        if records is None:
            try:
                records = self.records(row)
            except (OSError, ValueError):
                records = {}
        texts = [value for value in (*(row.get("evidence") or ()), row.get("component"), *(row.get("components") or ()),
                                     row.get("text"), row.get("cause")) if isinstance(value, str)]
        texts.extend(record_text(record) for record in records.values())
        found = defaultdict(set)
        for text in texts:
            for name, line in NAMED_FILE.findall(text):
                name = name.rstrip(".")
                if name not in found and (self.closed(name) or not (self.store.project / name).exists()):
                    continue
                found[name].update([int(line)] if line else ())
        return {name: sorted(lines) for name, lines in sorted(found.items())}

    def allowed_file(self, row, name, named=None):
        """Return the reason that a file cannot prove a statement about the finding, or None."""
        if self.closed(name):
            return "source falls outside project evidence scope"
        if self.store.project / name != (self.store.project / name).resolve():
            return "source unavailable at the project locator"
        tracked = self.tracked()
        if any(part.startswith(".") for part in PurePosixPath(name).parts):
            return None if tracked and name in tracked else "source falls outside project evidence scope"
        if tracked and name in tracked:
            return None
        named = self.named_files(row) if named is None else named
        if name in named:
            return None
        if self.private_place(name):
            return "source falls outside project evidence scope: no record of the finding names this private file"
        # Without Git no history separates a project file from a file of the helper.
        return ("Git does not track this file" if tracked is not None else "the project has no Git history") + (
            " and no record of the finding names it")

    # Searches

    def search(self, row):
        """Run each local search for one finding. Return the compact results without the texts."""
        searches, facts = [], []

        def add(name, query, sources=(), **extra):
            sources = list(sources)
            result = extra.pop("result", "FOUND" if sources else "NOT_FOUND")
            searches.append(dict(search=name, query=query, result=result, total=len(sources), sources=sources,
                                 **extra))

        refs, records = self.report_refs(row), {}
        try:
            if refs:
                records = self.records(row)
                add("project log", dict(records=refs, links="previous record, source cases and same case"),
                    ["log:" + ref for ref in records], unreadable=[ref for ref in refs if ref not in records])
                facts = recorded_facts(row, {ref: records[ref] for ref in self.own_refs(row) if ref in records},
                                       all_candidates=True)
            else:
                add("project log", dict(records=[]), result="NOT_APPLICABLE", reason="the finding names no log record")
        except (OSError, ValueError) as error:
            add("project log", dict(records=refs), result="UNAVAILABLE", reason=type(error).__name__ if
                not isinstance(error, ValueError) else str(error))
        named = self.named_files(row, records)
        add("named files", dict(files=list(named)),
            [f"{name}:{line}" if line else name for name, lines in named.items() for line in lines or (None,)
             if not self.allowed_file(row, name, named)])
        tracked = self.tracked()
        public = [name for name in named if not self.private_place(name)]
        if tracked is None:
            for name in ("Git history", "existing tests"):
                add(name, dict(files=public), result="UNAVAILABLE", reason="the project is no Git repository")
        else:
            commits = dict.fromkeys(commit for name in public for commit, _, _ in self.history(name))
            add("Git history", dict(files=public), ["commit:" + commit for commit in commits])
            add("existing tests", dict(files=public), dict.fromkeys(
                f"{name}:{line}" for file in public for name, line, _ in self.tests(file)))
        self.search_knowledge(row, records, add)
        return dict(version=1, searches=searches), facts

    def history(self, name):
        """Return each commit of one tracked file or folder."""
        tracked = self.tracked()
        if name not in self.histories:
            folder = name.rstrip("/") + "/"
            known = tracked and (name in tracked or any(entry.startswith(folder) for entry in tracked))
            log = self.git("log", "--format=%H%x09%cI%x09%s", "--", name) if known else None
            self.histories[name] = [tuple(line.split("\t", 2)) for line in (log or "").splitlines()]
        return self.histories[name]

    def code_files(self, row):
        """Return the tracked programs that a finding names, those of its component first. A name without its folder counts when
        one file of the project has it. A test is no program here."""
        from .passages import PROGRAMS

        tracked = self.tracked() or frozenset()
        if self._programs is None or self._programs[0] is not tracked:
            places = defaultdict(list)
            for name in tracked:
                places[PurePosixPath(name).name].append(name)
            self._programs = tracked, places
        found = {}
        for text in (row.get("component"), row.get("cause"), row.get("text")):
            for name, _ in NAMED_FILE.findall(str(text or "").replace(f"{self.store.project}/", "")):
                same = [name] if name in tracked else self._programs[1].get(PurePosixPath(name).name, ())
                if len(same) == 1 and PurePosixPath(same[0]).suffix in PROGRAMS and not is_test(same[0]):
                    found.setdefault(same[0])
        return list(found)

    def functions(self, name):
        """Return the line numbers of each function of one Python file by its name. Another name is no function."""
        text = self.text(name) if name.endswith(".py") else None
        if self.definitions.get(name, (None,))[0] != text or name not in self.definitions:
            found = {}
            try:
                for node in ast.walk(ast.parse(text or "")):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        found[node.name] = node.lineno, node.end_lineno
            except SyntaxError:
                pass
            self.definitions[name] = text, found
        return self.definitions[name][1]

    def named_functions(self, row, files):
        """Return the functions of these files that a finding names as code: with an underscore, in backticks, before brackets or
        before its line. A column or a program such as `eng_sk` is no function: no file that the finding names defines it."""
        text, found = finding_text(row), []
        for word in dict.fromkeys(re.findall(r"(?<![\w/.-])(?:\w+\.)?([A-Za-z_]\w{2,})\b(?!\.(?:py|md|json)|/)", text)):
            inside = [name for name in files if word in self.functions(name)]
            if len(inside) == 1 and ("_" in word or re.search(
                    rf"`(?:[\w.]*\.)?{word}(?:\([^`]*\))?`|\b{word}\(|\b{word}\b(?=.{{0,12}}\((?:line|lines))", text)):
                found.append((inside[0], word))
        return found

    def work_groups(self, rows, among=None):
        """Put each finding into one group and give the reason: (reason, name, findings). A finding without a partner is alone.

        A reason joins the reading only. Each finding keeps its own answer, its own test and its own commit. `among` holds the
        findings that decide which file has too many of them for a group."""
        files = [self.code_files(row) for row in rows]
        crowded = Counter(names[0] for names in (files if among is None else map(self.code_files, among)) if names)

        def message(place):
            text = finding_text(rows[place])
            return [flat(re.split(r"Evidence event|(?<=signals) |Check the journal", text)[0])[:60]] if MESSAGE.search(text) else []

        reasons = (("same message", message),
                   ("same function", lambda place: [":".join(found) for found in self.named_functions(rows[place], files[place])]),
                   ("same file", lambda place: [name for name in files[place][:1] if crowded[name] <= FILE_FINDINGS]),
                   ("same report", lambda place: filter(None, [report_of(rows[place])])))
        left, found = range(len(rows)), []
        for reason, names in reasons:
            groups, joined = defaultdict(list), set()
            for place in left:
                for name in names(place):
                    groups[name].append(place)
            for name, members in sorted(groups.items(), key=lambda group: -len(group[1])):
                if len(members := [place for place in members if place not in joined]) > 1:
                    joined.update(members)
                    found.append((members[0], reason, name, [rows[place] for place in members]))
            left = [place for place in left if place not in joined]
        found.extend((place, "alone", (files[place] or [None])[0], [rows[place]]) for place in left)
        return [group[1:] for group in sorted(found, key=lambda group: group[0])]

    def deleted_code(self, row):
        """Return each deleted name of the component of a finding with the commit that deleted it, or None when the code stands.

        The component names files and, in brackets, functions. The code is absent when each file is absent, or when the files
        hold at most half of the functions. A file that a commit moved and a function that stands in another file keep the
        finding in the queue. A name without a commit that deleted it proves nothing."""
        from .passages import PROGRAMS

        component = str(row.get("component") or "").replace(f"{self.store.project}/", "")
        places = [(name, words) for name, _, words in CODE_PLACE.findall(component) if PurePosixPath(name).suffix in PROGRAMS]
        if not places or not self.tracked():
            return None
        names, commits = list(dict.fromkeys(name for name, _ in places)), {}
        texts = [text for name in names if (text := self.text(name)) is not None]
        functions = [word for _, words in places for word in NAMED_CODE.findall(words)]
        if not texts:       # A function that the text of the finding names can stand in a new file.
            functions += [word for name in ("text", "cause") for word in NAMED_CODE.findall(str(row.get(name) or ""))
                          if "_" in word.partition(".")[0]]
        absent = [part for word in functions for part in [next((part for part in word.split(".") if not any(
            re.search(rf"\b{part}\b", text) for text in texts)), None)] if part]
        if texts and (not absent or len(absent) * 2 < len(functions)):
            return None
        stands = re.compile("|".join(rf"\b(?:def|class|function) {part}\b|^{part} *=" for part in dict.fromkeys(absent)), re.M)
        # A test can define a stub with the name of the function, so only the test of a finding about a test counts.
        kinds = {is_test(name) for name in names}
        if absent and any(any(part in text for part in absent) and stands.search(text) for name in self.tracked()
                          if PurePosixPath(name).suffix in PROGRAMS and is_test(name) in kinds and (text := self.text(name))):
            return None
        for name in dict.fromkeys(absent) if texts else names:
            key = tuple(names), name
            if key not in self.deletions:
                held = [text for file in (names if texts else [name]) if (text := self.git("show", f"HEAD:{file}")) is not None]
                if any(name in text for text in held) if texts else held:
                    return None     # No commit holds this deletion.
                found = ("-S" + name, "--", *names) if texts else ("--diff-filter=D", "--no-renames", "--", name)
                commit = (self.git("log", "-1", "--format=%H", *found) or "").strip()
                moved = self.git("show", "--format=", "--name-status", "-M", "--diff-filter=R", commit) if commit and not texts else None
                self.deletions[key] = None if f"\t{name}\t" in (moved or "") else commit
            if not self.deletions[key]:
                return None
            commits[name] = self.deletions[key]
        return commits

    def test_files(self):
        return [name for name in sorted(self.tracked() or ()) if is_test(name)]

    def tests(self, name):
        """Return the lines of the tracked tests that name one file or its module."""
        self.tracked()
        if name not in self.test_lines:
            path = PurePosixPath(name)
            words = [re.escape(name)]
            if path.suffix == ".py":
                words += [re.escape(".".join(path.with_suffix("").parts)), r"import (?:[\w, ]+, )?" + re.escape(path.stem)]
            pattern = re.compile(r"(?<![\w/])(?:" + "|".join(words) + r")(?!\w)")
            self.test_lines[name] = [(test, number, line) for test in self.test_files()
                                     if test != name and path.stem in (text := self.text(test) or "")
                                     for number, line in enumerate(text.splitlines(), 1)
                                     if path.stem in line and pattern.search(line)]
        return self.test_lines[name]

    def own_text(self, row, records=None):
        """Return the complete text of a finding: its own log records, or its row without a readable record."""
        try:
            records = self.records(row) if records is None else records
        except (OSError, ValueError):
            records = {}
        own = [record_text(records[ref]) for ref in self.own_refs(row) if ref in records]
        return "\n".join(own or dict.fromkeys(f"{name}: {row[name]}" for name in ("component", "cause", "text") if row.get(name)))

    def function_texts(self, row, text):
        """Return each complete function that the text names in the files of the finding, by its place. Each line has its number."""
        words, found = {word for word in re.findall(r"\w+", text) if len(word) > 3}, {}
        for name in self.code_files(row):
            lines = [] if self.allowed_file(row, name) else (self.text(name) or "").splitlines()
            for function, (first, last) in self.functions(name).items() if lines else ():
                if function in words:
                    found[f"{name}:{first}"] = function, "\n".join(
                        f"{number}: {line}" for number, line in enumerate(lines[first - 1:last], first))
        return found

    def all_tests(self):
        """Read each Python test of the project one time: its place, its text and its words, and the tests of each word."""
        texts = {name: text for name in self.test_files() if name.endswith(".py") and (text := self.text(name))}
        if self._all_tests is None or self._all_tests[0] != texts:
            tests = {}
            for file, text in texts.items():
                blocks, classes = list(BLOCK.finditer(text)), []
                for number, block in enumerate(blocks, 1):
                    depth, (kind, name) = len(block[1]), block.groups()[1:]
                    classes = [entry for entry in classes if entry[0] < depth]
                    if kind == "class":
                        classes.append((depth, name))
                    elif name.startswith("test"):
                        end = next((later.start() for later in blocks[number:] if len(later[1]) <= depth), len(text))
                        body = text[block.start():end].rstrip()
                        label = ".".join([*PurePosixPath(file).with_suffix("").parts, *(entry[1] for entry in classes), name])
                        tests[label] = file, block.start(), body, word_counts(body), word_counts(name).keys()
            self._all_tests = texts, tests, Counter(word for test in tests.values() for word in test[3])
        return self._all_tests

    def earlier_remedy_leads(self, row, reports):
        """Recover named test and commit leads from scoped source text without asserting a proof result."""
        leads = []
        expressions = [r"(?:[\w-]+\.)*test_[\w-]+\.[A-Z]\w*\.test_\w+", r"\b[a-f0-9]{7,40}\b"]
        if not any(all(re.search(expr, text) for expr in expressions) for _, text in reports):
            return leads
        texts, tests, _ = self.all_tests()
        named = set(self.code_files(row))
        for source, text in reports:
            for name in dict.fromkeys(re.findall(expressions[0], text)):
                entry = tests.get(name) or tests.get("tests." + name)
                if not entry or self.allowed_file(row, entry[0]):
                    continue
                file, start, body, _, _ = entry
                location = f"{file}:{texts[file].count(chr(10), 0, start) + 1}"
                for revision in dict.fromkeys(re.findall(expressions[1], text)):
                    commit = (self.git("rev-parse", "--verify", revision + "^{commit}") or "").strip()
                    if not re.fullmatch(r"[a-f0-9]{40}", commit):
                        continue
                    changed = set((self.git("diff-tree", "--no-commit-id", "--name-only", "-r", commit) or "").splitlines())
                    if not named.intersection(changed):
                        continue
                    candidate = dict(source=source, test=name, test_locator=location, test_digest=digest(body),
                                     commit=commit, changed_files=sorted(named.intersection(changed)),
                                     verification=None)
                    if candidate not in leads:
                        leads.append(candidate)
        return leads

    def probable_tests(self, row, text):
        """Return the tests that share the most and the rarest words with a finding, by name, with their place and their text.
        A test of an earlier correction is probably one of them. A test whose file names a file of the finding comes first."""
        texts, tests, known = self.all_tests()
        wanted, stems, marks = word_counts(text), {PurePosixPath(name).stem for name in self.code_files(row)}, {}
        near = {file for file, body in texts.items() if any(stem in body for stem in stems)}
        for name, (file, _, _, words, title) in tests.items():
            if shared := wanted.keys() & words.keys():
                size = 0.3 + 0.9 * words.total() / 120
                marks[name] = (1.5 if file in near else 1) * sum(log(1 + len(tests) / known[word]) * (
                    words[word] * 2.2 / (words[word] + size) + 2 * (word in title)) for word in shared)
        best = sorted(marks, key=lambda name: (-marks[name], name))
        return {name: (f"{tests[name][0]}:{texts[tests[name][0]].count(chr(10), 0, tests[name][1]) + 1}", tests[name][2]) for name in best}

    def sheets(self, rows):
        """Return one sheet for each group of findings: the text of each finding, then each named function and each probable test
        one time. The names after a finding tell which code and which tests belong to it."""
        found = []
        for reason, file, members in self.work_groups(rows):
            parts, code, tests = [f"# {reason}: {file or 'no file'}, findings: {len(members)}"], {}, {}
            for row in members:
                text = self.own_text(row)
                functions, near = self.function_texts(row, text), self.probable_tests(row, text)
                code.update(functions)
                tests.update(near)
                parts.append(f"## {row['id']}\n{text}\ncode: " + (", ".join(f"{name} {place}" for place, (name, _) in functions.items())
                             or "the finding names no function of its files") + "\nprobable tests: " + ("; ".join(near) or "none"))
            parts += ["# Code of the present files", *(f"{place}\n{body}" for place, (_, body) in sorted(code.items())),
                      "# Probable tests", *(f"{name} ({place})\n{body}" for name, (place, body) in tests.items())]
            found.append(dict(group=f"{reason}: {file or 'no file'}", findings=[row["id"] for row in members], text="\n\n".join(parts)))
        return found

    def search_knowledge(self, row, records, add):
        """Search the knowledge bases that the finding names. The permitted reader decides the access."""
        from . import knowledge_retrieval

        names = [row.get("kb"), row.get("component"), *(row.get("components") or ())]
        sources = sorted({PurePosixPath(name).name for name in names if isinstance(name, str)
                          and (name == row.get("kb") or re.fullmatch(r"kb/[^/.]+", name))})
        if not sources:
            return add("knowledge bases", dict(sources=[]), result="NOT_APPLICABLE",
                       reason="the finding names no knowledge base")
        own = [records[ref] for ref in self.own_refs(row) if ref in records]
        items = [match for record in own for match in re.findall(r'"item": "([^"\\]+)"', record.get("text") or "")]
        terms = list(dict.fromkeys(items or [flat(group_text(row) or str(row.get("item") or ""))]))
        if not any(terms):
            return add("knowledge bases", dict(sources=sources), result="NOT_RUN",
                       reason="the finding gives no search term")
        previous = {digest(search["query"]): search for search in
                    ((row.get("investigation") or {}).get("local_search") or {}).get("searches", ())
                    if search.get("search") == "knowledge bases"}
        for source in sources:
            for term in terms:
                query = dict(sources=[source], term=term)
                key = digest(query)
                earlier = previous.get(key) or {}
                if key not in self.knowledge or not self.knowledge[key]["complete"]:
                    if self.knowledge_left <= 0 or self.stopped and self.stopped():
                        add("knowledge bases", query, result="NOT_RUN", complete=False, continues=True,
                            continuation=earlier.get("continuation") or dict(query=query, remainder="unknown"))
                        continue
                    started = time.monotonic()
                    try:
                        cursor = (earlier.get("continuation") or {}).get("cursor")
                        self.knowledge[key] = knowledge_retrieval.find_records(
                            self.store, [source], term, seconds=self.knowledge_left, stop=self.stopped,
                            **({"continuation": cursor} if cursor else {}))
                    except knowledge_retrieval.CATALOGUE_ERRORS as error:
                        self.knowledge[key] = dict(status=type(error).__name__, matches=[], complete=False,
                                                   continuation=dict(query=query, remainder="unknown"))
                    self.knowledge_left -= time.monotonic() - started
                found = self.knowledge[key]
                stopped = self.stopped and self.stopped()
                if found["status"] in ("catalogue continuation changed", "catalogue revision changed"):
                    earlier = {}
                locators = list(dict.fromkeys(
                    [*earlier.get("sources", ()), *(match["locator"] for match in found["matches"])]))
                add("knowledge bases", query, locators,
                    result="FOUND" if locators else "NOT_RUN" if stopped else
                    "NOT_FOUND" if found["complete"] else "UNAVAILABLE",
                    status=found["status"], complete=found["complete"], continuation=found.get("continuation"),
                    pages=found.get("pages", []), source_states=found.get("unavailable", []),
                    **({"continues": True} if stopped else {}))

    # Packet of one helper assignment

    def material(self, row, *, offset=0, expected=None):
        """Return the complete evidence texts of one finding. A receipt covers none of these texts. The list `warnings` names
        each line that can hold a private value."""
        from .capture import private_warnings
        diagnostics = []
        try:
            records = self.records(row)
            if self.own_refs(row):
                diagnostics = self.log().diagnostics
        except (OSError, ValueError):
            records = {}
        entries = [dict(locator="log:" + ref, kind=record.get("kind"), date=record.get("date"), text=record_text(record),
                        own=ref in self.own_refs(row)) for ref, record in records.items()]
        texts = {entry["locator"]: entry["text"] for entry in entries}
        named, files, own = self.named_files(row, records), [], self.own_text(row, records)
        functions, inside = self.function_texts(row, own), defaultdict(set)       # A named function stands complete, one time.
        for place, (_, body) in functions.items():
            name, _, first = place.rpartition(":")
            inside[name].update(range(int(first), int(first) + body.count("\n") + 1))
        words = {word for text in (row.get("text"), *map(record_text, records.values())) if isinstance(text, str)
                 for word in NAMED_CODE.findall(text)}
        for name, lines in named.items():
            if (self.store.project / name).is_file() and (reason := self.allowed_file(row, name, named)):
                files.append(dict(file=name, reason=reason))
                continue
            text = self.text(name)
            if text is None:
                files.append(dict(file=name, folder=(self.store.project / name).is_dir(), **(
                    {"reason": "the file holds no text"} if (self.store.project / name).is_file() else {})))
                continue
            rows = text.splitlines()
            # Each line of a `.jsonl` file is another record, so a named line has no context there.
            around = 0 if name.endswith(".jsonl") else CONTEXT_LINES
            picked = {number for line in lines for number in range(line - around, line + around + 1)}
            # A record often names a function. Its lines show the decision without a line number.
            named_code = {}
            for word in sorted(words):
                if word in text and not re.fullmatch(r".+\.(?:py|md|txt|jsonl?|ya?ml|toml|sql|html)", word):
                    places = [number for number, line in enumerate(rows, 1) if word in line]
                    named_code[word] = len(places)
                    # A word on many lines is a field of a data file. The count stands without the lines.
                    picked.update(places if around or not lines else ())
            picked = sorted(number for number in picked - inside[name] if 0 < number <= len(rows) and rows[number - 1].strip())
            visible_page = picked[offset:offset + SHOWN]
            passages = [dict(locator=f"{name}:{number}", text=rows[number - 1]) for number in visible_page]
            # The empty lines keep the line numbers of the file.
            visible = inside.pop(name, set()) | set(visible_page)
            texts[name] = "\n".join(line if number in visible else "" for number, line in enumerate(rows, 1))
            files.append(dict(file=name, lines=len(rows), sha256=digest(text.encode()), passages=passages,
                              passages_total=len(picked), named_code=named_code, rest=f"read {name} in the project"))
        for name, visible in inside.items():
            texts[name] = "\n".join(line if number in visible else "" for number, line in enumerate(self.text(name).splitlines(), 1))
        public = [name for name in named if not self.private_place(name)]
        commits = {}
        for name in public if self.tracked() is not None else ():
            for commit, date, subject in self.history(name):
                commits.setdefault(commit, dict(locator="commit:" + commit, date=date, subject=subject, files=[]))
                commits[commit]["files"].append(name)
        tests = {f"{name}:{line}": text for file in public for name, line, text in self.tests(file)}
        knowledge = {}
        for search in ((row.get("investigation") or {}).get("local_search") or {}).get("searches", ()):
            if search["search"] == "knowledge bases":
                fetched = self.knowledge.get(digest(search["query"]), {}).get("matches", [])
                for entry in [*(dict(locator=locator) for locator in search["sources"]), *fetched]:
                    knowledge[entry["locator"]] = entry
        probable = self.probable_tests(row, own)
        version = digest([row.get("revision"), [(entry["locator"], digest(entry["text"])) for entry in entries],
                          [(item["file"], item.get("sha256")) for item in files],
                          list(commits), tests, probable, knowledge])
        if expected is not None and version != expected:
            return dict(status="material changed", revision=version, next_offset=0)
        total = max([len(entries), len(commits), len(tests), len(probable), len(knowledge),
                     *(item.get("passages_total", 0) for item in files)])
        page = slice(offset, offset + SHOWN)
        value = dict(
            records=entries[page], files=files,
            commits=dict(total=len(commits), shown=list(commits.values())[page]),
            tests=dict(total=len(tests), shown=[dict(locator=name, text=text) for name, text in list(tests.items())[page]]),
            functions=[dict(name=name, locator=place, text=body) for place, (name, body) in functions.items()],
            probable_tests=[dict(name=name, locator=place, text=body) for name, (place, body) in
                            list(probable.items())[page]],
            knowledge=list(knowledge.values())[page],
            page=dict(offset=offset, revision=version, next_offset=offset + SHOWN if total > offset + SHOWN else None))
        for entry in (*value["commits"]["shown"], *value["tests"]["shown"], *value["probable_tests"], *value["knowledge"]):
            texts[entry["locator"]] = entry.get("subject") or entry.get("text") or ""
        if diagnostics:
            value["log_diagnostics"] = diagnostics
        if warnings := private_warnings(texts, self.store.project):
            value["warnings"] = warnings
        return value

    # Check of one quoted source

    def position(self):
        """State the present end of each source that a helper can write to: the commit, the log record and the time."""
        import time

        head = self.git("rev-parse", "--verify", "HEAD") if self.tracked() is not None else None
        try:
            last = max((tuple(map(int, ref.split(":"))) for ref in self.log().records), default=(0, 0))
        except (OSError, ValueError):
            last = (0, 0)
        return dict(head=head.strip() if head else None, log=list(last), at=time.time())

    def earlier(self, row, locator, quote, issued):
        """Return the reason that a source is newer than its assignment, or None. A helper never proves its own text."""
        if match := RECORD_REF.fullmatch(locator):
            ref = tuple(map(int, match.groups()))
            old = ref <= tuple(issued["log"]) if issued.get("log") else locator.removeprefix("log:") in self.own_refs(row)
            return None if old else "the log record is newer than the assignment"
        head = issued.get("head") or "HEAD"
        if match := COMMIT_REF.fullmatch(locator):
            return (None if self.git("merge-base", "--is-ancestor", match[1], head) is not None
                    else "the commit is newer than the assignment")
        if KNOWLEDGE_REF.fullmatch(locator):
            return None
        name = locator.rpartition(":")[0]
        if name in (self.tracked() or ()):
            committed = self.git("show", f"{head}:{name}")
            return (None if committed is not None and flat(quote) in flat(committed)
                    else "the committed file at the time of the assignment does not hold the quoted text")
        try:
            info = (self.store.project / name).stat()
        except OSError:
            return "source unavailable at the project locator"
        # A program can set st_mtime back. The system then renews st_ctime.
        changed = max(info.st_mtime, info.st_ctime)
        return None if changed <= issued.get("at", changed) else "the file changed after the assignment"

    def check(self, row, locator, quote, *, named=None, issued=None):
        """Open one source and find the quoted text there. Return PASS with the locator or the reason.

        `issued` is the position of the sources at the start of an assignment. An answer needs a source before it."""
        found = self._check(row, locator, quote, named=named)
        if issued is not None and found["result"] == "PASS" and (
                reason := self.earlier(row, found["locator"], quote, issued)):
            return dict(result="UNKNOWN", reason=reason)
        return found

    def _check(self, row, locator, quote, *, named=None):
        def gap(reason):
            return dict(result="UNKNOWN", reason=reason)

        if not isinstance(locator, str) or not locator.strip():
            return gap("the field names no source")
        locator = locator.strip()
        if not isinstance(quote, str):
            return gap("the field gives no quoted text")
        wanted = flat(quote)
        path = FILE_REF.fullmatch(locator)
        segment = SEGMENT.fullmatch(PurePosixPath(path[1]).name) if path else None
        if segment and (path[2] or path[3]) and self.in_log(path[1]):
            locator = f"log:{int(segment[1])}:{path[2] or path[3]}"
        if match := RECORD_REF.fullmatch(locator):
            ref = f"{int(match[1])}:{int(match[2])}"
            try:
                log = self.log()
                record = log.records.get(ref)
            except (OSError, ValueError):
                return gap("the project log is unavailable")
            if record is None:
                if missing := log.gap_at(ref):
                    return dict(result="UNKNOWN", reason=f"the project log cannot verify record {ref}", coverage=missing)
                return gap(f"the project log holds no record {ref}")
            texts = [value for name, value in record.items() if isinstance(value, str) and name not in ("date", "author")]
            if reason := quote_gap(quote, next((text for text in texts if flat(text) == wanted), None)):
                return gap(reason)
            if not any(wanted in flat(text) for text in (*texts, record_text(record))):
                return gap(f"the quoted text does not stand in the log record {ref}")
            return dict(result="PASS", locator="log:" + ref, source_digest=digest(record))
        if match := COMMIT_REF.fullmatch(locator):
            if reason := quote_gap(quote):
                return gap(reason)
            if self.git("merge-base", "--is-ancestor", match[1], "HEAD") is None:
                return gap("the current Git history holds no such commit")
            text = self.git("show", "--no-color", "--no-ext-diff", "--no-textconv", "--format=%H%n%B", match[1]) or ""
            body = "\n".join(line[1:] if line[:1] in "+- " else line for line in text.splitlines())
            if wanted not in flat(text) and wanted not in flat(body):
                return gap("the quoted text stands neither in the message nor in the change of the commit")
            return dict(result="PASS", locator="commit:" + text.splitlines()[0], source_digest=digest(text.encode()))
        if match := KNOWLEDGE_REF.fullmatch(locator):
            return self.check_knowledge(match, locator, quote, gap)
        name, line = path[1], int(path[2] or path[3] or 0)
        if reason := self.allowed_file(row, name, named):
            return gap(reason)
        if not line:
            return gap("the source names no line of the file")
        text = self.text(name)
        if text is None:
            return gap("source unavailable at the project locator")
        rows = text.splitlines()
        if line > len(rows):
            return gap(f"the file has {len(rows)} lines, and the source names line {line}")
        if reason := quote_gap(quote, rows[line - 1]):
            return gap(reason)
        # The passage starts on the named line and has as many lines as it needs.
        passage, stands = "", False
        for number in range(line - 1, len(rows)):
            passage = flat(passage + " " + rows[number])
            first = flat(rows[line - 1])
            place = passage.find(wanted)
            if place >= 0:
                stands = bool(first) and place < len(first)
                break
            if len(passage) > len(first) + len(wanted):
                break
        if not stands:
            return gap(f"the quoted text does not start on line {line} of the file")
        return dict(result="PASS", locator=f"{name}:{line}", source_digest=digest(text.encode()))

    def in_log(self, name):
        from . import dreamon

        path = self.store.project / name
        return ".." not in PurePosixPath(name).parts and path.parent == dreamon.log_folder(self.store)

    def check_knowledge(self, match, locator, quote, gap):
        from . import knowledge_retrieval

        if reason := quote_gap(quote):
            return gap(reason)
        kb, tool, ident = match.groups()
        revision = None
        if tool == "get":
            ident, _, last = ident.rpartition(":")
            if not ident or not last.isdecimal():
                return gap("the knowledge source needs a record ID and a revision")
            revision = int(last)
        key = digest(["record", locator])
        if key not in self.knowledge:
            try:
                self.knowledge[key] = knowledge_retrieval.read_record(self.store, kb, tool, ident, revision=revision,
                                                                      seconds=KNOWLEDGE_SECONDS)
            except knowledge_retrieval.CATALOGUE_ERRORS as error:
                self.knowledge[key] = dict(status=type(error).__name__)
        found = self.knowledge[key]
        if found["status"] != "read":
            return gap(f"the knowledge record is unavailable: {found['status']}")
        record = found["record"]
        texts = list(_strings(record))
        if isinstance(record, dict) and all(isinstance(record.get(name), str) for name in FACT):
            # The search shows a fact as one line.
            texts.append(" ".join(record[name] for name in FACT))
        if not any(flat(quote) in flat(text) for text in texts):
            return gap("the quoted text does not stand in the knowledge record")
        return dict(result="PASS", locator=locator, source_digest=digest(found["record"]),
                    source_revision=found.get("source_revision"))


def _strings(value):
    if isinstance(value, str):
        yield value
    for child in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _strings(child)


_SEARCHES = {}


def local_search(store):
    """Return the shared search of this process for one project, so that each source stands in memory once."""
    search = _SEARCHES.setdefault((str(store.project), str(store.base)), None) or LocalSearch(store)
    _SEARCHES[str(store.project), str(store.base)] = search
    search.store = store
    return search


def recorded_facts(row, records, *, all_candidates=False):
    """Return quoted source statements. A quote alone establishes neither causation nor a test result."""
    from kb.dreamon_analysis import RECORDED_CAUSE

    facts = []
    components = {row["component"]} if isinstance(row.get("component"), str) and row["component"].strip() else set()
    components.update(name for name in row.get("components") or () if isinstance(name, str) and name.strip())

    def candidates(name):
        found = []
        for ref, record in records.items():
            value = record.get(name)
            if isinstance(value, str) and value.strip():
                found.append((value.strip(), ref, {field: record[field] for field in ("revision", "conditions")
                                                   if field in record}))
        if all_candidates:
            return found
        return found[:1] if len({value for value, _, _ in found}) == 1 else []

    if len(components) == 1:
        component, = components
        ref = next((ref for ref, record in records.items() if record.get("component") == component), None)
        if ref:
            facts.append(dict(field="scope", value=dict(component=component), source="log:" + ref, quote=component))
    for name, field in (("expected_behavior", "protected_behavior"), ("first_failing_step", "first_cause")):
        for value, ref, conditions in candidates(name):
            facts.append(dict(field=field, source="log:" + ref, quote=value,
                              value=dict(step=RECORDED_CAUSE, text=value) if field == "first_cause" else value,
                              conditions=conditions))
    return facts


def group_text(row):
    """Return the recorded cause text of a finding without the generated identifiers, or None."""
    if any(row.get(name) for name in ("journal", "observations", "unresolved_journal_refs")):
        # The generated sentence of a journal finding names a count and an event. It states no cause.
        return None
    named = row.get("text") if row.get("cause") in (None, "builder", "content", "test", "tool") else row.get("cause")
    if not isinstance(named, str) or not named.strip():
        return None
    if UNKNOWN_CAUSE.search(named):
        return None
    head = re.split(r"\s+Source\s+\S*\d", named, maxsplit=1)[0]
    # A check of knowledge base content names one item after its own name. The item is the place, and the check is the cause.
    if row.get("documented") == "content" and (checked := CHECKED_ITEM.fullmatch(head)):
        return checked[1] + ": #"
    # Another check can name its item too. The file of the finding is no check.
    item = re.fullmatch(r"([\w.]+): \S+", head)
    named_check = item and item[1] != PurePosixPath(str(row.get("component"))).name
    return flat(re.sub(r"\S*\d\S*" if named_check else GENERATED_ID, "#", head)) or None


def documented_kind(store, row):
    """Return the reason that no DreamOn run takes a finding, or None.

    `content` is a finding of a check about the data inside a knowledge base. Its origin and its knowledge base name it.
    `note` is a sentence of a workflow report that states no bug.
    `code deleted` is a finding whose file or functions a commit deleted.
    """
    def base(name):
        found = PurePosixPath(name).name if isinstance(name, str) and re.fullmatch(r"(?:kb/)?[^/]+/?", name) else ""
        return bool(found) and (store.project / "kb" / found / "kb.json").is_file()

    defects = [defect.get("case") for defect in row.get("defects") or () if isinstance(defect, dict)]
    cases = [case for case in (*defects, *(row.get("cases") or ())) if isinstance(case, str)]
    if cases and all(case.startswith("loop-finding-") for case in cases) and base(row.get("component")):
        return "content"
    if row.get("check") not in (None, "log.issue") and base(row.get("kb")):
        return "content"
    if row.get("component") == "workflow report" and (text := group_text(row)) and NOTE.fullmatch(text):
        return "note"
    return "code deleted" if local_search(store).deleted_code(row) else None


def finding_text(row):
    """Return the cause and the text of a finding without the place of its source."""
    cause = row.get("cause") if row.get("cause") not in (None, "builder", "content", "test", "tool") else ""
    return re.split(r"\s+Source\s+\S*\d", " ".join(filter(None, (cause, row.get("text")))), maxsplit=1)[0]


SAME_BUG = 0.7              # Two findings with this value of equal words report one bug.


def report_of(row):
    """Return the workflow report of a finding, or None."""
    case = next((entry.get("case") for entry in row.get("defects") or () if isinstance(entry, dict)), None)
    found = re.match(r"workflow-wf_[0-9a-f-]+?(?=-[0-9a-f]{12}$)", str(case or ""))
    return found[0] if found else None


def same_bug_pairs(rows, files, threshold=SAME_BUG, *, text=finding_text, any_place=False, messages=False):
    """Return (equal words, id, id) of the rows that state the same, the highest value first.

    `text(row)` returns the compared text and `files(row)` the program files of a row. Two rows need one report or one file,
    except with `any_place`. A generated message states no cause, so it joins nothing, except with `messages`. The word weights
    come from `rows`: a word of each row weighs nothing, so two rows alone give no pair."""
    rows = {row["id"]: row for row in rows}
    texts = {ident: text(row) for ident, row in rows.items()}
    counts = {ident: Counter(re.findall(r"[a-z_]{3,}", words.lower())) for ident, words in texts.items()}
    spread = Counter(word for words in counts.values() for word in words)
    holders, vectors = defaultdict(list), {}
    for ident, words in counts.items():
        vector = {word: (1 + log(count)) * log(len(counts) / spread[word]) for word, count in words.items()}
        length = sqrt(sum(value * value for value in vector.values())) or 1
        vectors[ident] = {word: value / length for word, value in vector.items()}
        for word, value in vectors[ident].items():
            holders[word].append((ident, value))
    place = {ident: (report_of(row), set(files(row))) for ident, row in rows.items()}
    skip = set() if messages else {ident for ident, words in texts.items() if MESSAGE.search(words)}
    pairs = []
    for ident, vector in vectors.items():
        equal = Counter()
        for word, value in vector.items():
            for other, weight in holders[word]:
                if other > ident:
                    equal[other] += value * weight
        for other, value in equal.items():
            value = round(value, 2)
            if value < threshold or ident in skip or other in skip:
                continue
            (report, own), (second, named) = place[ident], place[other]
            if any_place or (report and report == second) or own & named:
                pairs.append((value, ident, other))
    return sorted(pairs, reverse=True)


def joined(pairs):
    """Return the groups that the pairs connect, the largest first."""
    parent = {}

    def root(name):
        while parent.setdefault(name, name) != name:
            name = parent[name]
        return name

    for _, one, other in pairs:
        parent[root(one)] = root(other)
    found = defaultdict(list)
    for name in list(parent):
        found[root(name)].append(name)
    return sorted(found.values(), key=len, reverse=True)


def group_key(row):
    """Return one key for the findings of an area with the same cause, component and check."""
    cause = row.get("cause_key") or group_text(row)
    if not cause:
        return digest(["finding", row.get("area"), row.get("id"), row.get("revision")])
    return digest(["cause", row.get("area"), cause, row.get("component"), row.get("check"), row.get("kb")])


ANSWER_FIELDS = ("scope", "protected_behavior", "counterexample", "independent_check", "recovery", "first_cause")


def _field_value(name, value):
    """Return the reason that a value has not the form of its field, or None."""
    from kb.dreamon_analysis import CAUSE_STEPS

    if name == "scope":
        try:
            _review_scope(value)
        except ValueError as error:
            return str(error)
        if not any(isinstance(entry, str) and entry.strip() for entry in value.values()):
            return "the scope gives no value"
        return None
    if name == "first_cause":
        if (type(value) is not dict or value.keys() != {"step", "text"} or value["step"] not in CAUSE_STEPS
                or not reported_work.readable(value["text"])):
            return "the first cause needs step, one of " + ", ".join(CAUSE_STEPS) + ", and text"
        return None
    return None if reported_work.readable(value) else "the field gives no text"


def check_field(search, row, name, answer, *, named=None, issued=None):
    """Check one typed field: its form and its quoted source."""
    if type(answer) is not dict:
        return dict(result="UNKNOWN", reason="the field needs an object with value, source and quote")
    if reason := _field_value(name, answer.get("value")):
        return dict(result="UNKNOWN", reason=reason)
    return search.check(row, answer.get("source"), answer.get("quote"), named=named, issued=issued)
