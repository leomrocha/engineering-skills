"""End one part of a work plan: run eight steps in a fixed order, and stop at the first absent proof.

Command: uv run python -B scripts/part_end.py run SPEC --out DIR [--root DIR]
Command: uv run python -B scripts/part_end.py status --out DIR

SPEC is a JSON object with the keys part, commit, checkpoint, paths, heldout, suite, repeat, tag, log and plan
(docs/procedure.md, "End a part of a work plan"). A command of SPEC can hold {copy}, a clean copy of the commit without the
databases kb/**/*.sqlite3, and {root}, the repository. It starts in the clean copy. A suite of scripts/run_tests.py can name
modules that did not pass: the step repeat then needs a pass of each one. A word of a command of repeat with {failed} stands
one time for each of these modules, for example {root}/{failed}.

Steps: copy, digests, held-out, suite, repeat, tag, log, plan. Each step writes DIR/steps/NAME.json. A second run keeps each
valid proof of the same specification and continues at the first absent one. The program prints one JSON object. Exit code 0:
each step has its proof. Exit code 1: stopped, with stopped_at and reason. Exit code 2: wrong specification.
The program pushes nothing, copies no database and removes no file except its own clean copies.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

PACKAGE = Path(__file__).resolve().parents[1]
if str(PACKAGE) not in sys.path:
    sys.path.insert(0, str(PACKAGE))
from harness import commit_service
LOGBOOK = PACKAGE / 'skills/verified-improvement/logbook.py'
AUTHOR = 'scripts/part_end.py'
STEPS = ('copy', 'digests', 'held-out', 'suite', 'repeat', 'tag', 'log', 'plan')
NO_DATABASE = ':(exclude,glob)kb/**/*.sqlite3'
RAN = re.compile(r'^Ran (\d+) tests? in |^tests (\d+)\b', re.M)
SKIPPED = re.compile(r'^(?:OK|FAILED) \(.*?\bskipped=(\d+)', re.M)
# The report of scripts/run_tests.py: its counts, the modules after them, and a module that passed.
COUNTS = re.compile(r'^\d+ modules, (\d+) tests, \d+ problems, (\d+) skips, \d+ modules without a count of tests\.$', re.M)
NOT_PASSED = re.compile(r'^NOT PASSED: (.+)$', re.M)
MODULE_PASSED = re.compile(r'^(/.+\.py): (\d+) tests, 0 problems, (\d+) skips, \d+ s$', re.M)
FAILED = '{failed}'
SHA256 = re.compile(r'[0-9a-f]{64}')
KEYS = {'part', 'commit', 'checkpoint', 'paths', 'heldout', 'suite', 'repeat', 'tag', 'log', 'plan'}
ANONYMOUS = {'GIT_COMMITTER_NAME': 'Anonymous', 'GIT_COMMITTER_EMAIL': ''}


class Wrong(Exception):
    """A specification that the program cannot run."""


class Stop(Exception):
    """An absent proof. The first argument gives the reason, the second one the evidence."""


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else json.dumps(data, sort_keys=True).encode()).hexdigest()


def file_digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def git(root, *args, env=None):
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, env=dict(os.environ, **(env or {})))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_text(text, encoding='utf-8')
    os.replace(part, path)


def read(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def line(value):
    return isinstance(value, str) and bool(value.strip()) and len(value.splitlines()) == 1


def command(value):
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item for item in value)


def specification(path, root):
    """The checked specification with its two commits as complete IDs."""
    try:
        spec = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise Wrong(f'{path}: {error}') from None
    if not isinstance(spec, dict):
        raise Wrong('expected a JSON object')
    errors = [f'key {key} unknown' for key in sorted(spec.keys() - KEYS - {'repeat_reason'})]
    errors += [f'key {key} missing' for key in sorted(KEYS - spec.keys())]
    if errors:
        raise Wrong('; '.join(errors))

    def need(test, message):
        if not test:
            errors.append(message)

    def fields(name, *keys):
        value = spec[name]
        need(isinstance(value, dict) and value.keys() == set(keys), f'{name}: expected the keys {", ".join(keys)}')
        return isinstance(value, dict) and value.keys() == set(keys)

    need(line(spec['part']), 'part: expected one line of text')
    need(command(spec['paths']) and all(inside(root, name) for name in spec['paths']), 'paths: expected files below the repository')
    if fields('heldout', 'command', 'files'):
        need(command(spec['heldout']['command']), 'heldout: command is no list of texts')
        files = spec['heldout']['files']
        need(isinstance(files, dict) and files and all(Path(name).is_absolute() and isinstance(value, str) and SHA256.fullmatch(value)
                                                       for name, value in files.items()),
             'heldout: files maps the absolute path of each frozen file to its SHA-256')
    if fields('suite', 'command'):
        need(command(spec['suite']['command']), 'suite: command is no list of texts')
    rows = spec['repeat']
    good = isinstance(rows, list) and all(isinstance(row, dict) and row.keys() == {'name', 'command'} and line(row['name'])
                                          and command(row['command']) for row in rows)
    need(good, 'repeat: expected a list of objects with name and command')
    need(not good or rows or line(spec.get('repeat_reason')), 'repeat: an empty list needs the key repeat_reason')
    need(not good or len({row['name'] for row in rows}) == len(rows), 'repeat: a name occurs two times')
    if fields('tag', 'name', 'subject', 'text'):
        need(line(spec['tag']['name']) and git(root, 'check-ref-format', 'refs/tags/' + spec['tag']['name']).returncode == 0,
             'tag: name is no tag name')
        need(line(spec['tag']['subject']) and isinstance(spec['tag']['text'], str), 'tag: subject and text are texts')
    if fields('log', 'store', 'cases', 'project'):
        need(line(spec['log']['store']) and line(spec['log']['project']), 'log: store and project are texts')
        need(isinstance(spec['log']['cases'], list) and all(line(case) for case in spec['log']['cases']), 'log: cases is no list of texts')
    if fields('plan', 'file', 'old', 'new'):
        need(all(line(spec['plan'][key]) for key in ('file', 'old', 'new')) and spec['plan']['old'] != spec['plan']['new'],
             'plan: file, old and new are one line each, and old differs from new')
    for key in ('commit', 'checkpoint'):
        found = git(root, 'rev-parse', '--verify', '--quiet', f'{spec[key]}^{{commit}}') if line(spec[key]) else None
        need(found and found.returncode == 0, f'{key}: no commit of the repository')
        if found and found.returncode == 0:
            spec[key] = found.stdout.strip()
    if errors:
        raise Wrong('; '.join(errors))
    rows = entries_of(root, spec['log']['store'])
    errors += [f'log: the project {spec["log"]["project"]!r} holds no entry of the case {case!r}' for case in spec['log']['cases']
               if rows is not None and case_entry(rows, spec['log'], case) is None]
    if errors:
        raise Wrong('; '.join(errors))
    if git(root, 'merge-base', '--is-ancestor', spec['checkpoint'], spec['commit']).returncode:
        raise Wrong('checkpoint: the commit does not follow it')
    return spec


def inside(root, name):
    path = Path(name)
    return not path.is_absolute() and '..' not in path.parts and bool(path.parts)


def logbook():
    found = importlib.util.spec_from_file_location('project_logbook', LOGBOOK)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def read_log(store):
    module = logbook()
    with module.directory(store) as fd:
        return list(module.load(fd).after(None))


def entries_of(root, store):
    """The entries of the log before the first step, or None. The step log names the cause of an unreadable log."""
    try:
        return read_log((root / store).resolve())
    except (OSError, ValueError, KeyError, TypeError):
        return None


def case_entry(rows, given, case):
    """The last entry of the case in the project that this program did not write, or None."""
    return next((row for _, row in reversed(rows) if row.get('case') == case and row.get('project') == given['project']
                 and row.get('author') != AUTHOR), None)


class Run:
    def __init__(self, root, out, spec, spec_digest):
        self.root, self.out, self.spec, self.key = root, out, spec, spec_digest

    @contextmanager
    def copy_of_commit(self):
        """A clean copy of the commit without databases. It goes when the block ends."""
        folder = Path(tempfile.mkdtemp(prefix='part-end-')).resolve()
        try:
            archive = folder / 'files.tar'
            done = git(self.root, 'archive', '-o', str(archive), self.spec['commit'], '--', '.', NO_DATABASE)
            if done.returncode:
                raise Stop('git archive: ' + done.stderr.strip())
            with tarfile.open(archive) as stream:
                stream.extractall(folder / 'copy', filter='tar')
            yield folder / 'copy', archive
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def execute(self, name, words, tests=False, failures=False):
        """Run one command in its own clean copy and keep its output. With tests, the output names a count above 0. With
        failures, the exit code 1 is no stop when the report of scripts/run_tests.py names each module that did not pass."""
        output = self.out / 'steps' / f'{name}.txt'
        output.parent.mkdir(parents=True, exist_ok=True)
        with self.copy_of_commit() as (copy, _):
            argv = [word.replace('{copy}', str(copy)).replace('{root}', str(self.root)) for word in words]
            with output.open('wb') as stream:
                try:
                    code = subprocess.run(argv, cwd=copy, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT).returncode
                except OSError as error:
                    raise Stop(f'{name}: the command does not start: {error}') from None
        record = dict(command=words, exit=code, output=str(output), output_sha256=file_digest(output))
        text = output.read_text(encoding='utf-8', errors='replace')
        if tests:
            def relative(path):
                return next((str(Path(path).relative_to(base)) for base in (copy, self.root) if Path(path).is_relative_to(base)), path)

            counts = [*COUNTS.finditer(text)][-1:]
            record['tests'] = int(counts[0][1]) if counts else sum(int(a or b) for a, b in RAN.findall(text))
            record['skipped'] = int(counts[0][2]) if counts else sum(map(int, SKIPPED.findall(text)))
            record['passed'] = [relative(path) for path, ran, skipped in MODULE_PASSED.findall(text) if int(ran) > int(skipped)]
            if failures:
                record['not_passed'] = [relative(path) for path in NOT_PASSED.findall(text, counts[0].end())] if counts else []
        if failures and code == 1 and not record['not_passed']:
            raise Stop(f'{name}: the command ended with the exit code 1 and names no module that did not pass, as '
                       f'scripts/run_tests.py does; output {output}', record)
        if code and not (failures and code == 1):
            raise Stop(f'{name}: the command ended with the exit code {code}; output {output}', record)
        if tests and not record['tests']:
            raise Stop(f'{name}: the output names no test that ran; output {output}', record)
        if tests and record['skipped'] >= record['tests']:
            raise Stop(f'{name}: each test was skipped; output {output}', record)
        return record

    def copy(self):
        with self.copy_of_commit() as (copy, archive):
            files = sum(path.is_file() for path in copy.rglob('*'))
            if not files:
                raise Stop('the commit holds no file')
            return dict(commit=self.spec['commit'], files=files, archive_sha256=file_digest(archive))

    def digests(self):
        found, different = {}, []
        for name in self.spec['paths']:
            commit, before = (git(self.root, 'rev-parse', '--verify', '--quiet', f'{self.spec[key]}:{name}').stdout.strip() or None
                              for key in ('commit', 'checkpoint'))
            path = self.root / name
            present = git(self.root, 'hash-object', '--', name).stdout.strip() if path.is_file() else None
            found[name] = commit
            if commit != present or commit is None and before is None:
                different.append(name)
        if different:
            raise Stop('the working tree differs from the commit: ' + ', '.join(different))
        return dict(files=found)

    def frozen(self):
        changed = [name for name, value in self.spec['heldout']['files'].items()
                   if not Path(name).is_file() or file_digest(name) != value]
        if changed:
            raise Stop('a frozen held-out file is absent or changed: ' + ', '.join(changed))

    def held_out(self):
        self.frozen()
        record = self.execute('held-out', self.spec['heldout']['command'])
        self.frozen()
        return dict(record, frozen_files=len(self.spec['heldout']['files']))

    def suite(self):
        return self.execute('suite', self.spec['suite']['command'], tests=True, failures=True)

    def not_passed(self):
        """The modules that did not pass in the suite."""
        return read(self.out / 'steps/suite.json')['evidence'].get('not_passed', [])

    def repeat(self):
        failed, groups = self.not_passed(), []
        for number, row in enumerate(self.spec['repeat'], 1):
            if not failed and any(FAILED in word for word in row['command']):
                groups.append(dict(name=row['name'], tests=0, passed=[], not_run='each module passed in the suite'))
                continue
            words = [text for word in row['command'] for text in
                     ([word.replace(FAILED, path) for path in failed] if FAILED in word else [word])]
            groups.append(dict(self.execute(f'repeat-{number}', words, tests=True), name=row['name']))
        record = dict(groups=groups, tests=sum(row['tests'] for row in groups))
        if not groups:
            record['repeat_reason'] = self.spec['repeat_reason']
        absent = [path for path in failed if not any(path in row['passed'] for row in groups)]
        if absent:
            raise Stop('repeat: no repeat shows a pass of: ' + ', '.join(absent), record)
        return record

    def tag(self):
        spec, name = self.spec, self.spec['tag']['name']
        proof = digest([read(self.out / 'steps' / f'{step}.json')['proof_sha256'] for step in ('held-out', 'suite', 'repeat')])
        message = '\n\n'.join(filter(None, [spec['tag']['subject'].strip(), spec['tag']['text'].strip()]))
        legacy = '\n\n'.join(filter(None, [
            spec['tag']['subject'].strip(), f'Checkpoint {spec["checkpoint"]}. Result {spec["commit"]}.',
            spec['tag']['text'].strip(), f'Digest of the proofs {proof}.']))
        intent_path = self.out / 'tag-intent.json'
        intent = dict(run=self.key, tag=name, target=spec['commit'], proof_digest=proof, message_digest=digest(message.encode()))
        if git(self.root, 'show-ref', '--verify', '--quiet', 'refs/tags/' + name).returncode:
            write(intent_path, json.dumps(intent, indent=1) + '\n')
            try:
                commit_service.create_tag(self.root, name, spec['commit'], message=message, actor=ANONYMOUS)
            except commit_service.Refused as error:
                raise Stop(str(error)) from error
        target = git(self.root, 'rev-parse', f'refs/tags/{name}^{{commit}}').stdout.strip()
        if target != spec['commit']:
            raise Stop(f'the tag {name} exists on another commit: {target}')
        body = git(self.root, 'cat-file', 'tag', 'refs/tags/' + name).stdout.partition('\n\n')[2]
        if body.strip() not in (message, legacy):
            raise Stop(f'the tag {name} exists with another text')
        object_id = git(self.root, 'rev-parse', 'refs/tags/' + name).stdout.strip()
        if body.strip() == message:
            recorded = read(intent_path)
            if recorded not in (intent, dict(intent, object=object_id)):
                raise Stop(f'the tag {name} exists with another private proof')
            write(intent_path, json.dumps(dict(intent, object=object_id), indent=1) + '\n')
        return dict(tag=name, object=object_id, commit=target, proof_digest=proof)

    def log(self):
        """Append the state fixed for each case. The entry takes the context of the last entry of the case."""
        given, entries = self.spec['log'], []
        store = (self.root / given['store']).resolve()
        try:
            rows = read_log(store)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Stop(f'the program cannot read the log {store}: {error}') from None
        absent = [case for case in given['cases'] if case_entry(rows, given, case) is None]
        if absent:
            raise Stop(f'the project {given["project"]!r} of the log holds no entry of: ' + ', '.join(absent))
        failed = self.not_passed()
        proof = ('The held-out cases, the suite and the repeated groups passed.' if not failed else
                 f'The held-out cases passed. {len(failed)} test modules did not pass in the clean copy and passed in the repeat: '
                 f'{", ".join(failed)}. The other modules of the suite passed.')
        for case in dict.fromkeys(given['cases']):
            ident = 'part-end-' + digest([self.spec['part'], self.spec['commit'], self.spec['tag']['name'], given['project'], case])[:32]
            ref = next((ref for ref, row in rows if row.get('event_id') == ident), None)
            earlier = case_entry(rows, given, case)
            if ref is None:
                context = {key: earlier[key] for key in ('scope', 'component', 'units', 'conditions') if key in earlier}
                event = dict(context, event_id=ident, kind='correction', author=AUTHOR, project=given['project'], case=case,
                             outcome='fixed', refs=dict(commit=self.spec['commit'], tag=self.spec['tag']['name']),
                             text=f'The part {self.spec["part"]} ended. Commit {self.spec["commit"]}, tag {self.spec["tag"]["name"]}. '
                                  + proof)
                done = subprocess.run([sys.executable, '-B', str(LOGBOOK), str(store), 'append'], input=json.dumps(event),
                                      capture_output=True, text=True)
                if done.returncode:
                    raise Stop(f'the log took no entry of the case {case}: {done.stderr.strip()}')
                ref = json.loads(done.stdout)['ref']
            entries.append(dict(case=case, ref=ref))
        return dict(entries=entries)

    def plan(self):
        given = self.spec['plan']
        path = self.root / given['file']
        try:
            with path.open(encoding='utf-8', newline='') as stream:
                rows = stream.read().splitlines(keepends=True)
        except (OSError, ValueError) as error:
            raise Stop(f'the program cannot read the plan: {error}') from None
        plain = [row.rstrip('\r\n') for row in rows]
        count = plain.count(given['old'])
        if not count and given['new'] in plain:
            return dict(file=given['file'], line=plain.index(given['new']) + 1)
        if count != 1:
            raise Stop(f'the line old occurs {count} times in {given["file"]}')
        place = plain.index(given['old'])
        rows[place] = given['new'] + rows[place][len(given['old']):]
        part = path.with_name(path.name + '.part')
        with part.open('w', encoding='utf-8', newline='') as stream:
            stream.write(''.join(rows))
        shutil.copymode(path, part)
        os.replace(part, path)
        return dict(file=given['file'], line=place + 1)

    def end(self):
        """Run each step without a valid proof. The proof of a step names the proof before it."""
        work = dict(zip(STEPS, (self.copy, self.digests, self.held_out, self.suite, self.repeat, self.tag, self.log, self.plan)))
        chain, complete = self.key, proofs(self.out, self.key)[1] == len(STEPS)
        for number, name in enumerate(STEPS):
            path = self.out / 'steps' / f'{name}.json'
            # The working tree and the frozen files can change between two calls, so their check runs again.
            if number < proofs(self.out, self.key)[1] and (complete or name != 'digests'):
                if name == 'held-out' and not complete:
                    self.guard(name, self.frozen, chain)
                chain = read(path)['proof_sha256']
                continue
            start = time.monotonic()
            evidence = self.guard(name, work[name], chain)
            row = dict(name=name, state='done', key=self.key, evidence=evidence, after=chain)
            chain = row['proof_sha256'] = digest(row)
            write(path, json.dumps(dict(row, seconds=round(time.monotonic() - start, 2)), indent=1) + '\n')

    def guard(self, name, step, chain):
        start = time.monotonic()
        try:
            return step()
        except Stop as stop:
            row = dict(name=name, state='stopped', key=self.key, reason=stop.args[0], evidence=stop.args[1] if len(stop.args) > 1 else None,
                       after=chain, seconds=round(time.monotonic() - start, 2))
            write(self.out / 'steps' / f'{name}.json', json.dumps(row, indent=1) + '\n')
            raise


def outputs(evidence):
    rows = [evidence, *(evidence.get('groups') or [])] if isinstance(evidence, dict) else []
    return [(row['output'], row['output_sha256']) for row in rows if 'output' in row]


def proofs(out, key):
    """The rows of the reply and the count of valid proofs from the first step on."""
    rows, chain, valid = [], key, 0
    for number, name in enumerate(STEPS):
        path = out / 'steps' / f'{name}.json'
        row = read(path) or {}
        sound = row.get('key') == key and row.get('after') == chain and valid == number
        if sound and row.get('state') == 'done':
            plain = {field: value for field, value in row.items() if field not in ('proof_sha256', 'seconds')}
            sound = digest(plain) == row.get('proof_sha256') and all(
                Path(file).is_file() and file_digest(file) == value for file, value in outputs(row['evidence']))
            if sound:
                valid, chain = valid + 1, row['proof_sha256']
        rows.append(dict(name=name, state=row['state'], proof=str(path), seconds=row['seconds'],
                         **({'reason': row['reason']} if row['state'] == 'stopped' else {})) if sound and row else
                    dict(name=name, state='not started', proof=None, seconds=None))
    return rows, valid


def reply(out, reason=None):
    given = read(out / 'run.json')
    if given is None:
        raise Wrong(f'{out}: no run of a specification')
    rows, valid = proofs(out, given['key'])
    stopped = None if valid == len(STEPS) else STEPS[valid]
    return dict(part=given['part'], commit=given['commit'], state='fixed' if stopped is None else 'not confirmed', steps=rows,
                stopped_at=stopped, reason=None if stopped is None else reason or rows[valid].get('reason') or
                f'the proof of the step {stopped} is absent')


def run(spec_path, out, root):
    if git(root, 'rev-parse', '--show-toplevel').stdout.strip() != str(root):
        raise Wrong(f'{root}: no root folder of a Git repository')
    if out.is_relative_to(root) and git(root, 'check-ignore', '-q', '--', str(out)).returncode:
        raise Wrong(f'--out {out}: Git does not ignore the folder')
    spec = specification(spec_path, root)
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'part-end.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Wrong(f'another run writes {out}') from None
        key = digest([str(root), spec])
        write(out / 'run.json', json.dumps(dict(part=spec['part'], commit=spec['commit'], key=key, specification=spec), indent=1) + '\n')
        reason = None
        try:
            Run(root, out, spec, key).end()
        except Stop as stop:
            reason = stop.args[0]
        return reply(out, reason)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    sub = commands.add_parser('run', help='run each step without a valid proof')
    sub.add_argument('spec', type=Path)
    sub.add_argument('--out', type=Path, required=True)
    sub.add_argument('--root', type=Path, default=Path.cwd(), help='repository of the part (default: the current folder)')
    commands.add_parser('status', help='show each step and its proof').add_argument('--out', type=Path, required=True)
    a = parser.parse_args(argv)
    # A stop signal ends the program through its cleanup, so no clean copy stays.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        result = reply(a.out.resolve()) if a.action == 'status' else run(a.spec, a.out.resolve(), a.root.resolve())
    except Wrong as error:
        print(json.dumps(dict(error=str(error))))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return int(result['stopped_at'] is not None)


if __name__ == '__main__':
    sys.exit(main())
