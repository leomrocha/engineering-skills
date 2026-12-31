"""Compare the methods that suggest a question type and disciplines for a request.

tools/evaluation/request-cases.jsonl holds invented cases. A case with split "dev" can set a threshold. A case with
split "heldout" gives a measurement only. The program reads local model files and writes below --work only.

    python -B tools/evaluation/request_comparison.py --work FOLDER
    python -B tools/evaluation/request_comparison.py --work FOLDER --states

Each method runs in its own process, so that the cold time and the peak memory belong to that method.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb')]

CASES = Path(__file__).with_name('request-cases.jsonl')
SOURCES = ('rules', 'parser', 'classifier', 'vector')
# A method is a list of sources. A later source fills only a part that the earlier sources leave empty.
METHODS = {
    'rules': ('rules',),
    'parser': ('parser',),
    'classifier': ('classifier',),
    'vector': ('vector',),
    'rules+classifier': ('rules', 'classifier'),
    'rules+vector': ('rules', 'vector'),
    'all': ('rules', 'classifier', 'vector', 'parser'),
}
VECTOR_MODEL, VECTOR_SIZE = 'multilingual-small', 256
PARSERS = {'en': 'en_core_web_md', 'fr': 'fr_core_news_md'}
THRESHOLDS = tuple(value / 100 for value in range(30, 96, 5))
NOTHING = dict(question_type=None, roles=[])


def load_cases(path=CASES):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line]


def request_text(prompt):
    """The part of a prompt that harness/operations.py suggestion_route reads."""
    from harness.operations import active_clauses

    return '. '.join(active_clauses(prompt)[0])


def control_of(prompt):
    """The stop decision of the deterministic path: none, all, target or clarify."""
    from harness.operations import classify_prompt

    route = classify_prompt(prompt)
    if not route or route['intent'] not in ('stop', 'ambiguous'):
        return 'none'
    return {'stop all work': 'all', 'stop affected work': 'target', 'clarify stop target': 'clarify'}.get(
        route['operation'], 'none')


# Sources. Each one returns a function: (text, language) -> raw answer. A raw answer holds scores, so that a
# threshold applies later without a second model call.

def rules_source(work):
    from harness.requests import suggest

    def answer(text, language):
        found = suggest(text, limit=None, complete=True)
        if not found:
            return dict(NOTHING)
        return dict(question_type=found['question_type'], roles=[row['id'] for row in found['disciplines']])
    return answer, {}


def classifier_source(work):
    import request_model

    started = time.perf_counter()
    model = request_model.load(Path(work) / 'classifier')
    info = dict(load_seconds=round(time.perf_counter() - started, 2),
                index_bytes=sum(p.stat().st_size for p in (Path(work) / 'classifier').rglob('*') if p.is_file()))

    def answer(text, language):
        found = model(text)
        return dict(question_type=found['question_type'], roles=[found['discipline']] if found['discipline'] else [])
    return answer, info


def parser_features(doc):
    """Names of the facts that the dependency parser and its tagger give for one request."""
    result = []
    for token in doc:
        lemma = token.lemma_.lower()
        if token.is_punct:
            result.append('punct=' + token.text)
            continue
        result += [f'lemma={lemma}', f'dep={token.dep_}|{lemma}', f'arc={token.head.lemma_.lower()}>{lemma}']
        if token.head is token:
            result += [f'root={lemma}', f'rootpos={token.pos_}', f'rootmorph={token.morph}']
        if token.i == 0:
            result.append(f'first={lemma}|{token.pos_}')
    return result


class Linear:
    """A linear model over named features: one softmax for the question type, one sigmoid for each role."""

    KINDS = ('cause', 'design', 'none', 'value')

    def __init__(self, rows, features, epochs=300, rate=0.5, decay=1e-3):
        import numpy as np

        self.np = np
        self.roles = sorted({role for row in rows for role in row['roles']}) + ['engineering']
        self.names = {name: n for n, name in enumerate(sorted({f for row in features for f in row}))}
        matrix = np.stack([self.vector(row) for row in features])
        kinds = np.array([[float((row['question_type'] or 'none') == kind) for kind in self.KINDS] for row in rows],
                         dtype=np.float32)
        roles = np.array([[float(role in row['roles'] or role == 'engineering' and row['engineering'])
                           for role in self.roles] for row in rows], dtype=np.float32)
        self.weights = []
        for target, probability in ((kinds, self.softmax), (roles, self.sigmoid)):
            weights = np.zeros((matrix.shape[1], target.shape[1]), dtype=np.float32)
            for _ in range(epochs):
                error = probability(matrix @ weights) - target
                weights -= rate * (matrix.T @ error / len(rows) * 20 + decay * weights)
            self.weights.append(weights)

    def vector(self, features):
        result = self.np.zeros(len(self.names) + 1, dtype=self.np.float32)
        for name in features:
            if name in self.names:
                result[self.names[name]] = 1
        length = self.np.linalg.norm(result)
        if length:
            result /= length
        result[-1] = 1      # the constant input
        return result

    def softmax(self, value):
        value = self.np.exp(value - value.max(axis=-1, keepdims=True))
        return value / value.sum(axis=-1, keepdims=True)

    def sigmoid(self, value):
        return 1 / (1 + self.np.exp(-value))

    def __call__(self, features):
        vector = self.vector(features)
        kinds = self.softmax(vector @ self.weights[0])
        roles = self.sigmoid(vector @ self.weights[1])
        kind = int(kinds.argmax())
        order = sorted((n for n in range(len(self.roles) - 1)), key=lambda n: (-roles[n], self.roles[n]))
        return dict(kind=self.KINDS[kind], kind_score=float(kinds[kind]), engineering=float(roles[-1]),
                    ranked=[[self.roles[n], float(roles[n])] for n in order[:2]])


def parser_source(work):
    import request_model

    spacy = request_model.import_spacy()
    examples = request_model.examples()
    loaded, info = {}, dict(load_seconds=0, build_seconds=0, index_bytes=0, packages={})

    def model(language):
        if language not in loaded:
            started = time.perf_counter()
            nlp = spacy.load(PARSERS[language], exclude=['ner'])
            info['load_seconds'] += round(time.perf_counter() - started, 2)
            meta = nlp.meta
            info['packages'][PARSERS[language]] = dict(version=meta['version'], license=meta['license'])
            rows = [row for row in examples if row['language'] == language]
            started = time.perf_counter()
            linear = Linear(rows, [parser_features(doc) for doc in nlp.pipe(row['text'] for row in rows)])
            info['build_seconds'] += round(time.perf_counter() - started, 2)
            info['index_bytes'] += sum(weights.nbytes for weights in linear.weights)
            loaded[language] = nlp, linear
        return loaded[language]

    for language in PARSERS:
        model(language)

    def answer(text, language):
        if language not in PARSERS:
            return dict(unavailable='no parser for this language')
        nlp, linear = model(language)
        return linear(parser_features(nlp(text)))
    return answer, info


def vector_source(work, folder=None):
    import numpy as np
    import embedding
    import request_model

    examples = request_model.examples()
    started = time.perf_counter()
    encoder = embedding.load(VECTOR_MODEL, folder=folder)
    info = dict(load_seconds=round(time.perf_counter() - started, 2))
    started = time.perf_counter()
    table = embedding.cut(encoder.texts([row['text'] for row in examples]), VECTOR_SIZE)
    info.update(build_seconds=round(time.perf_counter() - started, 2), index_bytes=int(table.nbytes),
                spec={key: embedding.registry()['models'][VECTOR_MODEL][key] for key in ('commit', 'license')})

    def answer(text, language):
        near = table @ embedding.cut(encoder.texts([text], task='query'), VECTOR_SIZE)[0]
        place = int(np.argmax(near))
        row = examples[place]
        return dict(similarity=float(near[place]), question_type=row['question_type'],
                    roles=row['roles'][:2] if row['engineering'] else [])
    return answer, info


MAKERS = dict(rules=rules_source, parser=parser_source, classifier=classifier_source, vector=vector_source)


def peak_bytes():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == 'darwin' else value * 1024


def run_source(name, cases, work):
    """Answers of one source for each case, with the cold time, the warm times and the peak memory."""
    started = time.perf_counter()
    answer, info = MAKERS[name](work)
    answers, times, cold = {}, [], None
    for case in cases:
        text = request_text(case['text'])
        before = time.perf_counter()
        answers[case['id']] = answer(text, case['language']) if text else dict(NOTHING)
        if cold is None:
            cold = time.perf_counter() - started
        else:
            times.append(time.perf_counter() - before)
    times.sort()
    return dict(answers=answers, info=dict(
        info, cold_seconds=round(cold or 0, 3), warm_median_ms=round(times[len(times) // 2] * 1000, 2) if times else None,
        warm_max_ms=round(times[-1] * 1000, 2) if times else None, warm_samples=len(times), peak_bytes=peak_bytes()))


def decide(source, raw, threshold):
    """The question type and the roles that one raw answer gives at a threshold."""
    if not raw or 'unavailable' in raw or 'error' in raw:
        return dict(NOTHING)
    if source == 'parser' and 'kind' in raw:
        if raw['engineering'] < threshold:
            return dict(NOTHING)
        return dict(question_type=raw['kind'] if raw['kind'] != 'none' and raw['kind_score'] >= threshold else None,
                    roles=[role for role, score in raw['ranked'] if score >= threshold])
    if source == 'vector' and 'similarity' in raw:
        if raw['similarity'] < threshold:
            return dict(NOTHING)
    return dict(question_type=raw.get('question_type'), roles=list(raw.get('roles', [])))


def fill(answers):
    """Take each part from the first answer that has it."""
    return dict(question_type=next((row['question_type'] for row in answers if row['question_type']), None),
                roles=next((row['roles'] for row in answers if row['roles']), []))


def right(case, answer):
    """True when the question type is equal and the first role is permitted, or both give no role."""
    role = not answer['roles'] if not case['roles'] else bool(answer['roles']) and answer['roles'][0] in case['roles']
    return answer['question_type'] == case['question_type'] and role


def tune(source, cases, answers):
    """The threshold with the most right answers on the dev cases. A held-out case here raises ValueError."""
    if any(case['split'] != 'dev' for case in cases):
        raise ValueError('a threshold reads dev cases only')
    return max(THRESHOLDS, key=lambda value: (sum(right(case, decide(source, answers[case['id']], value))
                                                  for case in cases), value))


def sweep(cases, answers):
    """rules+vector at each threshold, so that the threshold of the joined method can come from the dev cases."""
    result = []
    for value in THRESHOLDS:
        row = dict(threshold=value)
        for split in ('dev', 'heldout'):
            chosen = [case for case in cases if case['split'] == split]
            row[split] = measures(chosen, {case['id']: fill([
                decide(name, answers.get(name, {}).get(case['id']), value if name == 'vector' else 0)
                for name in ('rules', 'vector')]) for case in chosen})
        result.append(row)
    return result


def measures(cases, predictions):
    """Numerator and denominator of each result and error kind."""
    result = {}

    def count(name, rows, test):
        result[name] = [sum(bool(test(case, predictions[case['id']])) for case in rows), len(rows)]

    typed = [case for case in cases if case['question_type']]
    named = [case for case in cases if case['roles']]
    wanted = [case for case in cases if case['engineering']]
    unwanted = [case for case in cases if not case['engineering']]
    count('right', cases, right)
    count('question_type_correct', typed, lambda case, row: row['question_type'] == case['question_type'])
    count('question_type_missed', typed, lambda case, row: row['question_type'] is None)
    count('question_type_wrong', cases,
          lambda case, row: row['question_type'] and row['question_type'] != case['question_type'])
    count('first_choice_correct', named, lambda case, row: row['roles'][:1] and row['roles'][0] in case['roles'])
    count('top_two_correct', named, lambda case, row: set(row['roles'][:2]) & set(case['roles']))
    count('wrong_discipline', named, lambda case, row: row['roles'] and row['roles'][0] not in case['roles'])
    count('irrelevant_procedure', unwanted, lambda case, row: row['question_type'] or row['roles'])
    count('abstention', wanted, lambda case, row: not row['question_type'] and not row['roles'])
    return result


def control_measures(cases, decisions):
    stop = [case for case in cases if case['control'] != 'none']
    other = [case for case in cases if case['control'] == 'none']
    return dict(false_cancellation=[sum(decisions[c['id']] != 'none' for c in other), len(other)],
                missed_cancellation=[sum(decisions[c['id']] == 'none' for c in stop), len(stop)],
                wrong_stop_scope=[sum(decisions[c['id']] not in ('none', c['control']) for c in stop), len(stop)])


def digest_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def environment():
    from importlib import metadata

    packages = {}
    for name in ('spacy', 'numpy', 'torch', 'transformers', 'tokenizers', 'safetensors', *PARSERS.values()):
        try:
            found = metadata.metadata(name)
            packages[name] = dict(version=found['Version'], license=(
                found.get('License-Expression') or (found.get('License') or '').split('\n')[0]))
        except metadata.PackageNotFoundError:
            packages[name] = None
    return dict(system=platform.platform(), machine=platform.machine(), cpus=os.cpu_count(),
                memory_bytes=os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES'),
                python=platform.python_version(), load_average=[round(v, 1) for v in os.getloadavg()],
                packages=packages, normalization='harness/operations.py active_clauses, clauses joined with ". "',
                corpus={name: digest_of(path) for name, path in (
                    ('cases', CASES), ('examples', ROOT / 'kb/request-examples.jsonl'),
                    ('rules', ROOT / 'harness/requests.py'))})


def compare(work, only=SOURCES):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    cases = load_cases()
    dev = [case for case in cases if case['split'] == 'dev']
    sources = {}
    for name in only:
        output = work / f'source-{name}.json'
        done = subprocess.run([sys.executable, '-B', __file__, '--work', str(work), '--source', name],
                              capture_output=True, text=True)
        if done.returncode:
            sources[name] = dict(answers={}, info=dict(error=done.stderr.strip()[-500:]))
        else:
            sources[name] = json.loads(output.read_text(encoding='utf-8'))
    thresholds = {name: tune(name, dev, sources[name]['answers']) for name in ('parser', 'vector')
                  if sources.get(name, {}).get('answers')}
    predictions = {}
    for method, parts in METHODS.items():
        predictions[method] = {case['id']: fill([
            decide(part, sources.get(part, {}).get('answers', {}).get(case['id']), thresholds.get(part, 0))
            for part in parts]) for case in cases}
    control = {case['id']: control_of(case['text']) for case in cases}
    groups = {}
    for split in ('dev', 'heldout'):
        rows = [case for case in cases if case['split'] == split]
        groups[split] = dict(control=control_measures(rows, control))
        for language in ('all', *sorted({case['language'] for case in rows})):
            chosen = [case for case in rows if language in ('all', case['language'])]
            groups[split][language] = {method: measures(chosen, predictions[method]) for method in METHODS}
        groups[split]['kinds'] = {
            kind: {method: measures([c for c in rows if c['kind'] == kind], predictions[method])['right']
                   for method in METHODS} for kind in sorted({case['kind'] for case in rows})}
    report = dict(environment=environment(), thresholds=thresholds,
                  resources={name: row['info'] for name, row in sources.items()}, measures=groups,
                  rules_vector_sweep=sweep(cases, {name: row['answers'] for name, row in sources.items()}),
                  cases=[dict(case, control_found=control[case['id']],
                              predictions={method: predictions[method][case['id']] for method in METHODS})
                         for case in cases])
    (work / 'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


# States of the optional classifier, measured at the prompt hook with its own settings, cache and state folders.

PROBES = ('Why does the gearbox run 30 degrees hotter since the rebuild?',
          'please look at why the sync keeps failing',
          'Should we keep the old approach or move to the new one for the export?',
          # The word rules give no discipline here, and the classifier gives one.
          'build takes 14 minutes now, it was 4 in september, where do i even look',
          'pin fins or straight fins for cooling two 20 W components with no fan')


def hook_states(work):
    """The hook text of each probe for each state of the classifier, beside the text with the option off."""
    from harness import cli, local_models
    from harness.state import Store

    base = Path(tempfile.mkdtemp(dir=work, prefix='states-'))
    (base / 'project/.engineering-skills').mkdir(parents=True)
    models = base / 'cache/engineering-skills/models'
    os.environ.update(XDG_CONFIG_HOME=str(base / 'config'), XDG_CACHE_HOME=str(base / 'cache'),
                      XDG_STATE_HOME=str(base / 'state'))
    store = Store(base / 'project')

    def hooks():
        return [cli.prompt_hook(store, dict(hook_event_name='UserPromptSubmit', prompt=prompt)) for prompt in PROBES]

    def load():
        try:
            answer = local_models.request('classify', 60, wait=True, text=PROBES[0])
        except ValueError as error:
            return dict(failed=str(error)[-200:])
        return dict(ready=bool(answer))

    def state(name, prepare=lambda: None):
        local_models.stop()
        prepare()
        started = time.perf_counter()
        first = local_models.classify(PROBES[0])
        first_ms = round((time.perf_counter() - started) * 1000, 1)
        loaded = load()
        started = time.perf_counter()
        replies = hooks()
        return dict(state=name, first_call_answered=bool(first and first.get('state') == 'ready'),
                    first_call_ms=first_ms, load=loaded,
                    hook_ms=round((time.perf_counter() - started) * 1000 / len(PROBES), 1),
                    same_as_off=sum(reply == off for reply, off in zip(replies, baseline)), probes=len(PROBES),
                    blocked=sum('decision' in reply for reply in replies),
                    context_bytes=[len(json.dumps(reply)) for reply in replies],
                    jobs=len(store.snapshot()['jobs']))

    def folder():
        return next(path for path in models.iterdir() if path.name.startswith('request-'))

    def fresh():
        local_models.stop()     # a running process keeps the loaded model
        shutil.rmtree(models, ignore_errors=True)

    baseline = hooks()
    local_models.change(classifier=True)
    rows = [state('ready')]

    fake = base / 'absent/spacy'
    fake.mkdir(parents=True)
    (fake / '__init__.py').write_text('raise ImportError("spaCy is absent")\n')
    os.environ['PYTHONPATH'] = str(fake.parent)
    rows.append(state('absent library'))
    del os.environ['PYTHONPATH']

    def stale():
        fresh()
        old = models / 'request-0000000000000000/roles'
        old.mkdir(parents=True)
        (old / 'meta.json').write_text('{}')
    rows.append(state('stale model folder', stale))

    fresh()
    load()

    def unreadable():
        for path in folder().rglob('*'):
            if path.is_file():
                path.chmod(0)
    rows.append(state('unreadable model files', unreadable))
    for path in models.rglob('*'):
        path.chmod(0o700)

    fresh()
    load()

    def incompatible():
        (folder() / 'kinds/meta.json').write_text('{"lang": "xx", "pipeline": ["absent_component"]}')
        (folder() / 'kinds/config.cfg').write_text('[nlp]\nlang = "xx"\npipeline = ["absent_component"]\n')
    rows.append(state('incompatible model files', incompatible))

    local_models.settings_path().write_text('{')
    rows.append(dict(state('unreadable settings file'), load=None))     # the option reads as OFF
    local_models.stop()
    return rows


def vector_states(work, source):
    """The load of the vector source with absent, truncated and incompatible model files."""
    import embedding

    result = []
    for name, change in (('absent', lambda path: path.unlink()),
                         ('truncated weights', lambda path: path.write_bytes(b'0' * 100)),
                         ('incompatible weights', lambda path: path.write_bytes(b'{}'))):
        folder = Path(tempfile.mkdtemp(dir=work, prefix='vector-'))
        for item in source.iterdir():
            if item.name != 'model.safetensors':
                (folder / item.name).symlink_to(item)
        weights = folder / 'model.safetensors'
        weights.write_bytes(b'')
        change(weights)
        try:
            embedding.load(VECTOR_MODEL, folder=folder)
            result.append(dict(state=name, loaded=True))
        except Exception as error:       # each library raises its own type
            result.append(dict(state=name, loaded=False, error=type(error).__name__))
        shutil.rmtree(folder)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--work', required=True)
    parser.add_argument('--source', choices=SOURCES)
    parser.add_argument('--states', action='store_true')
    args = parser.parse_args(argv)
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    if args.source:
        result = run_source(args.source, load_cases(), work)
        (work / f'source-{args.source}.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    elif args.states:
        import embedding

        source = embedding.model_folder(VECTOR_MODEL)     # before hook_states changes the cache folder
        result = dict(classifier=hook_states(work), vector=vector_states(work, source))
        (work / 'states.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
        print(json.dumps(result))
    else:
        report = compare(work)
        heldout = report['measures']['heldout']
        print(json.dumps(dict(thresholds=report['thresholds'], resources=report['resources'],
                              control=heldout['control'], heldout=heldout['all'],
                              environment=report['environment'])))


if __name__ == '__main__':
    main()
