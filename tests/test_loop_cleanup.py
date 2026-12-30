"""kb/loop_cleanup.py: the five steps, each class with its proof, and each exclusion. Every file is invented and stands in a
disposable repository with its own home, configuration, cache and temporary folder."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT)]
import loop_cleanup  # noqa: E402

PROGRAM = ROOT / 'kb/loop_cleanup.py'
LOGBOOK = ROOT / 'skills/verified-improvement/logbook.py'
ENDED = '2026-01-05T10:00:00Z'
BIG = 2000


class CleanupCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root, self.out = self.base / 'work/pump', self.base / 'work/pump/tmp/loops/engine'
        self.log, self.cache = self.root / '_local/project-log', self.base / 'cache/engineering-skills'
        for name in ('home', 'temporary', 'cache'):
            (self.base / name).mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.base / 'home'), XDG_CONFIG_HOME=str(self.base / 'config'),
                        XDG_CACHE_HOME=str(self.base / 'cache'), TMPDIR=str(self.base / 'temporary'))
        for name in ('ENGINEERING_SKILLS_BINDING', 'IMPROVEMENT_LOOP_PRESERVE_HISTORY'):
            self.env.pop(name, None)
        self.write('.gitignore', 'tmp/\n_local/\n')
        self.write('src/seal.py', 'limit = 60\n')
        self.policy()
        self.git('init', '-q')
        self.commit()
        self.report()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=t', '-c', 'user.email=t@example.org', *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'state')

    def write(self, name, data='x'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def policy(self, **values):
        self.write('tools/improvement-loop/cleanup.json', json.dumps(dict(dict(
            min_age_hours=0, duplicate_min_bytes=1000, places=[
                dict(path='tmp/parts/*/old', **{'class': 'commit-copy'}), dict(path='tmp/parts/*/cache', **{'class': 'test-cache'}),
                dict(path='tmp/parts/*/logs', **{'class': 'temporary-log'})]), **values)))

    def report(self, number=1, text='# Report\n', **fields):
        folder = self.out / f'iteration-{number}'
        folder.mkdir(parents=True, exist_ok=True)
        measure = dict(name='leaks', moment='after', definition_version=1, value=3, unit='leaks', cases=9, conditions={}, better='lower')
        measure.update(fields)
        (folder / 'report.json').write_text(json.dumps(dict(statistics=dict(
            iteration=dict(area='engine', target='engine', number=number, commit=None, start=None, end=ENDED), measure=[measure],
            issue=[], change=[]))))
        if text is not None:
            (folder / 'report.md').write_text(text)
        return folder

    def cached(self, folder='kb-search', key='ab' * 12, suffix='.sqlite3', size=10):
        path = self.cache / folder / (key + suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'i' * size)
        return path

    def call(self, command, *args, code=0, env=None):
        done = subprocess.run([sys.executable, '-B', str(PROGRAM), '--root', str(self.root), command, '--out', str(self.out),
                               *map(str, args)], env=env or self.env, capture_output=True, text=True, cwd=self.base)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def listed(self, *args, **options):
        """{path: class} of the items, and {path: reason} of the files that stay."""
        reply = self.call('list', *args, **options)
        return {row['path']: row['class'] for row in reply['items']}, {row['path']: row['reason'] for row in reply['stays']}

    def stays(self, name, reason, **options):
        items, stays = self.listed(**options)
        self.assertNotIn(name, items)
        self.assertIn(reason, stays.get(name, 'absent from stays'))

    def goes(self, name, wanted, **options):
        items, stays = self.listed(**options)
        self.assertEqual(items.get(name), wanted, stays.get(name))

    def logbook(self, *args, data=None):
        self.log.parent.mkdir(exist_ok=True)
        done = subprocess.run([sys.executable, '-B', str(LOGBOOK), str(self.log), *map(str, args)], env=self.env,
                              input=json.dumps(data) if data else None, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def entry(self, text='The seal leaks.'):
        return self.logbook('append', data=dict(kind='finding', author='t', text=text))

    def digest_of(self, path):
        return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]


class ClassTest(CleanupCase):
    def test_a_commit_copy_goes_only_with_bytes_of_the_history(self):
        self.write('tmp/parts/a/old/src/seal.py', 'limit = 60\n')
        self.write('tmp/parts/a/old/src/changed.py', 'limit = 61\n')
        self.goes('tmp/parts/a/old/src/seal.py', 'commit-copy')
        self.stays('tmp/parts/a/old/src/changed.py', 'not in the Git history')

    def test_a_test_cache_and_a_log_of_the_reported_time_go(self):
        self.write('tmp/parts/a/cache/x.bin')
        old = self.write('tmp/parts/a/logs/old.log')
        self.write('tmp/parts/a/logs/new.log')
        os.utime(old, (1_000_000, 1_000_000))
        self.goes('tmp/parts/a/cache/x.bin', 'test-cache')
        self.goes('tmp/parts/a/logs/old.log', 'temporary-log')
        self.stays('tmp/parts/a/logs/new.log', 'newer than the end of the iteration')
        shutil.rmtree(self.out / 'iteration-1')
        self.stays('tmp/parts/a/logs/old.log', 'no stored report')

    def test_an_index_goes_only_without_a_database(self):
        live = self.write('data/seals.sqlite3')
        far = self.base / 'far/other.db'
        far.parent.mkdir()
        far.write_bytes(b'x')
        files = dict(gone=self.cached(), check=self.cached('kb-checks', 'cd' * 12, '.json'), live=self.cached(key=self.digest_of(live)),
                     far=self.cached('kb-vectors', self.digest_of(far), '-own.sqlite3'), large=self.cached(key='ef' * 12, size=1_000_001),
                     closed=self.cached(key='1234' * 6), other=self.cached(key='notes'))
        self.write('_local/cleanup.json', json.dumps(dict(closed=['123412'], database_roots=[str(far.parent)])))
        items, stays = self.listed()
        self.assertEqual({key: items.get(str(path)) for key, path in files.items()}, dict(
            gone='stale-index', check='stale-index', live=None, far=None, large=None, closed=None, other=None))
        for key, reason in dict(live='its database exists', far='its database exists', large='larger', closed='closed knowledge base',
                                other='no digest').items():
            self.assertIn(reason, stays[str(files[key])])
        shutil.rmtree(far.parent)
        self.stays(str(files['gone']), 'is absent')

    def test_the_policy_of_the_package_and_a_linked_cache_keep_the_index(self):
        index = self.cached()
        (self.root / 'tools/improvement-loop/cleanup.json').unlink()
        self.stays(str(index), 'no cleanup policy of its own')
        self.policy()
        self.goes(str(index), 'stale-index')
        real = self.base / 'real'
        self.cache.rename(real)
        self.cache.symlink_to(real)
        self.stays(str(index), 'symbolic link')

    def test_a_log_segment_goes_after_compaction_and_compression(self):
        self.logbook('init', '--reserve', '0')
        self.entry()
        self.logbook('close')
        self.logbook('compress', '1')
        self.stays('_local/project-log/segment-00000001.jsonl', 'unresolved')
        reply = self.call('run')
        self.assertEqual([row['class'] for row in reply['classes']], ['log-segment'])
        self.assertFalse((self.log / 'segment-00000001.jsonl').exists())
        self.assertEqual(self.logbook('original', '1:1')['text'], 'The seal leaks.')

    def test_one_file_of_equal_bytes_stays(self):
        for name in ('tmp/a/1.bin', 'tmp/b/2.bin'):
            self.write(name, b'd' * BIG)
        self.write('tmp/b/small.bin', b'd' * 10)
        os.utime(self.root / 'tmp/b/2.bin', (1_000_000, 1_000_000))
        reply = self.call('list')
        self.assertEqual([(row['path'], row['class'], row['keeps']) for row in reply['items']], [('tmp/a/1.bin', 'duplicate', 'tmp/b/2.bin')])
        self.write('_local/3.bin', b'd' * BIG)
        self.assertEqual({row['path']: row['keeps'] for row in self.call('list')['items']},
                         {'tmp/a/1.bin': '_local/3.bin', 'tmp/b/2.bin': '_local/3.bin'})

    def test_the_file_that_stays_is_no_item_of_another_class(self):
        self.write('tmp/parts/a/cache/x.bin', b'd' * BIG)
        self.write('tmp/b/2.bin', b'd' * BIG)
        items, _ = self.listed()
        self.assertEqual(items, {'tmp/parts/a/cache/x.bin': 'test-cache'})

    def test_a_repository_without_its_own_policy_keeps_its_equal_files(self):
        """The policy of the package gives no permission for the files of a user."""
        for name in ('tmp/a/1.bin', 'tmp/b/2.bin'):
            self.write(name, b'd' * BIG)
        policy = loop_cleanup.read_policy(self.root)
        for own, count in ((True, 1), (False, 0)):
            with unittest.mock.patch.object(loop_cleanup, 'read_policy', return_value=dict(policy, own=own)), \
                    unittest.mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(loop_cleanup.main(['--root', str(self.root), 'list', '--out', str(self.out)]), 0)
            reply = json.loads(printed.getvalue())
            self.assertEqual(len(reply['items']), count)
        reasons = {row['path']: row['reason'] for row in reply['stays']}
        self.assertEqual({reasons[name] for name in ('tmp/a/1.bin', 'tmp/b/2.bin')}, {loop_cleanup.NO_POLICY})

    def test_no_duplicate_of_a_link_an_open_database_or_another_repository(self):
        first = self.write('tmp/a/1.bin', b'd' * BIG)
        os.link(first, self.root / 'tmp/a/2.bin')
        self.assertEqual(self.listed()[0], {})
        for name in ('tmp/b/x.sqlite3', 'tmp/c/.git/pack', 'tmp/c/y.bin'):
            self.write(name, b'e' * BIG)
        self.write('tmp/b/x.sqlite3-wal')
        self.assertEqual(self.listed()[0], {})


    def databases(self):
        """A live database below tmp/ and an older file with equal bytes."""
        live = self.write('tmp/data/plant/live.sqlite3')
        live.unlink()
        with contextlib.closing(sqlite3.connect(live)) as db:
            db.execute('CREATE TABLE seal(size)')
            db.commit()
        copy = self.write('tmp/a/copy.sqlite3', live.read_bytes())
        os.utime(copy, (1_000_000, 1_000_000))
        return live, copy

    def test_a_database_of_a_catalog_stays_and_its_copy_goes(self):
        live, copy = self.databases()
        self.goes('tmp/data/plant/live.sqlite3', 'duplicate')
        self.write('.engineering-skills/data.json', json.dumps(dict(catalog='catalog.json')))
        self.write('catalog.json', json.dumps(dict(plant='tmp/data/plant/live.sqlite3')))
        self.stays('tmp/data/plant/live.sqlite3', 'a catalog names this database')
        self.assertEqual([row['class'] for row in self.call('run')['classes']], ['duplicate'])
        self.assertEqual((live.is_file(), copy.exists()), (True, False))

    def test_the_write_ahead_log_of_a_database_that_stays_also_stays(self):
        live = self.write('tmp/parts/a/cache/live.sqlite3')
        live.unlink()
        with contextlib.closing(sqlite3.connect(live)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE seal(size)')
            db.commit()
            parts = {end: Path(f'{live}{end}').read_bytes() for end in ('', '-wal')}
        for end, data in parts.items():         # the files that a stopped writer leaves
            self.write(f'tmp/parts/a/cache/live.sqlite3{end}', data)
            os.utime(self.write(f'tmp/a/copy.sqlite3{end}', data), (1_000_000, 1_000_000))
        self.write('.engineering-skills/data.json', json.dumps(dict(catalog='catalog.json')))
        self.write('catalog.json', json.dumps(dict(plant='tmp/parts/a/cache/live.sqlite3')))
        for name, line in dict(ps='1 0 init', lsof='p1').items():       # an invented list of processes
            (self.base / 'bin').mkdir(exist_ok=True)
            (self.base / 'bin' / name).write_text(f'#!/bin/sh\necho {line}\n')
            (self.base / 'bin' / name).chmod(0o755)
        env = dict(self.env, PATH=f'{self.base}/bin:{os.environ["PATH"]}')
        self.stays('tmp/parts/a/cache/live.sqlite3-wal', 'a file of the database beside it', env=env)
        self.call('run', env=env)
        with contextlib.closing(sqlite3.connect(live)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM seal').fetchone(), (0,))

    def test_an_unreadable_catalog_keeps_each_database_and_no_other_file(self):
        self.databases()
        for name in ('tmp/a/1.bin', 'tmp/b/2.bin'):
            self.write(name, b'd' * BIG)
        self.write('.engineering-skills/data.json', json.dumps(dict(catalog='catalog.json')))
        self.write('catalog.json', '{')
        items, stays = self.listed()
        self.assertEqual(set(items.values()), {'duplicate'})
        self.assertEqual(len(items), 1)
        for name in ('tmp/data/plant/live.sqlite3', 'tmp/a/copy.sqlite3'):
            self.assertIn('the catalog of the knowledge bases is not readable', stays[name])

    def test_an_unreadable_folder_keeps_the_index_only_where_a_database_can_stand(self):
        index = self.cached()
        other = self.base / 'temporary/service'
        for folder, kept in ((other, False), (self.root / 'data', True)):
            folder.mkdir()
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o700)
            if os.access(folder, os.R_OK):
                self.skipTest('this user reads each folder')
            if folder == other:
                # The parent folder of the repository holds the temporary folder of a test in no other case.
                self.assertFalse(other.is_relative_to(self.root.parent))
            reply = self.call('list')
            self.assertEqual(str(index) in [row['path'] for row in reply['items']], not kept)
            self.assertIn(folder.name, [Path(row['path']).name for row in reply['unread_folders']])
        self.stays(str(index), 'can hold its database and is not readable')

    def test_a_link_in_the_cache_stays(self):
        index = self.cached()
        real = self.base / 'real.sqlite3'
        index.rename(real)
        index.symlink_to(real)
        self.stays(str(index), 'a symbolic link')


class CacheFileCase(CleanupCase):
    def setUp(self):
        super().setUp()
        self.file = 'tmp/parts/a/cache/deep/x.bin'
        self.write(self.file)


class RecordTest(CacheFileCase):
    def test_each_form_of_a_name_in_a_record_keeps_the_file(self):
        self.goes(self.file, 'test-cache')
        forms = {'_local/a.md': f'See `{self.file}`.', '_local/b.json': json.dumps(dict(text=f'line\n{self.root / self.file}:12')),
                 'tmp/parts/a/RESULT.md': 'cache/deep/x.bin', '_local/c.txt': 'tmp/parts/a/cache/', 'tmp/parts/run.py': "HERE / 'a/cache/deep/x.bin'",
                 '_local/d.sh': f'cat "$ROOT/{self.file}"', '_local/e.jsonl': json.dumps(self.file).replace('/', '\\/')}
        for name, text in forms.items():
            with self.subTest(name=name):
                record = self.write(name, text)
                self.stays(self.file, loop_cleanup.NAMED)
                record.unlink()

    def test_each_name_ending_and_encoding_of_a_text_is_a_record(self):
        texts = {'use': b'#!/bin/sh\ncat %s\n', 'a.html': b'<a href="../%s">', 'a.mjs': b'read("%s")', 'a.log': b'\x1b[32m%s\x1b[0m',
                 'A.MD': b'%s', 'a.jsonl': b'"\\u001b[32m%s\\u001b[0m"', 'a.yml': b'file: %s', 'a.utf16': None}
        for name, text in texts.items():
            with self.subTest(name=name):
                record = self.write(f'_local/{name}', self.file.encode('utf-16') if text is None else text % self.file.encode())
                self.stays(self.file, loop_cleanup.NAMED)
                record.unlink()
        self.write('_local/a.bin', b'\0' + self.file.encode())
        os.mkfifo(self.root / '_local/pipe')
        self.goes(self.file, 'test-cache')

    def test_a_path_beside_another_script_or_with_capital_letters(self):
        for text in (f'\u8a3c\u62e0\u306f{self.file}\u3067\u3059\u3002', f'{self.file}\u060c \u0627', self.file.upper(), f'a\u00a0{self.file}\u00a0b'):
            for form in (text, json.dumps(text)):
                with self.subTest(form=form):
                    self.write('_local/a.md', form)
                    self.stays(self.file, loop_cleanup.NAMED)

    def test_each_form_of_a_special_sign(self):
        files = ['/w/tmp/my data/r.bin', '/w/tmp/pi\u00e8ce/r.bin', '/w/tmp/ma\u00df/r.bin', '/w/tmp/\u8a66\u9a13/r.bin']
        names = loop_cleanup.Names('/w', files, [])
        for number, texts in enumerate(((r'cat tmp/my\ data/r.bin', '(../my%20data/r.bin)', 'tmp/MY Data/r.bin'),
                                        ('tmp/PI\u00c8CE/r.bin', 'tmp/pie\u0300ce/r.bin', r'tmp/pi\u00E8ce/r.bin', 'tmp/pi%C3%A8ce/r.bin'),
                                        ('tmp/ma\u00df/r.bin', 'tmp/MA\u00df/r.bin'), ('tmp/\u8a66\u9a13/r.bin',))):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(names.of(text.encode(), '/w/tmp/n'), {files[number]})

    def test_an_unreadable_folder_keeps_the_work_files(self):
        folder = self.write('_local/notes/a.md', self.file).parent
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        if os.access(folder, os.R_OK):
            self.skipTest('this user reads each folder')
        self.stays(self.file, '_local/notes can hold a record and is not readable')
        reply = self.call('run')
        self.assertEqual((reply['removed'], (self.root / self.file).is_file()), (0, True))
        self.assertEqual([row['path'] for row in json.loads((self.root / reply['cleanup']).read_text())['unread_folders']], ['_local/notes'])

    def test_the_log_a_tag_and_a_tracked_file_name_a_file(self):
        self.git('-c', 'tag.gpgsign=false', 'tag', '-a', 'r1', '-m', f'evidence {self.file}')
        self.stays(self.file, loop_cleanup.NAMED)
        self.git('tag', '-d', 'r1')
        self.write('docs/a.md', self.file)
        self.commit()
        self.stays(self.file, loop_cleanup.NAMED)
        self.write('docs/a.md', 'nothing')
        self.goes(self.file, 'test-cache')
        self.logbook('init', '--reserve', '0')
        self.entry(f'Evidence: {self.file}')
        self.logbook('close')
        self.logbook('compress', '1')
        self.logbook('compact')
        (self.log / 'segment-00000001.jsonl').unlink()
        self.stays(self.file, loop_cleanup.NAMED)

    def test_other_text_and_a_list_of_the_cleanup_name_no_file(self):
        self.write('_local/a.md', 'tmp/parts tmp/parts/a/cache2/ x.bin.old parts/a')
        self.write('tmp/parts/a/cache/notes.md', 'deep/x.bin')
        self.write('_local/lists/b.json', json.dumps(self.file))
        self.write('tmp/loops/engine/iteration-1/report/cleanup-list.json', json.dumps(self.file))
        self.policy(not_records=['_local/lists'], places=[dict(path='tmp/parts/a/cache', **{'class': 'test-cache'})])
        self.goes(self.file, 'test-cache')

    def test_a_name_with_a_space_and_an_accent(self):
        for number, name in enumerate(('tmp/parts/a/cache/seal test.bin', 'tmp/parts/a/cache/pi\u00e8ce.bin')):
            self.write(name)
            self.goes(name, 'test-cache')
            self.write(f'_local/{number}.json', json.dumps(dict(file=name)))
            self.stays(name, loop_cleanup.NAMED)

    def test_an_unreadable_record_keeps_the_work_files(self):
        record = self.write('_local/a.md')
        record.chmod(0)
        self.addCleanup(record.chmod, 0o600)
        if os.access(record, os.R_OK):
            self.skipTest('this user reads each file')
        self.stays(self.file, 'is not readable')


class ExclusionTest(CacheFileCase):
    def test_a_running_workflow_keeps_its_place(self):
        path = self.root / self.file
        commands = dict(holder=(['tail', '-f', str(path)], self.base), folder=(['sleep', '60'], path.parent))
        for name, (command, folder) in commands.items():
            with self.subTest(name=name):
                process = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL)
                try:
                    time.sleep(0.3)
                    self.stays(self.file, 'a process uses it')
                finally:
                    process.kill()
                    process.wait()
        process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', self.file], cwd=self.root)
        try:
            self.stays(self.file, 'a process uses it')
        finally:
            process.kill()
            process.wait()
        self.goes(self.file, 'test-cache')
        os.utime(path, (1_000_000, 1_000_000))
        self.policy(min_age_hours=3)
        self.stays(self.file, 'a change in the last 3 hours')

    def test_a_held_file_with_an_accent_or_a_backslash_stays_in_the_c_locale(self):
        for name in ('tmp/parts/a/cache/cl\u00e9.bin', 'tmp/parts/a/cache/a\\x.bin'):
            path = self.write(name)
            for place in (dict(stdin=path.open('rb'), cwd=self.base), dict(stdin=subprocess.DEVNULL, cwd=self.base, args=[str(path)])):
                with self.subTest(name=name, place=place):
                    process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', *place.pop('args', [])], **place)
                    try:
                        time.sleep(0.3)
                        self.stays(name, 'a process uses it', env=dict(self.env, LC_ALL='C', LANG='C'))
                    finally:
                        process.kill()
                        process.wait()
                        if hasattr(place['stdin'], 'close'):
                            place['stdin'].close()

    def test_without_lsof_only_iteration_files_go(self):
        programs = self.base / 'programs'
        programs.mkdir()
        for name in ('git', 'ps'):
            (programs / name).symlink_to(shutil.which(name))
        self.stays(self.file, 'no program can show the processes', env=dict(self.env, PATH=str(programs)))

    def test_a_program_that_does_not_start_shows_no_process(self):
        programs = self.base / 'programs'
        programs.mkdir()
        # The path holds no other ps, because a start that fails goes on to the next folder of the path.
        for name, first in (('git', '/bin/sh'), ('ps', '/an/absent/program'), ('lsof', '/an/absent/program')):
            (programs / name).write_text(f'#!{first}\nexec "{shutil.which(name)}" "$@"\n')
            (programs / name).chmod(0o755)
        self.stays(self.file, 'no program can show the processes', env=dict(self.env, PATH=str(programs)))

    def test_never_and_links(self):
        self.write('_local/cleanup.json', json.dumps(dict(never=['tmp/parts/a'])))
        self.stays(self.file, 'the policy keeps this path')
        (self.root / '_local/cleanup.json').unlink()
        (self.root / 'tmp/link').symlink_to(self.root / self.file)
        self.stays(self.file, 'the target of a symbolic link')
        (self.root / 'tmp/link').unlink()
        (self.root / 'tmp/parts/a/cache/link').symlink_to(self.base / 'home')
        self.stays('tmp/parts/a/cache/link', 'a symbolic link')
        (self.root / 'tmp/parts/b').symlink_to(self.root / 'tmp/parts/a')
        self.assertFalse([name for name in self.listed()[0] if name.startswith('tmp/parts/b')])

    def test_a_wrong_policy_gives_the_exit_code_2(self):
        for values in (dict(places=[dict(path='_local/x', **{'class': 'test-cache'})]), dict(places=[dict(path='tmp/../x', **{'class': 'test-cache'})]),
                       dict(places=[dict(path='tmp/x', **{'class': 'all'})]), dict(other=1), dict(min_age_hours=-1), dict(never='tmp')):
            with self.subTest(values=values):
                self.policy(**values)
                self.call('run', code=2)
                self.assertTrue((self.root / self.file).is_file())
        self.policy()
        self.write('_local/cleanup.json', json.dumps(dict(places=[])))
        self.call('list', code=2)


class StepTest(CleanupCase):
    def setUp(self):
        super().setUp()
        self.raw = self.write('tmp/parts/a/cache/x.bin', 'raw')

    def stopped(self, step, **options):
        reply = self.call('run', code=1, **options)
        self.assertEqual((reply['status'], reply['stopped_at'], reply['removed']), ('stopped', step, 0))
        self.assertTrue(reply['reason'])
        self.assertTrue(self.raw.is_file())
        return reply

    def test_the_proof_of_each_step_and_the_record_of_the_removal(self):
        reply = self.call('run')
        self.assertEqual([(row['step'], row['state']) for row in reply['steps']], [
            ('compact', 'not applicable'), ('measures', 'done'), ('report', 'done'), ('list', 'done'), ('remove', 'done')])
        self.assertEqual((reply['removed'], reply['bytes'], self.raw.parent.exists()), (1, 3, False))
        cleanup = json.loads((self.root / reply['cleanup']).read_text())
        self.assertEqual([(row['path'], row['bytes'], row['class']) for row in cleanup['removed']], [('tmp/parts/a/cache/x.bin', 3, 'test-cache')])
        self.assertTrue(cleanup['removed'][0]['reason'])
        again = self.call('run')
        self.assertEqual(again['removed'], 0)
        self.assertEqual(json.loads((self.root / reply['cleanup']).read_text())['bytes'], 3)

    def test_list_changes_no_file(self):
        def state():
            return {str(path): path.lstat().st_mtime_ns for path in self.root.rglob('*')}
        before = state()
        self.call('list')
        self.assertEqual(state(), before)

    def test_a_stop_at_compact(self):
        self.logbook('init', '--reserve', '0')
        self.entry()
        self.logbook('close')
        segment = self.log / 'segment-00000001.jsonl'
        segment.write_bytes(segment.read_bytes().replace(b'leaks', b'holds'))
        self.stopped('compact')

    def test_a_stop_at_measures(self):
        self.report(value='3')
        self.assertIn('leaks', self.stopped('measures')['reason'])
        (self.out / 'iteration-1/report.json').unlink()
        self.stopped('measures')

    def test_a_wrong_report_stops_the_cleanup_with_its_reason(self):
        self.report(value=2 ** 70)
        self.assertIn('64 bits', self.stopped('measures')['reason'])
        (self.out / 'iteration-1/report.json').write_text(json.dumps(dict(identity=dict(iteration=1), findings=dict(reopened=['x']))))
        self.assertIn('wrong type', self.stopped('measures')['reason'])

    def test_run_repeats_the_cleanup_of_the_last_iteration_with_a_report(self):
        (self.out / 'iteration-2/start').mkdir(parents=True)
        reply = self.call('run')
        self.assertEqual((reply['status'], reply['removed'], Path(reply['cleanup']).parts[-3]), ('done', 1, 'iteration-1'))

    def test_a_stop_at_the_report(self):
        (self.out / 'iteration-1/report.md').unlink()
        self.stopped('report')
        self.report(text='')
        self.stopped('report')

    def test_a_stop_at_the_list(self):
        (self.out / 'iteration-1/report/cleanup-list.json.part').mkdir(parents=True)
        self.stopped('list')

    def test_a_report_that_changes_after_its_proof_stops_the_removal(self):
        select = loop_cleanup.Selection.select

        def changed(selection):
            self.report(text='# Another report\n')
            return select(selection)

        with unittest.mock.patch.object(loop_cleanup.Selection, 'select', changed), unittest.mock.patch.dict(os.environ, self.env, clear=True):
            reply = loop_cleanup.end_iteration(self.root, self.out, 1)
        self.assertEqual((reply['stopped_at'], self.raw.is_file()), ('remove', True))

    def test_a_stop_between_the_list_and_the_removal_loses_no_size(self):
        other = self.write('tmp/parts/a/cache/y.bin', 'other')
        unlink = os.unlink

        def once(path, *args, **options):
            unlink(path, *args, **options)
            if str(path).endswith('x.bin'):
                raise KeyboardInterrupt

        with unittest.mock.patch.object(loop_cleanup.os, 'unlink', once), unittest.mock.patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(KeyboardInterrupt):
                loop_cleanup.end_iteration(self.root, self.out, 1)
        self.assertTrue(other.is_file())
        reply = self.call('run')
        cleanup = json.loads((self.root / reply['cleanup']).read_text())
        self.assertEqual(sorted((row['path'], row['bytes']) for row in cleanup['removed']),
                         [('tmp/parts/a/cache/x.bin', 3), ('tmp/parts/a/cache/y.bin', 5)])

    def test_a_file_that_changes_after_the_list_stays_and_the_others_go(self):
        other = self.write('tmp/parts/a/cache/y.bin', 'other')
        remove = loop_cleanup.remove_listed

        def changed(*args):
            self.raw.write_text('new content')
            return remove(*args)

        with unittest.mock.patch.object(loop_cleanup, 'remove_listed', changed), unittest.mock.patch.dict(os.environ, self.env, clear=True):
            reply = loop_cleanup.end_iteration(self.root, self.out, 1)
        self.assertEqual((reply['status'], reply['removed'], self.raw.is_file(), other.exists()), ('done', 1, True, False))

    def test_a_second_run_at_the_same_time_stops(self):
        with loop_cleanup.only_run(self.root):
            self.assertIn('another cleanup', self.stopped(None)['reason'])

    def test_the_setting_that_keeps_the_history_removes_nothing(self):
        reply = self.call('run', env=dict(self.env, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1'))
        self.assertEqual((reply['status'], reply['removed'], self.raw.is_file()), ('done', 0, True))

    def test_an_iteration_keeps_its_last_three_folders_and_names_in_its_own_folder_keep_nothing(self):
        for number in range(1, 5):
            self.report(number)
            self.write(f'tmp/loops/engine/iteration-{number}/trials/run.txt', 'trial')
        self.write('tmp/loops/engine/state.json', 'tmp/loops/engine/iteration-1/trials/run.txt')
        self.write('_local/plan.md', 'The loop stands in tmp/loops/engine/iteration-1/.')
        reply = self.call('run')
        self.assertEqual({row['class']: row['files'] for row in reply['classes']}, {'iteration-file': 1, 'test-cache': 1})
        self.assertEqual([(self.out / f'iteration-{number}/trials').exists() for number in range(1, 5)], [False, True, True, True])
        self.assertTrue((self.out / 'iteration-1/report.md').is_file())


if __name__ == '__main__':
    unittest.main()
