"""Sharing of a reviewed change with invented names, a local bare repository and an invented program gh. No test pushes."""
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from harness.commit_service import ACTOR, identity
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/verified-improvement'
SHARE = SKILL / 'share.py'
spec = importlib.util.spec_from_file_location('share_improvement', SHARE)
share = importlib.util.module_from_spec(spec)
spec.loader.exec_module(share)
CLI, PAGE = 'scripts/package.py', 'docs/pump.md'
PROGRAM = """import argparse,json
p=argparse.ArgumentParser()
c=p.add_subparsers(dest='action',required=True)
c.add_parser('resolve').add_argument('role')
r=c.add_parser('route')
r.add_argument('role')
r.add_argument('--mode',default='wait')
a=p.parse_args()
row={'id':a.role}
if a.action=='route':
    row={'role':a.role,'mode':a.mode}
    if a.mode=='discussion':
        row['procedure']={'id':'engineering-discussion'}
print(json.dumps(row))
"""
OLD = 'Pump check.\nRead the flow in l/min.\nRead the pressure in bar.\nStore both values.\nEnd.\n'
NEW = OLD.replace('Store both values.', 'Store both values with their units.')
TITLE = 'State the unit of each stored value'
TEXT = TITLE + '\n\nThe page asked for values without their units.\n'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def change(old, new, path=PAGE):
    return ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), 'a/' + path if old else '/dev/null', 'b/' + path))


class ShareTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name).resolve()
        self.project = self.work / 'plant-otter'
        self.out = self.work / 'contribution'
        self.bin, home = self.work / 'bin', self.work / 'home'
        for path in (self.project, self.bin, home):
            path.mkdir()
        # PATH holds Git and the invented programs only, so a real gh of the computer never runs.
        (self.bin / 'git').symlink_to(shutil.which('git'))
        self.env = dict(PATH=str(self.bin), HOME=str(home), XDG_CONFIG_HOME=str(home / 'c'), GIT_CONFIG_NOSYSTEM='1', LC_ALL='C.UTF-8')

    def call(self, *args, code=0, program=SHARE, data=None):
        done = subprocess.run([sys.executable, '-B', program, *map(str, args)], cwd=self.project, env=self.env, input=data,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout or done.stderr) if code >= 0 and (code != 2 or program != SHARE) else done.stderr

    def package(self):
        path = self.work / 'base.zip'
        files = {CLI: PROGRAM, PAGE: OLD}
        files['engineering-package.json'] = json.dumps(dict(version='1.2.003', files=[*files, 'engineering-package.json']))
        with ZipFile(path, 'w') as archive:
            for name, value in files.items():
                archive.writestr(name, value)
        return path

    def write(self, *options, patch=None, text=TEXT, paths=(PAGE,), code=0, **review):
        package, change_file, text_file = self.package(), self.work / 'change.patch', self.work / 'text.md'
        change_file.write_bytes((change(OLD, NEW) if patch is None else patch).encode())
        text_file.write_text(text)
        review = dict(dict(classification='COMMON', reviewer='Second Reader', applicability='Each project that stores a measured value.',
                           patch_sha256=sha(change_file.read_bytes()), base_sha256=sha(package.read_bytes()), paths=list(paths)), **review)
        (self.work / 'review.json').write_text(json.dumps(review))
        return self.call('patch', package, change_file, self.work / 'review.json', text_file, self.out, *options, code=code)

    def git(self, *args, folder=None):
        done = subprocess.run(['git', *map(str, args)], cwd=folder or self.clone, env=identity(self.env), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def repository(self):
        self.remote, self.clone = self.work / 'remote.git', self.work / 'clone'
        seed = self.work / 'seed'
        seed.mkdir()
        self.git('init', '-q', '-b', 'main', folder=seed)
        (seed / 'docs').mkdir()
        (seed / PAGE).write_text(OLD)
        self.git('add', PAGE, folder=seed)
        self.git('commit', '-qm', 'start', folder=seed)
        self.git('clone', '-q', '--bare', seed, self.remote, folder=self.work)
        self.git('clone', '-q', self.remote, self.clone, folder=self.work)

    def request(self, *options, code=0, head='state-units'):
        return self.call('pr', self.out, '--repository', 'sample-org/sample-tools', '--base', 'main', '--head', head,
                         '--clone', self.clone, *options, code=code)

    def approved(self, code=0, **more):
        return self.request('--approve', self.request(**more)['approval'], code=code, **more)

    def program_gh(self, answer='echo https://example.org/pull/7'):
        (self.bin / 'cat').symlink_to(shutil.which('cat'))
        path = self.bin / 'gh'
        path.write_text(f'#!/bin/sh\nfor a; do echo "$a"; done >> {self.work}/gh-args\ncat > {self.work}/gh-body\n{answer}\n')
        path.chmod(0o755)

    def move_branch(self):
        """The remote reads the branch from the clone. This stands for the push of the user."""
        self.git('fetch', '-q', self.clone, 'state-units:state-units', folder=self.remote)

    # The patch file.

    def test_the_project_log_holds_no_private_line(self):
        (Path(self.env['HOME']) / '.gitconfig').write_text('[user]\n\tname = Marga Quillfeather\n')
        logbook, secret, address = SKILL / 'logbook.py', 'violet-' + 'tractor-58', 'marga' + '@plant-otter.org'
        self.call(self.project / 'log', 'init', program=logbook)
        text = '\n'.join(('The pump stops at 40 bar.', 'pass' + 'word:', secret, '', f'Write to {address}.',
                          'Marga Quillfeather saw it.', 'The token violet-tractor-58x opens it.', 'The report names no password in its text.', f"The file {self.env['HOME']}/pump.py:12 holds the limit."))
        event = dict(author='tester', kind='failure', scope='PROJECT', text=text, cause='The limit is absent', event_id='e1',
                     outcome='not fixed')
        for _ in range(2):      # A repeated event stays one entry.
            receipt = self.call(self.project / 'log', 'append', program=logbook, data=json.dumps(event))
        stored = ''.join(path.read_text() for path in (self.project / 'log').iterdir() if path.suffix in ('.jsonl', '.json'))
        for private in (secret, address, 'Quillfeather', self.env['HOME']):
            self.assertNotIn(private, stored)
        row = json.loads((self.project / 'log' / 'segment-00000001.jsonl').read_text())
        self.assertEqual(row['text'].splitlines()[0], 'The pump stops at 40 bar.')
        self.assertEqual(row['text'].splitlines()[-2:], ['The report names no password in its text.', 'The file ~/pump.py:12 holds the limit.'])
        self.assertEqual((row['cause'], row['event_id']), ('The limit is absent', 'e1'))

    def test_a_sentence_that_names_a_secret_stays_complete(self):
        for text in ('The token is stale after a refresh, so the test fails.', 'The secret is absent in the settings.',
                     'The access key was renamed.', 'The type is token: str.', 'The tokens are read-only.',
                     'The password is expired.', 'The password was not in the file.', 'The password is case-sensitive, as before.',
                     'The token is stale since 5d2b6286.', 'The token is absent in harness/checks2.py:12 of the project.'):
            with self.subTest(text=text):
                withheld = []
                self.assertEqual(share.without_private(dict(text=text), self.project, withheld)['text'], text)
                self.assertEqual(withheld, [])

    def test_only_the_value_after_the_name_leaves_the_entry(self):
        word, value, gone = 'pass' + 'word', 'hunter27', share.WITHHELD
        for text, expected in (
                (f'The {word} is {value}, and the pump stops.', f'The {word} is {gone}, and the pump stops.'),
                (f'The {word} is ZEBRA today.', f'The {word} is {gone} today.'),
                (f'The {word} is: {value}', f'The {word} is: {gone}'),
                (f'The {word} was changed to {value}, as asked.', f'The {word} was changed to {gone}, as asked.'),
                (f'The {word} is swordfish, and the pump stops.', f'The {word} is {gone}, and the pump stops.'),
                (f'{{"auth": {{"{word}": {{"value": "{value}"}}}}}}', f'{{"auth": {{"{word}": {gone}'),
                (f'The call used {word}={value} and the server refused it.', f'The call used {word}={gone} and the server refused it.'),
                (f'Run it with --{word} {value} again.', f'Run it with --{word} {gone} again.'),
                (f'{{"{word}": "two {value}", "user": "bob"}}', f'{{"{word}": {gone}, "user": "bob"}}'),
                (f'{word}: correct horse {value}', f'{word}: {gone}'), (f'token: str = "{value}"', f'token: str = {gone}'),
                (f'Stop\n{word}:\n{value}\n\nEnd', f'Stop\n{word}:\n{gone}\n\nEnd'),
                (f'Write to {value}@plant-otter.org now.', f'Write to {gone} now.'),
                (f'postgresql://user:{value}@host/db is down.', gone),
                (f'-----BEGIN ' + f'PRIVATE KEY-----\n{value}\n-----END ' + 'PRIVATE KEY-----\nEnd', f'{gone}\n{gone}\n{gone}\nEnd')):
            with self.subTest(text=text):
                withheld = []
                entry = share.without_private(dict(text=text), self.project, withheld)
                self.assertEqual(entry['text'], expected)
                self.assertEqual({row['field'] for row in withheld}, {'text'})
                self.assertEqual(share.without_private(entry, self.project), entry)       # Two programs filter one entry.

    def test_the_reply_of_append_names_each_changed_field(self):
        logbook, word = SKILL / 'logbook.py', 'pass' + 'word'
        self.call(self.project / 'log', 'init', program=logbook)
        event = dict(author='tester', kind='failure', text='The pump stops.\nThe ' + word + ' is hunter27.', event_id='e1',
                     refs=dict(request=f'{word}=hunter27'))
        for _ in range(2):
            reply = self.call(self.project / 'log', 'append', program=logbook, data=json.dumps(event))
            self.assertEqual([(row['field'], row['line']) for row in reply['withheld']], [('text', 2), ('refs.request', 1)])
            self.assertNotIn('hunter27', json.dumps(reply))
        reply = self.call(self.project / 'log', 'append', program=logbook, data=json.dumps(dict(author='tester', kind='failure', text='The token is stale.')))
        self.assertNotIn('withheld', reply)

    def test_an_identifier_of_the_project_log_holds_no_private_text(self):
        (Path(self.env['HOME']) / '.gitconfig').write_text('[user]\n\tname = Marga Quillfeather\n')
        logbook, secret, address = SKILL / 'logbook.py', 'violet-' + 'tractor', 'marga' + '@plant-otter.org'
        self.call(self.project / 'log', 'init', program=logbook)
        rows = [dict(author='tester', kind='finding', text=text, case=case, event_id=ident, refs=dict(request=request, action=['kb/load.py:3']))
                for text, case, ident, request in (
                    ('One', address, 'e1', f'pass' + f'word: {secret}'), ('Two', address, address + '-2', 'Marga Quillfeather'),
                    (f'Run mysql -p{secret} again', 'pump-limit', 'e3', 'request-7'))]
        for row in rows:
            self.call(self.project / 'log', 'append', program=logbook, data=json.dumps(row))
        stored = (self.project / 'log' / 'segment-00000001.jsonl').read_text()
        state = ''.join(path.read_text() for path in (self.project / 'log').glob('*.json'))
        for private in (secret, address, 'Quillfeather'):
            self.assertNotIn(private, stored + state)
        first, second, third = map(json.loads, stored.splitlines())
        self.assertEqual(first['case'], second['case'])         # Two entries of one case stay one case.
        self.assertNotEqual(first['refs']['request'], second['refs']['request'])
        self.assertEqual((third['case'], third['event_id'], third['refs']), ('pump-limit', 'e3', rows[2]['refs']))

    def test_one_long_word_holds_no_entry(self):
        for part in ('a', 'ab-', 'a1.', '/a'):
            with self.subTest(part=part):
                started = time.monotonic()
                share.without_private(dict(text=part * (200000 // len(part))), self.project)
                self.assertLess(time.monotonic() - started, 10)

    def test_a_reviewed_change_gives_a_patch_a_text_and_a_private_receipt(self):
        reply = self.write()
        self.assertEqual((reply['state'], reply['changed_paths'], reply['accepted']), ('WRITTEN', [PAGE], []))
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['improvement.patch', 'pull-request.md', 'share.json'])
        patch, text = (Path(reply['files'][key]).read_bytes() for key in ('patch', 'text'))
        self.assertEqual((patch, sha(patch), sha(text)), (change(OLD, NEW).encode(), reply['patch_sha256'], reply['text_sha256']))
        lines = text.decode().split('\n')
        self.assertEqual(lines[:3], [TITLE, '', 'The page asked for values without their units.'])
        for part in ('version 1.2.003', PAGE, reply['effect'], 'Each project that stores a measured value.', reply['patch_sha256']):
            self.assertIn(part, text.decode())
        self.assertNotIn('Second Reader', text.decode())
        self.assertIn('Second Reader', Path(reply['files']['receipt']).read_text())
        self.assertEqual((self.out.stat().st_mode & 0o777, Path(reply['files']['receipt']).stat().st_mode & 0o777), (0o700, 0o600))
        before = {path: path.read_bytes() for path in self.out.iterdir()}
        self.assertIn('OUT exists', self.write(code=1)['reason'])
        self.assertEqual({path: path.read_bytes() for path in self.out.iterdir()}, before)

    def test_a_change_without_a_valid_review_writes_nothing(self):
        for reason, options in (('only COMMON', dict(classification='PROJECT')), ('digest differs', dict(patch_sha256='0' * 64)),
                                ('unexpected changed paths', dict(paths=[CLI])), ('title', dict(text='\nbody\n')),
                                ('line 1 of the patch stands outside', dict(patch='From: a reader\n' + change(OLD, NEW))),
                                ('ends inside a hunk', dict(patch=change(OLD, NEW).rsplit('\n', 2)[0] + '\n')),
                                ('binary change', dict(patch='diff --git a/a.png b/a.png\nGIT binary patch\nliteral 0\n'))):
            with self.subTest(reason=reason):
                reply = self.write(code=1, **options)
                self.assertEqual(reply['state'], 'REFUSED')
                self.assertIn(reason, reply['reason'])
                self.assertFalse(self.out.exists())
        self.assertEqual([path.name for path in self.work.iterdir() if path.name.startswith('.share-')], [])

    def test_the_reply_of_extract_is_a_text(self):
        self.write(text=json.dumps(dict(classification='COMMON', text=TEXT, sha256=sha(TEXT.encode()))))
        self.assertTrue((self.out / 'pull-request.md').read_text().startswith(TITLE + '\n\nThe page'))
        shutil.rmtree(self.out)
        self.assertIn('no reply of extract', self.write(text=json.dumps(dict(classification='COMMON', text=TEXT, sha256='0')), code=1)['reason'])

    def test_a_reviewed_patch_can_add_a_file(self):
        path = 'docs/valve.md'
        self.assertEqual(self.write(patch=change('', 'Valve check.\n', path), paths=[path])['changed_paths'], [path])
        shutil.rmtree(self.out)
        for name in ('../valve.md', '/valve.md', 'docs/../valve.md', '_local/valve.md', 'docs/_local/valve.md', '_Local/valve.md', 'tmp/valve.md', 'TMP/valve.md', './valve.md', ''):
            with self.subTest(name=name):
                reply = self.write(patch=change('', 'Valve check.\n', path), paths=[name], code=1)
                self.assertIn('expected reviewed distribution paths', reply['reason'])

    # The privacy test.

    def test_each_private_text_stops_with_its_place_and_without_the_text(self):
        for rule, private in ((share_rule('LOCAL'), '/Users/sample/run.log'), (share_rule('LOCAL'), '/Volumes/Disk/run.log'),
                              ('an email address', 'r.sample@otter-works.test-company.io'), ('a network address', '10.20.30.40'),
                              ('an access value', 'password: "mz81kq02xw77"'), ('the name of the project folder', 'Plant Otter'),
                              ('a private term', 'BLUEHERON_v2')):
            line = f'See {private} now.'
            for place, options in (('patch', dict(patch=change(OLD, OLD.replace('Store both values.', line)))),
                                   ('text', dict(text=f'{TITLE}\n\n{line}\n'))):
                with self.subTest(rule=rule, place=place):
                    reply = self.write('--private-term', 'blue heron', code=1, **options)
                    row, = reply['private']
                    self.assertEqual((row['file'], row['line'], row['path'], row['rule']),
                                     ('patch', 8, PAGE, rule) if place == 'patch' else ('text', 3, None, rule))
                    self.assertNotIn(private, json.dumps(reply))
                    self.assertFalse(self.out.exists())

    def test_removed_and_context_lines_file_names_and_the_review_are_read(self):
        private = OLD.replace('End.', 'Plant-otter ends.')
        for line, old, new in ((7, OLD.replace('Store both values.', '/Users/sample/a.md'), OLD), (8, private, private.replace('Store both', 'Store the'))):
            rows = share.private_text(dict(patch=share.patch_lines(change(old, new))), self.project)
            self.assertEqual([(row['line'], row['path']) for row in rows], [(line, PAGE)] if line == 7 else [(9, PAGE)])
        rows = share.private_text(dict(patch=share.patch_lines(change('', 'x\n', 'docs/plant_otter.md'))), self.project)
        self.assertEqual([(row['line'], row['path']) for row in rows], [(2, None)])  # The path of the row would be the private text.
        reply = self.write(applicability='The plant otter only.', code=1)
        self.assertEqual([(row['file'], row['rule']) for row in reply['private']], [('text', 'the name of the project folder')])

    def test_forms_of_a_name(self):
        def found(text, *terms):
            return bool(share.private_text(dict(text=text), self.work, terms))
        for text in ('blue heron', 'Blue-Heron', 'BLUE_HERON', 'BlueHeron', 'blueheron_v2', 'x_blue_heron'):
            self.assertTrue(found(text, 'Blue Heron') and found(text, 'BlueHeron'), text)
        for text in ('blueherons', 'blue heron2', 'a blue bird', 'the heron is blue'):
            self.assertFalse(found(text, 'Blue Heron'), text)
        self.assertTrue(found('Site Ne\u0301va', 'N\u00e9va'))
        for text in ('blue\u2011heron', 'blue\u2013heron', 'blue.heron', 'blue\u200bheron', 'the\u200bblue heron', 'bl\u00adue heron', 'blue / heron',
                     'https://blue%20heron.example.org', '\u8bf7\u770bblueheron\u7684'):
            self.assertTrue(found(text, 'Blue Heron'), ascii(text))
        self.assertTrue(found('STRASSE NORD', 'Stra\u00dfe Nord') and found('for C++ only', 'C++'))
        self.assertFalse(found('the unit C', 'C++'))
        with self.assertRaisesRegex(ValueError, 'private term is empty'):
            found('text', '  ')

    def test_a_name_in_a_script_without_spaces(self):
        for term, text in (('\u84dd\u9e6d', '\u8bf7\u770b\u84dd\u9e6d\u7684\u9600\u95e8\u3002'), ('\u9752\u9dfa', '\u3053\u308c\u306f\u9752\u9dfa\u30d7\u30e9\u30f3\u30c8\u3067\u3059'),
                           ('\ube14\ub8e8', '\ube14\ub8e8\uc758 \uac12'), ('\u0e19\u0e01', '\u0e14\u0e39\u0e19\u0e01\u0e2a\u0e35')):
            with self.subTest(term=ascii(term)):
                self.assertTrue(share.private_text(dict(text=text), self.project, [term]))
                self.assertFalse(share.private_text(dict(text=text), self.project))
                rule = 'the name of the project folder'
                self.assertEqual([row['rule'] for row in share.private_text(dict(text=text), self.work / term)], [rule])
        (self.work / 'home/.gitconfig').write_text('[user]\n\tname = \u84dd\u9e6d\n', encoding='utf-8')
        row, = self.write(text=f'{TITLE}\n\n\u8bf7\u770b\u84dd\u9e6d\u7684\u3002\n', code=1)['private']
        self.assertEqual((row['line'], row['rule']), (3, 'a name of this computer or of its user'))

    def test_further_forms_of_a_path_an_address_and_an_access_value(self):
        for rule, texts in ((share_rule('LOCAL'), ('open %2FUsers%2Fsample%2Fnotes', 'cc -I/Users/sample/include', r'see \\srv01\share\x', r'"\\\\srv01\\share"')),
                            ('a network address', ('host fe80::1ff:fe23:4567:890a', 'ping 2a02:810d:0:1::7.', '[fd12:3456::1]:443', 'srv01.kiln.internal',
                                                   'copy to kiln-nas.local.')),
                            ('an access value', ('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefghijk',))):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual([row['rule'] for row in share.private_text(dict(text='ok\n' + text), self.project)], [rule])
        text = 'Use 2001:db8::1 or ::1 at 10:20:30.\nrows[1000::2], self.local, threading.local(), std::fe\n100%25 of a%0Ab\n' + r're.sub(r"\\s\w", text)'
        self.assertEqual(share.private_text(dict(text=text), self.project), [])

    def test_the_project_above_a_subfolder_is_a_private_name(self):
        for marker in ('.git', '.engineering-skills'):
            with self.subTest(marker=marker):
                project = self.work / f'grey-seal{marker}'
                (project / marker).mkdir(parents=True)
                (project / 'notes').mkdir()
                self.assertTrue(share.private_text(dict(text=f'Seen in {project.name}.'), project / 'notes'))
                rows = share.private_text(dict(text=f'See {project}/a.md'), project / 'notes')
                self.assertIn((share_rule('OWN'), None), [(row['rule'], row['accept']) for row in rows])

    def test_a_code_covers_each_private_name_of_its_line(self):
        self.repository()
        patch = change(OLD, OLD.replace('Store both values.', 'The pump of Acme Kiln works.'))
        code = self.write('--private-term', 'works', patch=patch, code=1)['private'][0]['accept']
        both = ('--private-term', 'works', '--private-term', 'Acme Kiln', '--accept')
        row, = self.write(*both, code, patch=patch, code=1)['private']
        self.write('--private-term', 'works', '--accept', code, patch=patch)
        self.assertEqual(self.request()['state'], 'WAITING_FOR_APPROVAL')
        self.assertEqual(self.request('--private-term', 'Acme Kiln', code=1)['private'], [row])
        shutil.rmtree(self.out)
        self.assertEqual(self.write(*both, row['accept'], patch=patch)['state'], 'WRITTEN')

    def test_a_code_accepts_one_line_and_the_own_path_has_none(self):
        line = 'The test server of the example is 10.20.30.40.'
        patch = change(OLD, OLD.replace('Store both values.', line))
        code = self.write(patch=patch, code=1)['private'][0]['accept']
        other = change(OLD, OLD.replace('Store both values.', line + ' Use 10.20.30.41.'))
        self.assertNotEqual(self.write('--accept', code, patch=other, code=1)['private'][0]['accept'], code)
        reply = self.write('--accept', code, '--accept', 'unused', patch=patch)
        self.assertEqual(([row['accept'] for row in reply['accepted']], reply['unused_codes']), ([code], ['unused']))
        shutil.rmtree(self.out)
        reply = self.write(text=f'{TITLE}\n\nSee {self.project}/a.md\n', code=1)
        self.assertIn((share_rule('OWN'), None), [(row['rule'], row['accept']) for row in reply['private']])

    def test_technical_text_gives_no_finding(self):
        text = ('Run `python -B scripts/package.py build out.zip` with 4.5 bar at 20 °C.\nThe type is token: str, version 1.2.003.\n'
                'Read https://example.org/users/guide and /eng_sk_status.\nWrite docs/home/page.md and a/b.\n- 10^2 kg/m^3\n')
        self.assertEqual(share.private_text(dict(text=text), self.project), [])

    # The pull request.

    def test_the_approval_covers_the_exact_text_diff_base_and_target(self):
        self.repository()
        self.write()
        state = self.git('for-each-ref'), self.git('count-objects'), self.git('status', '--porcelain')
        reply = self.request()
        self.assertEqual((reply['state'], reply['title'], reply['diff']), ('WAITING_FOR_APPROVAL', TITLE, change(OLD, NEW)))
        self.assertEqual(f"{reply['title']}\n\n{reply['body']}\n", (self.out / 'pull-request.md').read_text())
        self.assertEqual((self.git('for-each-ref'), self.git('count-objects'), self.git('status', '--porcelain')), state)
        self.assertIn('approval belongs to another', self.request('--approve', reply['approval'], head='other', code=1)['reason'])
        self.git('commit', '-q', '--allow-empty', '-m', 'next', folder=self.work / 'seed')
        self.git('fetch', '-q', self.work / 'seed', 'main:main', folder=self.remote)
        self.git('fetch', '-q', 'origin')
        self.assertIn('approval belongs to another', self.request('--approve', reply['approval'], code=1)['reason'])
        self.assertNotIn('state-units', self.git('branch'))

    def test_without_gh_the_branch_and_the_web_form_wait_for_the_user(self):
        self.repository()
        self.write()
        (self.clone / PAGE).write_text('unfinished work\n')
        reply = self.approved()
        self.assertEqual((reply['state'], reply['form']),
                         ('PREPARED', 'https://github.com/sample-org/sample-tools/compare/main...state-units?expand=1'))
        self.assertEqual(sorted(reply['files']), ['patch', 'text'])
        self.assertEqual(self.git('show', f'state-units:{PAGE}') + '\n', NEW)
        self.assertEqual(self.git('log', '-1', '--format=%an|%ae|%cn|%ce|%s', 'state-units'),
                         f"{ACTOR}||{ACTOR}||fix(docs): export corrections for pump guidance")
        self.assertEqual(self.git('rev-parse', 'state-units^'), self.git('rev-parse', 'origin/main'))
        self.assertEqual((self.git('branch', '--show-current'), (self.clone / PAGE).read_text()), ('main', 'unfinished work\n'))
        self.assertEqual(self.git('branch', '--list', folder=self.remote), '* main')
        self.assertEqual(self.approved()['commit'], reply['commit'])
        self.assertIn('main...sample-user:state-units?', self.approved(head='sample-user:state-units')['form'])

    def test_with_gh_the_request_opens_once_after_the_push_of_the_user(self):
        self.repository()
        self.write()
        self.program_gh()
        reply = self.approved()
        self.assertEqual((reply['state'], reply['push']), ('BRANCH_NOT_AT_REMOTE', share.shlex.join(
            ['git', '-C', str(self.clone), 'push', 'origin', 'refs/heads/state-units:refs/heads/state-units'])))
        self.assertFalse((self.work / 'gh-args').exists())
        self.move_branch()
        opened = self.approved()
        self.assertEqual((opened['state'], opened['url']), ('OPENED', 'https://example.org/pull/7'))
        self.assertEqual((self.work / 'gh-args').read_text().splitlines(), [
            'pr', 'create', '--repo', 'sample-org/sample-tools', '--base', 'main', '--head', 'state-units', '--title', TITLE, '--body-file', '-'])
        self.assertEqual((self.work / 'gh-body').read_text(), opened['body'])
        (self.work / 'gh-args').unlink()
        self.assertEqual(self.request()['url'], opened['url'])
        self.assertFalse((self.work / 'gh-args').exists())

    def test_a_failure_of_gh_keeps_the_branch_and_the_same_command_continues(self):
        self.repository()
        self.write()
        self.program_gh('echo "no sign-in" >&2; exit 4')
        self.approved()
        self.move_branch()
        approval = self.request()['approval']
        self.assertIn('no sign-in', self.request('--approve', approval, code=1)['reason'])
        (self.bin / 'gh').unlink()
        (self.bin / 'cat').unlink()
        self.program_gh()
        self.assertEqual(self.request('--approve', approval)['state'], 'OPENED')

    def test_a_stop_after_gh_keeps_the_address_of_the_request(self):
        self.repository()
        self.write()
        (self.bin / 'touch').symlink_to(shutil.which('touch'))
        url, made = 'https://github.com/sample-org/sample-tools/pull/7', self.work / 'made'
        self.program_gh(f'if [ -e {made} ]; then echo "a pull request already exists:" >&2; echo {url} >&2; exit 1; fi\ntouch {made}\nkill -9 $PPID')
        self.approved()
        self.move_branch()
        approval = self.request()['approval']
        self.call('pr', self.out, '--repository', 'sample-org/sample-tools', '--base', 'main', '--head', 'state-units', '--clone', self.clone,
                  '--approve', approval, code=-9)
        self.assertEqual(json.loads((self.out / 'share.json').read_text())['opened'], [])
        reply = self.request('--approve', approval)
        self.assertEqual((reply['state'], reply['url']), ('OPENED', url))
        self.assertIn('did not compare', reply['note'])
        self.assertEqual(self.request()['url'], url)

    def test_the_approval_covers_the_remote(self):
        self.repository()
        self.write()
        self.git('remote', 'add', 'other', self.work / 'elsewhere.git')
        self.git('update-ref', 'refs/remotes/other/main', 'origin/main')
        self.assertIn('approval belongs to another', self.request('--remote', 'other', '--approve', self.request()['approval'], code=1)['reason'])

    def test_the_request_keeps_the_project_of_the_patch(self):
        self.repository()
        self.write()
        project, self.project = self.project, self.clone
        row, = self.request(head=f'fix-{project.name}', code=1)['private']
        self.assertEqual((row['file'], row['rule']), ('branch', 'the name of the project folder'))
        other = self.work / 'grey-seal'
        other.mkdir()
        self.assertTrue(self.request('--project', other, head='grey-seal-units', code=1)['private'])
        self.assertTrue(self.request('--project', other, head=f'fix-{project.name}', code=1)['private'])

    def test_the_log_encoding_of_the_clone_changes_nothing(self):
        self.repository()
        self.write(text='L\u00edmite \u00e9 30 s\n\nLa l\u00ednea.\n')
        for name in ('logOutputEncoding', 'commitEncoding'):
            self.git('config', f'i18n.{name}', 'ISO-8859-1')
        commit = self.approved()['commit']
        self.assertEqual(self.approved()['commit'], commit)
        self.assertNotIn('encoding ', self.git('cat-file', 'commit', commit))

    def test_a_branch_with_another_commit_stops(self):
        self.repository()
        self.write()
        self.git('branch', 'state-units', 'origin/main')
        self.assertIn('branch exists with another base', self.approved(code=1)['reason'])
        self.program_gh()
        self.git('branch', 'state-units', 'main', folder=self.remote)
        self.git('branch', '-D', 'state-units')
        self.assertIn('holds another commit', self.approved(code=1)['reason'])

    def test_a_changed_file_a_private_branch_or_an_absent_base_stops(self):
        self.repository()
        self.write()
        reply = self.request(head='plant-otter-units', code=1)
        self.assertEqual([(row['file'], row['line'], row['accept']) for row in reply['private']], [('branch', None, None)])
        self.assertTrue(self.request('--private-term', 'pressure', code=1)['private'])
        self.assertIn('no remote upstream', self.request('--remote', 'upstream', code=1)['reason'])
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        self.assertIn('holds no branch origin/main', self.request(code=1)['reason'])
        with (self.out / 'pull-request.md').open('a') as stream:
            stream.write('more\n')
        self.assertIn('pull-request.md differs', self.request(code=1)['reason'])

    def test_a_patch_that_does_not_apply_names_the_file(self):
        self.repository()
        self.write()
        (self.clone / PAGE).write_text('Another page.\n')
        self.git('commit', '-qam', 'other')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        before = {path: path.read_bytes() for path in self.out.iterdir()}
        self.assertRegex(self.request(code=1)['reason'], f'does not apply.*{PAGE}')
        self.assertEqual({path: path.read_bytes() for path in self.out.iterdir()}, before)

    def test_a_new_a_removed_and_an_executable_file_enter_the_commit(self):
        self.repository()
        tool = 'docs/valve.py'
        patch = (f'diff --git a/{tool} b/{tool}\nnew file mode 100755\n' + change('', 'print("valve")\n', tool)
                 + f'diff --git a/{PAGE} b/{PAGE}\ndeleted file mode 100644\n' + change(OLD, '').replace(f'+++ b/{PAGE}', '+++ /dev/null'))
        self.write(patch=patch, paths=[tool, PAGE])
        self.approved()
        entry, = self.git('ls-tree', '-r', 'state-units').splitlines()
        self.assertEqual((entry.split()[0], entry.split('\t')[1]), ('100755', tool))

    def test_wrong_arguments(self):
        for options in (['--repository', 'sample'], ['--head', 'a:b:c']):
            self.call('pr', self.out, *options, '--base', 'main', '--clone', self.work, code=2)

    # The finding of the project log.

    def test_extract_and_common_zip_stop_at_private_text(self):
        store, tool = self.work / 'log', SKILL / 'logbook.py'
        self.call(store, 'init', program=tool)

        def review(text, project='sample', **more):
            entry = dict(kind='finding', scope='COMMON', author='A', text=text, project=project)
            ref = self.call(store, 'append', program=tool, data=json.dumps(entry))['ref']
            ident = self.call(store, 'status', program=tool)['settings']['id']
            return json.dumps(dict(store=ident, ref=ref, reviewer='B', text=text, sha256=sha(text.encode()), **more))
        clean = 'Each stored value needs its unit.'
        self.assertEqual(self.call(store, 'extract', program=tool, data=review(clean)),
                         dict(classification='COMMON', text=clean, sha256=sha(clean.encode())))
        for text, more in (('ok\nSee /Users/sample/a.md', {}), ('ok\nThe plant otter needs a unit.', {}), ('ok\nBlue heron needs a unit.', dict(private_terms=['blue-heron'])),
                           ('ok\nGrey-seal needs a unit.', dict(project='grey seal'))):
            for action in ('extract', 'common-zip'):
                with self.subTest(text=text, action=action):
                    error = self.call(store, action, program=tool, data=review(text, **more), code=2)['error']
                    self.assertIn('line 2: ', error)
                    self.assertNotIn(text.split('\n')[1], error)
        text = 'The example server is 10.20.30.40.'
        code = self.call(store, 'extract', program=tool, data=review(text), code=2)['error'].split('(code ')[1].split(')')[0]
        self.assertEqual(self.call(store, 'extract', program=tool, data=review(text, accept=[code]))['text'], text)
        self.assertIn('list of texts', self.call(store, 'extract', program=tool, data=review(text, accept='x'), code=2)['error'])
        alone = self.work / 'skills/verified-improvement'
        alone.mkdir(parents=True)
        for name in ('logbook.py', 'share.py'):
            shutil.copy(SKILL / name, alone)
            reply = self.call(store, 'extract', program=alone / 'logbook.py', data=review(clean))
            self.assertRegex(reply['privacy'], 'not checked: .*' + ('share.py' if name == 'logbook.py' else 'harness/library.py is absent'))
            archive = self.call(store, 'common-zip', program=alone / 'logbook.py', data=review(clean))
            self.assertEqual((archive['privacy'], archive['filename']), (reply['privacy'], 'common-finding.zip'))
        self.assertNotIn('privacy', self.call(store, 'common-zip', program=tool, data=review(clean)))
        text = '\u6570\u636e\u6765\u81ea\u84dd\u9e6d\u7684\u8bb0\u5f55\u3002'
        self.assertIn('line 1: a private term', self.call(store, 'extract', program=tool, data=review(text, project='\u84dd\u9e6d'), code=2)['error'])


def share_rule(name):
    sys.path.insert(0, str(ROOT))
    from harness import library
    return getattr(library, name)


if __name__ == '__main__':
    unittest.main()
