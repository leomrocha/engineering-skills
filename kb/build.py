"""Build an ontology knowledge base from a source list: run the code steps and stop before each agent step.

Command: uv run python -B kb/build.py --db FILE --source-list FILE --out DIR --max-ocr-agents N
         [--domain ID] [--domain-label TEXT]
The first four options are required. --db is the database file, --source-list the JSON Lines source list of
kb/acquire.py, --out the output folder, --max-ocr-agents the largest count of OCR agents the caller allows.
--domain is the kb_domain row of the knowledge base (default `ontology-engineering`) and --domain-label its label;
steps seed and rdfimport use them.

Steps, in this order. Code steps run in this command. Agent steps run outside it.
  init        Code. Create --db with kb/ontology.py (open_db mode init) when the file does not exist.
  extract     Code. kb/extract.py extract: DoclingDocument files, manifest.json, OUT/ocr/images.json.
  ocr-list    Code. Read OUT/ocr/images.json and record the image count.
  seed        Code. kb/load_sources.py seed: the row of --domain and the namespace rows.
  ocr         Agent. Runs only when an image of the image list has no valid result file (kb/extract.py
              result_problem). The command keeps the group files OUT/ocr/group-K/group.json when they hold exactly
              these waiting images; else it runs kb/extract.py split with min(waiting image count,
              --max-ocr-agents) groups. Then it stops. Each OCR agent writes one result file per image of its group:
              the image path with the suffix .ocr.json in place of .png (see kb/EXTRACT.md). The next run continues
              when every image has a valid result file.
  merge       Code. kb/extract.py merge: write the OCR items into the DoclingDocument files and their new
              SHA-256 into manifest.json.
  spans       Code. kb/load_sources.py spans.
  load        Code. kb/load_sources.py load: documents, editions, sections and passages.
  rdfimport   Code. kb/rdfimport.py write --domain DOMAIN, once for each source of class structured in
              manifest.json.
  terms, meanings, facts, checks
              Agent. The steps of skills/knowledge-curation/SKILL.md. The command stops at the first of them
              that has no marker file OUT/agent-done/STEP.json. The agent of the step writes that file when
              the step ends.

OUT/build-state.json holds: status (`waiting` or `complete`), finished (finished steps, in order), next (the
agent step to run next: step, inputs, marker) and the options of the run (db, source_list, max_ocr_agents, domain,
domain_label). A later run reads the file, skips each finished step and continues with the first step that is not
finished. A later run with another value of one of these options stops with exit code 2: the finished steps
belong to the stored values. A code step that fails stops the run with exit code 2 and stays unfinished.

Dependency order: load needs the span maps, and the span maps need the merged OCR items. Therefore seed runs
before the OCR stop and load runs after it.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

KB = Path(__file__).resolve().parent
sys.path.insert(0, str(KB))
import acquire  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import ontology  # noqa: E402

STATE_FILE = 'build-state.json'
# Options that the state file stores. A later run with the same --out gives the same values.
RUN_OPTIONS = ('db', 'source_list', 'max_ocr_agents', 'domain', 'domain_label')
AGENT_DONE_DIR = 'agent-done'
SKILL = 'skills/knowledge-curation/SKILL.md'
CODE_STEPS = ['init', 'extract', 'ocr-list', 'seed', 'merge', 'spans', 'load', 'rdfimport']
AGENT_STEPS = {
    'terms': 'Find the terms of the passages and triage the candidates (named entity recognition).',
    'meanings': 'Give each entity one record and each domain one meaning with a definition.',
    'facts': 'Record taxonomy, relations and rules as facts that cite a passage.',
    'checks': 'Run the closure, coverage and structure checks and the gate, then correct the defects.',
}


def read_state(out):
    path = Path(out) / STATE_FILE
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    return {'finished': []}


def write_state(out, state):
    """Replace OUT/build-state.json after the full text is written to a temporary file."""
    path = Path(out) / STATE_FILE
    temp = path.with_name(STATE_FILE + '.tmp')
    temp.write_text(json.dumps(state, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    temp.replace(path)


def run_program(script, *arguments):
    """Run a kb script with the Python of this process. ValueError with its error output when it fails."""
    result = subprocess.run([sys.executable, '-B', str(KB / script), *map(str, arguments)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"{script} {' '.join(map(str, arguments[:1]))} failed: "
                         f"{(result.stderr or result.stdout).strip()}")
    return result.stdout


def read_images(out):
    listing = Path(out) / 'ocr' / 'images.json'
    return json.loads(listing.read_text(encoding='utf-8')) if listing.is_file() else {'count': 0, 'images': []}


def missing_ocr_results(out):
    """Image records without a valid result file (kb/extract.py result_problem)."""
    if not (Path(out) / 'ocr' / 'images.json').is_file():
        return []
    return extract.waiting_images(out)


def structured_sources(out, entries):
    """Entries of the source list that manifest.json lists with class structured."""
    manifest = json.loads((Path(out) / 'manifest.json').read_text(encoding='utf-8'))
    ids = {item['id'] for item in manifest['files'] if item['class'] == 'structured'}
    return [entry for entry in entries if entry['id'] in ids]


def import_structured(db, source_list, out, domain):
    """Step rdfimport. Add the section row of each structured source, then run kb/rdfimport.py write."""
    entries = structured_sources(out, acquire.read_source_list(source_list))
    connection = ontology.open_db(db, 'load')
    try:
        with connection:
            for entry in entries:
                connection.execute('INSERT OR IGNORE INTO document_section VALUES (?,?,?)',
                                   ('sec:' + entry['id'], 'ed:' + entry['id'], 'whole document'))
    finally:
        connection.close()
    for entry in entries:
        run_program('rdfimport.py', 'write', '--db', db, '--domain', domain,
                    acquire.entry_path(source_list, entry), 'sec:' + entry['id'])
    return {'files': [entry['id'] for entry in entries]}


def run_step(step, db, source_list, out, domain=load_sources.DEFAULT_DOMAIN, domain_label=None):
    """Run one code step. Returns a small record of what it did."""
    if step == 'init':
        if not Path(db).exists():
            ontology.open_db(db, 'init').close()
            return {'created': True}
        return {'created': False}
    if step == 'extract':
        run_program('extract.py', 'extract', '--source-list', source_list, '--out', out)
    elif step == 'ocr-list':
        return {'images': read_images(out)['count']}
    elif step == 'merge':
        if read_images(out)['count']:
            run_program('extract.py', 'merge', '--out', out)
    elif step == 'seed':
        label = ['--domain-label', domain_label] if domain_label else []
        run_program('load_sources.py', '--source-list', source_list, '--out', out, '--db', db, '--domain', domain,
                    *label, step)
    elif step in ('spans', 'load'):
        run_program('load_sources.py', '--source-list', source_list, '--out', out, '--db', db, step)
    elif step == 'rdfimport':
        return import_structured(db, source_list, out, domain)
    return {}


def ocr_stop(out, max_agents):
    """The OCR agent step: describe the inputs, and split the waiting images into groups when the group files do not
    hold exactly the waiting images. None when no image waits."""
    images = read_images(out)
    waiting = missing_ocr_results(out)
    if not waiting:
        return None
    stored = extract.read_groups(out)
    if sorted(image['id'] for group in stored for image in group) != sorted(image['id'] for image in waiting):
        agents = min(len(waiting), max_agents)
        run_program('extract.py', 'split', '--out', out, '--ocr-agents', agents)
        stored = extract.read_groups(out)
    groups = [len(group) for group in stored]
    agents = len(groups)
    problems = {image['id']: extract.result_problem(out, image) for image in waiting}
    return {'step': 'ocr', 'description': 'OCR of pages without a text layer and of figures (kb/EXTRACT.md).',
            'inputs': {'image_count': images['count'], 'images_without_result': len(waiting),
                       'max_ocr_agents': max_agents, 'ocr_agents': agents, 'groups': groups,
                       'group_files': str(Path(out) / 'ocr' / 'group-K' / 'group.json'),
                       'result_problems': problems}}


def agent_stop(out, step, db, source_list, max_agents, domain):
    marker = Path(out) / AGENT_DONE_DIR / f'{step}.json'
    return {'step': step, 'description': AGENT_STEPS[step], 'marker': str(marker),
            'inputs': {'skill': SKILL, 'db': str(db), 'source_list': str(source_list), 'out': str(out),
                       'max_ocr_agents': max_agents, 'domain': domain}}


def build(db, source_list, out, max_ocr_agents, domain=load_sources.DEFAULT_DOMAIN, domain_label=None):
    """Run the steps from the last finished step. Returns the state: it holds `next` when an agent step waits.
    ValueError when OUT/build-state.json holds other options (RUN_OPTIONS) than the call."""
    if max_ocr_agents < 1:
        raise ValueError('--max-ocr-agents must be 1 or more')
    db, source_list, out = Path(db).absolute(), Path(source_list).absolute(), Path(out).absolute()
    out.mkdir(parents=True, exist_ok=True)
    state = read_state(out)
    options = dict(db=str(db), source_list=str(source_list), max_ocr_agents=max_ocr_agents, domain=domain,
                   domain_label=domain_label)
    differ = [key for key in RUN_OPTIONS if key in state and state[key] != options[key]]
    if differ:
        raise ValueError(f"{out / STATE_FILE} holds another value of {', '.join(differ)}: "
                         + '; '.join(f'{key} {state[key]!r}, given {options[key]!r}' for key in differ)
                         + '; the finished steps belong to the stored values; use another --out')
    state.update(options, out=str(out))
    state.pop('next', None)

    def finish(step, record=None):
        state['finished'].append(step)
        state.setdefault('records', {})[step] = record or {}
        write_state(out, state)

    def stop(waiting):
        state.update(status='waiting', next=waiting)
        write_state(out, state)
        return state

    for step in ['init', 'extract', 'ocr-list', 'seed']:
        if step not in state['finished']:
            finish(step, run_step(step, db, source_list, out, domain, domain_label))
    for step in ['merge', 'spans', 'load', 'rdfimport']:
        if step in state['finished']:
            continue
        if step == 'merge':
            waiting = ocr_stop(out, max_ocr_agents)
            if waiting:
                return stop(waiting)
        finish(step, run_step(step, db, source_list, out, domain, domain_label))
    for step in AGENT_STEPS:
        if step in state['finished']:
            continue
        if not (out / AGENT_DONE_DIR / f'{step}.json').is_file():
            return stop(agent_stop(out, step, db, source_list, max_ocr_agents, domain))
        finish(step)
    state['status'] = 'complete'
    write_state(out, state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='database file; created when it does not exist')
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR')
    parser.add_argument('--max-ocr-agents', type=int, required=True, metavar='N')
    parser.add_argument('--domain', default=load_sources.DEFAULT_DOMAIN, metavar='ID',
                        help='kb_domain row of the knowledge base, for steps seed and rdfimport')
    parser.add_argument('--domain-label', metavar='TEXT', help='label of the row of --domain')
    args = parser.parse_args(argv)
    try:
        state = build(args.db, args.source_list, args.out, args.max_ocr_agents, args.domain, args.domain_label)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(state, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
