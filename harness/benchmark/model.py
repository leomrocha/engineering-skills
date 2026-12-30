"""Versioned result model of the benchmark: the records of a run and the layout of a run directory.

Each record class checks its own fields. to_json() gives the stored form and from_json() reads it back. from_json()
refuses an unknown field, a missing field and a value outside the declared choices. benchmarks/README.md describes
the use of each record.
"""
from dataclasses import MISSING, asdict, dataclass, field, fields
import hashlib
import json
import math
import re

from ..checks import check_warning, require as need

SCHEMA_VERSION = 1

# A value state tells how the benchmark obtained a value.
OBSERVED, COMPUTED, ESTIMATED, SIMULATED = 'observed', 'computed', 'estimated', 'simulated'
UNAVAILABLE, UNSUPPORTED, INAPPLICABLE = 'unavailable', 'unsupported', 'inapplicable'
VALUE_STATES = (OBSERVED, COMPUTED, ESTIMATED, SIMULATED, UNAVAILABLE, UNSUPPORTED, INAPPLICABLE)
MISSING_STATES = (UNAVAILABLE, UNSUPPORTED, INAPPLICABLE)  # value is null and reason is mandatory
QUALIFIED_STATES = (ESTIMATED, SIMULATED)                  # reason (assumption or source) is mandatory

ATTEMPT_STATUSES = (
    'successful',   # the scorer accepted the result
    'failed',       # the scorer refused the result
    'error',        # an exception or a process exit stopped the attempt
    'timeout',      # the time limit stopped the attempt; its duration is a lower bound
    'incomplete',   # the user or the resource budget stopped the work; --resume continues it
    'unsupported',  # a prerequisite is absent on this computer
    'excluded',     # a declared rule leaves this combination out
)
ATTEMPTED = ('successful', 'failed', 'error', 'timeout')
OUTCOMES = ('correct', 'partial', 'wrong', 'abstained', 'unscored')
KINDS = ('deterministic', 'replay', 'local-model', 'live-provider', 'human', 'simulated')
COHORTS = ('public', 'private', 'contributed')
SPLITS = ('development', 'held-out')
DIRECTIONS = ('lower', 'higher', 'none')
METRIC_KINDS = ('duration', 'cost', 'rate', 'count', 'size', 'score')
COMPARISON_KINDS = ('single-factor', 'whole-system')
COMPARISON_CLASSES = ('internal', 'matched local run', 'reproduction of a published protocol', 'adapted workload',
                      'published context only')
SEVERITIES = ('low', 'medium', 'high', 'critical')
PROFILES = ('quick', 'standard', 'full')

IDENT = re.compile(r'[a-z0-9][a-z0-9_.-]*')

# Layout of a run directory. The runner writes RUN_FILES. The renderers write PAGE_FILES and public/.
RUN_FILES = dict(
    run='run.json', system='system.json', plan='plan.json', cases='cases.jsonl', attempts='attempts.jsonl',
    observations='observations.jsonl', failures='failures.jsonl', metrics='metrics.json',
    comparisons='comparisons.csv', sources='sources.json', bibliography='BIBLIOGRAPHY.md',
    kb_statistics='kb/statistics.json', kb_collections='kb/collections.csv', checksums='checksums.sha256')
PAGE_FILES = ('README.md', 'failures.md', 'system.md', 'methodology.md', 'reproduce.md', 'kb/summary.md')
OUTPUTS, EVIDENCE, PUBLIC = 'outputs', 'evidence', 'public'


def encode(value):
    """Canonical JSON bytes: sorted keys, no spaces, no NaN."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encode(value)).hexdigest()


def ident(value, name):
    need(isinstance(value, str) and IDENT.fullmatch(value),
         f'{name}: use lower-case letters, digits, "-", "_" and ".": {value!r}')


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


class Record:
    def to_json(self):
        return asdict(self)

    @classmethod
    def from_json(cls, value):
        need(isinstance(value, dict), f'{cls.__name__}: expected an object')
        known = {item.name: item for item in fields(cls)}
        unknown = sorted(set(value) - set(known))
        need(not unknown, f'{cls.__name__}: unknown fields {unknown}')
        absent = sorted(name for name, item in known.items() if name not in value
                        and item.default is MISSING and item.default_factory is MISSING)
        need(not absent, f'{cls.__name__}: missing fields {absent}')
        return cls(**value)


@dataclass
class Variant(Record):
    """One way to do the task of a case."""
    id: str
    title: str
    description: str = ''
    settings: dict = field(default_factory=dict)   # each setting that differs from the other variants

    def __post_init__(self):
        ident(self.id, 'variant id')


@dataclass
class Metric(Record):
    """One entry of the metric dictionary. Every field is mandatory, except the ones with a default."""
    id: str
    title: str
    question: str
    unit: str
    kind: str
    direction: str
    collection_point: str
    estimator: str
    scope: str
    formula: str
    numerator: str
    denominator: str
    resolution: str
    uncertainty: str
    missing_data: str
    known_bias: str
    version: int = 1
    source: str = ''   # id of an entry of docs/benchmarks/research/sources.json, for an external definition

    def __post_init__(self):
        ident(self.id, 'metric id')
        need(self.kind in METRIC_KINDS, f'{self.id}: unknown metric kind {self.kind!r}')
        need(self.direction in DIRECTIONS, f'{self.id}: unknown direction {self.direction!r}')
        for name in ('title', 'question', 'unit', 'collection_point', 'estimator', 'scope', 'formula', 'numerator',
                     'denominator', 'resolution', 'uncertainty', 'missing_data', 'known_bias'):
            # TODO: the code after this check must handle the missing value
            check_warning(isinstance(getattr(self, name), str) and getattr(self, name).strip(), f'{self.id}: {name} is empty')


@dataclass
class Case(Record):
    """Manifest of one case. The digest covers every field: a changed case is another case for a comparison."""
    id: str
    title: str
    purpose: str
    task: str
    input: object            # JSON value, or the names of input files in input_files
    expected: object         # expected answer or acceptable range; the scorer reads it, the run never does
    scoring: str             # scoring rule in words, with its tolerances
    reason: str              # reason for inclusion
    source: dict             # title, license, revision; url for an external source
    kind: str = 'deterministic'
    cohort: str = 'public'
    split: str = 'development'
    domain: str = 'software'
    profiles: list = field(default_factory=lambda: ['standard', 'full'])
    size: dict = field(default_factory=dict)              # for example {"records": 1000, "bytes": 52000}
    resources: dict = field(default_factory=dict)         # expected demand: seconds, memory_bytes, disk_bytes
    input_files: dict = field(default_factory=dict)       # path relative to the repository: sha256
    required_evidence: list = field(default_factory=list)
    permitted: list = field(default_factory=list)
    forbidden: list = field(default_factory=list)
    setup: str = ''
    cleanup: str = ''
    authored_by: str = 'project authors'                  # a role, never a personal name
    reviewed_by: str = 'not reviewed'
    scored_by: str = 'deterministic scorer of the suite'
    known_bias: str = ''
    timeout_s: float = 60.0
    task_group: str = ''     # cases of one group are not independent tasks; empty: the case is its own group

    def __post_init__(self):
        ident(self.id, 'case id')
        need(self.kind in KINDS, f'{self.id}: unknown kind {self.kind!r}')
        need(self.cohort in COHORTS, f'{self.id}: unknown cohort {self.cohort!r}')
        need(self.split in SPLITS, f'{self.id}: unknown split {self.split!r}')
        need(self.profiles and set(self.profiles) <= set(PROFILES), f'{self.id}: unknown profile in {self.profiles}')
        need(number(self.timeout_s) and self.timeout_s > 0, f'{self.id}: timeout_s must be above 0')
        need({'title', 'license', 'revision'} <= set(self.source), f'{self.id}: source needs title, license, revision')
        for name in ('title', 'purpose', 'task', 'scoring', 'reason'):
            need(isinstance(getattr(self, name), str) and getattr(self, name).strip(), f'{self.id}: {name} is empty')
        encode(self.input), encode(self.expected)

    def digest(self):
        return digest(self.to_json())


@dataclass
class Comparison(Record):
    """A declared pair of variants. The suite fixes it before the run."""
    id: str
    question: str
    baseline: str
    candidate: str
    metrics: list
    factors: list            # what differs; more than one factor needs kind whole-system
    kind: str = 'single-factor'
    comparison_class: str = 'internal'
    note: str = ''

    def __post_init__(self):
        ident(self.id, 'comparison id')
        need(self.kind in COMPARISON_KINDS, f'{self.id}: unknown kind {self.kind!r}')
        need(self.comparison_class in COMPARISON_CLASSES, f'{self.id}: unknown class {self.comparison_class!r}')
        need(self.baseline != self.candidate, f'{self.id}: baseline and candidate are the same variant')
        need(self.factors, f'{self.id}: name the factor that differs')
        need(len(self.factors) == 1 or self.kind == 'whole-system',
             f'{self.id}: several factors differ; declare kind whole-system')


@dataclass
class Observation(Record):
    """One value of one metric in one attempt."""
    metric: str
    value: object = None
    state: str = OBSERVED
    reason: str = ''
    method: str = ''             # collection method; aggregates never mix two methods
    operation: str = 'run'       # operation of the attempt, for example "retrieval#2"
    parent: str = ''             # operation that contains this one
    process: str = 'worker'      # worker, tree, child or runner
    numerator: object = None     # raw counters of a rate
    denominator: object = None
    lower_bound: bool = False    # true after a timeout: the real value is at least this value
    evidence: str = ''           # path relative to the run directory
    attempt_id: str = ''         # the runner fills it

    def __post_init__(self):
        ident(self.metric, 'metric')
        need(self.state in VALUE_STATES, f'{self.metric}: unknown value state {self.state!r}')
        if self.state in MISSING_STATES:
            need(self.value is None, f'{self.metric}: state {self.state} needs the value null')
            need(self.reason.strip(), f'{self.metric}: state {self.state} needs a reason')
        else:
            need(number(self.value) or type(self.value) is bool,
                 f'{self.metric}: state {self.state} needs a finite number')
            need(self.state not in QUALIFIED_STATES or self.reason.strip(),
                 f'{self.metric}: state {self.state} needs the assumption or the source in reason')
        for part in (self.numerator, self.denominator):
            need(part is None or number(part), f'{self.metric}: numerator and denominator are numbers or null')


@dataclass
class Failure(Record):
    """One defect that a reader must see."""
    kind: str                    # for example wrong-result, missing-evidence, unsupported-claim, crash, timeout, limit
    summary: str
    consequence: str = ''
    severity: str = 'medium'
    protected_state: bool = False   # true: the attempt changed something that the case protects
    expected: object = None
    observed: object = None
    recovery: str = ''
    evidence: str = ''
    attempt_id: str = ''         # the runner fills the next fields
    suite: str = ''
    case_id: str = ''
    variant: str = ''
    reproduce: str = ''

    def __post_init__(self):
        need(self.severity in SEVERITIES, f'unknown severity {self.severity!r}')
        # TODO: the code after this check must handle the missing value
        check_warning(self.summary.strip(), 'a failure needs a summary')


@dataclass
class Score(Record):
    """Result of the independent scorer."""
    passed: bool
    outcome: str                 # one of OUTCOMES
    observations: list = field(default_factory=list)
    failures: list = field(default_factory=list)
    evidence: str = ''

    def __post_init__(self):
        need(type(self.passed) is bool, 'passed is true or false')
        need(self.outcome in OUTCOMES, f'unknown outcome {self.outcome!r}')


@dataclass
class Attempt(Record):
    """One execution of one case with one variant. The identifier is stable, so --resume finds finished work."""
    id: str                      # SUITE:CASE:VARIANT:rREPETITION:aATTEMPT
    suite: str
    case_id: str
    variant: str
    repetition: int              # from 1
    attempt: int                 # from 1; above 1 for a retry of the same repetition
    status: str
    outcome: str = 'unscored'
    reason: str = ''
    started_utc: str = ''
    ended_utc: str = ''
    order: int = 0               # position in the execution order of the run
    seed: int = 0
    exit_code: object = None
    output: str = ''             # path relative to the run directory
    output_sha256: str = ''
    load_before: object = None
    load_after: object = None
    disturbed: bool = False      # true: other work on the computer can distort the times

    def __post_init__(self):
        need(self.status in ATTEMPT_STATUSES, f'{self.id}: unknown status {self.status!r}')
        need(self.outcome in OUTCOMES, f'{self.id}: unknown outcome {self.outcome!r}')
        need(self.status in ('successful', 'failed') or self.reason.strip(),
             f'{self.id}: status {self.status} needs a reason')
        # TODO: the code after this check must handle the missing value
        check_warning(self.id == attempt_id(self.suite, self.case_id, self.variant, self.repetition, self.attempt),
                      f'{self.id}: identifier and fields differ')


def attempt_id(suite, case_id, variant, repetition, attempt):
    return f'{suite}:{case_id}:{variant}:r{repetition}:a{attempt}'


@dataclass
class Coverage(Record):
    """Planned work and its result. Each count keeps its reasons."""
    suite: str
    planned: int
    successful: int = 0
    failed: int = 0
    error: int = 0
    timeout: int = 0
    incomplete: int = 0
    unsupported: int = 0
    excluded: int = 0
    reasons: dict = field(default_factory=dict)    # status: {reason: count}

    def __post_init__(self):
        total = sum(getattr(self, status) for status in ATTEMPT_STATUSES)
        need(total == self.planned, f'{self.suite}: {total} counted attempts and {self.planned} planned attempts')

    @property
    def attempted(self):
        return sum(getattr(self, status) for status in ATTEMPTED)
