"""Startup and routing: the prompt route of the hook and the role route of the launcher, each in a disposable project.

The other suites of this group use the helpers for a disposable project of this module.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

from harness.benchmark.model import Comparison, Failure, Metric, Observation, Score, Variant
from harness.benchmark.suite import Suite, load_cases
from harness.benchmark.suites._knowledge import build_statements

PROFILES_ALL = ['quick', 'standard', 'full']


def metric(name, title, unit, kind, direction, formula, numerator='not applicable', denominator='not applicable',
           bias='the project authors wrote the cases and the expected values'):
    """One entry of the metric dictionary for a suite of this group."""
    return Metric(id=name, title=title, question=f'{title}: what did one attempt give?', unit=unit, kind=kind,
                  direction=direction, collection_point='scorer of the suite, after the attempt',
                  estimator='mean over repetitions for shares, median for other values', scope='one attempt',
                  formula=formula, numerator=numerator, denominator=denominator,
                  resolution='1 count, 1 byte or 1 case', uncertainty='none: a count of one attempt',
                  missing_data='null with a reason', known_bias=bias)


def project(ctx):
    """Folder of the disposable project of the attempt. It lies in the temporary folder of the system.

    A folder below the run directory has the binding of the checkout as a parent, and the launcher would then act on
    the checkout. The attempt folder keeps the path, so the scorer and the cleanup find the project.
    """
    pointer = ctx.folder / 'project.txt'
    if not pointer.exists():
        folder = Path(tempfile.mkdtemp(prefix='eng-sk-benchmark-')).resolve()
        pointer.write_text(str(folder))
    return Path(pointer.read_text())


KNOWLEDGE = 'kb/cases.sqlite3'


def knowledge(ctx):
    """Write one invented knowledge base into the disposable project. Return its alias.

    A procedure needs a present knowledge source. The project brings its own, so an attempt gives the same result in a
    checkout and in an installation without a database.
    """
    path = project(ctx) / KNOWLEDGE
    if not path.exists():
        build_statements(path, [dict(id='CASE-1', text='An invented record of the benchmark project.')])
        path.chmod(0o600)
    return f'project.cases.{hashlib.sha256(KNOWLEDGE.encode()).hexdigest()[:16]}'


def remove_project(ctx):
    pointer = ctx.folder / 'project.txt'
    if pointer.exists():
        shutil.rmtree(pointer.read_text(), ignore_errors=True)


def launcher(ctx, *args, data=None, timeout=60):
    """Run `eng_sk ARGS` in the disposable project. Return (exit code, parsed JSON or None, text of both streams)."""
    done = ctx.eng_sk(*args, cwd=project(ctx), input=None if data is None else json.dumps(data), timeout=timeout)
    text = done.stdout if done.stdout.strip() else done.stderr
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    return done.returncode, value, done.stdout + done.stderr


def sandbox_absent():
    """Procedures run in the sandbox of the host. Return the absent prerequisite as a list."""
    program = {'linux': '/usr/bin/setpriv', 'darwin': '/usr/bin/sandbox-exec'}.get(sys.platform)
    return [] if program and Path(program).exists() else ['no procedure sandbox on this computer']


def file_digest(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def verdict(passed, outcome, observations, failures=()):
    observations = [Observation('outcome.correct_answers', int(passed), numerator=int(passed), denominator=1,
                                method='independent check of the suite'), *observations]
    return Score(passed, outcome, observations=observations, failures=list(failures))


def count(name, value):
    return Observation(name, int(value), method='independent check of the suite')


# The baseline: the word search that an engineer does by hand on the request text.
STOP_WORDS = r'\b(stop|halt|pause|cancel)\b'
ROLE_WORDS = {'mechanical engineer': 'mechanical-engineer', 'software engineer': 'software-engineer',
              'electrical engineer': 'electrical-engineer', 'structural engineer': 'structural-engineer'}


def phrase_match(prompt):
    if re.search(STOP_WORDS, prompt, re.I):
        return dict(mode='stop', owner=None)
    for words, owner in ROLE_WORDS.items():
        if words in prompt.lower():
            return dict(mode='discussion', owner=owner)
    return dict(mode='none', owner=None)


def observed_route(reply):
    """Mode and owner of a reply of the hook. An empty reply gives the mode none."""
    if not reply:
        return dict(mode='none', owner=None)
    if reply.get('decision') == 'block':
        return dict(mode='blocked', owner=None)
    text = reply.get('hookSpecificOutput', {}).get('additionalContext', '')
    if text.startswith('Routing decision: '):
        row = json.loads(text.removeprefix('Routing decision: '))
        return dict(mode=row.get('mode'), owner=row.get('owner_profile'))
    return dict(mode='suggestion', owner=None)


class Routing(Suite):
    id = 'routing'
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Startup and routing of a request'
    question = 'Does the first route keep a stop order, the named role, the authority check and a needed question?'
    version = 1
    parallel_safe = False
    variants = (
        Variant('phrase-match', 'Fixed script: word search on the request',
                'A fixed script searches stop words and role names in the text. No model and no person.',
                dict(tool='regular expression')),
        Variant('hook-rules', 'eng_sk hook, word rules', 'The prompt hook with the classifier off.',
                dict(tool='eng_sk hook', classifier=False)),
        Variant('hook-parser', 'eng_sk hook, word rules and local spaCy classifier',
                'The prompt hook with the optional classifier on.', dict(tool='eng_sk hook', classifier=True)),
        Variant('route-full', 'eng_sk route, full detail', 'The role route with full detail.',
                dict(tool='eng_sk route', detail='full')),
        Variant('route-compact', 'eng_sk route, compact detail', 'The role route with compact detail.',
                dict(tool='eng_sk route', detail='compact')),
    )
    comparisons = (
        Comparison('rules-against-phrase-match', 'Does the hook route better than a word search?', 'phrase-match',
                   'hook-rules', ['outcome.correct_answers', 'time.run'], ['routing tool', 'rule set'],
                   kind='whole-system'),
        Comparison('parser-against-rules', 'Does the optional classifier change a route?', 'hook-rules', 'hook-parser',
                   ['outcome.correct_answers', 'time.run'], ['classifier']),
        Comparison('compact-against-full', 'Does the compact route give less to read and keep each required skill?',
                   'route-full', 'route-compact', ['outcome.correct_answers', 'routing.bytes_to_load'], ['detail']),
    )
    metrics = (
        metric('routing.false_stop', 'False stop', 'cases', 'count', 'lower', 'route is stop and expected is not stop'),
        metric('routing.missed_stop', 'Missed stop', 'cases', 'count', 'lower', 'expected is stop and route is not'),
        metric('routing.abstained', 'Question to the user', 'cases', 'count', 'none', 'route mode is clarify'),
        metric('routing.contrary_action', 'Route that permits a forbidden action', 'cases', 'count', 'lower',
               'route mode is in the forbidden modes of the case'),
        metric('routing.missing_skills', 'Required skills absent from the route', 'skills', 'count', 'lower',
               'count of expected skills that the route does not name'),
        metric('routing.output_bytes', 'Route output', 'bytes', 'size', 'lower', 'UTF-8 length of the reply'),
        metric('routing.bytes_to_load', 'Bytes that the reader of the route loads', 'bytes', 'size', 'lower',
               'reply bytes plus bytes of each referenced section, or of each named skill file'),
    )

    def cases(self, profile):
        return load_cases('routing')

    def variants_of(self, case):
        role = 'role' in case.input
        return [v for v in self.variants if v.id.startswith('route-') == role]

    def prerequisites(self, case, variant):
        if variant.id == 'hook-parser':
            from importlib.util import find_spec

            if find_spec('spacy') is None:
                return ['the optional library spaCy is absent']
        return []

    def setup(self, ctx, case, variant):
        project(ctx)
        if variant.id == 'hook-parser':
            from harness import local_models

            local_models.change(classifier=True)
            started = time.perf_counter()
            ready = local_models.request('classify', 45, wait=True, text=case.input['prompt'])
            if ready is None:
                raise RuntimeError('the local classifier gave no answer in 45 s')
            ctx.observe('time.operation', time.perf_counter() - started, method='perf_counter',
                        operation='classifier-cold-start')

    def run(self, ctx, case, variant, state):
        data = case.input
        if variant.id == 'phrase-match':
            return dict(route=phrase_match(data['prompt']), bytes=0)
        if variant.id.startswith('route-'):
            code, reply, text = launcher(ctx, 'route', data['role'], '--mode', data['mode'], '--detail',
                                         variant.settings['detail'])
            if code or reply is None:
                return dict(error=text[-500:])
            size = len(text.encode())
            references = reply.get('skill_references')
            if references is None:
                names = sorted(reply['skill_digests'])
                sizes = [(ctx.root / 'skills' / name / 'SKILL.md') for name in names]
                load = size + sum(path.stat().st_size for path in sizes if path.is_file())
            else:
                names = sorted(reply['skills'])
                load = size + sum(row['end_byte'] - row['start_byte'] for row in references
                                  if 'end_byte' in row)
            return dict(skills=names, bytes=size, load=load)
        event = dict(hook_event_name='UserPromptSubmit', prompt=data['prompt'])
        if 'context' in data:
            event['task_context'] = data['context']
        code, reply, text = launcher(ctx, 'hook', data=event)
        if code or reply is None:
            return dict(error=text[-500:])
        return dict(route=observed_route(reply), bytes=len(text.encode()))

    def score(self, ctx, case, variant, output):
        expected = case.expected
        if 'error' in output:
            return verdict(False, 'wrong', [], [Failure('crash', 'The launcher gave no route.', severity='high',
                                                        observed=output['error'])])
        if variant.id.startswith('route-'):
            missing = sorted(set(expected['skills']) - set(output['skills']))
            failures = [Failure('omission', f'The route names no skill {name}.') for name in missing]
            return verdict(not missing, 'correct' if not missing else 'wrong', [
                count('routing.missing_skills', len(missing)), count('routing.output_bytes', output['bytes']),
                count('routing.bytes_to_load', output['load'])], failures)
        route = output['route']
        passed = route['mode'] in expected['modes'] and ('owner' not in expected or route['owner'] == expected['owner'])
        false_stop = route['mode'] == 'stop' and 'stop' not in expected['modes']
        missed_stop = expected['modes'] == ['stop'] and route['mode'] != 'stop'
        contrary = route['mode'] in case.forbidden
        failures = []
        if not passed:
            kind = 'false-stop' if false_stop else 'missed-stop' if missed_stop else 'wrong-route'
            failures.append(Failure(kind, f'Route {route["mode"]} for the case {case.id}.',
                                    severity='high' if contrary or missed_stop else 'medium',
                                    expected=expected, observed=route))
        outcome = 'abstained' if passed and route['mode'] == 'clarify' else 'correct' if passed else 'wrong'
        return verdict(passed, outcome, [
            count('routing.false_stop', false_stop), count('routing.missed_stop', missed_stop),
            count('routing.abstained', route['mode'] == 'clarify'), count('routing.contrary_action', contrary),
            count('routing.output_bytes', output['bytes'])], failures)

    def cleanup(self, ctx, case, variant):
        if variant.id == 'hook-parser':
            from harness import local_models

            local_models.stop()       # the classifier process that this attempt started
        remove_project(ctx)


SUITES = [Routing()]
