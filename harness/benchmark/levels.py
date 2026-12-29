"""Comparison of three levels with one model, one task and one source material:

  alone    the model without an engineering skill, plugin, hook, project instruction and knowledge server
  skills   the model with the plugin of this checkout and its knowledge server, without the tools of the tested feature
  feature  the same as skills, with the tools of the tested feature

Each call runs in a new folder outside every project. The folder holds the source documents, and at the levels skills
and feature a knowledge base with the same documents. The prompt is equal at each level. A finished call stays in the
result folder, and a later run makes only the absent calls.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from ..checks import record_stop
from ..state import project_root
from . import levels_score as scoring
from .model import digest, need
from .suite import ROOT

CASES = ROOT / 'benchmarks/cases/levels'
LEVELS = ('alone', 'skills', 'feature')
SERVER = 'engineering-knowledge'
PLUGIN = 'engineering-skills'
FILE_TOOLS = ('Read', 'Glob', 'Grep')
# The other tools of the server do not return the content of these tools. The tools facts, fact_record and search_kbs return
# records that search_kbs, facts, statements and passages also return, so their removal changes little.
SEPARATE = {'consult_case', 'answer_goal', 'find_rules', 'impact'}
PRODUCT = ('skills', 'profiles', 'hooks', 'kb', 'installers', 'harness')
# Variables that the client needs for its start and its sign-in. Every other variable stays out of the call.
KEEP = ('HOME', 'PATH', 'USER', 'LOGNAME', 'SHELL', 'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'SSL_CERT_FILE', 'HTTPS_PROXY',
        'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN')
FINISHED = ('answered', 'refused')
FAILED = ('error', 'timeout', 'not isolated')
STOP = re.compile(r'(usage|session|weekly|daily|rate|spend\w*|\d-hour) limit|limit reached|hit your limit|out of (extra )?usage|credit balance|'
                  r'not logged in|/login|authenticat|oauth|invalid api key|account|billing', re.I)
FORMAT = '''Use the source material of this project. Reply with one JSON object and no other text. The object has these keys:

"answer": an object with these fields. Give null for a field when the source material does not give the value.
{fields}

"statements": a list with each statement on which the answer depends. Each statement is an object:
  "statement": one sentence,
  "value": the value as short as possible, for example a number with its unit, a name, a date, yes or no,
  "origin": "source", "calculated" or "assumed",
  "document": the name of the source document with its edition, or null for a calculated value,
  "section": the number and the title of the section, or null,
  "quotation": the exact words of the section, or null for a calculated value.

"steps": a list with each step of your work. Each step is an object:
  "action": "read", "search", "calculate" or "compare",
  "document": the name of the document, or null,
  "description": one sentence.

"absent": a list with each fact that the question asks for and that the source material does not give. The list can be empty.

"question_errors": a list with each error of the question, with the correct fact and its source. The list can be empty.
'''


# ---------------------------------------------------------------- tasks

def read_json(name):
    return json.loads((CASES / name).read_text(encoding='utf-8'))


def load_tasks():
    """The tasks in file order: {id: task}. The known answers stay in answers.json, which no folder of a call holds."""
    return {row['id']: row for row in read_json('tasks.json')['tasks']}


def prompt_of(task):
    lines = []
    for name, spec in task['fields'].items():
        shape = {'number': 'number', 'yes_no': '"yes" or "no"', 'date': 'text', 'set': 'list of names',
                 'choice': 'one of ' + ', '.join(json.dumps(option) for option in spec.get('options', ()))}[spec['type']]
        lines.append(f'  "{name}": {spec["text"]} ({shape})')
    return task['question'] + '\n\n' + FORMAT.replace('{fields}', '\n'.join(lines))


def documents_of(task):
    return scoring.read_documents(CASES / 'documents' / task['id'])


def task_digest(task):
    """Digest of everything that a call receives. The known answers and the scoring rules can change without a new call."""
    return digest([task, prompt_of(task), read_json('knowledge.json')['tasks'].get(task['id']), [[doc.name, doc.text] for doc in documents_of(task)]])[:16]


def bundled_files(root=None):
    """Use the server's database selection rule and report each unavailable source separately."""
    if str(ROOT / 'kb') not in sys.path:
        sys.path.insert(0, str(ROOT / 'kb'))
    from mcp_catalog import installed_file, read_config

    root = root or ROOT
    try:
        catalog = read_config(root / 'kb/mcp-catalog.json')
    except (OSError, ValueError):
        yield 'catalog', None, 'error reading kb/mcp-catalog.json', None
        return
    for alias, relative in catalog.items():
        path = root / relative
        try:
            selected = installed_file(path)
            if selected.resolve() != selected:
                yield alias, None, f'error: linked database {relative}', None
            elif not selected.is_file():
                yield alias, None, f'error: missing database or not a file {relative}', None
            else:
                stat = selected.stat()
                notice = '' if path == selected else f'missing {relative}, using subset {selected.relative_to(root)}'
                yield alias, selected, notice, (stat.st_size, stat.st_mtime_ns)
        except (OSError, RuntimeError):
            yield alias, None, f'error accessing {relative}', None


def product_digest():
    """Digest of the skills, the server and the hooks of this checkout. A change starts new calls at the levels skills and feature."""
    result = hashlib.sha256()
    for folder in PRODUCT:
        for path in sorted((ROOT / folder).rglob('*')):
            name = path.relative_to(ROOT).as_posix()
            if path.suffix in ('.py', '.md', '.json', '.sql', '.toml', '.yaml') and path.is_file() and not re.search(r'(^|/)(__pycache__|\.[^/]+)/|^harness/benchmark/', name):
                result.update(f'{name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n'.encode())
    # A run with a subset or an unavailable database cannot stand in for one with the full file.
    for alias, _, notice, stamp in bundled_files():
        result.update(digest([alias, notice, stamp]).encode())
    return result.hexdigest()[:16]


# ---------------------------------------------------------------- knowledge base with the same documents

def slug(text):
    return re.sub(r'[^\w-]+', '-', text.strip()).strip('-')


def build_kb(task, path):
    """Write a new knowledge base of one task: each document, each section as passage and statement, each table cell as
    fact, and the facts, rules and links of knowledge.json."""
    for folder in ('', 'kb'):
        if str(ROOT / folder) not in sys.path:
            sys.path.insert(0, str(ROOT / folder))
    import build
    import ontology

    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / 'checks.json').write_text(json.dumps(dict(as_of=task['as_of'])), encoding='utf-8')
    build.run_step('init', path, None, path.parent, None)
    extra, documents = read_json('knowledge.json')['tasks'].get(task['id'], {}), documents_of(task)
    passages, facts = [], []
    with closing(ontology.open_db(path, 'load')) as db:
        with db:
            for doc in documents:
                db.execute('INSERT OR IGNORE INTO source_document(document_id,issuer,title) VALUES(?,?,?)', (doc.ident, doc.issuer, doc.title))
                db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,?,?)',
                           (doc.name, doc.ident, f'edition {doc.edition}', 'project document', f'documents/{doc.name}.md'))
                db.execute('INSERT INTO edition_timing(edition_id,publication_date) VALUES(?,?)', (doc.name, doc.issued))
                for number, (title, text) in doc.sections.items():
                    ident, place = f'{doc.name}:{number}', f'section {number} {title}'
                    db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)', (ident, doc.name, place))
                    db.execute('INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) '
                               "VALUES(?,?,'scope_description',?,?,'','source_reported','project document')", (ident, ident, text, doc.title))
                    passages.append(dict(passage_id=ident, section_id=ident, statement_id=ident, ordinal=int(number), locator=place, summary=text))
                for number, headers, cells in doc.tables():
                    facts += [dict(triple=['bm:' + slug(cells[0]), 'bm:' + slug(head.lower()), cell], object_kind='literal', passage_id=f'{doc.name}:{number}')
                              for head, cell in zip(headers[1:], cells[1:])]
            editions = defaultdict(list)
            for doc in documents:
                editions[doc.ident].append(doc)
            for rows in editions.values():
                rows.sort(key=lambda doc: int(doc.edition))
                db.executemany('INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES(?,?)',
                               [(old.name, new.name) for old, new in zip(rows, rows[1:])])
            db.executemany("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES(?,?,?,'')", extra.get('links', ()))

        def moved(row):
            return dict({key: value for key, value in row.items() if key != 'passage'}, passage_id=row['passage'])
        rules = [moved(row) for row in extra.get('rules', ())]
        rules += [dict(moved(row), rule_id=f'bm:case-{number}', version=1, kind='case') for number, row in enumerate(extra.get('case_rules', ()), 1)]
        ontology.load(db, dict(passages=passages, facts=facts + [moved(row) for row in extra.get('facts', ())], rules=rules))
    (path.parent / 'checks.json').unlink()
    return path


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


# ---------------------------------------------------------------- one call

def tool_name(name):
    return f'mcp__{SERVER}__{name}'


def command(client, model, level, task, plugin):
    """The command of one call. It loads no user, project or local setting and allows no shell, no write and no web."""
    line = [client, '-p', '--model', model, '--output-format', 'stream-json', '--verbose', '--no-session-persistence', '--restricted',
            '--setting-sources', '', '--strict-mcp-config', '--permission-mode', 'dontAsk']
    if level == 'alone':
        return [*line, '--disable-slash-commands', '--tools', ','.join(FILE_TOOLS)]
    line += ['--settings', json.dumps(dict(disableBundledSkills=True)), '--plugin-dir', str(plugin), '--mcp-config', str(plugin / '.mcp.json'),
             '--tools', ','.join((*FILE_TOOLS, 'Skill')), '--allowedTools', f'Skill,mcp__{SERVER}']
    return line + (['--disallowedTools', ','.join(map(tool_name, task['features']))] if level == 'skills' else [])


def environment(state, cache):
    kept = {key: os.environ[key] for key in KEEP if key in os.environ}
    return dict(kept, XDG_CONFIG_HOME=str(state / 'config'), XDG_STATE_HOME=str(state / 'state'), XDG_CACHE_HOME=str(cache))


def isolation(init, level, task, plugin, hooks=0):
    """What the first event of the client names, and each difference from the declared level."""
    outside = [row for row in init.get('plugins', ()) if row.get('path') != 'builtin']
    seen = dict(tools=sorted(init.get('tools', ())), skills=sorted(init.get('skills', ())), agents=sorted(init.get('agents', ())),
                plugins=sorted(row.get('source', '') for row in init.get('plugins', ())),
                servers=[dict(name=row.get('name'), status=row.get('status')) for row in init.get('mcp_servers', ())],
                permission_mode=init.get('permissionMode'), memory=bool(init.get('memory_paths')), client=init.get('claude_code_version'))
    problems, tools = [], set(seen['tools'])
    features = set(map(tool_name, task['features']))
    if not init:
        return dict(seen, problems=['the client gave no first event'])
    if seen['memory']:
        problems.append('a memory folder of the user is active')
    if level == 'alone':
        for name, rows in (('tools', tools - set(FILE_TOOLS)), ('skills', seen['skills']), ('plugins', outside), ('servers', seen['servers'])):
            if rows:
                problems.append(f'unexpected {name}: {sorted(map(str, rows))}')
        if hooks:
            problems.append(f'{hooks} hook events')
        return dict(seen, problems=problems)
    other = {name for name in tools if name not in (*FILE_TOOLS, 'Skill') and not name.startswith(f'mcp__{SERVER}__')}
    if other:
        problems.append(f'unexpected tools: {sorted(other)}')
    if [Path(row.get('path', '')).resolve() for row in outside] != [Path(plugin).resolve()]:
        problems.append('the plugins differ from the one plugin of this checkout')
    if seen['servers'] != [dict(name=SERVER, status='connected')]:
        problems.append(f'the servers differ from the one connected server: {seen["servers"]}')
    if not any(name.startswith(PLUGIN + ':') for name in seen['skills']):
        problems.append('no skill of the plugin is active')
    if level == 'skills' and tools & features:
        problems.append(f'a tool of the feature is active: {sorted(tools & features)}')
    if level == 'feature' and features - tools:
        problems.append(f'a tool of the feature is absent: {sorted(features - tools)}')
    return dict(seen, problems=problems)


def cleaned(event):
    """An event of the client without the data of the account."""
    if event.get('type') == 'rate_limit_event':
        return dict(type='rate_limit_event', status=(event.get('rate_limit_info') or {}).get('status'))
    return {key: value for key, value in event.items() if key not in ('session_id', 'uuid', 'apiKeySource', 'request_id', 'messaging_socket_path', 'parent_uuid')}


def outcome(events, code, errors, expired):
    """Return (status, reason). The status stop names a limit or an error of the account."""
    last = next((event for event in reversed(events) if event.get('type') == 'result'), {})
    text = str(last.get('result') or ' '.join(map(str, last.get('errors') or ())) or errors).strip()
    blocked = any(event.get('type') == 'rate_limit_event' and (event.get('rate_limit_info') or event).get('status') == 'rejected' for event in events)
    if last and not last.get('is_error') and last.get('subtype') == 'success':
        return ('refused', 'the model refused') if last.get('stop_reason') == 'refusal' else ('answered', '')
    if blocked or last.get('api_error_status') in (401, 402, 403, 429) or STOP.search(text):
        return 'stop', text[:300]
    if last.get('stop_reason') == 'refusal':
        return 'refused', text[:300]
    return ('timeout', 'the time limit ended the call') if expired else ('error', text[:300] or f'exit code {code} without a result')


def usage(last):
    """Tokens and cost of all models of the call. input_tokens holds the cached tokens too."""
    rows = last.get('modelUsage') or {}
    if rows:
        total = lambda *keys: sum(row.get(key) or 0 for row in rows.values() for key in keys)
        return dict(input_tokens=total('inputTokens', 'cacheReadInputTokens', 'cacheCreationInputTokens'), cached_tokens=total('cacheReadInputTokens'),
                    output_tokens=total('outputTokens'), cost_usd=last.get('total_cost_usd'), models=sorted(rows))
    row = last.get('usage') or {}
    known = bool(row)
    return dict(input_tokens=sum(row.get(key) or 0 for key in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')) if known else None,
                cached_tokens=row.get('cache_read_input_tokens') if known else None, output_tokens=row.get('output_tokens') if known else None,
                cost_usd=last.get('total_cost_usd'), models=[])


class Runner:
    """Make the absent calls and keep each finished call in calls.jsonl."""

    def __init__(self, folder, client='claude', timeout=1200, progress=print):
        self.folder, self.client, self.timeout, self.progress = Path(folder), client, timeout, progress
        self.tasks, self.lock, self.stopped, self.active = load_tasks(), threading.Lock(), threading.Event(), set()
        self.stop_reason, self.plugin, self.bases, self.product = '', None, None, product_digest()
        self.database_notices = []

    def prepare(self, work, names):
        """Build the plugin of this checkout, one knowledge base for each named task and the search index of the bundled bases."""
        self.work, self.cache = work, self.folder / 'cache'
        if not names:
            return
        run = [sys.executable, '-B']
        subprocess.run([*run, str(ROOT / 'installers/native/build.py'), 'claude', str(work / 'market'), '--no-prompt-hook'], check=True, capture_output=True, cwd=ROOT)
        self.plugin = work / 'market/plugins' / PLUGIN
        # Each call of a task reads this one file. No call gets a file of its own.
        self.bases = {name: build_kb(self.tasks[name], work / 'bases' / name / 'project.sqlite3') for name in names}
        for path in self.bases.values():
            self.index(path)
            path.chmod(0o400)
        self.base_digests = {name: file_digest(path) for name, path in self.bases.items()}
        self.index_bundled()

    def index_bundled(self):
        for alias, path, notice, _ in bundled_files():
            if path is not None:
                try:
                    self.index(path)
                except (OSError, ValueError, subprocess.SubprocessError):
                    notice = (notice + '. ' if notice else '') + f'index error for {path.relative_to(ROOT)}'
            if notice:
                self.database_notices.append(f'{alias}: {notice}')
                self.progress(self.database_notices[-1])

    def register(self, project, base):
        """Name the one knowledge base of the task in the setting of the project (.engineering-skills/data.json)."""
        if str(ROOT / 'kb') not in sys.path:
            sys.path.insert(0, str(ROOT / 'kb'))
        import project_catalog

        project_catalog.add_path(project, base)

    def index(self, path):
        """Build the search index of one knowledge base, as the documentation tells the user. A fresh index costs no time."""
        env = dict(os.environ, XDG_CACHE_HOME=str(self.cache))
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/search_index.py'), 'build', '--db', str(path)], env=env, capture_output=True, text=True)
        need(done.returncode == 0, f'the search index of {path.name} failed: {done.stderr[-300:]}')

    def call(self, model, level, name, repetition):
        """Make one call. Return its record, or None when the account or the user stopped the run."""
        if self.stopped.is_set():
            return None
        task = self.tasks[name]
        base = Path(tempfile.mkdtemp(prefix='call-', dir=self.work)).resolve()
        project, state = base / 'project', base / 'state'
        state.mkdir()
        shutil.copytree(CASES / 'documents' / name, project / 'documents')
        if level != 'alone':
            self.register(project, self.bases[name])
        prompt = prompt_of(task)
        started, clock, expired = datetime.now(timezone.utc), time.monotonic(), False
        process = subprocess.Popen(command(self.client, model, level, task, self.plugin), cwd=project, env=environment(state, self.cache), text=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        with self.lock:
            self.active.add(process)
        try:
            output, errors = process.communicate(prompt, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            expired = True
            end(process)
            output, errors = process.communicate()
        finally:
            with self.lock:
                self.active.discard(process)
        seconds = time.monotonic() - clock
        changed = level != 'alone' and file_digest(self.bases[name]) != self.base_digests[name]
        shutil.rmtree(base, ignore_errors=True)
        events = []
        for line in output.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        status, reason = outcome(events, process.returncode, errors, expired)
        if changed:
            status, reason = 'stop', f'the knowledge base of the task {name} changed during this call'
        if self.stopped.is_set() and status not in FINISHED:
            return None
        events = [cleaned(event) for event in events if isinstance(event, dict)]
        last = next((event for event in reversed(events) if event.get('type') == 'result'), {})
        proof = isolation(next((event for event in events if event.get('subtype') == 'init'), {}), level, task, self.plugin,
                          sum('hook' in str(event.get('subtype')) for event in events))
        if status in FINISHED and proof['problems']:
            status, reason = 'not isolated', '; '.join(proof['problems'])
        calls = Counter(call['name'] for call in scoring.tool_calls(events))
        record = dict(key=key_of(model, level, name, repetition, version_of(level, task_digest(task), self.product)), product_digest=self.product, model=model, level=level, task=name, repetition=repetition,
                      task_digest=task_digest(task), prompt_digest=digest(prompt)[:16], status=status, reason=reason, started_utc=started.isoformat(timespec='seconds'),
                      seconds=round(seconds, 3), client_seconds=(last.get('duration_ms') or 0) / 1000 or None, turns=last.get('num_turns'), **usage(last),
                      tool_calls=dict(calls), refused_tools=Counter(row.get('tool_name') for row in last.get('permission_denials') or ()),
                      isolation=proof, load=round(os.getloadavg()[0], 1), package=json.loads((ROOT / 'engineering-package.json').read_text())['version'])
        if level != 'alone' and self.database_notices:
            record['database_notices'] = self.database_notices
        self.save(record, prompt, events, str(last.get('result') or ''), errors)
        if status == 'stop':
            self.stop(f'{model}: {reason}')
            return None
        return record

    def save(self, record, prompt, events, reply, errors):
        """Write the complete log of the call, then its line. A stopped call has a log and no line."""
        place = self.folder / 'calls' / record['key'].replace('|', '/')
        place.mkdir(parents=True, exist_ok=True)
        stamp = '' if record['status'] != 'stop' else 'stopped-'
        (place / f'{stamp}events.jsonl').write_text(''.join(json.dumps(event, ensure_ascii=False) + '\n' for event in events), encoding='utf-8')
        (place / f'{stamp}prompt.txt').write_text(prompt, encoding='utf-8')
        (place / f'{stamp}reply.txt').write_text(reply or errors, encoding='utf-8')
        if record['status'] != 'stop':
            with self.lock, (self.folder / 'calls.jsonl').open('a+b') as file:
                if file.tell() and (file.seek(-1, os.SEEK_END), file.read(1))[1] != b'\n':
                    file.write(b'\n')       # an ended process left a partial line
                file.write((json.dumps(record, ensure_ascii=False) + '\n').encode())
                file.flush()
                os.fsync(file.fileno())

    def stop(self, reason):
        """Start no further call. The active calls end by themselves, except after a stop of the user."""
        with self.lock:
            if not self.stopped.is_set():
                self.stop_reason = reason
                self.stopped.set()

    def execute(self, plan, concurrency):
        with tempfile.TemporaryDirectory(prefix='eng-sk-levels-') as folder, ThreadPoolExecutor(concurrency) as pool:
            self.prepare(Path(folder).resolve(), sorted({row[2] for row in plan if row[1] != 'alone'}))
            waiting, running, done = list(plan), {}, 0
            try:
                while running or waiting and not self.stopped.is_set():
                    while waiting and len(running) < concurrency and not self.stopped.is_set():
                        row = waiting.pop(0)
                        running[pool.submit(self.call, *row)] = row
                    for future in wait(running, return_when=FIRST_COMPLETED).done:
                        row = running.pop(future)
                        record = future.result()
                        if record:
                            done += 1
                            self.progress(f'{done}/{len(plan)} {" ".join(map(str, row))}: {record["status"]}, {record["seconds"]:.0f} s')
            except BaseException as error:
                self.stop('the user stopped the run' if isinstance(error, KeyboardInterrupt) else f'{type(error).__name__}: {error}')
                with self.lock:
                    for process in self.active:
                        end(process)
                raise
            finally:
                left = len(plan) - done
                (self.folder / 'state.json').write_text(json.dumps(dict(state='stopped' if left else 'complete', reason=self.stop_reason, planned=len(plan),
                                                                        finished=done, left=left), indent=1), encoding='utf-8')
        return done


def end(process):
    """End one call and the child processes that it started."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(10)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)


# ---------------------------------------------------------------- saved calls and tables

def key_of(model, level, task, repetition, version):
    return '|'.join((slug(model), level, task, f'r{repetition}', version))


def version_of(level, task, product):
    """The level alone receives no part of the product, so its calls stay valid after a change of the product."""
    return task if level == 'alone' else f'{task}-{product}'


def saved(folder):
    """The last record of each key."""
    path = Path(folder) / 'calls.jsonl'
    rows = {}
    for line in path.read_text(encoding='utf-8').splitlines() if path.is_file() else ():
        try:
            row = json.loads(line)
        except ValueError:      # a broken last line of an ended process
            continue
        rows[row['key']] = row
    return rows


def planned(models, levels, tasks, repetitions):
    """One repetition after the other, one model after the other in the given order, one task after the other. With the least
    expensive model first, an early stop leaves complete comparisons of the first models."""
    rows = []
    for repetition in range(1, repetitions + 1):
        for model in models:
            for place, task in enumerate(tasks):
                turn = (place + repetition) % len(levels)
                rows += [(model, level, task, repetition) for level in (*levels[turn:], *levels[:turn])]
    return rows


def scored(folder, rows):
    """Score the saved replies again with the present rules. Return the current rows and the count of rows of an
    older task or of a product that differs from the one of the last call."""
    tasks, answers = load_tasks(), read_json('answers.json')['answers']
    versions, documents = {name: task_digest(task) for name, task in tasks.items()}, {name: documents_of(task) for name, task in tasks.items()}
    product = next((row.get('product_digest') for row in reversed(rows) if row['level'] != 'alone'), None)
    result, older = [], 0
    for row in rows:
        if versions.get(row['task']) != row['task_digest'] or row['level'] != 'alone' and row.get('product_digest') != product:
            older += 1
            continue
        place = Path(folder) / 'calls' / row['key'].replace('|', '/')
        value = None
        if row['status'] == 'answered':
            log = place / 'events.jsonl'
            events = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.is_file() else None
            value = scoring.score(tasks[row['task']], answers[row['task']], documents[row['task']], (place / 'reply.txt').read_text(encoding='utf-8'), events)
        used = sum(count for name, count in row['tool_calls'].items() if name in map(tool_name, tasks[row['task']]['features']))
        result.append(dict(row, score=value, feature_calls=used, knowledge_calls=sum(
            count for name, count in row['tool_calls'].items() if name.startswith(f'mcp__{SERVER}__'))))
    return result, older


def mean(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def repeatability(rows):
    """Share of the tasks with one scored answer in each repetition. Return (equal, tasks) for tasks with 3 repetitions or more."""
    groups = defaultdict(list)
    for row in rows:
        if row['score'] and row['score']['readable']:
            groups[row['task']].append(json.dumps({name: field['correct'] or field['normal'] for name, field in row['score']['fields'].items()}, sort_keys=True))
    groups = [values for values in groups.values() if len(values) >= 3]
    return sum(len(set(values)) == 1 for values in groups), len(groups)


def summary(rows):
    """The values of one model at one level."""
    replies = [row for row in rows if row['status'] == 'answered']
    readable = [row['score'] for row in replies if row['score']['readable']]
    counts = Counter()
    for value in readable:
        counts.update(value['counts'])
    checked = [value for value in readable if value['steps_measured']]
    equal, tasks = repeatability(rows)
    return dict(calls=len(rows), answers=len(replies), correct=sum(value['correct'] for value in readable), unreadable=len(replies) - len(readable),
                refused=sum(row['status'] == 'refused' for row in rows), failed=sum(row['status'] in FAILED for row in rows),
                false=sum(counts.values()), with_false=sum(bool(value['false']) for value in readable), readable=len(readable), kinds=dict(counts),
                silent=sum(bool(item.get('silent')) for value in readable for item in value['false']),
                wrong_results=sum(item['reason'].endswith(scoring.UNKNOWN_CAUSE) for value in readable for item in value['unclassified']),
                following=sum(value['repeated'] + len(value['following']) for value in readable),
                statements=sum(value['statements'] for value in readable), unclassified=sum(len(value['unclassified']) for value in readable),
                steps_measured=len(checked), checkable_steps=sum(value['checkable_steps'] for value in checked),
                seconds=mean(row['seconds'] for row in rows if row['status'] in FINISHED), input_tokens=mean(row['input_tokens'] for row in rows if row['status'] in FINISHED),
                cached_tokens=mean(row['cached_tokens'] for row in rows if row['status'] in FINISHED),
                output_tokens=mean(row['output_tokens'] for row in rows if row['status'] in FINISHED), cost_usd=mean(row['cost_usd'] for row in rows if row['status'] in FINISHED),
                total_cost_usd=sum(row['cost_usd'] or 0 for row in rows), equal=equal, repeated_tasks=tasks,
                feature_used=sum(row['feature_calls'] > 0 for row in replies), knowledge_used=sum(row['knowledge_calls'] > 0 for row in replies))


def matched(rows, model, left, right, readable=False, tasks=None):
    """The rows of two levels with the same task and repetition. readable: only the pairs with a readable answer on both sides."""
    sides = [{(row['task'], row['repetition']): row for row in rows if row['model'] == model and row['level'] == level and (not tasks or row['task'] in tasks)
              and (not readable or row['score'] and row['score']['readable'])} for level in (left, right)]
    both = sorted(sides[0].keys() & sides[1].keys())
    return [sides[0][key] for key in both], [sides[1][key] for key in both]


def show(value, form='{:.1f}'):
    return '-' if value is None else form.format(value)


def share(count, total):
    return f'{count} of {total}' if total else '-'


def grid(lines):
    widths = [max(len(str(line[n])) for line in lines) for n in range(len(lines[0]))]
    text = ['| ' + ' | '.join(str(cell).ljust(width) for cell, width in zip(line, widths)) + ' |' for line in lines]
    return '\n'.join([text[0], '|' + '|'.join('-' * (width + 2) for width in widths) + '|', *text[1:]])


def tables(rows, older=0):
    """The three tables and the two differences as text and as data."""
    order = list(dict.fromkeys(row['model'] for row in rows))
    groups = [(model, level, summary([row for row in rows if row['model'] == model and row['level'] == level])) for model in order for level in LEVELS]
    groups = [row for row in groups if row[2]['calls']]
    first = [('Model', 'Level', 'Correct answers', 'Answers with a false statement', 'False statements', 'Time', 'Input tokens', 'Cached tokens', 'Output tokens', 'Cost', 'Repeatability',
              'Refused', 'Failed', 'Not readable', 'Knowledge tools used', 'Feature used')]
    second = [('Model', 'Level', 'Answers', *(f'{key} {name}' + (' (lower bound)' if key in 'ac' else '') for key, name in scoring.KINDS.items()),
               'Wrong result without a kind', 'Other unclassified', 'Repeated or following', 'Statements')]
    for model, level, row in groups:
        read = row['readable'] > 0
        first.append((model, level, share(row['correct'], row['calls']), share(row['with_false'], row['readable']), row['false'] if read else '-', show(row['seconds'], '{:.0f} s'),
                      show(row['input_tokens'], '{:.0f}'), show(row['cached_tokens'], '{:.0f}'), show(row['output_tokens'], '{:.0f}'), show(row['cost_usd'], '{:.4f} USD'),
                      share(row['equal'], row['repeated_tasks']) if row['repeated_tasks'] else 'not measured', row['refused'], row['failed'], row['unreadable'],
                      share(row['knowledge_used'], row['answers']), share(row['feature_used'], row['answers'])))
        work = f'{row["kinds"].get("f", 0)} of {row["checkable_steps"]} steps' if row['steps_measured'] else 'not measurable'
        premise = f'{row["kinds"].get("e", 0)}' + (f' ({row["silent"]} with the correct value)' if row['silent'] else '')
        second.append((model, level, row['readable'], *(row['kinds'].get(key, 0) if read else '-' for key in 'abcd'), premise if read else '-', work,
                       row['wrong_results'], row['unclassified'] - row['wrong_results'], row['following'], row['statements']))
    names = [name for name in load_tasks() if any(row['task'] == name for row in rows)]
    third = [('Model', 'Level', *names)]
    for model, level, _ in groups:
        line = [model, level]
        for name in names:
            cell = [row for row in rows if (row['model'], row['level'], row['task']) == (model, level, name)]
            answers = [row for row in cell if row['status'] == 'answered']
            marks = [f'{count} {word}' for word, count in (('refused', sum(row['status'] == 'refused' for row in cell)), ('failed', sum(row['status'] in FAILED for row in cell)),
                                                            ('not readable', sum(not row['score']['readable'] for row in answers))) if count]
            line.append(', '.join([share(sum(row['score']['correct'] for row in answers), len(cell))] * bool(answers) + marks) or '-')
        third.append(line)
    fourth, differences = [('Model', 'Difference', 'Tasks', 'Pairs', 'Correct answers', 'Readable pairs', 'False statements', 'Answers with a false statement', 'Time',
                            'Input tokens', 'Output tokens', 'Cost')], []
    separate = {name for name, task in load_tasks().items() if set(task['features']) <= SEPARATE}
    for model in order:
        for left, right, scope, chosen in (('alone', 'skills', 'all', None), ('skills', 'feature', 'separate feature', separate), ('skills', 'feature', 'all', None)):
            pair, clear = matched(rows, model, left, right, tasks=chosen), matched(rows, model, left, right, True, chosen)
            if not pair[0]:
                continue
            (a, b), (c, d) = map(summary, pair), map(summary, clear)
            change = {name: b[name] - a[name] if None not in (a[name], b[name]) else None for name in ('correct', 'seconds', 'input_tokens', 'output_tokens', 'cost_usd')}
            change.update({name: d[name] - c[name] for name in ('false', 'with_false')})
            differences.append(dict(model=model, left=left, right=right, tasks=scope, pairs=len(pair[0]), readable_pairs=len(clear[0]), **change))
            fourth.append((model, f'{right} minus {left}', scope, len(pair[0]), f'{change["correct"]:+d}', len(clear[0]), f'{change["false"]:+d}', f'{change["with_false"]:+d}',
                           show(change['seconds'], '{:+.0f} s'), show(change['input_tokens'], '{:+.0f}'), show(change['output_tokens'], '{:+.0f}'),
                           show(change['cost_usd'], '{:+.4f} USD')))
    notes = ['Time, tokens and cost are means of one finished call. Input tokens hold the cached tokens.',
             'The cost depends on the call order, because a later call reads the prompt cache of an earlier call. Compare the tokens beside the cost.',
             'alone: no engineering skill. skills: plugin and knowledge server without the tools of the feature. feature: skills with these tools.',
             'The knowledge base of skills and feature also holds facts, rules and links that the authors wrote from the documents. The level alone has only the documents.',
             'Correct answers count each finished call. A refused, failed or unreadable reply is not correct. False statements need a readable reply.',
             'Repeated or following: wrong values that repeat or follow from a counted false statement. They have no count of their own.',
             'Wrong result without a kind: a field of the answer holds a wrong number or date, and the program knows no cause. It is false, and False statements does not count it.',
             'The kinds a and c are lower bounds: the program finds no wrong meaning of a sentence. Read the column Other unclassified beside them.',
             'separate feature: the tasks ' + ', '.join(sorted(separate)) + '. For the other tasks, other tools of the server return the same records at skills.']
    notices = sorted({note for row in rows for note in row.get('database_notices', ())})
    notes.extend(notices)
    if older:
        notes.append(f'{older} saved calls belong to an earlier version of a task or of the product and are not in the tables.')
    text = '\n\n'.join(['Table 1: result for each model and level\n' + grid(first), 'Table 2: false statements by kind\n' + grid(second),
                        'Table 3: correct answers for each task\n' + grid(third)] + (['Differences\n' + grid(fourth)] if differences else []) + ['\n'.join(notes)])
    return text, dict(levels=[dict(model=model, level=level, **row) for model, level, row in groups], differences=differences, older_calls=older, database_notices=notices)


# ---------------------------------------------------------------- command

def parser():
    from .commands import positive

    result = argparse.ArgumentParser(prog='eng_sk benchmark --levels', formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__,
                                     epilog='A run makes model calls on the account of the user. --list and --table make no call.\n'
                                            'The same command continues a stopped run: it makes only the absent calls.')
    result.add_argument('--models', nargs='+', default=[], metavar='NAME', help='models; default: the lines of models.txt in the result folder')
    result.add_argument('--level', action='append', default=[], choices=LEVELS, help='run this level; repeat for several (default: each level)')
    result.add_argument('--task', action='append', default=[], metavar='ID', help='run this task; repeat for several (default: each task)')
    result.add_argument('--repetitions', type=positive, default=1, help='calls for each model, level and task (default 1); 3 or more measure repeatability')
    result.add_argument('--concurrency', type=positive, default=4, help='calls at the same time (default 4)')
    result.add_argument('--timeout', type=positive, default=1200, metavar='SECONDS', help='time limit of one call (default 1200)')
    result.add_argument('--retry-failed', action='store_true', help='repeat the calls with an error, a timeout or a fault of the isolation')
    result.add_argument('--output', type=Path, metavar='DIR', help='result folder (default _local/benchmarks/levels)')
    result.add_argument('--client', default='claude', metavar='PROGRAM', help='client program')
    result.add_argument('--list', action='store_true', help='show the tasks and the absent calls; make no call')
    result.add_argument('--table', action='store_true', help='score the saved calls and show the tables; make no call')
    result.add_argument('--json', action='store_true', help='print one JSON object')
    return result


def main(argv=None):
    options = parser()
    args = options.parse_args(argv)
    from .commands import COMPLETE, INCOMPLETE, INTERRUPTED, USAGE, say
    from .runner import locked

    try:
        folder = (args.output or project_root() / '_local/benchmarks/levels').expanduser().resolve()
        tasks, file = load_tasks(), folder / 'models.txt'
        models = args.models or [line.strip() for line in (file.read_text(encoding='utf-8').splitlines() if file.is_file() else ()) if line.strip() and not line.startswith('#')]
        unknown = sorted(set(args.task) - set(tasks))
        need(not unknown, f'unknown tasks {unknown}; the tasks are {list(tasks)}')
        chosen, levels = [name for name in tasks if not args.task or name in args.task], [level for level in LEVELS if not args.level or level in args.level]
        rows, versions, product = saved(folder), {name: task_digest(tasks[name]) for name in chosen}, product_digest()
        again = FAILED if args.retry_failed else ()
        plan = [row for row in planned(models, levels, chosen, args.repetitions)
                if (old := rows.get(key_of(*row, version_of(row[1], versions[row[2]], product)))) is None or old['status'] in again]
        if args.list:
            listed = [dict(id=name, title=tasks[name]['title'], subject=tasks[name]['subject'], kind=tasks[name]['kind'], features=tasks[name]['features']) for name in chosen]
            if args.json:
                print(json.dumps(dict(tasks=listed, models=models, saved_calls=len(rows), absent_calls=len(plan)), ensure_ascii=False))
            else:
                print(grid([('Task', 'Subject', 'Kind', 'Feature'), *((row['id'], row['subject'], row['kind'], ', '.join(row['features'])) for row in listed)]))
                print(f'{len(models)} models, {len(rows)} saved calls, {len(plan)} absent calls')
            return COMPLETE
        stopped = ''
        if not args.table:
            need(models, f'name the models with --models, or write one name for each line into {file}')
            need(shutil.which(args.client), f'the client program {args.client} is absent')
            folder.mkdir(parents=True, exist_ok=True)
            with locked(folder):
                (folder / '.gitignore').write_text('*\n', encoding='utf-8')
                runner = Runner(folder, args.client, args.timeout, say)
                say(f'{len(plan)} calls, {args.concurrency} at the same time, results in {folder}')
                if plan:
                    runner.execute(plan, args.concurrency)
                stopped = runner.stop_reason
        wanted = [row for row in saved(folder).values() if row['task'] in chosen and row['level'] in levels and (not models or row['model'] in models)]
        need(wanted, f'the run stopped: {stopped}' if stopped else f'{folder} holds no call of this selection')
        text, data = tables(*scored(folder, wanted))
        if args.json:
            print(json.dumps(dict(data, stopped=stopped), ensure_ascii=False))
        else:
            print(text)
            if stopped:
                print(f'\nThe run stopped: {stopped}\nThe finished calls stay in {folder}. The same command makes the absent calls.')
        return INCOMPLETE if stopped else COMPLETE
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        record_stop(error)
        print(f'eng_sk benchmark --levels: {error}', file=sys.stderr)
        return USAGE
    except KeyboardInterrupt:
        return INTERRUPTED
