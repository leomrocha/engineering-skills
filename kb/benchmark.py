"""Benchmark of a knowledge base (KB) built from target files. One code, one command: run.

Commands:
  run [--profile FILE] [--targets F...] [--domain D] [--out DIR] [--db FILE] [--gold F...] [--questions FILE]
      [--variants FILE] [--repeat 2] [--no-agents]
      Run the measures whose inputs exist and write OUT/PROFILE/RUN/result.json. Append one line to
      OUT/PROFILE/history.jsonl. A measure without inputs has no entry in result.json.
      Build of the targets: when the targets name files, the file of --db does not exist and the path of --db lies
      below the folder of --out, the command first writes
      OUT/sources.jsonl (one entry per target, format of kb/acquire.py) and runs the code steps of kb/build.py of
      this repository: --db DB --source-list OUT/sources.jsonl --out OUT/build --extractions OUT/extractions
      --max-ocr-agents 1 --domain DOMAIN.
      kb/build.py stops before the first agent step, and the run starts no agent step. OUT/build.txt holds the output
      of kb/build.py; the key build of result.json holds the finished steps and the agent step that waits
      (next_step). Without the key maps in the profile, M2 reads the map index OUT/build/spans/maps/_index.json.
  rescore RUN_DIR [--source FILE]
      Recompute stale code measures against the recorded source revision. Supply --source for a moved original
      or matching historical revision. Older runs can use their retained snapshots.
  version [--write]
      Print the current measure code digests. --write stores them in kb/benchmark/version.json and raises the version
      when a digest changed.
  compare [--tolerance X] [--accept-smaller-base] BEFORE AFTER
      List each measure with its value before and after (generalization check of kb/IMPROVEMENT-LOOP.md, section
      "Benchmark knowledge base"). BEFORE and AFTER are the --out folders of two runs. The result file of a folder is
      FOLDER/result.json, else the result.json of the last run (key run) below FOLDER/PROFILE/RUN/. The file
      FOLDER/tests.json (keys ran, failures, errors, and outcomes: test identifier to outcome) gives the test result. The
      key test_changes lists the tests of compare_tests: newly_failed fails the check, no_longer_passed (a test that
      passed before and that the run after skipped or did not run) gives no result, and identifiers states compared or
      not recorded. A file in one folder only gives no result; without both files the tests are not measured. Each measure of
      BAD_DIRECTION (M1 to M5) and each test count of TEST_BAD_DIRECTION gets the move worse (a move in its bad
      direction), better, same, not measured (no entry in both result files: no run had the inputs of the measure),
      absent (an entry without a number value in both result files) or unavailable (a number value in one folder
      only). The moves not measured and absent block nothing. --tolerance X (a number from 0 to 1, default 0): a move
      of a measure of BAD_DIRECTION in its bad direction of at most X times the absolute value before gets the move
      same. The check fails (passed false) when a measure or a test count gets the move worse. Else a measure of
      BAD_DIRECTION or a test count with the move unavailable gives no result (passed null, list unavailable). Else a check without a
      measure of BAD_DIRECTION with a number value in both folders gives no result. Else the check passes. Exit code
      0 for a passed check, 1 for a failed check, 3 for a check without result (exit code 2 stays the code of an
      error). Conditions: another profile, seed or set of target SHA-256 values, or another digest of a measure, gives
      the move not comparable and no result; a result without such a key gives the mark not recorded and blocks
      nothing. A ratio measure (M2, M3, M5) whose denominator falls by more than the tolerance (smaller_base) gives no
      result; the option --accept-smaller-base accepts it. M4.consistent compares check_owl. The key causes and the
      error output hold one sentence per cause, with the values and the counts of both sides.
A profile is a JSON object. Keys: name, targets (paths or globs, relative to the repository root), domain, db (the
built KB), gold (files), questions, variants, repeat, agents (false: no agent measure), seed, as_of, maps, sample_size,
extract_out (the --out folder of kb/extract.py; the question writer reads the text of a target from the DoclingDocument
file that OUT/manifest.json gives for the file name of the target). Key questions: file (a question list), or known
(files) with bank (folder of the held-out bank) and draw (count), or generate (true: one agent writes the questions
from the targets). A question file that the profile names and that gives no valid question stops the run.
Key maps: index (JSON: document ID to file, format, heading; the map of a document is DOCUMENT.json beside the index)
and source_dir.
A locator of a question names a file relative to the repository root, or with a parameter: {source_dir}/NAME or
{extract_out}/docling/ID.json. The line of a DoclingDocument file (suffix .json) is a line of its normalized text
(passages.normalize_docling; the span maps give the same lines as norm_first_line and norm_last_line). The line of
another file is a line of the file. A locator with a parameter that the run does not give makes the question invalid.

Measures. Each measure has a code (key in result.json), a name, a title and a description. The entry in result.json
holds code, name, title and description.
  M1 gate_defects         Defects found by gate: closure, coverage and structure checks of kb/ontology.py on the built KB
  M2 grounding            Records supported by their source: share of definitions that pass quote_check and support
                          (kb/passages.py)
  M3 coverage             Source terms that reach the KB: share of candidate terms and passages in the KB or in a
                          recorded decision
  M4 structure            Modelling pitfalls: count of the items with an OOPS! pitfall that code detects (keys
                          pitfall_types: count of the pitfalls, entities: count of the graph terms, pitfalls: each item),
                          and check-owl of the export (consistent null with the cause without the package owlrl)
  M5 gold_comparison      Agreement with a reference ontology: recall, precision and F1 of terms, subclass pairs,
                          domain and range, definitions. The value is the mean of F1 over the components with a gold
                          statement (in_mean true); without one it is null. definitions_word_overlap compares words, not
                          meaning: differing_definitions lists each accepted pair with a different text
  M6 questions            Questions answered correctly: one agent answers from the KB alone; code scores the answers
  M7 sample_check         Defect share in a sample: one agent checks a code-drawn sample; code computes the upper bound
                          of the defect share. A reply without true or false for a record gives the value null: the keys
                          missing and invalid name the records, received holds the counts of the valid verdicts
  M8 reproducibility      Agreement of two builds: two builds of the same targets; agreement of the exported triples
                          (repeat 2)
  M9 variants             Comparison of build configurations: build per variant, each scored with M1 to M7 (only when the
                          profile names variants). Variant kind "skill" builds with the skill. Variant kind "baseline"
                          builds without the skill. Variant kind "export" scores an existing export file.
  M10 seeded_defects      Known defects that the checks catch: checks on tests/fixtures/ontology_defects.json (code only)
  M11 cost                Cost of the build: the agent calls that the run made, tokens and seconds from the run log

M10 runs as code only and makes no agent call. M11 reports the agent calls that the run made.
When agents are on, every measure runs on the main subject and on each variant.
A profile string may hold {source_dir}, {maps_index} or {extract_out}; run takes them from --source-dir,
--maps-index and --extract-out (the --out folder of kb/extract.py).
The database of --db and each database of a builder opens with ontology.open_db(FILE, 'read').
Agent calls go through call_agent(role, packet). Tests replace ADAPTER with a stub.
default_adapter requires ENG_SK_BENCHMARK_DEPLOYMENT and routes the role prompt and packet through
the engineering dispatcher. The dispatcher checks policy, discloses the attempt and records its result.
Use --no-agents for code-only measurement. Missing token observations remain UNKNOWN.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import glob
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import ontology  # noqa: E402
import owl2rl  # noqa: E402
from catalog_ranking import UNSPACED_SCRIPT  # noqa: E402
from checks import record_stop  # noqa: E402
from collection_store import name_unread  # noqa: E402
import passages  # noqa: E402
import reasoning  # noqa: E402
import relational  # noqa: E402
import row_write  # noqa: E402
import settings  # noqa: E402

BENCH_DIR = settings.path('BENCH_DIR', 'kb/benchmark')
VERSION_FILE = BENCH_DIR / 'version.json'
STATES_FILE = BENCH_DIR / 'question_states.json'
CATALOGUE = settings.path('CATALOGUE', 'kb/ontology-engineering/oops_catalogue.json')
DEFECTS_FIXTURE = settings.path('DEFECTS_FIXTURE', 'tests/fixtures/ontology_defects.json')
QUESTION_STATES = ('held_out', 'known', 'retired')
LEVELS = ('L1', 'L2')
ANSWER_KINDS = ('iri_set', 'label_set', 'number', 'yes_no')
DEFAULT_SEED = 'benchmark'
DEFAULT_DRAW = 20
DEFAULT_SAMPLE = 30
TEXT_LIMIT = 20000
AGENTS_DIR = settings.path('AGENTS_DIR', 'skills/knowledge-curation/agents')
ROLES = ('question_writer', 'answer', 'sample_checker', 'builder')
ROLE_PROMPTS = {role: AGENTS_DIR / f'benchmark-{role}.md' for role in ROLES}  # prompt file of each agent role


# Agent adapter
def default_adapter(role, packet):
    """Send only the role prompt and packet to the selected deployment."""
    deployment = os.environ.get('ENG_SK_BENCHMARK_DEPLOYMENT', '').strip()
    if not deployment:
        raise ValueError('set ENG_SK_BENCHMARK_DEPLOYMENT or run --no-agents')
    prompt = ROLE_PROMPTS[role].read_text(encoding='utf-8') + '\nJSON packet:\n' + json.dumps(packet, ensure_ascii=False)
    request = dict(task='benchmark', deployment=deployment, input=prompt, data_class='project',
                   purpose='Benchmark role ' + role, output='JSON result for ' + role)
    request['request_id'] = 'benchmark-' + hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    # Inherit stderr so a caller can see the dispatch disclosure before transmission.
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/eng_sk.py'), 'dispatch'],
                          input=json.dumps(request), stdout=subprocess.PIPE, text=True)
    if done.returncode:
        raise ValueError(f'benchmark request {request["request_id"]} incomplete. Check the dispatch journal')
    row = json.loads(done.stdout)
    if (row['status'] not in ('RESULT', 'VERIFIED') or row['request_id'] != request['request_id']
            or row['deployment'] != deployment):
        raise ValueError('invalid benchmark receipt')
    result = row['result']
    if isinstance(result, str):
        match = re.search(r'\{.*\}', result, re.S)
        result = json.loads(match.group(0)) if match else None
    if not isinstance(result, dict):
        raise ValueError('benchmark agent returned no JSON object')
    return dict(result=result, usage=row.get('usage'), model=row.get('actual_model') or 'UNKNOWN',
                attempt_id=row['attempt_id'], charge=row.get('charge'), billing=row['billing'])


ADAPTER = default_adapter


class RunLog:
    """Run log: one JSON line per agent call (role, seconds, tokens, model)."""

    def __init__(self, path, adapter=None):
        self.adapter = adapter if adapter is not None else ADAPTER
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text('')

    def call(self, role, packet):
        start = time.monotonic()
        reply = {}
        try:
            reply = self.adapter(role, packet)
            return reply.get('result') or {}
        finally:
            usage = reply.get('usage') or {}
            def count(key, alternate):
                value = usage.get(key, usage.get(alternate))
                return value if type(value) is int and value >= 0 else 'UNKNOWN'
            line = dict(role=role, seconds=round(time.monotonic() - start, 3),
                        model=reply.get('model') or 'UNKNOWN', attempt_id=reply.get('attempt_id'),
                        status='RESULT' if reply else 'INCOMPLETE',
                        input_tokens=count('input_tokens', 'prompt_tokens'),
                        output_tokens=count('output_tokens', 'completion_tokens'),
                        usage=usage, charge=reply.get('charge'), billing=reply.get('billing'))
            with self.path.open('a') as handle:
                handle.write(json.dumps(line) + '\n')

    def lines(self):
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()]

    def models(self, *roles):
        return sorted({x['model'] for x in self.lines() if not roles or x['role'] in roles}) or ['none']


# Subjects: the KB under measure
class Subject:
    """Hold one read transaction per input through graph export and scoring."""

    def __init__(self, name, db_paths=(), graph_file=None, as_of=None, *, pin=False, expected=None):
        import rdflib
        self.name = name
        self.db_paths = [Path(p) for p in db_paths]
        self.dbs = []
        self.graph = rdflib.Graph()
        self.turtle = ''
        self.pins = []
        try:
            for path in self.db_paths:
                if expected and not path.is_file():
                    raise ValueError(f'{path}: source unavailable. Supply the matching revision with --source')
                db = ontology.open_db(path, 'read')
                self.dbs.append(db)
                db.execute('BEGIN')
                day = expected['as_of'] if expected else as_of or _as_of_of(path)
                ontology.use_as_of(db, day)
                if pin or expected:
                    record = source_pin(db, day)
                    if expected and record != expected:
                        raise ValueError(f'{path}: benchmark source or schema changed. '
                                         'Supply the matching historical revision with --source')
                    self.pins.append(record)
                text = ontology.export_turtle(db)
                self.turtle += text
                self.graph.parse(data=text, format='turtle')
            if graph_file:
                text = Path(graph_file).read_text()
                self.turtle += text
                self.graph.parse(data=text, format=rdflib.util.guess_format(str(graph_file)) or 'turtle')
        except BaseException:
            self.close()
            raise

    @property
    def has_db(self):
        return bool(self.dbs)

    @property
    def has_graph(self):
        return len(self.graph) > 0

    def close(self):
        for db in self.dbs:
            db.close()


def _as_of_of(db):
    """The key as_of of the checks of the KB folder of the database file db (passages.kb_checks), or None."""
    try:
        value = passages.checks_as_of(passages.kb_checks(db))
    except (OSError, ValueError, KeyError):
        value = None
    return value


NO_DATE_EFFECT = ('The run has no date and reads each record, also a record with an end date. The validity of the records in dated '
                  'is unknown for this run.')
NO_DATE = f'The profile and the checks of the knowledge base hold no key as_of. {NO_DATE_EFFECT}'


def run_as_of(profile, db):
    """The as-of date of a run and its source: the profile, the checks of the KB folder, else no date with
    its cause: (None, NO_DATE), or the error of a checks file whose date the run cannot read."""
    if profile.get('as_of'):
        return profile['as_of'], 'profile'
    value = _as_of_of(ROOT / db) if db else None
    if value:
        return value, 'checks of the knowledge base'
    try:
        passages.checks_as_of(passages.kb_checks(ROOT / db if db else None))
    except (OSError, ValueError, KeyError) as error:
        return None, (f'The profile holds no key as_of, and the key as_of of the checks of the knowledge base is not readable: '
                      f'{error}. {NO_DATE_EFFECT}')
    return None, NO_DATE


def _digest_of(*functions):
    text = ''.join(inspect.getsource(f) for f in functions)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


MEASURES = {
    'M1': ('gate_defects', 'Defects found by gate', 'Count of rows of kb_entity, kb_meaning and kb_fact that the closure, coverage and structure checks of kb/ontology.py report.'),
    'M2': ('grounding', 'Records supported by their source', 'Share of definitions that pass quote_check and support of kb/passages.py.'),
    'M3': ('coverage', 'Source terms that reach the KB', 'Share of candidate terms and source passages that the KB or a recorded decision holds.'),
    'M4': ('structure', 'Modelling pitfalls', 'Count of items with an OOPS! pitfall that a code detector finds in the KB, with the check-owl result of the export.'),
    'M5': ('gold_comparison', 'Agreement with a reference ontology', 'Recall, precision and F1 of terms, subclass pairs, domain and range, and definitions against the gold files.'),
    'M6': ('questions', 'Questions answered correctly', 'Share of closed questions that one agent answers correctly from the KB alone. Code scores the answers.'),
    'M7': ('sample_check', 'Defect share in a sample', 'Upper bound of the defect share, from one agent check of a code-drawn sample (Clopper-Pearson).'),
    'M8': ('reproducibility', 'Agreement of two builds', 'Share of exported triples that two builds of the same targets have in common.'),
    'M9': ('variants', 'Comparison of build configurations', 'Build per variant of the profile, each scored with M1 to M7. A variant of kind baseline builds without the skill.'),
    'M10': ('seeded_defects', 'Known defects that the checks catch', 'Share of seeded defects of tests/fixtures/ontology_defects.json that the checks find.'),
    'M11': ('cost', 'Cost of the build', 'Agent calls, tokens and seconds from the run log.'),
}
MEASURE_CODE = {v[0]: k for k, v in MEASURES.items()}


def _entry(name, value, numerator, denominator, population, seed, model, code, **extra):
    """Entry of a measure. name is the readable name of the measure (key of MEASURE_CODE)."""
    key = MEASURE_CODE[name]
    return dict(code=key, name=name, title=MEASURES[key][1], description=MEASURES[key][2], value=value,
                numerator=numerator, denominator=denominator, population=population,
                seed=seed, model=model, digest=_digest_of(*code), **extra)


def _ratio(part, whole):
    return round(part / whole, 4) if whole else 0.0


def _f1(recall, precision):
    return round(2 * recall * precision / (recall + precision), 4) if recall + precision else 0.0


# M1 gate defects
def _defect_counts(result):
    counts = {}
    for key, value in result.items():
        if key in ('review', 'schema_views', 'options', 'document_shares', 'dated'):
            continue
        if isinstance(value, dict) and 'count' in value and 'items' in value:
            counts[key] = value['count']
    return counts


def m1_gate_defects(subject, ctx):
    if not subject.has_db:
        return None
    total, rows, per = 0, 0, {}
    for db in subject.dbs:
        for check, func in (('closure', ontology.closure), ('coverage', ontology.coverage),
                            ('structure', ontology.structure)):
            for key, count in _defect_counts(func(db)).items():
                per[f'{check}.{key}'] = per.get(f'{check}.{key}', 0) + count
                total += count
        rows += sum(db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('kb_entity', 'kb_meaning', 'kb_fact'))
    return _entry('gate_defects', total, total, rows, 'rows of kb_entity, kb_meaning and kb_fact', ctx['seed'], 'code',
                  (m1_gate_defects, _defect_counts), by_list={k: v for k, v in sorted(per.items()) if v})


# M2 grounding
def read_map_index(maps):
    """Entries of the map index of a profile: list of dict(document, file, format, heading, mapping)."""
    if not maps or not Path(ROOT / maps['index']).is_file():
        return []
    index_path = ROOT / maps['index']
    source_dir = ROOT / maps['source_dir']
    out = []
    for document, entry in sorted(json.loads(index_path.read_text()).items()):
        mapping_file = index_path.parent / f'{document}.json'
        if (source_dir / entry['file']).is_file() and mapping_file.is_file():
            out.append(dict(document=document, path=source_dir / entry['file'], format=entry.get('format'),
                            heading=entry.get('heading'), mapping=json.loads(mapping_file.read_text())))
    return out


def m2_grounding(subject, ctx):
    entries = ctx['map_entries']
    if not subject.has_db or not entries:
        return None
    checked, failed = 0, set()
    for db in subject.dbs:
        as_of = ontology.question_date(db)
        for entry in entries:
            document = ontology.index_document(db, entry['document'])
            quote = passages.quote_check(entry['path'], db, entry['mapping'], entry['format'], entry['heading'], as_of,
                                         document)
            support = passages.support(entry['path'], db, entry['mapping'], entry['format'], entry['heading'],
                                       as_of=as_of, document=document)
            checked += quote['checked']
            failed |= {f['meaning_id'] for f in quote['findings'] + support['findings']}
    if not checked:
        return None
    passed = checked - len(failed)
    return _entry('grounding', _ratio(passed, checked), passed, checked,
                  'current definitions of the mapped documents', ctx['seed'], 'code',
                  (m2_grounding, read_map_index))


# M3 coverage
def m3_coverage(subject, ctx):
    if not subject.has_db:
        return None
    terms = covered_terms = psgs = covered_psgs = 0
    for db in subject.dbs:
        terms += db.execute('SELECT count(*) FROM tmp_build_term_candidate').fetchone()[0]
        covered_terms += db.execute(
            'SELECT count(*) FROM tmp_build_term_candidate c WHERE EXISTS(SELECT 1 FROM kb_lexical_form f '
            'JOIN kb_meaning_form mf USING(form_id) WHERE f.normalized=c.normalized AND f.language=c.language) '
            'OR EXISTS(SELECT 1 FROM tmp_build_form_decision d WHERE d.normalized=c.normalized '
            'AND d.language=c.language)').fetchone()[0]
        psgs += db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0]
        covered_psgs += db.execute(
            'SELECT count(*) FROM src_source_passage p WHERE p.passage_id IN (SELECT passage_id FROM kb_meaning '
            'WHERE passage_id IS NOT NULL UNION SELECT passage_id FROM kb_fact WHERE passage_id IS NOT NULL '
            'UNION SELECT passage_id FROM kb_meaning_form WHERE passage_id IS NOT NULL '
            'UNION SELECT passage_id FROM src_entity_occurrence)').fetchone()[0]
    whole = terms + psgs
    if not whole:
        return None
    part = covered_terms + covered_psgs
    return _entry('coverage', _ratio(part, whole), part, whole, 'candidate terms and source passages',
                  ctx['seed'], 'code', (m3_coverage,),
                  terms=dict(covered=covered_terms, total=terms), passages=dict(covered=covered_psgs, total=psgs))


# M4 structure
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
SKOS = 'http://www.w3.org/2004/02/skos/core#'
CLASS_TYPES = (OWL + 'Class', RDFS + 'Class')
PROPERTY_TYPES = (OWL + 'ObjectProperty', OWL + 'DatatypeProperty', OWL + 'AnnotationProperty', RDF + 'Property')
TERM_TYPES = CLASS_TYPES + PROPERTY_TYPES + (OWL + 'NamedIndividual', SKOS + 'Concept', RDFS + 'Datatype')
STANDARD = (RDF, RDFS, OWL, SKOS, 'http://www.w3.org/2001/XMLSchema#')


def _typed(graph, types):
    import rdflib
    return {s for t in types for s in graph.subjects(rdflib.RDF.type, rdflib.URIRef(t)) if isinstance(s, rdflib.URIRef)}


def _p04(g):
    import rdflib
    out = []
    for s in sorted(_typed(g, CLASS_TYPES + PROPERTY_TYPES)):
        linked = any(p not in (rdflib.RDF.type, rdflib.SKOS.prefLabel, rdflib.SKOS.altLabel, rdflib.SKOS.hiddenLabel,
                               rdflib.SKOS.definition, rdflib.RDFS.label, rdflib.RDFS.comment)
                     for p, _ in g.predicate_objects(s)) or any(True for _ in g.subject_predicates(s))
        if not linked:
            out.append(str(s))
    return out


def _p08(g):
    import rdflib
    out = []
    for s in sorted(_typed(g, CLASS_TYPES + PROPERTY_TYPES)):
        named = any(True for p in (rdflib.RDFS.label, rdflib.SKOS.prefLabel) for _ in g.objects(s, p))
        described = any(True for p in (rdflib.RDFS.comment, rdflib.SKOS.definition) for _ in g.objects(s, p))
        if not named or not described:
            out.append(str(s))
    return out


def _p11(g):
    import rdflib
    out = []
    for s in sorted(_typed(g, (OWL + 'ObjectProperty', OWL + 'DatatypeProperty'))):
        if not any(True for _ in g.objects(s, rdflib.RDFS.domain)) or not any(True for _ in g.objects(s, rdflib.RDFS.range)):
            out.append(str(s))
    return out


def _p13(g):
    import rdflib
    out = []
    for s in sorted(_typed(g, (OWL + 'ObjectProperty',))):
        if not any(True for _ in g.objects(s, rdflib.OWL.inverseOf)) and not any(True for _ in g.subjects(rdflib.OWL.inverseOf, s)):
            out.append(str(s))
    return out


def _p19(g):
    import rdflib
    out = []
    for s in sorted(_typed(g, PROPERTY_TYPES)):
        if len(set(g.objects(s, rdflib.RDFS.domain))) > 1 or len(set(g.objects(s, rdflib.RDFS.range))) > 1:
            out.append(str(s))
    return out


def _p24(g):
    import rdflib
    return sorted(str(s) for s, o in g.subject_objects(rdflib.RDFS.subClassOf) if s == o)


def _p25(g):
    import rdflib
    return sorted(str(s) for s, o in g.subject_objects(rdflib.OWL.inverseOf) if s == o)


def _p32(g):
    import rdflib
    labels = {}
    for s in _typed(g, CLASS_TYPES):
        for label in g.objects(s, rdflib.SKOS.prefLabel):
            labels.setdefault(ontology.normalize(str(label)), set()).add(str(s))
    return sorted(i for ids in labels.values() if len(ids) > 1 for i in ids)


def _p34(g):
    import rdflib
    typed = {s for s, _ in g.subject_objects(rdflib.RDF.type)}
    out = set()
    for p in (rdflib.RDFS.subClassOf, rdflib.RDFS.domain, rdflib.RDFS.range):
        for o in g.objects(None, p):
            if isinstance(o, rdflib.URIRef) and o not in typed and not str(o).startswith(STANDARD):
                out.add(str(o))
    return sorted(out)


def _p36(g):
    pattern = re.compile(r'\.(rdf|owl|ttl|xml|html|n3|nt)(?=[#/]|$)')
    return sorted(str(s) for s in _typed(g, TERM_TYPES) if pattern.search(str(s)))


def _p38(g):
    import rdflib
    if any(True for _ in g.subjects(rdflib.RDF.type, rdflib.OWL.Ontology)) or not len(g):
        return []
    return ['no owl:Ontology declaration']


DETECTORS = dict(P04=_p04, P08=_p08, P11=_p11, P13=_p13, P19=_p19, P24=_p24, P25=_p25, P32=_p32, P34=_p34,
                 P36=_p36, P38=_p38)


def oops_titles():
    catalogue = json.loads(CATALOGUE.read_text())
    return {p['id']: p['title'] for p in catalogue['pitfalls']}


def m4_structure(subject, ctx):
    if not subject.has_graph or not CATALOGUE.is_file():
        return None
    import rdflib
    titles = oops_titles()
    found = []
    for pitfall, detect in sorted(DETECTORS.items()):
        items = detect(subject.graph)
        if items:
            found.append(dict(id=pitfall, title=titles[pitfall], count=len(items), items=items))
    extra = {}
    try:
        import owlrl
        graph = rdflib.Graph()
        graph += subject.graph
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(graph)
        errors = sorted(str(m) for m in graph.objects(None, rdflib.URIRef(
            'http://www.daml.org/2002/03/agents/agent-ont#error')))
        extra['check_owl'] = dict(consistent=not errors, errors=errors)
    except ImportError as error:
        extra['check_owl'] = dict(consistent=None, cause=f'no consistency check: the package {error.name} is absent')
    count = sum(pitfall['count'] for pitfall in found)
    return _entry('structure', count, count, len(DETECTORS), 'items with a pitfall, over the pitfalls with a code detector',
                  ctx['seed'], 'code', (m4_structure, oops_titles, *DETECTORS.values()), pitfalls=found,
                  pitfall_types=len(found), entities=len({term for triple in subject.graph for term in triple[::2]
                                                          if not isinstance(term, rdflib.Literal)}), **extra)


# M5 gold comparison
def _gold_graph(files):
    import rdflib
    graph = rdflib.Graph()
    for path in files:
        graph.parse(str(ROOT / path) if not Path(path).is_absolute() else str(path),
                    format=rdflib.util.guess_format(str(path)))
    return graph


def _namespace(iri):
    """The part of an identifier before its local name, with the last '#', '/' or, in an identifier without both, ':'."""
    mark = next((m for m in '#/:' if m in iri), None)
    return iri[:iri.rindex(mark) + 1] if mark else iri


def _facets(graph, scope=None):
    import rdflib
    inside = (lambda x: True) if scope is None else (lambda x: str(x).startswith(scope))
    terms = {str(s) for s in _typed(graph, TERM_TYPES) if inside(s)}
    subs, shape, defs = set(), set(), {}
    for predicate in (rdflib.RDFS.subClassOf, rdflib.RDFS.subPropertyOf):
        subs |= {(str(s), str(o)) for s, o in graph.subject_objects(predicate)
                 if isinstance(s, rdflib.URIRef) and isinstance(o, rdflib.URIRef) and str(s) in terms and str(o) in terms}
    for name, predicate in (('domain', rdflib.RDFS.domain), ('range', rdflib.RDFS.range)):
        shape |= {(str(s), name, str(o)) for s, o in graph.subject_objects(predicate)
                  if isinstance(s, rdflib.URIRef) and isinstance(o, rdflib.URIRef) and str(s) in terms}
    for predicate in (rdflib.SKOS.definition, rdflib.RDFS.comment):
        for s, o in graph.subject_objects(predicate):
            if str(s) in terms:
                defs.setdefault(str(s), str(o))
    return dict(terms=terms, subclass=subs, domain_range=shape, definitions=defs)


def _tokens(text):
    """The words of a text. Each character of a script without spaces between words is one word."""
    return {part for word in re.findall(r'\w+', text.casefold())
            for part in re.sub(f'({UNSPACED_SCRIPT.pattern})', r' \1 ', word).split()}


def _definition_match(gold, found):
    a, b = _tokens(gold), _tokens(found)
    return bool(a and b) and len(a & b) / len(a | b) >= 0.5


def _scores(gold, found, matched=None):
    hit = len(gold & found) if matched is None else matched
    recall, precision = _ratio(hit, len(gold)), _ratio(hit, len(found))
    return dict(recall=recall, precision=precision, f1=_f1(recall, precision), matched=hit, gold=len(gold),
                found=len(found), in_mean=bool(gold))


def m5_gold(subject, ctx):
    if not subject.has_graph or not ctx['gold']:
        return None
    gold_graph = _gold_graph(ctx['gold'])
    gold = _facets(gold_graph)
    spaces = {_namespace(t) for t in gold['terms']}
    found = _facets(subject.graph, tuple(spaces))
    parts = dict(terms=_scores(gold['terms'], found['terms']),
                 subclass_pairs=_scores(gold['subclass'], found['subclass']),
                 domain_range=_scores(gold['domain_range'], found['domain_range']))
    pairs = [dict(term=str(t), gold=d, found=found['definitions'][t]) for t, d in sorted(gold['definitions'].items())
             if t in found['definitions'] and _definition_match(d, found['definitions'][t])]
    parts['definitions_word_overlap'] = _scores(set(gold['definitions']), set(found['definitions']), len(pairs))
    differing = [pair for pair in pairs if ' '.join(pair['gold'].split()) != ' '.join(pair['found'].split())]
    counted = [p['f1'] for p in parts.values() if p['in_mean']]
    mean = round(sum(counted) / len(counted), 4) if counted else None
    return _entry('gold_comparison', mean, sum(p['matched'] for p in parts.values()),
                  sum(p['gold'] for p in parts.values()), 'terms, subclass pairs, domain and range, definitions of the gold files',
                  ctx['seed'], 'code', (m5_gold, _facets, _scores, _definition_match, _tokens, _namespace, _typed),
                  components=parts, differing_definitions=differing)


# Questions
def question_problem(record, params=None):
    """The failed check of a question record, or None when the record has the question format and each locator names
    a line of an existing file. params: the values of the parameters of a locator file ({source_dir}, {extract_out})."""
    try:
        if not (isinstance(record['id'], str) and isinstance(record['question'], str)
                and record['level'] in LEVELS and record['answer_kind'] in ANSWER_KINDS and record['locators']):
            return 'question format'
        if record['answer_kind'] in ('iri_set', 'label_set') and not isinstance(record['answer'], list):
            return 'answer is no list'
        for locator in record['locators']:
            path = ROOT / fill_params(locator['file'], params or {})
            if not path.is_file():
                return f"locator file {locator['file']} absent"
            if not 1 <= int(locator['line']) <= len(locator_lines(path)):
                return f"locator line {locator['line']} outside {locator['file']}"
        return None
    except (KeyError, TypeError, ValueError) as error:
        return f'{type(error).__name__}: {error}'


def validate_question(record, params=None):
    """True when question_problem finds no failed check."""
    return question_problem(record, params) is None


def keep_valid(records, params, dropped):
    """The valid records. Each other record adds (id, failed check) to the list dropped."""
    kept = []
    for record in records:
        problem = question_problem(record, params)
        if problem is None:
            kept.append(record)
        else:
            dropped.append((str(record.get('id')) if isinstance(record, dict) else repr(record), problem))
    return kept


def dropped_text(count, dropped):
    """Mark of a question set with dropped questions: 'K of N valid; dropped: ID (check), ...', else ''."""
    if not dropped:
        return ''
    return (f'{count - len(dropped)} of {count} valid; dropped: '
            + ', '.join(f'{qid} ({problem})' for qid, problem in dropped))


def locator_lines(path):
    """Lines that a question locator counts: the normalized text of a DoclingDocument file (suffix .json), else the
    lines of the file."""
    path = Path(path)
    if path.suffix.lower() == '.json':
        return passages.spans(path, 'docling')[0].split('\n')
    return path.read_text(errors='replace').split('\n')


def load_question_files(paths):
    out = []
    for path in paths:
        full = ROOT / path
        if full.is_file():
            out += json.loads(full.read_text())
    return out


def question_states():
    return json.loads(STATES_FILE.read_text()) if STATES_FILE.is_file() else {}


def draw_questions(bank, count, seed, states=None):
    """Code-only draw: the bank questions in state held_out (default state), sorted by id, `count` of them chosen
    with the seed. Questions in state known or retired never enter the draw."""
    states = question_states() if states is None else states
    pool = sorted((q for q in bank if states.get(q['id'], 'held_out') == 'held_out'), key=lambda q: q['id'])
    return sorted(random.Random(f'{seed}:draw').sample(pool, min(count, len(pool))), key=lambda q: q['id'])


def extracted_docling(name, extract_out):
    """The DoclingDocument file that EXTRACT_OUT/manifest.json gives for the source file name, else None."""
    manifest = ROOT / extract_out / 'manifest.json'
    if not manifest.is_file():
        return None
    for entry in json.loads(manifest.read_text(encoding='utf-8')).get('files', []):
        if entry.get('file') == name and entry.get('docling'):
            path = ROOT / extract_out / entry['docling']
            return path if path.is_file() else None
    return None


def target_text(path, extract_out=None):
    """The text of a target file for the question writer. extract_out: the --out folder of kb/extract.py; the
    normalized text of the DoclingDocument file of the target wins when manifest.json lists one. Else passages.spans
    reads the target."""
    full = ROOT / path if not Path(path).is_absolute() else Path(path)
    docling = extracted_docling(full.name, extract_out) if extract_out else None
    if docling is not None:
        return passages.spans(docling, 'docling')[0][:TEXT_LIMIT]
    try:
        return passages.spans(full)[0][:TEXT_LIMIT]
    except (OSError, ValueError, KeyError, UnicodeDecodeError):
        return full.read_text(errors='replace')[:TEXT_LIMIT]


def build_question_set(profile, targets, log, agents):
    """Questions of the run: (list, description). A user file wins. Else known questions plus a draw of the bank.
    Else one agent writes questions from the target files. ValueError when the profile names a question file
    (key file or key known) and the files give no valid question. A question that fails question_problem stays out of
    the run: the description names its ID and its failed check, and the file dropped_questions.json beside the run log
    lists them."""
    spec = profile.get('questions') or {}
    params = profile.get('params') or {}
    marks = []

    def mark(source, count, dropped):
        if dropped:
            marks.append(dict(source=source, read=count, dropped=[dict(id=i, check=c) for i, c in dropped]))
            (log.path.parent / 'dropped_questions.json').write_text(json.dumps(marks, indent=1) + '\n')
        return dropped_text(count, dropped)

    def valid(names):
        read, dropped = load_question_files(names), []
        kept = keep_valid(read, params, dropped)
        if names and not kept:
            raise ValueError(f"question files {', '.join(map(str, names))}: {len(read)} questions read, 0 valid; a "
                             'question needs the question format and locators that name lines of existing files '
                             '(parameters: --source-dir, --extract-out)')
        return kept, mark(', '.join(map(str, names)), len(read), dropped)
    if spec.get('file'):
        questions, note = valid([spec['file']])
        return questions, f"user file {spec['file']}" + (f'; {note}' if note else '')
    known, known_note = valid(spec.get('known', []))
    bank_dir = ROOT / spec['bank'] if spec.get('bank') else None
    bank, bank_note = [], ''
    if bank_dir and bank_dir.is_dir():
        read, dropped = load_question_files(sorted(str(p.relative_to(ROOT)) for p in bank_dir.glob('*.json'))), []
        bank = keep_valid(read, None, dropped)
        bank_note = mark(spec['bank'], len(read), dropped)
    if known or bank:
        drawn = draw_questions(bank, spec.get('draw', DEFAULT_DRAW), profile['seed'])
        return (known + drawn, f'{len(known)} known and {len(drawn)} drawn from the held-out bank'
                + (f'; known files: {known_note}' if known_note else '') + (f'; bank: {bank_note}' if bank_note else ''))
    if spec.get('generate') and agents and targets:
        packet = dict(task='Write closed-answer questions from the texts. Each answer comes from the text.',
                      format=dict(id='str', question='str', level='L1|L2', answer_kind='|'.join(ANSWER_KINDS),
                                  answer='list or value', locators=[dict(file='path', line='1-based line')]),
                      texts={str(t): target_text(t, profile.get('extract_out')) for t in targets})
        read, dropped = log.call('question_writer', packet).get('questions', []), []
        questions = keep_valid(read, None, dropped)
        note = mark('question_writer', len(read), dropped)
        return questions, 'generated by one agent from the target files' + (f'; {note}' if note else '')
    return [], 'none'


def _norm_set(values):
    return sorted(ontology.normalize(str(v)) for v in values)


def score_answer(question, answer):
    kind, expected = question['answer_kind'], question['answer']
    try:
        if kind in ('iri_set', 'label_set'):
            return _norm_set(answer) == _norm_set(expected)
        if kind == 'number':
            return float(answer) == float(expected)
        return ontology.normalize(str(answer)) == ontology.normalize(str(expected))
    except (TypeError, ValueError):
        return False


def m6_questions(subject, ctx):
    if not ctx['agents'] or not subject.has_graph or not ctx['questions']:
        return None
    questions = ctx['questions']
    packet = dict(task='Answer each question from the KB only. Give the answer in the kind named.',
                  questions=[dict(id=q['id'], question=q['question'], answer_kind=q['answer_kind']) for q in questions],
                  kb_turtle=subject.turtle)
    answers = ctx['log'].call('answer', packet).get('answers', {})
    right = sum(score_answer(q, answers[q['id']]) for q in questions if q['id'] in answers)
    return _entry('questions', _ratio(right, len(questions)), right, len(questions), ctx['question_population'],
                  ctx['seed'], ctx['log'].models('answer'), (m6_questions, score_answer, _norm_set))


# M7 sample check
def clopper_pearson_upper(defects, n, alpha=0.05):
    """Upper end of the one-sided 1-alpha confidence interval of the share of defects (n draws, `defects` found)."""
    if n == 0 or defects >= n:
        return 1.0

    def cdf(p):
        return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(defects + 1))
    low, high = 0.0, 1.0
    for _ in range(60):
        mid = (low + high) / 2
        low, high = (mid, high) if cdf(mid) > alpha else (low, mid)
    return round(high, 4)


def span_texts(entries):
    """Passage ID to the span texts of the mapped sources."""
    out = {}
    for entry in entries:
        text, items = passages.spans(entry['path'], entry['format'], entry['heading'])
        for item in items:
            out.setdefault(passages.passage_of(entry['mapping'], item), []).append(text[item['start']:item['end']])
    return out


def m7_sample(subject, ctx):
    if not ctx['agents'] or not subject.has_db or not ctx['map_entries']:
        return None
    spans = span_texts(ctx['map_entries'])
    records = []
    for index, db in enumerate(subject.dbs):
        for meaning, definition, passage in db.execute(
                'SELECT meaning_id,definition,passage_id FROM current_meaning WHERE passage_id IS NOT NULL ORDER BY 1'):
            if passage in spans:
                records.append(dict(meaning_id=meaning, definition=definition, passage_id=passage,
                                    span=' '.join(spans[passage])))
    if not records:
        return None
    size = min(ctx['sample_size'], len(records))
    sample = sorted(random.Random(f"{ctx['seed']}:sample").sample(records, size), key=lambda r: r['meaning_id'])
    packet = dict(task='For each record decide if the span supports the definition. Answer verdicts: id to true when '
                       'the record is a defect.', records=sample)
    verdicts = ctx['log'].call('sample_checker', packet).get('verdicts')
    verdicts = verdicts if isinstance(verdicts, dict) else {}
    names = [r['meaning_id'] for r in sample]
    missing = [name for name in names if name not in verdicts]
    invalid = [name for name in names if name in verdicts and not isinstance(verdicts[name], bool)]
    defects = sum(1 for name in names if verdicts.get(name) is True)
    received = dict(count=size - len(missing) - len(invalid), defects=defects)
    extra = dict(missing=missing, invalid=invalid, unknown_ids=sorted(set(verdicts) - set(names)), received=received)
    complete = not missing and not invalid
    if not complete:
        extra['cause'] = (f'{received["count"]} of {size} records have a verdict true or false; {defects} of them are '
                          f'defects. No verdict: {", ".join(missing) or "none"}. Verdict of another type: '
                          f'{", ".join(invalid) or "none"}.')
    return _entry('sample_check', clopper_pearson_upper(defects, size) if complete else None,
                  defects if complete else None, size,
                  f'{size} of {len(records)} records with a mapped span', ctx['seed'],
                  ctx['log'].models('sample_checker'), (m7_sample, clopper_pearson_upper, span_texts),
                  confidence=0.95, **extra)


# M10 seeded defects
FIXTURE_EVIDENCE = (('TEST-OD101-S3', 'Section 3', 'An iterative process builds an ontology in seven steps.'),
                    ('TEST-OD101-S4', 'Section 4', 'A modeller checks each class for a definition and a place in the hierarchy.'))
FIXTURE_DOC = dict(issuer='Stanford', title='Ontology Development 101: A Guide to Creating Your First Ontology',
                   revision='2001', type='method guide',
                   url='https://protege.stanford.edu/publications/ontology_development/ontology101.pdf',
                   scope='ontology development', limits='test fixture paraphrase', status='active',
                   acquisition='local reading', statement_kind='recommendation')


def _defect_db(day):
    seed = owl2rl.source_seed()
    for sid, locator, claim in FIXTURE_EVIDENCE:
        seed['evidence'].append(dict(FIXTURE_DOC, id=sid, locator=locator, claim=claim))
    db = sqlite3.connect(':memory:')
    db.execute('PRAGMA foreign_keys=ON')
    relational.build(db, seed)
    ontology.migrate(db)
    ontology.load_owl2rl(db)
    ontology.use_as_of(db, day)
    with db:
        # The meanings of tests/fixtures/ontology_defects.json cite the domain `general`.
        row_write.write(db, 'kb_domain', ('general', 'General', None, None), conflict='IGNORE')
    return db


def _record_found(rows, wanted):
    if isinstance(wanted, dict):
        return any(all(row.get(k) == v for k, v in wanted.items()) for row in rows)
    return wanted in rows


def m10_seeded(ctx):
    if not DEFECTS_FIXTURE.is_file():
        return None
    fixture = json.loads(DEFECTS_FIXTURE.read_text())
    day = '2026-12-07'
    db = _defect_db(day)
    with db:
        for record in fixture['records']:
            ontology.load(db, record['load'])
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / fixture['source']['file']
        source.write_text(fixture['source']['text'])
        results = dict(structure=ontology.structure(db), closure=ontology.closure(db),
                       support=passages.support(source, db, fixture['source']['map'], min_words=5, min_share=0.3,
                                                as_of=day))
    found = []
    for record in fixture['records']:
        hits = []
        for expected in record['gate']:
            result = results[expected['check']][expected['list']]
            rows = result['items'] if isinstance(result, dict) and 'items' in result else result
            if expected['check'] == 'support':
                rows = [dict(r, document='D') for r in result] if isinstance(result, list) else rows
            hits.append(_record_found(rows, expected['record']))
        if all(hits):
            found.append(record['class'])
    db.close()
    total = len(fixture['records'])
    missed = [r['class'] for r in fixture['records'] if r['class'] not in found]
    return _entry('seeded_defects', _ratio(len(found), total), len(found), total,
                  'defect classes of tests/fixtures/ontology_defects.json', ctx['seed'], 'code',
                  (m10_seeded, _defect_db, _record_found), found=found, missed=missed)


# Builds, M8, M9
def build_kb(log, name, kind, targets, domain, workdir):
    """One builder agent call per target. Result: the list of database paths."""
    paths = []
    for index, target in enumerate(targets):
        out = Path(workdir) / f'{name}-{index}.sqlite3'
        packet = dict(task='Build a KB from the target file.', kind=kind, with_skill=(kind == 'skill'),
                      target=str(target), domain=domain, out_db=str(out))
        reply = log.call('builder', packet)
        if reply.get('db') and Path(reply['db']).is_file():
            paths.append(Path(reply['db']))
    return paths


def m8_repeat(ctx):
    if ctx['repeat'] != 2 or not ctx['agents'] or not ctx['targets']:
        return None
    graphs = []
    for run in (1, 2):
        paths = build_kb(ctx['log'], f'repeat{run}', 'skill', ctx['targets'], ctx['domain'], ctx['run_dir'] / 'builds')
        with closing(Subject(f'repeat{run}', paths, as_of=ctx['as_of'])) as subject:
            graphs.append({tuple(map(str, t)) for t in subject.graph})
    union = graphs[0] | graphs[1]
    same = graphs[0] & graphs[1]
    return _entry('reproducibility', _ratio(len(same), len(union)), len(same), len(union),
                  'triples of two builds of the same targets', ctx['seed'], ctx['log'].models('builder'), (m8_repeat,))


def score_subject(subject, ctx, include_agents=True):
    """Entries M1 to M7 for one subject. A measure without inputs gives no entry."""
    out = {}
    for key, func in (('M1', m1_gate_defects), ('M2', m2_grounding), ('M3', m3_coverage), ('M4', m4_structure),
                      ('M5', m5_gold), ('M6', m6_questions), ('M7', m7_sample)):
        if not include_agents and key in ('M6', 'M7'):
            continue
        entry = func(subject, ctx)
        if entry is not None:
            out[key] = entry
    return out


def m9_variants(ctx):
    variants = ctx['variants']
    if not variants or not ctx['agents']:
        return None
    scored = {}
    for variant in variants:
        kind = variant.get('kind', 'skill')
        if kind == 'export':
            subject = Subject(variant['name'], graph_file=ROOT / variant['export'], as_of=ctx['as_of'])
        else:
            targets = [ROOT / t for t in variant['targets']]
            paths = build_kb(ctx['log'], variant['name'], kind, targets, ctx['domain'], ctx['run_dir'] / 'builds')
            subject = Subject(variant['name'], paths, as_of=ctx['as_of'])
        with closing(subject):
            variant_ctx = dict(ctx, gold=variant.get('gold', ctx['gold']))
            scored[variant['name']] = score_subject(subject, variant_ctx)
    return _entry('variants', len(scored), len(scored), len(variants), 'variants of the profile', ctx['seed'],
                  ctx['log'].models('builder'), (m9_variants, build_kb), variants=scored)


def m11_cost(ctx):
    lines = ctx['log'].lines()
    if not lines:
        return None
    # An idempotent response can appear more than once. Count each billed attempt once.
    attempts = {line.get('attempt_id') or i: line for i, line in enumerate(lines)}
    def total(key):
        values = [x[key] for x in attempts.values()]
        return sum(values) if all(type(x) is int for x in values) else 'UNKNOWN'
    units = sorted({x['billing'] for x in attempts.values() if x.get('billing')})
    charges = {}
    for unit in units:
        values = [x['charge'] for x in attempts.values() if x.get('billing') == unit]
        charges[unit] = sum(values) if all(type(x) is int for x in values) else 'UNKNOWN'
    count = len(attempts)
    return _entry('cost', count, count, count, 'distinct attempts in the run log', ctx['seed'],
                  ctx['log'].models(), (m11_cost,), input_tokens=total('input_tokens'),
                  output_tokens=total('output_tokens'), charges_by_unit=charges, requests=len(lines),
                  seconds=round(sum(x['seconds'] for x in lines), 3),
                  calls_by_role={r: sum(1 for x in attempts.values() if x['role'] == r) for r in sorted({x['role'] for x in lines})})


# Profile and run
def fill_params(value, params):
    """Replace {name} in each string of a profile with params[name]. An unknown name raises ValueError."""
    if isinstance(value, str):
        def one(match):
            if match.group(1) not in params:
                raise ValueError(f'profile parameter {match.group(1)} has no value')
            return str(params[match.group(1)])
        return re.sub(r'\{([a-z_]+)\}', one, value)
    if isinstance(value, list):
        return [fill_params(v, params) for v in value]
    if isinstance(value, dict):
        return {k: fill_params(v, params) for k, v in value.items()}
    return value


def load_profile(path=None, params=None, **options):
    profile = fill_params(json.loads(Path(path).read_text()), params or {}) if path else {}
    # A profile of kb/improve.py holds the home folder as `~` (kb/paths.py).
    if profile.get('db'):
        profile['db'] = os.path.expanduser(profile['db'])
    if isinstance(profile.get('targets'), list):
        profile['targets'] = [os.path.expanduser(place) for place in profile['targets']]
    if isinstance(profile.get('maps'), dict):
        profile['maps'] = {key: os.path.expanduser(value) if isinstance(value, str) else value for key, value in profile['maps'].items()}
    profile['params'] = dict(params or {})
    profile.setdefault('name', Path(path).stem if path else 'manual')
    for key, value in options.items():
        if value is not None and value != []:
            profile[key] = value
    profile.setdefault('targets', [])
    profile.setdefault('domain', 'general')
    profile.setdefault('gold', [])
    profile.setdefault('variants', [])
    profile.setdefault('repeat', 1)
    profile.setdefault('agents', True)
    profile.setdefault('seed', DEFAULT_SEED)
    profile.setdefault('sample_size', DEFAULT_SAMPLE)
    return profile


def resolve_targets(patterns):
    found = []
    for pattern in patterns:
        found += sorted(glob.glob(pattern if Path(pattern).is_absolute() else str(ROOT / pattern)))
    return sorted(set(found))


def source_pin(db, day):
    """Hash the logical SQLite snapshot, including committed WAL rows, without a second database.

    The ontology digest intentionally skips some columns and tables. Here the benchmark needs all
    stored rows, including relation and FTS shadow tables. SQLite supplies rowid order for ordinary
    tables and primary key order for WITHOUT ROWID tables when scanning without indexes.
    """
    schema = list(db.execute('SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name'))
    version = db.execute('PRAGMA main.user_version').fetchone()[0]
    schema_hash = hashlib.sha256(json.dumps([version, schema], ensure_ascii=True).encode()).hexdigest()
    rows = hashlib.sha256()
    for _, name, kind, _, without_rowid, _ in sorted(db.execute('PRAGMA main.table_list')):
        if kind not in ('table', 'shadow') or name == 'sqlite_schema':
            continue
        table = '"' + name.replace('"', '""') + '"'
        # Explicit order avoids a dependency on planner settings such as reverse_unordered_selects.
        info = list(db.execute(f'PRAGMA main.table_xinfo({table})'))
        columns = {r[1].lower() for r in info}
        rowid = next((x for x in ('rowid', '_rowid_', 'oid') if x not in columns), None)
        if without_rowid or not rowid:
            keys = sorted((r[5], r[1]) for r in info if r[5])
            order = ','.join('"' + key.replace('"', '""') + '"' for _, key in keys)
            fields = '*'
        else:
            order = rowid
            fields = rowid + ',*'
        rows.update(repr(name).encode() + b'\n')
        query = f'SELECT {fields} FROM main.{table} NOT INDEXED'
        if order:
            query += ' ORDER BY ' + order
        for row in db.execute(query):
            rows.update(repr(row).encode() + b'\n')
    return dict(format='sqlite-logical-v1', as_of=day, schema_sha256=schema_hash, rows_sha256=rows.hexdigest())


BUILD_FOLDER = 'build'  # --out folder of kb/build.py below the --out folder of run (build_targets)
BUILD_SOURCE_LIST = 'sources.jsonl'  # source list of the targets below the --out folder of run (build_targets)
BUILD_SCRIPT = ROOT / 'kb' / 'build.py'
# Result file of build step language-check below the --out folder of kb/build.py (kb/build.py LANGUAGE_RESULT), and
# the reason of its results: the build of the targets runs no agent step.
BUILD_LANGUAGE_RESULT = 'language-check.json'
BUILD_LANGUAGE_REASON = 'build of the benchmark targets without agents: no language check'


def target_source_list(targets, path):
    """Write the JSON Lines source list path (format of kb/acquire.py) with one entry per target file: id (the file
    name without suffix; a repeated name gets the suffix -2, -3, ...), path (absolute), sha256, and null for title,
    publisher, edition, url, download_url, licence and extraction. Result: the entries."""
    entries, seen = [], {}
    for target in targets:
        path_of = Path(target).resolve()
        stem = path_of.stem
        seen[stem] = seen.get(stem, 0) + 1
        entries.append(dict(id=stem if seen[stem] == 1 else f'{stem}-{seen[stem]}', path=str(path_of), title=None,
                            publisher=None, edition=None, url=None, download_url=None, licence=None,
                            sha256=hashlib.sha256(path_of.read_bytes()).hexdigest(), extraction=None))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(entry, ensure_ascii=False) + '\n' for entry in entries), encoding='utf-8')
    return entries


def build_targets(targets, db, folder, domain):
    """Build the database db from the target files with the code steps of kb/build.py of this repository (ROOT): the
    command writes FOLDER/sources.jsonl (target_source_list) and runs kb/build.py --db db --source-list
    FOLDER/sources.jsonl --out FOLDER/build --extractions FOLDER/extractions --max-ocr-agents 1 --domain domain
    --language-check log. The option --extractions keeps the copies of the Docling extractions in FOLDER. The step
    language-check of kb/build.py gets the result file FOLDER/build/language-check.json: each target without a result
    gets a result that is not sure (language null, by code, BUILD_LANGUAGE_REASON), so the texts of the targets
    without a tag get the tag und and the step runs no agent. kb/build.py stops before the next agent step; the run
    starts no agent step. ValueError for a target that is no file or for an exit code other than 0.
    Result: db, source_list, out, finished (the finished steps) and next_step (the agent step that waits, or null)."""
    missing = [str(target) for target in targets if not Path(target).is_file()]
    if missing:
        raise ValueError(f'target is no file: {", ".join(missing)}')
    folder = Path(folder)
    source_list = folder / BUILD_SOURCE_LIST
    entries = target_source_list(targets, source_list)
    result_file = folder / BUILD_FOLDER / BUILD_LANGUAGE_RESULT
    results = json.loads(result_file.read_text(encoding='utf-8')) if result_file.is_file() else {'sources': {}}
    for entry in entries:
        results['sources'].setdefault(entry['id'], dict(language=None, sure=False, by='code',
                                                        reason=BUILD_LANGUAGE_REASON))
    result_file.parent.mkdir(parents=True, exist_ok=True)
    result_file.write_text(json.dumps(results, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    command = [sys.executable, '-B', str(BUILD_SCRIPT), '--db', str(db), '--source-list', str(source_list),
               '--out', str(folder / BUILD_FOLDER), '--extractions', str(folder / 'extractions'),
               '--max-ocr-agents', '1', '--domain', domain,
               '--language-check', 'log']
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    (folder / 'build.txt').write_text(done.stdout + done.stderr, encoding='utf-8')
    if done.returncode != 0:
        raise ValueError(f'kb/build.py: exit code {done.returncode} (output {folder / "build.txt"})')
    state = json.loads(done.stdout)
    return dict(db=str(db), source_list=str(source_list), out=str(folder / BUILD_FOLDER),
                finished=state.get('finished', []), next_step=(state.get('next') or {}).get('step'))


def build_maps(folder):
    """The key maps of a profile for the map index of the build of build_targets: index FOLDER/build/spans/maps/
    _index.json, source_dir FOLDER/build (the root of the map entries of kb/load_sources.py)."""
    build_out = Path(folder) / BUILD_FOLDER
    return dict(index=str(build_out / 'spans' / 'maps' / '_index.json'), source_dir=str(build_out))


def db_below_out(db, out_root):
    """True when the database path db (relative to ROOT, or absolute) lies below the folder out_root. Only such a
    database gets the build of the targets (run): the build writes no database outside the folder of the run."""
    return (ROOT / db).resolve().is_relative_to((ROOT / out_root).resolve())


def run(profile, out_root=None, run_id=None, *, adapter=None):
    """Run the measures of a profile. Result: the result record, also written to RUN_DIR/result.json. When the profile
    gives targets and a database file db that does not exist, the command first builds db from the targets
    (build_targets, key build of the result) and, without the key maps in the profile, measures M2 with the map index
    of this build (build_maps). The build starts only for a database path below out_root (db_below_out): a database
    path elsewhere, for example a mistyped path of a knowledge base folder, gets no build."""
    stamp = run_id or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
    if not out_root:
        raise ValueError('out_root is required')
    folder = Path(out_root)
    profile_dir = folder / profile['name']
    run_dir = profile_dir / stamp
    targets = resolve_targets(profile['targets'])
    db = profile.get('db')
    built = None
    if db and profile['targets'] and not (ROOT / db).exists() and db_below_out(db, folder):
        if not targets:
            raise ValueError(f'the targets {", ".join(map(str, profile["targets"]))} name no file')
        built = build_targets(targets, ROOT / db, folder, profile['domain'])
        if not profile.get('maps'):
            profile['maps'] = build_maps(folder)
    run_dir.mkdir(parents=True)
    log = RunLog(run_dir / 'agent_log.jsonl', adapter)
    agents = profile['agents'] is not False
    map_entries = read_map_index(profile.get('maps'))
    as_of, as_of_source = run_as_of(profile, db)
    questions, population = build_question_set(profile, targets, log, agents)
    ctx = dict(seed=profile['seed'], gold=profile['gold'], targets=targets, domain=profile['domain'], agents=agents,
               log=log, run_dir=run_dir, map_entries=map_entries, questions=questions, question_population=population,
               sample_size=profile['sample_size'], repeat=profile['repeat'], variants=profile['variants'], as_of=as_of)
    (run_dir / 'profile.json').write_text(json.dumps(profile, indent=1, sort_keys=True))
    measures = {}
    with closing(Subject('main', [ROOT / db] if db else (), as_of=as_of, pin=True)) as subject:
        measures.update(score_subject(subject, ctx))
        source_revision = subject.pins[0] if db else None
        dated = ontology.dated_records(subject.dbs[0]) if db and as_of is None else None
    for key, entry in (('M8', m8_repeat(ctx)), ('M9', m9_variants(ctx)), ('M10', m10_seeded(ctx)), ('M11', m11_cost(ctx))):
        if entry is not None:
            measures[key] = entry
    result = dict(profile=profile['name'], run=stamp, version=json.loads(VERSION_FILE.read_text()).get('version')
                  if VERSION_FILE.is_file() else None, seed=profile['seed'],
                  as_of=as_of, as_of_source=as_of_source,
                  targets=[dict(path=str(path), sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())
                           for path in targets if Path(path).is_file()], measures=measures)
    if dated is not None:
        result['dated'] = dict(count=len(dated), items=[list(row) for row in dated])
    if source_revision:
        result['source_revision'] = source_revision
    if built:
        result['build'] = built
    (run_dir / 'result.json').write_text(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
    line = dict(run=stamp, time=datetime.now(timezone.utc).isoformat(), version=result['version'],
                values={k: v['value'] for k, v in sorted(measures.items())})
    with (profile_dir / 'history.jsonl').open('a') as handle:
        handle.write(json.dumps(line, sort_keys=True) + '\n')
    return result


# Digests, version, rescore
def measure_digests():
    groups = dict(M1=(m1_gate_defects, _defect_counts), M2=(m2_grounding, read_map_index), M3=(m3_coverage,),
                  M4=(m4_structure, oops_titles, *DETECTORS.values()),
                  M5=(m5_gold, _facets, _scores, _definition_match, _tokens, _namespace, _typed),
                  M6=(m6_questions, score_answer, _norm_set), M7=(m7_sample, clopper_pearson_upper, span_texts),
                  M8=(m8_repeat,), M9=(m9_variants, build_kb), M10=(m10_seeded, _defect_db, _record_found),
                  M11=(m11_cost,))
    return {k: _digest_of(*v) for k, v in groups.items()}


def write_version():
    current = measure_digests()
    old = json.loads(VERSION_FILE.read_text()) if VERSION_FILE.is_file() else dict(version=0, measures={})
    version = old['version'] if old['measures'] == current else old['version'] + 1
    VERSION_FILE.write_text(json.dumps(dict(version=version, measures=current), indent=1, sort_keys=True) + '\n')
    return dict(version=version, measures=current)


def rescore(run_dir, source=None):
    """Recheck the source revision before replacing any stale code scores."""
    run_dir = Path(run_dir)
    result = json.loads((run_dir / 'result.json').read_text())
    profile = json.loads((run_dir / 'profile.json').read_text())
    current = measure_digests()
    stale = [k for k, v in result['measures'].items() if k in ('M1', 'M2', 'M3', 'M4', 'M5', 'M10') and v['digest'] != _entry_digest(k, current)]
    pin = result.get('source_revision')
    if pin:
        files = [Path(source) if source else ROOT / profile['db']]
        day = pin['as_of']
    else:
        if source:
            raise ValueError('This historical run has no source revision for verifying --source')
        files = sorted((run_dir / 'snapshot').glob('*.sqlite3'))
        day = profile.get('as_of')
        if profile.get('db') and not files:
            raise ValueError('Missing historical snapshot and source revision')
    ctx = dict(seed=profile['seed'], gold=profile['gold'], agents=False, map_entries=read_map_index(profile.get('maps')))
    with closing(Subject('main', files, as_of=day, expected=pin)) as subject:
        fresh = score_subject(subject, ctx, include_agents=False)
    if 'M10' in stale:
        fresh['M10'] = m10_seeded(ctx)
    for key in stale:
        if key in fresh:
            result['measures'][key] = fresh[key]
    (run_dir / 'result.json').write_text(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
    return dict(rescored=sorted(set(stale) & set(fresh)))


def _entry_digest(key, current):
    return current[key]


# Generalization check: compare
# The bad direction of each measure of the check: up (a higher value is worse) or down (a lower value is worse).
BAD_DIRECTION = {'M1': 'up', 'M2': 'down', 'M3': 'down', 'M4': 'up', 'M5': 'down'}
TESTS_FILE = 'tests.json'
# The bad direction of each test count of TESTS_FILE.
TEST_BAD_DIRECTION = {'failures': 'up', 'errors': 'up'}
# Exit code of compare for a check without result (a measure of BAD_DIRECTION with the move unavailable, or no measure
# of BAD_DIRECTION with a number value in both folders).
COMPARE_NO_RESULT = 3
# Move of a measure of BAD_DIRECTION without an entry in both result files: no run measured it (a measure without inputs
# has no entry in result.json).
NOT_MEASURED = 'not measured'
# Move of a measure of BAD_DIRECTION with an entry but without a number value in both result files. It blocks nothing.
ABSENT = 'absent'


def result_file(folder):
    """The result file of the run folder folder: FOLDER/result.json, else the result.json of the run with the last key
    run below FOLDER/PROFILE/RUN/. ValueError without result file."""
    folder = Path(folder)
    if (folder / 'result.json').is_file():
        return folder / 'result.json'
    found = sorted(folder.glob('*/*/result.json'))
    if not found:
        raise ValueError(f'{folder}: no result.json in the folder and no PROFILE/RUN/result.json below it')
    return max(found, key=lambda path: (str(json.loads(path.read_text(encoding='utf-8')).get('run', '')), str(path)))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def move(before, after, bad, tolerance=0):
    """The move of a value from before to after with the bad direction bad (up or down): worse, better, same, or
    unavailable when a value is no number. A move in the bad direction of at most tolerance times the absolute value
    before gets the move same."""
    if not _number(before) or not _number(after):
        return 'unavailable'
    if after == before:
        return 'same'
    if after > before if bad == 'up' else after < before:
        return 'same' if abs(after - before) <= tolerance * abs(before) else 'worse'
    return 'better'


def tolerance_value(text):
    """The value of the option --tolerance: a number from 0 to 1. ValueError for another value."""
    value = float(text)
    if not 0 <= value <= 1 or math.isnan(value):
        raise ValueError(f'--tolerance {text}: no number from 0 to 1')
    return value


LOADER_TEST = re.compile(r'^unittest\.loader\.(?:_FailedTest|ModuleSkipped)\.')
FIXTURE_NAMES = ('setUpModule', 'tearDownModule', 'setUpClass', 'tearDownClass')


def test_scope(item):
    """The module or the class of an item that is no test of its own: the import error of a module
    (unittest.loader._FailedTest.M) and an error of a fixture (M.setUpModule, M.C.setUpClass). None for a test."""
    if LOADER_TEST.match(item):
        return LOADER_TEST.sub('', item)
    head, _, last = item.rpartition('.')
    return head if head and last in FIXTURE_NAMES else None


def test_outcome(outcomes, item):
    """The outcome of the test item in the object outcomes (kb/loop_sandbox.py OUTCOME_RUNNER). An item with a
    test_scope passed when a test below the scope passed and no entry below it is an error. A test without an entry
    takes the outcome of an error or a skip of its module or class, else 'did not run'. None without outcomes."""
    if outcomes is None:
        return None
    names = {name: LOADER_TEST.sub('', name) for name in outcomes}
    scope = test_scope(item)
    if scope is not None:
        below = [outcomes[name] for name, plain in names.items() if (plain + '.').startswith(scope + '.')]
        for outcome in ('error', 'passed', 'failure', 'unexpected_success', 'expected_failure', 'skipped'):
            if outcome in below:
                return outcome
        item = scope
    if item in outcomes:
        return outcomes[item]
    above = [outcomes[name] for name in outcomes if (scope := test_scope(name)) and item.startswith(scope + '.')
             and outcomes[name] in ('error', 'skipped')]
    return above[0] if above else 'did not run'


def _test_counts(folder):
    path = Path(folder) / TESTS_FILE
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


FAILING_OUTCOMES = ('failure', 'error', 'unexpected_success')


def compare_tests(before, after):
    """Compare two test records (the counts ran, failures and errors, and outcomes: test identifier to outcome); None
    stands for an absent record. Result: counts (one entry per count of TEST_BAD_DIRECTION), ran of both sides,
    newly_failed (a test without a failing outcome before and with one after), newly_passed, no_longer_passed (a test
    that passed before and has the outcome skipped, expected_failure or did not run after), identifiers (compared, or not
    recorded: one record holds no outcomes, and code compared the counts only), worse and unavailable (names of the
    moves). A test that fails on both sides enters no list."""
    counts = []
    for key, bad in TEST_BAD_DIRECTION.items():
        old, new = ((side or {}).get(key) for side in (before, after))
        counts.append(dict(code=f'tests.{key}', before=old, after=new, bad_direction=bad, move=NOT_MEASURED
                           if not _number(old) and not _number(new) else move(old, new, bad)))
    result = dict(counts=counts, ran=dict(before=(before or {}).get('ran'), after=(after or {}).get('ran')),
                  newly_failed=[], newly_passed=[], no_longer_passed=[], identifiers='not recorded')
    old, new = ((side or {}).get('outcomes') for side in (before, after))
    if isinstance(old, dict) and isinstance(new, dict):
        result['identifiers'] = 'compared'
        for name, outcome in sorted(new.items()):
            earlier = test_outcome(old, name)
            if outcome in FAILING_OUTCOMES and earlier not in FAILING_OUTCOMES:
                result['newly_failed'].append(dict(test=name, before=earlier, after=outcome))
        for name, outcome in sorted(old.items()):
            later = test_outcome(new, name)
            if outcome in FAILING_OUTCOMES and later == 'passed':
                result['newly_passed'].append(dict(test=name, before=outcome, after=later))
            elif outcome == 'passed' and later != 'passed' and later not in FAILING_OUTCOMES:
                result['no_longer_passed'].append(dict(test=name, before=outcome, after=later))
    result['worse'] = [entry['code'] for entry in counts if entry['move'] == 'worse']
    result['worse'] += ['tests.newly_failed'] if result['newly_failed'] else []
    result['unavailable'] = [entry['code'] for entry in counts if entry['move'] == 'unavailable']
    result['unavailable'] += ['tests.no_longer_passed'] if result['no_longer_passed'] else []
    return result


RATIO_MEASURES = ('M2', 'M3', 'M5')
NOT_COMPARABLE, NOT_RECORDED = 'not comparable', 'not recorded'


def run_conditions(results):
    """The conditions of the two results (keys before and after) that a comparison needs equal: the profile, the seed
    and the SHA-256 values of the targets. Result: name to equal, different or NOT_RECORDED (a result of an earlier
    version holds no such key)."""
    states = {}
    for name in ('profile', 'seed', 'targets'):
        old, new = (results[side].get(name) for side in ('before', 'after'))
        if name == 'targets':
            old, new = (sorted(item['sha256'] for item in value) if isinstance(value, list) else None
                        for value in (old, new))
        states[name] = NOT_RECORDED if old is None or new is None else 'equal' if old == new else 'different'
    return states


def measure_notes(key, entry):
    """The sentences on what the value of the measure entry leaves out, for the text of the command run."""
    name, notes = f'{key} {entry["name"]}', [entry['cause']] if entry.get('cause') else []
    absent = [part for part, scores in (entry.get('components') or {}).items() if not scores['in_mean']]
    if absent:
        notes.append(f'the gold files hold no statement for {", ".join(absent)}, so the value leaves out these components')
    differing = entry.get('differing_definitions') or []
    if differing:
        notes.append(f'{len(differing)} matched definitions have another text than the gold files. The match compares '
                     f'words, not meaning')
        notes += [f'{pair["term"]}: gold {pair["gold"]!r}, found {pair["found"]!r}' for pair in differing]
    return [f'{name}: {note}' for note in notes]


def test_notes(tests):
    """The sentence for a comparison of test records without test identifiers (compare_tests)."""
    ran = tests['ran']
    if tests['identifiers'] == 'compared' or ran['before'] is None and ran['after'] is None:
        return []
    old, new = (NOT_RECORDED if value is None else value for value in ran.values())
    return [f'tests: at least one record holds no test identifiers, so the comparison reads the counts only and names no '
            f'removed test. Tests that ran: before {old}, after {new}']


def _side_text(entry, side):
    """The value of a side of a measure entry with its counts."""
    counts = entry.get(f'counts_{side}') or {}
    value = 'no value' if entry[side] is None else entry[side]
    return f'{value} ({counts["numerator"]} of {counts["denominator"]})' \
        if _number(counts.get('numerator')) and _number(counts.get('denominator')) else f'{value}'


def consistency_entry(old, new, state):
    """The entry M4.consistent of compare from the check_owl records of both sides; state: the move of M4."""
    pair = old.get('consistent'), new.get('consistent')
    if state == NOT_COMPARABLE:
        found = NOT_COMPARABLE
    elif pair == (None, None):
        found = ABSENT
    elif None in pair:
        found = 'unavailable'
    else:
        found = 'same' if pair[0] == pair[1] else 'worse' if pair[0] else 'better'
    return dict(code='M4.consistent', name='check_owl', before=pair[0], after=pair[1], bad_direction='false', move=found,
                cause_before=old.get('cause'), cause_after=new.get('cause'))


def compare_causes(measures, tests, conditions):
    """One sentence per measure and per test result that stops a passed comparison."""
    causes = []
    different = [name for name, state in conditions.items() if state == 'different']
    if different:
        causes.append(f'the two runs have another {", ".join(different)}: their values are not comparable')
    for entry in measures:
        text = f'{entry["code"]} {entry["name"] or ""}'.strip() + \
            f': before {_side_text(entry, "before")}, after {_side_text(entry, "after")}'
        if entry['move'] == 'worse':
            causes.append(f'{text}; the value moved in its bad direction ({entry["bad_direction"]})')
        elif entry['move'] == 'unavailable':
            causes.append(f'{text}; one side has no value' + ''.join(
                f'; {side}: {entry[f"cause_{side}"]}' for side in ('before', 'after') if entry.get(f'cause_{side}')))
        elif entry['move'] == NOT_COMPARABLE and not different:
            causes.append(f'{text}; the two runs used another measure code (digest)')
        elif entry.get('smaller_base'):
            causes.append(f'{text}; the run after measures fewer records than the run before')
    for entry in tests['counts']:
        if entry['move'] in ('worse', 'unavailable'):
            causes.append(f'{entry["code"]}: before {entry["before"]}, after {entry["after"]}')
    for name in ('newly_failed', 'no_longer_passed'):
        if tests[name]:
            causes.append(f'tests.{name}: ' + ', '.join(f'{row["test"]} ({row["before"]}, then {row["after"]})'
                                                        for row in tests[name]))
    return causes


def compare(before, after, tolerance=0, accept_smaller_base=False):
    """Compare the run folders before and after (module text, command compare). Result: the files, the tolerance, one
    entry per measure (code, name, before, after, bad_direction, move), one entry per test count, test_changes (the
    lists of compare_tests), the list worse, the list unavailable (the measures of BAD_DIRECTION and the test counts with
    a value on one side only, and tests.no_longer_passed), conditions (run_conditions), not_comparable (another
    condition or another digest of the measure code), smaller_base (a ratio measure whose denominator falls by more
    than the tolerance; accept_smaller_base true lets it pass), causes (one sentence per part that stops a passed
    comparison), notes (test_notes: test records without identifiers) and passed (true, false, or null without
    result). A measure of BAD_DIRECTION without an entry in both result files gets the move NOT_MEASURED; a measure of
    BAD_DIRECTION with an entry but without a number value in both result files gets the move ABSENT. Both moves block
    nothing. The tolerance applies to the measures of BAD_DIRECTION, not to the test counts."""
    tolerance_value(tolerance)
    files = dict(before=result_file(before), after=result_file(after))
    results = {side: json.loads(path.read_text(encoding='utf-8')) for side, path in files.items()}
    values = {side: result.get('measures', {}) for side, result in results.items()}
    conditions = run_conditions(results)
    codes = sorted(set(values['before']) | set(values['after']) | set(BAD_DIRECTION), key=lambda c: int(c[1:]))
    measures = []
    for code in codes:
        old, new = (values[side].get(code, {}).get('value') for side in ('before', 'after'))
        bad = BAD_DIRECTION.get(code)
        if not bad:
            state = 'not checked'
        elif code not in values['before'] and code not in values['after']:
            state = NOT_MEASURED
        elif not _number(old) and not _number(new):
            state = ABSENT
        else:
            state = move(old, new, bad, tolerance)
        entries = {side: values[side].get(code) or {} for side in ('before', 'after')}
        digests = [entry.get('digest') for entry in entries.values()]
        if bad and _number(old) and _number(new) and (
                'different' in conditions.values() or None not in digests and digests[0] != digests[1]):
            state = NOT_COMPARABLE
        entry = dict(code=code, name=MEASURES[code][0] if code in MEASURES else None, before=old, after=new,
                     bad_direction=bad, move=state,
                     digest=NOT_RECORDED if None in digests else 'equal' if digests[0] == digests[1] else 'different',
                     **{f'counts_{side}': {key: value.get(key) for key in ('numerator', 'denominator')}
                        for side, value in entries.items()})
        bases = [entry[f'counts_{side}']['denominator'] for side in ('before', 'after')]
        entry['smaller_base'] = (code in RATIO_MEASURES and _number(old) and _number(new) and all(map(_number, bases))
                                 and bases[0] - bases[1] > tolerance * bases[0])
        measures.append(entry)
        if code == 'M4' and any('check_owl' in value for value in entries.values()):
            measures.append(consistency_entry(*(value.get('check_owl') or {} for value in entries.values()), state))
    tests = compare_tests(_test_counts(before), _test_counts(after))
    causes = compare_causes(measures, tests, conditions)
    counts = tests.pop('counts')
    worse = [entry['code'] for entry in measures if entry['move'] == 'worse'] + tests.pop('worse')
    unavailable = [entry['code'] for entry in measures if entry['bad_direction']
                   and entry['move'] == 'unavailable'] + tests.pop('unavailable')
    not_comparable = [entry['code'] for entry in measures if entry['move'] == NOT_COMPARABLE]
    smaller_base = [entry['code'] for entry in measures if entry.get('smaller_base')]
    no_result = unavailable or not_comparable or (smaller_base and not accept_smaller_base)
    compared = [entry['code'] for entry in measures if entry['move'] in ('worse', 'better', 'same')]
    passed = False if worse else (None if no_result or not compared else True)
    return dict(before=str(files['before']), after=str(files['after']), tolerance=tolerance, measures=measures,
                conditions=conditions, tests=counts, test_changes=tests, worse=worse, unavailable=unavailable,
                not_comparable=not_comparable, smaller_base=smaller_base, accept_smaller_base=accept_smaller_base,
                notes=test_notes(tests),
                causes=causes or ([] if compared else ['no measure of M1 to M5 has a value in both run folders']),
                passed=passed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    r = sub.add_parser('run')
    r.add_argument('--profile', type=Path)
    r.add_argument('--targets', nargs='+')
    r.add_argument('--domain')
    r.add_argument('--out', type=Path, required=True, help='output folder; no default')
    r.add_argument('--db', required=True, help='KB database under measure; no default')
    r.add_argument('--source-dir', help='value of {source_dir} in the profile')
    r.add_argument('--maps-index', help='value of {maps_index} in the profile')
    r.add_argument('--extract-out', help='value of {extract_out} in the profile and in the question locators: the '
                                         '--out folder of kb/extract.py')
    r.add_argument('--gold', nargs='+')
    r.add_argument('--questions', help='JSON file of questions')
    r.add_argument('--variants', type=Path, help='JSON file with the list of variants')
    r.add_argument('--repeat', type=int, choices=(1, 2))
    r.add_argument('--no-agents', action='store_true')
    s = sub.add_parser('rescore')
    s.add_argument('run_dir', type=Path)
    s.add_argument('--source', type=Path)
    v = sub.add_parser('version')
    v.add_argument('--write', action='store_true')
    c = sub.add_parser('compare')
    c.add_argument('--tolerance', type=tolerance_value, default=0.0,
                   help='share of the absolute value before that a move in the bad direction can reach and still get '
                        'the move same (0 to 1, default 0)')
    c.add_argument('--accept-smaller-base', action='store_true',
                   help='a ratio measure (M2, M3, M5) with a smaller denominator after the change stops no passed check')
    c.add_argument('before', type=Path, help='--out folder of the run before the change')
    c.add_argument('after', type=Path, help='--out folder of the run after the change')
    a = parser.parse_args(argv)
    if a.action == 'run':
        name_unread(a.db)
        options = dict(targets=a.targets, domain=a.domain, db=a.db, gold=a.gold, repeat=a.repeat)
        if a.questions:
            options['questions'] = dict(file=a.questions)
        if a.variants:
            options['variants'] = json.loads(a.variants.read_text())
        if a.no_agents:
            options['agents'] = False
        params = {k: v for k, v in (('source_dir', a.source_dir), ('maps_index', a.maps_index),
                                    ('extract_out', a.extract_out)) if v}
        result = run(load_profile(a.profile, params, **options), a.out)
        print(json.dumps(dict(run=result['run'], measures={k: v['value'] for k, v in result['measures'].items()}),
                         indent=1, sort_keys=True))
        if result['as_of'] is None:
            print(f"{result['as_of_source']} Count of records in dated of result.json: {result.get('dated', {}).get('count', 0)}.", file=sys.stderr)
        for key, entry in result['measures'].items():
            for note in measure_notes(key, entry):
                print(note, file=sys.stderr)
    elif a.action == 'rescore':
        print(json.dumps(rescore(a.run_dir, a.source), indent=1))
    elif a.action == 'compare':
        result = compare(a.before, a.after, a.tolerance, a.accept_smaller_base)
        print(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False))
        for cause in result['causes'] + result['notes']:
            print(cause, file=sys.stderr)
        return {True: 0, False: 1}.get(result['passed'], COMPARE_NO_RESULT)
    else:
        print(json.dumps(write_version() if a.write else dict(measures=measure_digests()), indent=1, sort_keys=True))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, sqlite3.Error, json.JSONDecodeError) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
