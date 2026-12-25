"""Check subject libraries through scripts/package.py in fresh processes, with invented libraries of three subjects."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZIP_BZIP2, ZIP_LZMA, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
HALF = 'import json, sys\ngap = json.load(open(sys.argv[1]))["gap"]["value"]\nprint(json.dumps({"shim": gap / 2}))\n'
CONTRACT = dict(
    operation='shim-thickness', role='mechanical-engineer', entry='procedures/half.py', dependencies=[], term='shim',
    source='Invented note 4', owner='author', conditions={}, checks=['shim'],
    cases=[dict(input={'gap': {'value': 4, 'unit': 'mm'}}, expected={'shim': 2.0})],
    definition=dict(goal='Give the shim thickness for a measured gap', effects=[],
                    inputs=[dict(name='gap', type='number', unit='mm')], outputs=[dict(name='shim', type='number', unit='mm')],
                    interface=dict(revision=1, supports=[1])))
JOINTS = dict(
    format_version=1, id='joints', version='1', title='Flange joints', subjects=['mechanical engineering', 'flange joint'],
    members=[dict(id='shim', kind='procedure', path='procedures/shim.json', phase='use'),
             dict(id='terms', kind='terminology', path='terms/joints.json', phase='use',
                  rights=dict(license='CC0-1.0'), sources=[dict(id='NOTE-4', revision=1, locator='page 3')])],
    requires=[dict(library='units', versions=['1'], phase='use', reason='converts a gap')],
    interfaces=[dict(id='Invented gauge format', revisions=[2])], rights=dict(license='MIT', path='LICENSE'),
    sources=[dict(id='NOTE-4', revision=1)])
IMPORTS = dict(format_version=1, id='imports', subjects=['software engineering'],
               members=[dict(id='retry', kind='rule', path='rules/retry.md'),
                        dict(id='row', kind='grammar', path='rules/row.gbnf')])
CABLES = dict(format_version=1, id='cables', version='2', subjects=['electrical engineering'],
              members=[dict(id='drop', kind='example', path='examples/drop.md'),
                       dict(id='shared', kind='reference', path='terms/joints.json')])
FILES = {
    'procedures/half.py': HALF, 'procedures/shim.json': json.dumps(CONTRACT), 'LICENSE': 'MIT License\nauthor@example.org\n',
    'terms/joints.json': '{"shim": "a thin plate that fills a gap"}\n', 'rules/retry.md': 'Repeat an import three times.\n',
    'rules/row.gbnf': 'root ::= token\ntoken ::= "a" | "b"\n', 'examples/drop.md': 'A cable with 2 mA has a drop of 10 mV.\n'}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Case(unittest.TestCase):
    source = ROOT

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.place = Path(temp.name).resolve()
        self.project = self.place / 'work/project'
        self.project.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.place / 'user'), XDG_STATE_HOME=str(self.place / 'state'),
                        XDG_CONFIG_HOME=str(self.place / 'config'))
        for name in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
            self.env.pop(name, None)

    def run_script(self, script, *args, data=None, cwd=None):
        return subprocess.run([sys.executable, '-B', str(self.source / 'scripts' / script), *map(str, args)],
                              cwd=cwd or self.project, env=self.env, input=None if data is None else json.dumps(data),
                              capture_output=True, text=True)

    def library(self, *args, cwd=None):
        done = self.run_script('package.py', 'library', *args, cwd=cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def refused(self, *args, cwd=None):
        done = self.run_script('package.py', 'library', *args, cwd=cwd)
        self.assertEqual((done.returncode, done.stdout, done.stderr.count('\n')), (2, '', 1), done.stderr)
        return done.stderr

    def write(self, files):
        for name, content in files.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def manifest(self, spec, *, complete=True, name=None):
        name = f"engineering-libraries/{name or spec['id']}.json"
        self.write({name: json.dumps(spec)})
        if complete:
            self.library('complete', name, '--write')
        return name

    def three(self):
        self.write(FILES)
        return [self.manifest(spec) for spec in (JOINTS, IMPORTS, CABLES)]

    def own(self, reply):
        return [row for row in reply['libraries'] if row['origin'] == 'project']

    def states(self, reply):
        return {row['id']: row['state'] for row in reply['members']}


class Libraries(Case):
    def test_three_subjects_use_one_form(self):
        self.three()
        rows = self.own(self.library('catalogue'))
        self.assertEqual([(row['id'], row['version'], row['members']) for row in rows], [
            ('cables', '2', {'example': 1, 'reference': 1}), ('imports', None, {'rule': 1, 'grammar': 1}),
            ('joints', '1', {'procedure': 1, 'terminology': 1})])
        self.assertEqual(rows[2]['requires'], ['units'])
        for name in ('joints', 'imports', 'cables'):
            reply = self.library('check', name)
            self.assertEqual((reply['status'], reply['private'], reply['problems']), ('COMPLETE', [], []), reply)

    def test_a_subject_selects_its_libraries_only(self):
        self.three()
        for subject, expected in (('Mechanical', ['joints']), ('engineering SOFTWARE', ['imports']), ('joint flange', ['joints'])):
            reply = self.library('catalogue', '--subject', subject)
            self.assertEqual([row['id'] for row in self.own(reply)], expected)
            self.assertIn('electrical engineering', reply['subjects'])
        reply = self.library('catalogue', '--subject', 'electric')
        self.assertEqual((reply['status'], reply['libraries']), ('NO_MATCH', []))
        self.assertIn('expected a word', self.refused('catalogue', '--subject', ' '))

    def test_subjects_of_other_scripts(self):
        self.write(FILES)
        self.manifest(dict(CABLES, subjects=['विद्युत अभियांत्रिकी', '機械工学', 'Génie électrique']))
        for subject, count in (('विद्युत', 1), ('機械工学', 1), ('ÉLECTRIQUE', 1), ('विद', 0)):
            self.assertEqual(len(self.own(self.library('catalogue', '--subject', subject))), count, subject)

    def test_show_gives_the_contract_and_the_rights(self):
        self.three()
        reply = self.library('show', 'joints')
        shim, terms = reply['members']
        self.assertEqual((shim['identity'], shim['rights_from'], shim['rights']['license']), ('joints/shim', 'library', 'MIT'))
        self.assertEqual((terms['rights'], terms['sources'][0]['locator']), ({'license': 'CC0-1.0'}, 'page 3'))
        self.assertNotIn('rights_from', terms)
        self.assertEqual((shim['procedure']['goal'], shim['procedure']['interface']['revision'], shim['procedure']['registered']),
                         (CONTRACT['definition']['goal'], 1, []))
        self.assertIn('steps', shim['procedure']['absent'])
        self.assertIn('no permission', reply['authority'])
        self.assertFalse((self.place / 'state').exists())

    def test_absent_statements_stay_empty_and_refuse_nothing(self):
        self.three()
        reply = self.library('show', 'imports')
        self.assertEqual([reply[name] for name in ('version', 'title', 'rights', 'sources', 'requires', 'interfaces')], [None] * 6)
        self.assertLessEqual({'version', 'title', 'rights', 'sources', 'requires', 'interfaces'}, set(reply['absent']))
        reply = self.library('check', 'imports')
        self.assertEqual((reply['status'], reply['members'][0]['rights']), ('COMPLETE', 'absent'))
        self.assertIsNone(self.library('build', 'imports', self.place / 'imports.zip')['version'])

    def test_each_change_names_its_member(self):
        self.three()
        (self.project / 'procedures/half.py').write_text(HALF + '# changed\n')
        reply = self.library('check', 'joints')
        self.assertEqual((reply['status'], self.states(reply), reply['usable']),
                         ('INCOMPLETE', {'shim': 'changed', 'terms': 'complete'}, ['terms']))
        row = next(row for row in reply['members'][0]['files'] if row['path'] == 'procedures/half.py')
        self.assertEqual((row['state'], row['present']), ('changed', sha256(self.project / 'procedures/half.py')))
        (self.project / 'terms/joints.json').unlink()
        self.assertEqual(self.states(self.library('check', 'joints')), {'shim': 'changed', 'terms': 'absent'})
        self.assertEqual(self.states(self.library('check', 'cables')), {'drop': 'complete', 'shared': 'absent'})

    def test_a_defect_of_the_licence_text_leaves_the_members_usable(self):
        self.three()
        (self.project / 'LICENSE').unlink()
        reply = self.library('check', 'joints')
        self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'absent', 'terms': 'complete'}, ['shim', 'terms']))

    def test_an_unreadable_manifest_stays_alone(self):
        self.three()
        for name, text in (('a', '{"id": 1'), ('b', '{"id": "b", "id": "c"}'), ('c', json.dumps(dict(CABLES, format_version=2))),
                           ('d', json.dumps(dict(CABLES, members=[]))), ('e', '[' * 100000), ('f', json.dumps(dict(CABLES, id='No ID')))):
            self.write({f'engineering-libraries/bad-{name}.json': text})
        self.write({'engineering-libraries/bad-g.json': b'\xff\xfe\x00'})
        reply = self.library('catalogue')
        self.assertEqual([row['id'] for row in self.own(reply)], ['cables', 'imports', 'joints'])
        self.assertEqual([row['manifest'] for row in reply['unreadable']],
                         [f'engineering-libraries/bad-{name}.json' for name in 'abcdefg'])
        self.assertTrue(all(row['reason'] and str(self.place) not in row['reason'] for row in reply['unreadable']))
        self.assertEqual(self.library('check', 'joints')['status'], 'COMPLETE')

    def test_a_wrong_value_affects_its_field_or_member_only(self):
        self.write(FILES)
        self.manifest(dict(JOINTS, version=5, sources=[dict(id='NOTE-4'), dict(locator='page 2')], members=[
            *JOINTS['members'], dict(id='odd', kind='gizmo', path='LICENSE'), dict(id='out', kind='rule', path='../other.md'),
            dict(id='shim', kind='rule', path='LICENSE'), 'text', dict(id='late', kind='rule', path='LICENSE', phase='later')]))
        reply = self.library('check', 'joints')
        self.assertEqual([row['state'] for row in reply['members']], ['complete'] * 2 + ['invalid'] * 4 + ['complete'])
        self.assertEqual((reply['usable'], reply['version']), (['shim', 'terms', 'late'], None))
        places = [row['place'] for row in reply['problems']]
        self.assertEqual(sorted(places), sorted(['version', 'sources[1].id', 'members[2].kind', 'members[3].path', 'members[4].id',
                                                 'members[5]', 'members[6].phase']))
        self.assertTrue(all(row['rule'] for row in reply['problems']))
        self.assertEqual(self.library('show', 'joints')['sources'], [{'id': 'NOTE-4'}])

    def test_a_wrong_optional_field_stops_no_archive_and_an_invalid_member_does(self):
        self.write(FILES)
        self.manifest(dict(CABLES, rights='MIT'))
        reply = self.library('build', 'cables', self.place / 'a.zip')
        self.assertEqual(reply['problems'], [dict(place='rights', rule='expected an object')])
        self.assertEqual(self.library('check', self.place / 'a.zip')['status'], 'COMPLETE')
        self.manifest(dict(CABLES, members=[*CABLES['members'], dict(id='odd', kind='gizmo', path='LICENSE')]))
        self.assertIn('members[2].kind: expected one of', self.refused('build', 'cables', self.place / 'b.zip'))

    def test_an_unknown_field_is_named(self):
        self.write(FILES)
        self.manifest(dict(CABLES, colour='red', members=[dict(CABLES['members'][0], weight=2)]))
        reply = self.library('show', 'cables')
        self.assertEqual((reply['unknown_fields'], reply['problems']), (['colour', 'members[0].weight'], []))
        self.assertEqual(self.library('check', 'cables')['status'], 'COMPLETE')

    def test_a_contract_that_no_reader_can_use(self):
        self.three()
        for text, rule in (('{', 'no readable JSON object'), (json.dumps(dict(CONTRACT, entry='/bin/sh.py')), 'the path is absolute'),
                           (json.dumps(dict(CONTRACT, dependencies='half.py')), 'expected a list of paths')):
            self.write({'procedures/shim.json': text})
            reply = self.library('check', 'joints')
            self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'invalid', 'terms': 'complete'}, ['terms']))
            self.assertIn(rule, reply['problems'][0]['rule'])
            self.assertEqual([row.get('state') for row in self.library('show', 'joints')['members']], ['invalid', None])

    def test_a_link_out_of_the_root(self):
        self.write(FILES)
        (self.place / 'secret.md').write_text('outside\n')
        (self.project / 'rules/retry.md').unlink()
        (self.project / 'rules/retry.md').symlink_to(self.place / 'secret.md')
        self.manifest(IMPORTS)
        reply = self.library('check', 'imports')
        self.assertEqual((self.states(reply), reply['usable']), ({'retry': 'invalid', 'row': 'complete'}, ['row']))
        self.assertIn('the link leaves the folder', reply['problems'][0]['rule'])
        self.assertIn('the link leaves the folder', self.refused('build', 'imports', self.place / 'x.zip'))
        self.assertFalse((self.place / 'x.zip').exists())

    def test_one_id_with_two_digests_and_two_places_of_one_digest(self):
        self.three()
        self.manifest(JOINTS, name='same')
        reply = self.library('check', 'joints')
        self.assertEqual(reply['also_in'], [dict(manifest='engineering-libraries/same.json', origin='project')])
        self.assertEqual(len(self.own(self.library('catalogue'))), 3)
        self.manifest(dict(JOINTS, version='2'), name='other')
        reason = self.refused('show', 'joints')
        for text in ('joints.json (version 1, project)', 'other.json (version 2, project)'):
            self.assertIn(text, reason)
        inner = self.project / 'rules'
        inner.mkdir(exist_ok=True)
        self.assertEqual(self.library('show', self.stated_path(reason, 'other.json'), cwd=inner)['version'], '2')
        self.assertEqual(self.library('show', 'engineering-libraries/other.json')['version'], '2')

    def stated_path(self, reason, name):
        return next(word for word in reason.split() if word.endswith(name))

    def test_the_message_for_one_id_in_the_project_and_the_package_selects_each_library(self):
        self.write(FILES)
        self.manifest(dict(CABLES, id='unit-conversion'), name='own')
        reason = self.refused('show', 'unit-conversion')
        self.assertEqual(self.library('show', self.stated_path(reason, 'libraries/unit-conversion.json'))['origin'], 'package')
        reply = self.library('show', self.stated_path(reason, 'own.json'))
        self.assertEqual((reply['origin'], reply['subjects']), ('project', ['electrical engineering']))

    def test_a_wrong_optional_value_leaves_its_member_usable(self):
        self.write(FILES)
        first, second = IMPORTS['members']
        for change, place in ((dict(phase='later'), 'phase'), (dict(optional='yes'), 'optional'),
                              (dict(sources=[dict(id='N', locator=5)]), 'sources[0].locator'),
                              (dict(rights=dict(license=5)), 'rights.license'), (dict(rights='MIT'), 'rights')):
            with self.subTest(place):
                self.manifest(dict(IMPORTS, rights=dict(license='MIT'), members=[dict(first, **change), second]))
                reply = self.library('check', 'imports')
                self.assertEqual((reply['usable'], [row['place'] for row in reply['problems']]),
                                 (['retry', 'row'], [f'members[0].{place}']))
                # A licence of the library does not replace own rights that no reader can use.
                self.assertEqual(reply['members'][0]['rights'], 'absent' if 'rights' in change else 'stated')
                self.assertNotIn(place, self.library('show', 'imports')['members'][0]['absent'])
                archive = self.place / f'{len(place)}.zip'
                self.assertEqual(self.library('build', 'imports', archive)['problems'], reply['problems'])
                self.assertEqual(self.library('check', archive)['status'], 'COMPLETE')
        self.manifest(dict(IMPORTS, members=[dict(first, path='../x.md', phase='later'), second]))
        self.assertEqual(self.library('check', 'imports')['usable'], ['row'])
        self.assertIn('members[0].path', self.refused('build', 'imports', self.place / 'x.zip'))

    def test_a_link_to_a_manifest_has_one_root(self):
        self.three()
        path = self.project / 'engineering-libraries/imports.json'
        (self.project / 'shared').mkdir()
        path.rename(self.project / 'shared/imports.json')
        path.symlink_to('../shared/imports.json')
        for name in ('imports', 'engineering-libraries/imports.json', path):
            self.assertEqual(self.library('check', name)['status'], 'COMPLETE', name)
        (self.project / 'rules/retry.md').write_text('Repeat an import two times.\n')
        reply = self.library('complete', 'engineering-libraries/imports.json', '--write')
        self.assertEqual((reply['changed'], reply['absent'], path.is_symlink()), (['rules/retry.md'], [], True))
        self.assertEqual(self.library('check', 'imports')['status'], 'COMPLETE')

    def test_a_refused_file_that_no_member_needs_stops_the_archive(self):
        name = self.three()[1]
        (self.place / 'outside.md').write_text('outside\n')
        (self.project / 'note.md').symlink_to(self.place / 'outside.md')
        spec = json.loads((self.project / name).read_text())
        spec['files']['note.md'] = '0' * 64
        self.write({name: json.dumps(spec)})
        self.assertEqual([row['place'] for row in self.library('check', 'imports')['problems']], ['files[note.md]'])
        self.assertIn('files[note.md]: the link leaves', self.refused('build', 'imports', self.place / 'x.zip'))

    def test_pages_and_an_empty_project(self):
        self.assertEqual(self.own(self.library('catalogue')), [])
        self.assertIn('unknown library', self.refused('show', 'joints'))
        self.three()
        total, rows, cursor = self.library('catalogue')['total'], [], []
        while True:
            reply = self.library('catalogue', '--limit', 2, *cursor)
            rows += [row['id'] for row in reply['libraries']]
            if reply['status'] == 'COMPLETE':
                break
            cursor = ['--after', reply['next'].split()[-1]]
        self.assertEqual((len(rows), len(set(rows))), (total, total))
        self.manifest(dict(IMPORTS, id='further'))
        self.assertIn('changed from revision', self.refused('catalogue', '--limit', 2, *cursor))
        self.assertEqual(self.library('catalogue', '--limit', 'all')['total'], total + 1)

    def test_complete_computes_the_digests_only(self):
        self.write(FILES)
        name = self.manifest(JOINTS, complete=False)
        before = (self.project / name).read_bytes()
        reply = self.library('complete', name)
        self.assertEqual((reply['written'], (self.project / name).read_bytes()), (False, before))
        self.assertEqual({key: value for key, value in reply['manifest'].items() if key != 'files'}, JOINTS)
        self.assertEqual(set(reply['manifest']['files']), {'LICENSE', 'procedures/half.py', 'procedures/shim.json', 'terms/joints.json'})
        self.assertEqual(self.library('check', 'joints')['usable'], ['shim', 'terms'])
        self.assertEqual(set(self.states(self.library('check', 'joints')).values()), {'no_digest'})
        self.assertIn('no digest', self.refused('build', 'joints', self.place / 'x.zip'))
        self.assertNotIn('note', self.library('complete', name, '--write'))
        (self.project / 'procedures/half.py').write_text(HALF + '# 2\n')
        reply = self.library('complete', name, '--write')
        self.assertEqual((reply['changed'], reply['written']), (['procedures/half.py'], True))
        self.assertIn('version 1 now names other content', reply['note'])
        self.assertFalse(self.library('complete', name, '--write')['written'])

    def test_complete_keeps_the_digests_that_it_cannot_compute(self):
        name = self.three()[0]
        stated = json.loads((self.project / name).read_text())['files']
        (self.project / 'procedures/shim.json').unlink()
        reply = self.library('complete', name, '--write')
        self.assertEqual((reply['manifest']['files'], reply['absent'], reply['removed']), (stated, ['procedures/shim.json'], []))

    def test_a_file_that_no_member_needs(self):
        name = self.three()[1]
        spec = json.loads((self.project / name).read_text())
        spec['files']['LICENSE'] = '0' * 64
        self.write({name: json.dumps(spec)})
        reply = self.library('check', 'imports')
        self.assertEqual((reply['status'], set(self.states(reply).values()), reply['other_files'][0]['state']),
                         ('INCOMPLETE', {'complete'}, 'changed'))
        self.assertEqual(self.library('complete', name, '--write')['removed'], ['LICENSE'])


class Archives(Case):
    def packed(self, name='joints'):
        self.three()
        self.library('build', name, self.place / f'{name}.zip')
        return self.place / f'{name}.zip'

    def test_an_archive_holds_the_members_only(self):
        archive = self.packed()
        reply = self.library('build', 'joints', self.place / 'second.zip')
        with ZipFile(archive) as stream:
            self.assertEqual(set(stream.namelist()), {'engineering-library.json', 'LICENSE', 'procedures/half.py',
                                                     'procedures/shim.json', 'terms/joints.json'})
        self.assertEqual(archive.read_bytes(), (self.place / 'second.zip').read_bytes())
        self.assertEqual((reply['files'], reply['left_out'], reply['sha256']), (5, [], sha256(archive)))
        self.assertEqual(Path(reply['receipt']).read_text(), f"{sha256(archive)}  second.zip\n")
        self.assertIn('no name of a person', reply['review'])
        self.assertIn('archive already exists', self.refused('build', 'joints', archive))
        empty = self.place / 'empty'
        empty.mkdir()
        checked = self.library('check', archive, cwd=empty)
        self.assertEqual((checked['status'], checked['unlisted'], checked['digest']), ('COMPLETE', [], reply['digest']))
        self.assertEqual(list(empty.iterdir()), [])

    def test_a_procedure_of_an_archive_runs_after_its_approval_only(self):
        archive = self.packed()
        self.project = self.place / 'work/receiver'
        with ZipFile(archive) as stream:
            stream.extractall(self.project)
        self.assertEqual(self.library('check', 'engineering-library.json')['status'], 'COMPLETE')
        request = dict(request_id='r1', conditions={}, input=dict(gap=dict(value=8, unit='mm')))
        self.assertNotIn('"VERIFIED"', self.run_script('eng_sk.py', 'execute', 'shim-thickness', data=request).stdout)
        contract = json.loads((self.project / 'procedures/shim.json').read_text())
        staged = json.loads(self.run_script('eng_sk.py', 'stage', data=contract).stdout)
        row = self.library('show', 'engineering-library.json')['members'][0]['procedure']['registered']
        self.assertEqual(row, [dict(revision=staged['revision'], active=False)])
        entry = self.project / 'procedures/half.py'
        entry.write_text(HALF + '# changed\n')
        row = self.library('show', 'engineering-library.json')['members'][0]['procedure']['registered']
        self.assertEqual(row, [])
        entry.write_text(HALF)
        self.run_script('eng_sk.py', 'activate', 'shim-thickness', staged['revision'], '--reviewer', 'reviewer')
        done = json.loads(self.run_script('eng_sk.py', 'execute', 'shim-thickness', data=dict(request, request_id='r2')).stdout)
        self.assertEqual((done['status'], done['result']['shim']), ('VERIFIED', 4))

    def rewrite(self, archive, change, extra=()):
        target = archive.with_name('rewritten.zip')
        with ZipFile(archive) as source, ZipFile(target, 'w') as out:
            for name in source.namelist():
                out.writestr(name, change.get(name, source.read(name)))
            for name, content in extra:
                out.writestr(name, content)
        return target

    def test_a_changed_archive_names_its_entries(self):
        archive = self.packed()
        target = self.rewrite(archive, {'terms/joints.json': '{}'}, [('note.txt', 'new'), ('../up.txt', 'new'), ('folder/', '')])
        reply = self.library('check', target)
        self.assertEqual((self.states(reply), reply['usable'], reply['unlisted']),
                         ({'shim': 'complete', 'terms': 'changed'}, ['shim'], ['../up.txt', 'note.txt']))

    def test_a_repeated_or_damaged_entry(self):
        archive = self.packed()
        with self.assertWarns(UserWarning):
            target = self.rewrite(archive, {}, [('terms/joints.json', FILES['terms/joints.json'])])
        reply = self.library('check', target)
        self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'complete', 'terms': 'invalid'}, ['shim']))
        self.assertIn('more than one time', reply['problems'][0]['rule'])
        raw = self.rewrite(archive, {}).read_bytes()
        damaged = self.place / 'damaged.zip'
        damaged.write_bytes(raw.replace(b'thin plate', b'thick bolt', 1))
        reply = self.library('check', damaged)
        self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'complete', 'terms': 'invalid'}, ['shim']))
        damaged.write_bytes(b'no archive')
        self.assertIn('unreadable archive', self.refused('check', damaged))
        with ZipFile(self.place / 'other.zip', 'w') as stream:
            stream.writestr('a.txt', 'a')
        self.assertIn('holds no engineering-library.json', self.refused('check', self.place / 'other.zip'))

    def test_a_damaged_entry_of_each_compression_method(self):
        archive = self.packed()
        for method in (ZIP_BZIP2, ZIP_LZMA):
            target = self.place / f'method-{method}.zip'
            with ZipFile(archive) as source, ZipFile(target, 'w') as out:
                for name in source.namelist():
                    out.writestr(name, source.read(name), method if name == 'terms/joints.json' else None)
                entry = out.getinfo('terms/joints.json')
            raw = bytearray(target.read_bytes())
            start = entry.header_offset + 30 + len(entry.filename)
            for index in range(start + 9, start + entry.compress_size):
                raw[index] ^= 0xFF
            target.write_bytes(raw)
            reply = self.library('check', target)
            self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'complete', 'terms': 'invalid'}, ['shim']))
            self.assertIn('not readable', reply['problems'][0]['rule'])
            self.assertNotIn('None', reply['problems'][0]['rule'])

    def test_a_link_as_an_archive_entry(self):
        archive, target = self.packed(), self.place / 'link.zip'
        with ZipFile(archive) as source, ZipFile(target, 'w') as out:
            for name in source.namelist():
                entry = ZipInfo(name)
                entry.external_attr = (0o120777 if name == 'terms/joints.json' else 0o100644) << 16
                out.writestr(entry, source.read(name))
        reply = self.library('check', target)
        self.assertEqual((self.states(reply), reply['usable']), ({'shim': 'complete', 'terms': 'invalid'}, ['shim']))
        self.assertIn('holds a link', reply['problems'][0]['rule'])

    def test_a_finding_that_the_owner_accepts(self):
        self.three()
        self.write({'rules/retry.md': 'Select /root/item of the file.\nSelect /root/row of the file.\n'})
        self.library('complete', 'engineering-libraries/imports.json', '--write')
        first, second = (row['accept'] for row in self.library('check', 'imports')['private'])
        reason = self.refused('build', 'imports', self.place / 'x.zip')
        self.assertTrue(first in reason and second in reason and '--accept CODE' in reason, reason)
        reason = self.refused('build', 'imports', self.place / 'x.zip', '--accept', first)
        self.assertTrue('line 2' in reason and 'line 1' not in reason, reason)
        reply = self.library('build', 'imports', self.place / 'x.zip', '--accept', first, '--accept', second, '--accept', 'old')
        self.assertEqual(([row['line'] for row in reply['accepted']], reply['unused_codes']), ([1, 2], ['old']))
        self.write({'rules/retry.md': 'Select /root/item of the file.\nRead /root/other of the computer.\n'})
        self.library('complete', 'engineering-libraries/imports.json', '--write')
        self.assertIn('line 1', self.refused('build', 'imports', self.place / 'y.zip', '--accept', first, '--accept', second))

    def test_no_code_accepts_a_path_of_this_computer(self):
        self.three()
        self.write({'rules/retry.md': f'https://example.org/?file={self.project}/a.md\n'})
        self.library('complete', 'engineering-libraries/imports.json', '--write')
        self.assertEqual(self.library('check', 'imports')['private'], [
            dict(path='rules/retry.md', line=1, rule='the path of this project or of your home folder', accept=None)])
        self.assertNotIn('--accept', self.refused('build', 'imports', self.place / 'x.zip', '--accept', 'None'))

    def test_private_text_stops_the_archive(self):
        self.three()
        key = 'ab12' * 4
        rule = 'the path of a home folder or of this computer'
        own = 'the path of this project or of your home folder'
        cases = (
            ('See /Users/sample/notes.md', rule), ('See /home/sample/notes.md', rule), ('/private/var/x', rule), ('/root/x', rule),
            ('C:\\Work\\part.step', rule), ('"C:\\\\Users\\\\sample"', rule), ('file:///x/y', rule), (f'in {self.project}/a.md', own),
            (f'in {self.place}/user/a.md', own), ('password = geheim', 'an access value'), ('"api_key": "' + key + '"', 'an access value'),
            ('Authorization: Bearer ' + key, 'an access value'), ('sk-' + key, 'an access value'),
            ('-----BEGIN RSA PRIVATE ' + 'KEY-----', 'an access value'), ('Ask sample@example.org', 'an email address'),
            ('In C:\\notes.txt', rule), ('and C:\\reports', rule), ('"C:\\notes.txt"', rule), ('"C:\\reports"', rule), ('C:\\temp', rule),
            ('c:\\work\\part.step', rule), ('C:/Work/part.step', rule), ('/mnt/c/Users/sample/plan.csv', rule),
            ('/Volumes/disk/Users/sample/plan.csv', rule), ('\\\\server\\Users\\sample', rule), ('vscode://file/Users/sample/a', rule),
            ('https://user:pa55word@host.example/x', 'an access value'), ('store://user:geheim@host/x', 'an access value'),
            ('token: string = "geheim"', 'an access value'), ('password: string theory', 'an access value'))
        for text, expected in cases:
            with self.subTest(text):
                self.write({'rules/retry.md': 'First line.\n' + text + '\n'})
                self.library('complete', 'engineering-libraries/imports.json', '--write')
                found = [(row['path'], row['line'], row['rule']) for row in self.library('check', 'imports')['private']]
                self.assertIn(('rules/retry.md', 2, expected), found)
                reason = self.refused('build', 'imports', self.place / 'private.zip')
                self.assertIn(f'rules/retry.md line 2: {expected}', reason)
                self.assertNotIn(key, reason)
                self.assertNotIn('sample', reason)
                self.assertFalse((self.place / 'private.zip').exists() or (self.place / 'private.zip.sha256').exists())

    def test_common_words_stop_nothing(self):
        self.three()
        self.write({
            'rules/retry.md': 'The password and the token expire. Run /usr/bin/env and read /etc/hosts.\n'
                              'https://www.example.org/home/page and https://example.org/Users/x\n'
                              'The load bearer carries the beam. Use rk-methods, sk-learn-models and image@2x.png.\n'
                              'The route public/private/shared and "A:\\nthe text".\n'
                              'token: string\n{"password": "string", "secret": "${STORE_KEY}"}\n"Q:\\n\\nA: text"\n'
                              'https://${USER}:${WORD}@example.org/x and App\\Users\\Model and src/Users/list.ts\n',
            'rules/row.gbnf': 'root ::= token\ntoken ::= "a"\nsecret ::= [a-z]+\n',
            'procedures/half.py': 'def next_token(token: str, secret=None):\n    token = token.strip()\n    return token\n' + HALF})
        for name in ('imports', 'joints'):
            self.library('complete', f'engineering-libraries/{name}.json', '--write')
            self.assertEqual(self.library('check', name)['private'], [])
            self.library('build', name, self.place / f'{name}.zip')

    def test_private_text_of_a_program_a_manifest_and_a_binary_file(self):
        self.three()
        self.write({'procedures/half.py': '# password: geheim\nurl = "user token=abc"\ntoken = "abc"\n' + HALF,
                    'rules/retry.md': b'\0\1' + str(self.project).encode() + b'\0 /Users/other/x', 'examples/drop.md': 'A drop.\n'})
        for name in ('imports', 'joints', 'cables'):
            self.library('complete', f'engineering-libraries/{name}.json', '--write')
        self.assertEqual([row['line'] for row in self.library('check', 'joints')['private']], [1, 2, 3])
        self.assertEqual([(row['path'], row['line']) for row in self.library('check', 'imports')['private']], [('rules/retry.md', None)])
        path = self.project / 'engineering-libraries/cables.json'
        hidden = json.dumps(dict(json.loads(path.read_text()), title='See /Users/sample/x')).replace('/Users', '\\u002fUsers')
        clean = path.read_text()
        path.write_text(hidden)
        self.assertEqual([(row['path'], row['line']) for row in self.library('check', 'cables')['private']],
                         [('engineering-libraries/cables.json', None)])
        path.write_text(clean)
        path.write_text(json.dumps(dict(json.loads(path.read_text()), owner='sample@example.org'), indent=1))
        self.assertEqual([row['path'] for row in self.library('check', 'cables')['private']], ['engineering-libraries/cables.json'])

    def test_a_reserved_folder_and_an_inner_link(self):
        self.three()
        self.write({'node_modules/a.md': 'text\n'})
        (self.project / 'rules/link.md').symlink_to(self.project / 'rules/retry.md')
        self.manifest(dict(IMPORTS, members=[dict(id='local', kind='rule', path='node_modules/a.md'),
                                             dict(id='link', kind='rule', path='rules/link.md')]))
        reason = self.refused('build', 'imports', self.place / 'x.zip')
        self.assertIn('node_modules/a.md: the folder is reserved', reason)
        self.assertIn('rules/link.md: the path is a link', reason)

    def test_a_database_stays_with_its_owner(self):
        self.three()
        path = self.project / 'store.sqlite3'
        with sqlite3.connect(path) as connection:
            connection.execute('CREATE TABLE src_edition_evidence(rights_json TEXT)')
        connection.close()
        self.manifest(dict(IMPORTS, members=[*IMPORTS['members'], dict(id='facts', kind='knowledge', path='store.sqlite3')]))
        self.assertEqual(self.library('show', 'imports')['members'][2]['rights_in'], 'src_edition_evidence.rights_json')
        reply = self.library('build', 'imports', self.place / 'x.zip')
        self.assertEqual([row['path'] for row in reply['left_out']], ['store.sqlite3'])
        checked = self.library('check', self.place / 'x.zip')
        self.assertEqual((self.states(checked)['facts'], checked['usable']), ('absent', ['retry', 'row']))
        path.unlink()
        self.assertTrue(self.library('build', 'imports', self.place / 'y.zip')['left_out'])
        self.assertEqual((self.place / 'x.zip').read_bytes(), (self.place / 'y.zip').read_bytes())


class Package(Case):
    def copy(self):
        """Copy the listed files of the package to a disposable tree."""
        target = self.place / 'package'
        package = json.loads((ROOT / 'engineering-package.json').read_text())
        for name in package['files']:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, path)
        self.source = target
        return target, package

    def test_the_starter_libraries_agree_with_their_files(self):
        package = json.loads((ROOT / 'engineering-package.json').read_text())
        kinds, files = set(), set(package['files'])
        for name in package['libraries']:
            reply = self.library('check', ROOT / name)
            self.assertEqual((reply['problems'], reply['private']), ([], []), name)
            for row in (row for member in reply['members'] for row in member['files']):
                stored = row['path'].endswith('.sqlite3')
                self.assertEqual(row['state'] if not (stored and row['state'] == 'absent') else 'match', 'match', row)
                self.assertTrue(stored or row['path'] in files, row['path'])
            kinds.update(member['kind'] for member in reply['members'])
            self.assertIn(name, files)
        self.assertLessEqual({'procedure', 'rule', 'knowledge', 'terminology', 'grammar'}, kinds)

    def test_the_conversion_of_the_starter_set_runs_from_its_archive(self):
        self.library('build', 'unit-conversion', self.place / 'units.zip')
        with ZipFile(self.place / 'units.zip') as stream:
            stream.extractall(self.project)
        contract = json.loads((self.project / 'libraries/unit-conversion/contract.json').read_text())
        cases = json.loads((self.project / 'libraries/unit-conversion/cases.json').read_text())
        contract['cases'] += cases['cases']
        contract['definition']['counterexamples'] += cases['refused']
        done = self.run_script('eng_sk.py', 'stage', data=contract)
        reply = json.loads(done.stdout)
        self.assertEqual((len(reply['cases']), len(reply['counterexamples'])), (7, 3), done.stdout)

    def test_a_build_names_a_changed_member_and_a_package_without_libraries_works(self):
        target, package = self.copy()
        done = self.run_script('package.py', 'build', self.place / 'a.zip')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.states(self.library('check', 'software-engineering-knowledge')), {'knowledge': 'absent', 'rules': 'absent'})
        with (target / 'kb/units.py').open('a') as stream:
            stream.write('# changed\n')
        done = self.run_script('package.py', 'build', self.place / 'b.zip')
        self.assertEqual((done.returncode, (self.place / 'b.zip').exists()), (2, False))
        self.assertIn('kb/units.py: changed', done.stderr)
        self.assertIn('library complete libraries/unit-conversion.json --write', done.stderr)
        self.library('complete', target / 'libraries/unit-conversion.json', '--write')
        self.assertEqual(self.run_script('package.py', 'build', self.place / 'b.zip').returncode, 0)
        listed = list(package['files'])
        package['files'].remove('libraries/unit-conversion/cases.json')
        (target / 'engineering-package.json').write_text(json.dumps(package))
        done = self.run_script('package.py', 'build', self.place / 'd.zip')
        self.assertEqual((done.returncode, (self.place / 'd.zip').exists()), (2, False))
        self.assertIn('libraries/unit-conversion/cases.json: absent from files of engineering-package.json', done.stderr)
        package['files'] = listed
        package.pop('libraries')
        (target / 'engineering-package.json').write_text(json.dumps(package))
        self.assertEqual(self.library('catalogue')['libraries'], [])
        self.assertEqual(self.run_script('package.py', 'build', self.place / 'c.zip').returncode, 0)
        package['libraries'] = 'libraries'
        (target / 'engineering-package.json').write_text(json.dumps(package))
        self.three()
        reply = self.library('catalogue')
        self.assertEqual((len(reply['libraries']), reply['unreadable'][0]['manifest']), (3, 'engineering-package.json'))


if __name__ == '__main__':
    unittest.main()
