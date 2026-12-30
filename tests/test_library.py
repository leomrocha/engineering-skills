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
        done = self.run_script('package.py', 'library', 'catalogue', '--subject', ' ')
        self.assertIn('expected a word', done.stderr)
        self.assertEqual((done.returncode, json.loads(done.stdout)['total']), (0, self.library('catalogue')['total']))
        # Without a word the reply also holds a library that states no subject.
        self.manifest({name: value for name, value in CABLES.items() if name != 'subjects'})
        self.assertEqual([row['id'] for row in self.own(self.library('catalogue', '--subject', ' '))], ['cables', 'imports', 'joints'])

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


class Requirements(Case):
    """The required libraries of a library. Each file and each statement is invented."""

    def put(self, ident, version='1', *, requires=(), name=None, members=None, files=None, **fields):
        """Write one library with the digests of its files. Without `members` it holds one rule."""
        self.write({'notes/rule.md': 'An invented rule.\n', **(files or {})})
        members = members or [dict(id='rule', kind='rule', path='notes/rule.md')]
        spec = dict(format_version=1, id=ident, members=members, **fields)
        if version is not None:
            spec['version'] = version
        if requires is not None:
            spec['requires'] = [dict(library=row) if isinstance(row, str) else row for row in requires]
        names = [row['path'] for row in members]
        for row in members:
            if row['kind'] == 'procedure':
                names.append(json.loads((self.project / row['path']).read_text())['entry'])
        spec.setdefault('files', {item: sha256(self.project / item) for item in names})
        self.write({f'engineering-libraries/{name or ident}.json': json.dumps(spec)})
        return self.project / f'engineering-libraries/{name or ident}.json'

    def tool(self, ident, version='1', *, member='convert', interface=None, entry=HALF, **fields):
        """Write a library with one procedure. `interface` is the statement of its contract."""
        definition = {key: value for key, value in CONTRACT['definition'].items() if key != 'interface'}
        if interface:
            definition['interface'] = interface
        folder = f"tools/{fields.get('name') or ident}"
        contract = dict(CONTRACT, operation=f'{ident}-{member}', entry=f'{folder}/run.py', definition=definition)
        return self.put(ident, version, members=[dict(id=member, kind='procedure', path=f'{folder}/tool.json')],
                        files={f'{folder}/run.py': entry, f'{folder}/tool.json': json.dumps(contract)}, **fields)

    def resolve(self, *args):
        reply = self.library('resolve', *args)
        self.assertEqual(set(reply), {
            'id', 'version', 'digest', 'origin', 'manifest', 'flags', 'combination', 'libraries', 'requirements', 'problems',
            'units', 'cycles', 'unused', 'unreadable', 'authority'})
        return reply

    def result(self, reply):
        return reply['flags']['result'], reply['flags']['information']

    def missing(self, reply):
        return [(row['field'], row['id']) for row in reply['flags']['missing']]

    def kinds(self, reply):
        return {row['library']: row['kind'] for row in reply['problems']}

    def row(self, reply, source, library):
        return next(row for row in reply['requirements'] if (row['from'], row['library']) == (source, library))

    def chosen(self, reply):
        return {row['id']: row for row in reply['libraries']}

    # Requirement 72: recursive dependencies.

    def test_each_library_of_several_levels_has_its_paths(self):
        self.put('reaction', requires=['quantity', dict(library='energy', reason='states the heat')])
        self.put('quantity', requires=['algebra'])
        self.put('energy', requires=['algebra', 'quantity'])
        self.put('algebra')
        self.put('bridge', requires=['absent-steel'])
        reply = self.resolve('reaction')
        self.assertEqual((self.result(reply), reply['problems'], reply['cycles']), (('PASS', 'COMPLETE'), [], []))
        self.assertEqual(reply['units'], [['algebra'], ['quantity'], ['energy'], ['reaction']])
        self.assertEqual([row['id'] for row in reply['libraries']], ['algebra', 'quantity', 'energy', 'reaction'])
        rows = self.chosen(reply)
        self.assertEqual(rows['reaction']['paths'], [['reaction']])
        self.assertEqual(sorted(rows['algebra']['paths']), [['reaction', 'energy', 'algebra'], ['reaction', 'quantity', 'algebra']])
        self.assertEqual(sorted(rows['quantity']['paths']), [['reaction', 'energy', 'quantity'], ['reaction', 'quantity']])
        self.assertEqual(self.row(reply, 'reaction', 'energy')['reason'], 'states the heat')
        self.assertEqual({row['state'] for row in reply['requirements']}, {'met'})
        self.assertEqual({row['validity'] for row in reply['flags']['validity']}, {'NO_DATE_IN_SOURCE'})
        self.assertRegex(reply['combination'], '^[0-9a-f]{64}$')

    def test_a_cycle_is_one_unit_and_no_error(self):
        self.put('valve', requires=['pump', 'seal'])
        self.put('pump', requires=['pipe'])
        self.put('pipe', requires=['valve', 'pump'])
        self.put('seal')
        reply = self.resolve('valve')
        self.assertEqual((self.result(reply), reply['units']), (('PASS', 'COMPLETE'), [['seal'], ['pipe', 'pump', 'valve']]))
        self.assertEqual(reply['cycles'], [['pump', 'pipe', 'pump'], ['valve', 'pump', 'pipe', 'valve']])
        self.assertEqual(self.chosen(reply)['valve']['paths'], [['valve', 'pump', 'pipe', 'valve']])

    def test_a_library_that_names_itself(self):
        self.put('parser', requires=[dict(library='parser', versions=['1'])])
        reply = self.resolve('parser')
        self.assertEqual((self.result(reply)[0], reply['cycles'], reply['units']), ('PASS', [['parser', 'parser']], [['parser']]))
        self.put('parser', requires=[dict(library='parser', versions=['2'])])
        reply = self.resolve('parser')
        self.assertEqual((self.result(reply)[0], reply['combination'], self.kinds(reply)), ('CONFLICT', None, {'parser': 'conflict'}))

    def test_a_chain_longer_than_the_recursion_limit(self):
        count = sys.getrecursionlimit() + 200
        for index in range(count):
            self.put(f'step{index}', requires=[f'step{(index + 1) % count}'])
        reply = self.resolve('step0')
        self.assertEqual((self.result(reply)[0], len(reply['libraries']), len(reply['units'])), ('PASS', count, 1))
        self.assertEqual([len(steps) for steps in reply['cycles']], [count + 1])
        self.put(f'step{count - 1}')
        reply = self.resolve('step0')
        self.assertEqual((len(reply['units']), reply['units'][0], reply['cycles']), (count, [f'step{count - 1}'], []))

    def test_a_graph_with_many_paths_stays_small(self):
        for level in range(30):  # 2 ** 30 paths lead to the last library.
            for side in 'ab':
                self.put(f'layer{level}{side}', requires=[f'layer{level + 1}a', f'layer{level + 1}b'] if level < 29 else ())
        self.put('network', requires=['layer0a', 'layer0b'])
        reply = self.resolve('network')
        self.assertEqual((self.result(reply)[0], len(reply['libraries']), len(reply['requirements'])), ('PASS', 61, 118))
        self.assertEqual([len(steps) for steps in self.chosen(reply)['layer29b']['paths']], [31, 31])

    def test_the_order_of_the_statements_decides_nothing(self):
        def write(turn):
            self.put('motor', requires=['coil', dict(library='wire', versions=['1', '2']), 'frame'][::turn])
            self.put('coil', requires=[dict(library='wire', versions=['2', '3'])])
            self.put('frame', requires=[dict(library='paint', versions=['9'])])
            for version, name in list(zip('123', ('x', 'y', 'z') if turn == 1 else ('z', 'y', 'x'))):
                self.put('wire', version, name=name)
            self.put('paint', '8')
            reply = self.resolve('motor')
            return (self.result(reply), self.kinds(reply), reply['units'], self.chosen(reply)['wire']['version'],
                    sorted((row['from'], row['library'], row['state']) for row in reply['requirements']))
        first = write(1)
        self.assertEqual(first, write(-1))
        self.assertEqual((first[0][0], first[1], first[3]), ('FAIL', {'paint': 'not_met'}, '2'))

    # Requirement 73: reuse of the libraries and procedures of this computer.

    def test_a_library_of_the_package_meets_a_requirement(self):
        self.put('survey', requires=[dict(library='unit-conversion', members=['convert-unit'])])
        self.put('unrelated', requires=['survey'])
        reply = self.resolve('survey')
        self.assertEqual((self.result(reply)[0], sorted(self.chosen(reply))), ('PASS', ['survey', 'unit-conversion']))
        row = self.chosen(reply)['unit-conversion']
        self.assertEqual(row['origin'], 'package')
        self.assertEqual([item['needed'] for item in row['members'] if item['id'] == 'convert-unit'], [True])

    def test_a_stored_procedure_is_named_with_its_active_state(self):
        self.tool('gauge', interface=dict(revision=1, supports=[1]))
        self.put('inspection', requires=['gauge'])
        member = self.chosen(self.resolve('inspection'))['gauge']['members'][0]
        self.assertEqual((member['registered'], member['interface']), ([], dict(revision=1, supports=[1])))
        contract = json.loads((self.project / 'tools/gauge/tool.json').read_text())
        staged = json.loads(self.run_script('eng_sk.py', 'stage', data=contract).stdout)
        found = lambda: self.chosen(self.resolve('inspection'))['gauge']['members'][0]['registered']
        self.assertEqual(found(), [dict(revision=staged['revision'], active=False)])
        done = self.run_script('eng_sk.py', 'activate', 'gauge-convert', staged['revision'], '--reviewer', 'reviewer')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(found(), [dict(revision=staged['revision'], active=True)])

    def test_a_library_outside_the_project_enters_with_use_only(self):
        self.put('solder', requires=['alloy'])
        path = self.put('alloy')
        archive = self.place / 'alloy.zip'
        self.library('build', 'alloy', archive)
        path.unlink()
        self.assertEqual(self.kinds(self.resolve('solder')), {'alloy': 'absent'})
        reply = self.resolve('solder', '--use', archive)
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['alloy']['origin'], reply['unused']), ('PASS', 'archive', []))
        reply = self.resolve(archive, '--use', 'solder')
        self.assertEqual((reply['origin'], sorted(self.chosen(reply)), reply['unused']), ('archive', ['alloy'], ['solder']))

    def test_equal_manifests_are_one_provider_and_an_intact_place_serves(self):
        self.put('ledger', requires=['tax'])
        path = self.put('tax')
        self.put('tax', name='copy')
        reply = self.resolve('ledger')
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['tax']['also_in']),
                         ('PASS', [dict(manifest='engineering-libraries/tax.json', origin='project')]))
        # The project holds the manifest of the package without the files of its members.
        path.unlink()
        self.write({'engineering-libraries/units.json': (ROOT / 'libraries/unit-conversion.json').read_bytes()})
        self.put('ledger', requires=['unit-conversion'])
        reply = self.resolve('ledger')
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['unit-conversion']['origin']), ('PASS', 'package'))
        reply = self.resolve('ledger', '--use', 'engineering-libraries/units.json')
        self.assertEqual((self.result(reply)[0], self.kinds(reply)), ('FAIL', {'unit-conversion': 'not_met'}))

    def test_two_fitting_libraries_stay_an_open_choice(self):
        self.put('orbit', requires=[dict(library='gravity', versions=['1', '2'])])
        self.put('gravity', '1', name='g1', requires=['time'])
        self.put('gravity', '2', name='g2')
        self.put('gravity', '3', name='g3')
        reply = self.resolve('orbit')
        self.assertEqual((self.result(reply), reply['combination'], sorted(self.chosen(reply))),
                         (('INCONCLUSIVE', 'COMPLETE'), None, ['orbit']))
        self.assertEqual(self.row(reply, 'orbit', 'gravity')['state'], 'choice')
        choices = reply['problems'][0]['choices']
        self.assertEqual([(row['version'], row['result']) for row in choices], [('1', 'FAIL'), ('2', 'PASS')])
        self.assertIn('time', choices[0]['problems'][0])
        reply = self.resolve('orbit', '--use', choices[1]['digest'])
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['gravity']['version']), ('PASS', '2'))
        again = self.resolve('orbit', *(item for row in reply['libraries'] for item in ('--use', row['digest'])))
        self.assertEqual(again['combination'], reply['combination'])
        reply = self.resolve('orbit', '--use', 'engineering-libraries/g3.json')
        self.assertEqual((self.result(reply)[0], self.kinds(reply)), ('CONFLICT', {'gravity': 'conflict'}))

    def test_a_choice_names_only_the_problems_that_it_adds(self):
        def size(count):
            self.put('orbit', requires=['time', *(f'body{index}' for index in range(count))])
            for index in range(count):
                for version in '12':
                    self.put(f'body{index}', version, name=f'body{index}-{version}', requires=['mass'] if version == '2' else ())
            reply = self.resolve('orbit')
            choices = [item['choices'] for item in reply['problems'] if item['kind'] == 'choice']
            self.assertEqual((self.kinds(reply)['time'], len(choices)), ('absent', count))
            for first, second in choices:
                self.assertEqual((first['result'], first['problems'], second['result']), ('FAIL', [], 'FAIL'))
                self.assertEqual([('mass' in text, 'time' in text) for text in second['problems']], [(True, False)])
            return len(json.dumps(reply))
        self.assertLess(size(40), 5 * size(10))

    def test_a_broken_library_leaves_the_intact_one_as_the_only_provider(self):
        self.put('survey', requires=['datum'])
        for number in '12':
            self.put('datum', number, name=f'd{number}', files={f'notes/{number}.md': number},
                     members=[dict(id='point', kind='knowledge', path=f'notes/{number}.md')])
        (self.project / 'notes/1.md').write_text('changed')
        reply = self.resolve('survey')
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['datum']['version']), ('PASS', '2'))
        self.assertEqual([(row['state'], row['reasons']) for row in self.row(reply, 'survey', 'datum')['providers']],
                         [('does_not_fit', ['member point: notes/1.md: changed']), ('fits', [])])

    # Requirement 81: compatibility of the interfaces.

    def need(self, revisions, member='convert', **fields):
        self.put('flange', requires=[dict(library='length', **fields)],
                 interfaces=[dict(id=f'length/{member}', revisions=revisions), dict(id='Invented gauge format', revisions=[7])])

    def test_the_interface_revision_decides_beside_the_version(self):
        for interface, revisions, result, state in (
                (dict(revision=2, supports=[1, 2]), [1], 'PASS', 'met'), (dict(revision=2, supports=[2]), [1], 'FAIL', 'not_met'),
                (dict(revision=3), [3, 4], 'PASS', 'met'), (dict(revision=2), [1], 'UNKNOWN', 'unknown'),
                (None, [1], 'UNKNOWN', 'unknown')):
            with self.subTest(interface=interface, revisions=revisions):
                self.tool('length', interface=interface)
                self.need(revisions, versions=['1'])
                reply = self.resolve('flange')
                row = self.row(reply, 'flange', 'length')
                self.assertEqual((self.result(reply)[0], row['state'], row['interfaces']), (result, state, {'convert': revisions}))
                if result == 'UNKNOWN':
                    field = 'interface.supports of convert' if interface else 'interface revision of convert'
                    self.assertEqual((self.missing(reply), row['providers'][0]['missing']), ([(field, 'length')], [field]))
                    self.assertIsNotNone(reply['combination'])
                if result == 'FAIL':
                    self.assertIn('interface revision 2 of convert, supported 2, required 1', row['providers'][0]['reasons'])

    def test_an_interface_that_no_reader_can_use(self):
        path = self.project / 'tools/length/tool.json'
        for stated, rule in ((dict(revision='two'), 'interface.revision'), (dict(revision=2, supports='all'), 'interface.supports'),
                             (dict(supports=[1]), 'interface.revision'), (None, 'definition.interface')):
            with self.subTest(stated=stated):
                self.tool('length')
                contract = json.loads(path.read_text())
                contract['definition']['interface'] = stated
                path.write_text(json.dumps(contract))
                self.library('complete', 'engineering-libraries/length.json', '--write')
                self.need([1])
                reply = self.resolve('flange')
                self.assertEqual((self.result(reply), self.missing(reply)),
                                 (('UNKNOWN', 'INCOMPLETE'), [('interface revision of convert', 'length')]))
                reason = reply['problems'][0]['reasons'][0]
                self.assertIn('interface of convert not readable: ', reason)
                self.assertIn(rule, reason)
                self.assertNotIn('not stated', reason)
                self.assertIsNone(self.chosen(reply)['length']['members'][0]['interface'])

    def test_a_member_without_an_interface_and_an_absent_member(self):
        self.put('length')
        self.need([1], 'rule')
        reply = self.resolve('flange')
        self.assertEqual(self.result(reply)[0], 'FAIL')
        self.assertIn('the kind rule has no interface', reply['problems'][0]['reasons'][0])
        self.put('metric', members=[dict(id='convert', kind='rule', path='notes/rule.md')])
        self.need([1], members=['convert'])
        reply = self.resolve('flange')
        row = self.row(reply, 'flange', 'length')
        self.assertEqual((row['state'], row['providers'][0]['reasons'], row['same_member']),
                         ('not_met', ['member convert: absent'], ['metric/convert']))

    def test_an_interface_on_a_library_that_another_one_requires(self):
        self.tool('length', interface=dict(revision=2, supports=[2]))
        self.put('gasket', requires=['length'])
        self.put('flange', interfaces=[dict(id='length/convert', revisions=[1])])
        reply = self.resolve('flange')
        row = self.row(reply, 'flange', 'length')
        self.assertEqual((self.result(reply)[0], row['state'], row['left_out']), ('PASS', 'left_out', 'interface only'))
        self.put('flange', requires=['gasket'], interfaces=[dict(id='length/convert', revisions=[1])])
        self.assertEqual(self.kinds(self.resolve('flange')), {'length': 'not_met'})
        for requires, result in (((), 'PASS'), (['gasket'], 'UNKNOWN')):  # A row with a wrong value counts in the same cases.
            self.put('flange', requires=requires, interfaces=[dict(id='length/convert', revisions='1')])
            reply = self.resolve('flange')
            self.assertEqual((self.result(reply), self.missing(reply)),
                             ((result, 'INCOMPLETE'), [('interfaces[0].revisions', 'flange')]))

    # Failures and their recovery.

    def test_an_absent_library_keeps_the_other_ones(self):
        self.put('circuit', requires=['resistor', dict(library='diode', members=['curve'])])
        self.put('resistor', requires=['ohm'])
        self.put('ohm')
        self.put('lamp', requires=['ohm'])
        self.write({'engineering-libraries/broken.json': '{"id": '})
        reply = self.resolve('circuit')
        self.assertEqual((self.result(reply), reply['combination']), (('FAIL', 'INCOMPLETE'), None))
        self.assertEqual((sorted(self.chosen(reply)), self.kinds(reply)), (['circuit', 'ohm', 'resistor'], {'diode': 'absent'}))
        self.assertEqual(reply['flags']['missing'][0], dict(field='library', id='diode', affects='circuit > diode'))
        self.assertIn(('readable manifest', 'engineering-libraries/broken.json'), self.missing(reply))
        self.assertEqual(reply['problems'][0]['needs'][0]['path'], ['circuit', 'diode'])
        other = self.resolve('lamp')
        self.assertEqual((self.result(other), len(other['unreadable'])), (('PASS', 'COMPLETE'), 1))
        self.put('diode', members=[dict(id='curve', kind='knowledge', path='notes/rule.md')])
        self.assertEqual(self.result(self.resolve('circuit')), ('PASS', 'COMPLETE'))

    def test_versions_that_disagree(self):
        self.put('engine', requires=[dict(library='fuel', versions=['1']), 'injector', 'oil'])
        self.put('injector', requires=[dict(library='fuel', versions=['2'])])
        self.put('oil')
        reply = self.resolve('engine')
        self.assertEqual((self.result(reply)[0], self.kinds(reply)), ('CONFLICT', {'fuel': 'conflict'}))
        for version in '12':
            self.put('fuel', version, name=f'fuel{version}')
        reply = self.resolve('engine')
        self.assertEqual((self.result(reply)[0], reply['combination'], sorted(self.chosen(reply))),
                         ('CONFLICT', None, ['engine', 'injector', 'oil']))
        self.assertEqual([(row['path'], row['versions']) for row in reply['problems'][0]['needs']],
                         [(['engine', 'fuel'], ['1']), (['engine', 'injector', 'fuel'], ['2'])])
        self.assertEqual({row['state'] for row in reply['requirements'] if row['library'] == 'fuel'}, {'conflict'})
        self.assertEqual(self.result(self.resolve('oil')), ('PASS', 'COMPLETE'))
        self.put('injector', requires=[dict(library='fuel', versions=['2', '1'])])
        reply = self.resolve('engine')
        self.assertEqual((self.result(reply)[0], self.chosen(reply)['fuel']['version']), ('PASS', '1'))

    def test_members_that_no_single_library_holds_are_a_conflict(self):
        self.put('report', requires=[dict(library='chart', members=['bar']), 'table'])
        self.put('table', requires=[dict(library='chart', members=['line'])])
        for number, member in enumerate(('bar', 'line')):
            self.put('chart', name=member, members=[dict(id=member, kind='example', path='notes/rule.md')])
        reply = self.resolve('report')
        self.assertEqual((self.result(reply)[0], self.kinds(reply)), ('CONFLICT', {'chart': 'conflict'}))

    def test_the_given_library_is_the_only_provider_of_its_id(self):
        self.put('compiler', '1', requires=['linker'])
        self.put('linker', requires=[dict(library='compiler', versions=['2'])])
        second = self.put('compiler', '2', name='second', requires=['linker'])
        reply = self.resolve('engineering-libraries/compiler.json')
        self.assertEqual((self.result(reply)[0], reply['version'], self.kinds(reply)), ('CONFLICT', '1', {'compiler': 'conflict'}))
        self.assertEqual(self.result(self.resolve(second))[0], 'PASS')

    def test_a_changed_or_absent_file_of_a_needed_member(self):
        self.tool('length')
        self.put('plate', requires=['length', 'colour'])
        self.put('colour')
        script = self.project / 'tools/length/run.py'
        for change, word in ((lambda: script.write_text('print(1)\n'), 'changed'), (script.unlink, 'absent')):
            change()
            reply = self.resolve('plate')
            self.assertEqual((self.result(reply), self.kinds(reply)), (('FAIL', 'INCOMPLETE'), {'length': 'not_met'}))
            self.assertIn(f'member convert: tools/length/run.py: {word}', reply['problems'][0]['reasons'][0])
            self.assertIn('colour', self.chosen(reply))
            own = self.resolve('length')
            self.assertEqual((self.result(own)[0], self.kinds(own), own['libraries'][0]['members'][0]['state']),
                             ('FAIL', {'length': 'not_met'}, word))
            self.assertEqual(self.result(self.resolve('colour'))[0], 'PASS')
        script.write_text(HALF)
        self.assertEqual(self.result(self.resolve('plate')), ('PASS', 'COMPLETE'))

    def test_a_refused_file_keeps_its_reason(self):
        self.put('colour', files={'notes/colour.md': 'red'}, members=[dict(id='colour', kind='rule', path='notes/colour.md')])
        self.put('length')
        rule, outside = self.project / 'notes/rule.md', self.place / 'outside.md'
        outside.write_bytes(rule.read_bytes())
        rule.unlink()
        rule.symlink_to(outside)
        self.assertEqual(self.result(self.resolve('colour'))[0], 'PASS')
        checked = self.library('check', 'length')['members'][0]['files'][0]['reason']
        self.assertEqual(checked, 'the link leaves the folder of the library')
        self.assertIn(f'member rule: notes/rule.md: refused: {checked}', ' '.join(self.resolve('length')['problems'][0]['reasons']))
        rule.unlink()
        rule.write_bytes(outside.read_bytes())
        self.assertEqual(self.result(self.resolve('length'))[0], 'PASS')

    def test_a_defect_of_a_member_that_nobody_needs(self):
        self.put('length', files={'notes/extra.md': 'x', 'notes/case.md': 'y'}, members=[
            dict(id='rule', kind='rule', path='notes/rule.md'), dict(id='extra', kind='example', path='notes/extra.md', optional=True),
            dict(id='case', kind='check', path='notes/case.md', phase='check')])
        self.put('plate', requires=['length'])
        self.put('plan', requires=[dict(library='length', members=['extra'])])
        for name in ('extra', 'case'):
            (self.project / f'notes/{name}.md').write_text('changed')
        reply = self.resolve('plate')
        self.assertEqual([(row['id'], row['needed'], row['state']) for row in self.chosen(reply)['length']['members']],
                         [('rule', True, 'complete'), ('extra', False, 'changed'), ('case', False, 'changed')])
        self.assertEqual(self.result(reply), ('PASS', 'COMPLETE'))
        self.assertEqual(self.result(self.resolve('plan'))[0], 'FAIL')
        self.assertEqual(self.result(self.resolve('plate', '--phase', 'check'))[0], 'FAIL')

    def test_wrong_arguments(self):
        self.put('plate')
        self.assertIn('0' * 64, self.refused('resolve', 'plate', '--use', '0' * 64))
        self.assertIn('unknown library', self.refused('resolve', 'nothing'))
        self.put('screw')
        for value, reason in (('nothing', 'unknown library'), ('broken.zip', 'unreadable archive'), ('broken.json', 'no readable JSON'),
                              ('0' * 64, 'no local library'), ('long-name-' * 9 + 'end.zip', 'unreadable archive')):
            self.write({} if '.' not in value else {value: '{'})
            message = self.refused('resolve', 'plate', '--use', 'screw', '--use', value)
            self.assertIn(f'--use {value}: ', message)
            self.assertIn(reason, message)
        self.assertNotEqual(self.run_script('package.py', 'library', 'resolve', 'plate', '--phase', 'use').returncode, 0)
        self.assertEqual(self.result(self.resolve('plate'))[0], 'PASS')

    # Missing information.

    def test_an_absent_statement_is_named_and_removes_no_provider(self):
        self.put('soil', requires=[dict(library='grain', versions=['1']), 'water'])
        self.put('grain', None)
        self.put('water', None, requires=None)
        reply = self.resolve('soil')
        self.assertEqual((self.result(reply), self.kinds(reply)), (('UNKNOWN', 'INCOMPLETE'), {'grain': 'unknown'}))
        self.assertEqual(self.missing(reply), [('version', 'grain'), ('requires', 'water')])
        self.assertIsNotNone(reply['combination'])
        self.assertEqual(self.result(self.resolve('water')), ('PASS', 'INCOMPLETE'))
        self.put('grain', '1', name='stated')
        reply = self.resolve('soil')
        self.assertEqual((self.result(reply)[0], self.kinds(reply), [row['result'] for row in reply['problems'][0]['choices']]),
                         ('UNKNOWN', {'grain': 'choice'}, ['UNKNOWN', 'PASS']))

    def test_a_requirement_that_no_reader_can_use(self):
        self.put('grain')
        for row, place, result in (
                (dict(library='No ID'), 'requires[1].library', 'UNKNOWN'), ('grain', 'requires[1]', 'UNKNOWN'),
                (dict(library='grain', versions='1'), 'requires[1].versions', 'UNKNOWN'),
                (dict(library='grain', optional='yes'), 'requires[1].optional', 'UNKNOWN'),
                (dict(library='grain', reason=5), 'requires[1].reason', 'PASS'),
                (dict(library='grain', version='2'), 'requires[1].version', 'PASS'),
                (dict(library='No ID', optional=True), 'requires[1].library', 'PASS'),
                (dict(library='grain', versions='1', optional=True), 'requires[1].versions', 'PASS')):
            with self.subTest(place=place, row=row):
                path = self.put('soil', requires=['grain'])
                spec = json.loads(path.read_text())
                spec['requires'].append(row)
                path.write_text(json.dumps(spec))
                reply = self.resolve('soil')
                self.assertEqual((self.result(reply), self.missing(reply)), ((result, 'INCOMPLETE'), [(place, 'soil')]))
                self.assertIn('grain', self.chosen(reply))
        spec['requires'] = 'grain'
        path.write_text(json.dumps(spec))
        self.assertEqual(self.result(self.resolve('soil'))[0], 'UNKNOWN')
        self.put('soil', requires=['grain'], interfaces=[dict(id='grain/rule', revisions='1')])
        self.assertEqual(self.missing(self.resolve('soil')), [('interfaces[0].revisions', 'soil')])

    def test_a_file_without_a_digest_stays_usable(self):
        self.put('grain', files={}, **{'members': [dict(id='rule', kind='rule', path='notes/rule.md')]})
        path = self.project / 'engineering-libraries/grain.json'
        spec = json.loads(path.read_text())
        spec['files'] = {}
        path.write_text(json.dumps(spec))
        self.put('soil', requires=['grain'])
        reply = self.resolve('soil')
        self.assertEqual((self.result(reply), self.missing(reply)),
                         (('PASS', 'INCOMPLETE'), [('digest of notes/rule.md', 'grain')]))

    # Optional requirements and phases.

    def test_an_optional_requirement_without_use_never_changes_the_result(self):
        self.put('valve', requires=[dict(library='plot', versions=['2'], optional=True), dict(library='sound', optional=True), 'seal'])
        self.put('seal')
        self.put('plot', '1', requires=['colour'])
        self.put('colour')
        reply = self.resolve('valve')
        self.assertEqual((self.result(reply), sorted(self.chosen(reply))), (('PASS', 'COMPLETE'), ['seal', 'valve']))
        self.assertEqual([(row['state'], row['left_out']) for row in reply['requirements']],
                         [('left_out', 'optional'), ('left_out', 'optional'), ('met', None)])
        # Another library needs the same one: the optional requirement removes no provider, also when --use repeats the choice.
        self.put('seal', requires=['plot'])
        reply = self.resolve('valve')
        self.assertEqual((self.result(reply)[0], self.row(reply, 'valve', 'plot')['state']), ('PASS', 'not_met'))
        again = self.resolve('valve', *(item for row in reply['libraries'] for item in ('--use', row['digest'])))
        self.assertEqual((self.result(again)[0], again['combination'], self.row(again, 'valve', 'plot')['state']),
                         ('PASS', reply['combination'], 'not_met'))

    def test_a_selected_optional_library_that_fits(self):
        self.put('valve', requires=[dict(library='plot', versions=['1'], optional=True), 'seal'])
        self.put('seal')
        self.put('plot', '1', requires=['colour'])
        self.put('colour')
        reply = self.resolve('valve', '--use', 'plot')
        self.assertEqual((self.result(reply), sorted(self.chosen(reply))),
                         (('PASS', 'COMPLETE'), ['colour', 'plot', 'seal', 'valve']))
        row = self.row(reply, 'valve', 'plot')
        self.assertEqual((row['state'], row['left_out'], reply['unused']), ('met', None, []))

    def test_a_selected_optional_library_that_does_not_fit(self):
        def valve(**fields):
            self.put('valve', requires=[dict(library='length', optional=True, **fields), 'seal'],
                     interfaces=[dict(id='length/convert', revisions=[1])])
        self.put('seal')
        cases = (
            ('version', dict(versions=['1']), '5', dict(revision=1), 'CONFLICT', 'conflict', 'version 5, required 1'),
            ('interface', {}, '1', dict(revision=2, supports=[2]), 'FAIL', 'not_met', 'interface revision 2 of convert'),
            ('member', dict(members=['draw']), '1', dict(revision=1), 'FAIL', 'not_met', 'member draw: absent'),
            ('no version', dict(versions=['1']), None, dict(revision=1), 'UNKNOWN', 'unknown', 'version not stated'),
            ('unreadable row', dict(versions='1'), '1', dict(revision=1), 'UNKNOWN', 'unknown', 'requires[0].versions'))
        for name, fields, version, interface, result, state, reason in cases:
            with self.subTest(name):
                valve(**fields)
                self.tool('length', version, interface=interface)
                self.assertEqual(self.result(self.resolve('valve'))[0], 'PASS')
                reply = self.resolve('valve', '--use', 'length')
                self.assertEqual((self.result(reply)[0], self.row(reply, 'valve', 'length')['state']), (result, state))
                self.assertIn(reason, ' '.join(reply['problems'][0]['reasons']))
                self.assertEqual((reply['combination'] is None, 'seal' in self.chosen(reply)), (result != 'UNKNOWN', True))
        valve()
        self.tool('length', interface=dict(revision=1))
        (self.project / 'tools/length/run.py').write_text('print(1)\n')
        self.assertEqual((self.result(self.resolve('valve'))[0], self.kinds(self.resolve('valve', '--use', 'length'))),
                         ('PASS', {'length': 'not_met'}))

    def test_two_optional_libraries_that_need_each_other(self):
        self.put('valve', requires=[dict(library='plot', versions=['2'], optional=True), dict(library='sound', optional=True)])
        self.put('plot', requires=['sound'])
        self.put('sound', requires=['plot'])
        self.assertEqual(self.result(self.resolve('valve', '--use', 'plot'))[0], 'CONFLICT')
        first = self.resolve('valve', '--use', 'sound')
        both = self.resolve('valve', '--use', 'sound', '--use', 'plot')
        self.assertEqual((self.result(first)[0], self.result(both)[0], both['combination']), ('PASS', 'PASS', first['combination']))

    def test_a_phase_is_followed_on_request(self):
        self.put('valve', requires=[dict(library='bench', phase='check'), dict(library='press', phase='build'),
                                    dict(library='seal', phase='use')])
        self.put('seal')
        self.put('bench')
        reply = self.resolve('valve')
        self.assertEqual((self.result(reply)[0], [row['left_out'] for row in reply['requirements']]),
                         ('PASS', ['phase check', 'phase build', None]))
        reply = self.resolve('valve', '--phase', 'check')
        self.assertEqual((self.result(reply)[0], sorted(self.chosen(reply))), ('PASS', ['bench', 'seal', 'valve']))
        self.assertEqual(self.kinds(self.resolve('valve', '--phase', 'check', '--phase', 'build')), {'press': 'absent'})
        # A requirement of another phase says nothing on a library that the combination already holds.
        self.put('valve', requires=['seal', dict(library='seal', phase='build', versions=['9'])])
        reply = self.resolve('valve')
        self.assertEqual((self.result(reply)[0], [row['state'] for row in reply['requirements']]), ('PASS', ['met', 'left_out']))
        self.assertEqual(self.kinds(self.resolve('valve', '--phase', 'build')), {'seal': 'not_met'})

    def test_the_command_writes_nothing_and_starts_nothing(self):
        self.tool('length', entry='open("started", "w").write("x")\n')
        self.put('plate', requires=['length'])

        def files():
            return {str(path): path.read_bytes() for path in self.place.rglob('*') if path.is_file()}
        before = files()
        self.assertIn('no permission', self.resolve('plate')['authority'])
        self.assertEqual(files(), before)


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
            ('\\\\server\\plans', rule), ('"\\\\\\\\server\\\\plans"', rule), ('/mnt/plans/a.csv', rule), ('/var/log/pump.log', rule),
            ('AKIA' + 'AB12' * 4, 'an access value'),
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


class Sharing(Case):
    """Two projects with two home folders. `giver` selects and packs, `taker` imports, tests and activates."""

    def setUp(self):
        super().setUp()
        self.projects = {}
        for name in ('taker', 'giver'):
            home = self.place / name
            project = home / 'work/project'
            project.mkdir(parents=True)
            self.projects[name] = project, dict(self.env, HOME=str(home / 'user'), XDG_STATE_HOME=str(home / 'state'),
                                                XDG_CONFIG_HOME=str(home / 'config'))
        self.enter('giver')

    def enter(self, name):
        self.project, self.env = self.projects[name]

    def content(self, folder):
        return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob('*') if path.is_file()}

    def packed(self, name='joints', *members, archive=None):
        """Pack a library of the three subjects in the first project, and enter the second one."""
        self.enter('giver')
        if not (self.project / 'engineering-libraries').exists():
            self.three()
        archive = self.place / (archive or f'{name}.zip')
        reply = self.library('build', name, archive, *(value for member in members for value in ('--member', member)))
        self.enter('taker')
        return archive, reply

    def eng(self, *args, data=None):
        done = self.run_script('eng_sk.py', *args, data=data)
        return json.loads(done.stdout) if done.stdout.strip() else dict(reason=done.stderr)

    def shim(self, number, gap=8):
        reply = self.eng('execute', 'shim-thickness', data=dict(request_id=f'r{number}', conditions={},
                                                                input=dict(gap=dict(value=gap, unit='mm'))))
        return (reply.get('result') or {}).get('shim') if reply.get('status') == 'VERIFIED' else None

    def own_procedure(self, factor=4, **fields):
        """Give the project an own procedure of the same operation in a file with the same path, and activate it."""
        contract = dict(CONTRACT, cases=[dict(CONTRACT['cases'][0], expected={'shim': 4 / factor})], **fields)
        self.write({'procedures/half.py': HALF.replace('/ 2', f'/ {factor}'), 'terms/joints.json': '{"shim": "own text"}\n'})
        revision = self.eng('stage', data=contract)['revision']
        self.assertEqual(self.eng('activate', 'shim-thickness', revision, '--reviewer', 'reviewer')['revision'], revision)
        return revision

    # Export of the selected members.

    def test_the_archive_holds_the_selected_members_only(self):
        for name, member, files, omitted in (
                ('joints', 'shim', {'LICENSE', 'procedures/half.py', 'procedures/shim.json'}, ['terms']),
                ('imports', 'row', {'rules/row.gbnf'}, ['retry']), ('cables', 'drop', {'examples/drop.md'}, ['shared'])):
            archive, reply = self.packed(name, member)
            self.assertEqual((reply['members'], reply['omitted']), ([member], omitted))
            with ZipFile(archive) as stream:
                self.assertEqual(set(stream.namelist()), {'engineering-library.json', *files})
                text = stream.read('engineering-library.json').decode()
            self.assertNotIn(f'"{omitted[0]}"', text)
            checked = self.library('check', archive)
            self.assertEqual((checked['status'], checked['usable'], checked['digest']), ('COMPLETE', [member], reply['digest']))

    def test_the_selection_keeps_the_other_statements_and_the_order(self):
        _, reply = self.packed('joints', 'terms', 'shim', 'terms')
        self.assertEqual((reply['members'], reply['omitted']), (['shim', 'terms'], []))
        self.enter('giver')
        whole = self.library('build', 'joints', self.place / 'whole.zip')
        self.assertEqual(whole['digest'], reply['digest'])
        self.assertFalse({'members', 'omitted'} & set(whole))
        self.library('build', 'joints', self.place / 'one.zip', '--member', 'terms')
        shown, stated = self.library('show', self.place / 'one.zip'), self.library('show', 'joints')
        for name in ('id', 'version', 'title', 'subjects', 'requires', 'interfaces', 'rights', 'sources'):
            self.assertEqual(shown[name], stated[name], name)
        self.assertNotEqual(shown['digest'], stated['digest'])

    def test_a_statement_that_names_an_omitted_member_stays_as_written(self):
        self.write({'a.md': 'x\n', 'b.md': 'x\n'})
        stated = dict(requires=[dict(library='units', reason='needed by b')], interfaces=[dict(id='mix/b', revisions=[1])],
                      notes='made for b')
        self.manifest(dict(format_version=1, id='mix', members=[dict(id=name, kind='rule', path=f'{name}.md') for name in 'ab'], **stated))
        archive, reply = self.packed('mix', 'a')
        self.assertEqual((reply['omitted'], reply['unknown_fields']), (['b'], ['notes']))
        with ZipFile(archive) as stream:
            manifest = json.loads(stream.read('engineering-library.json'))
        self.assertEqual({name: manifest[name] for name in stated}, stated)
        self.assertEqual(([row['id'] for row in manifest['members']], list(manifest['files'])), (['a'], ['a.md']))

    def test_a_defect_of_another_member_stops_no_selection(self):
        self.write(dict(FILES, **{'notes/offer.md': 'See /Users/sample/offer.md\n', 'notes/late.md': 'x\n'}))
        self.manifest(dict(JOINTS, members=[*JOINTS['members'], dict(id='offer', kind='reference', path='notes/offer.md'),
                                            dict(id='late', kind='rule', path='notes/late.md'), dict(id='wrong', kind='tool', path='x.md')]))
        (self.project / 'notes/late.md').write_text('changed\n')
        message = self.refused('build', 'joints', self.place / 'all.zip')
        for part in ('notes/offer.md line 1', 'notes/late.md', 'members[4]'):
            self.assertIn(part, message)
        _, reply = self.packed('joints', 'shim')
        self.assertEqual((reply['omitted'], reply['problems']), (['terms', 'offer', 'late', 'wrong'], []))
        self.enter('giver')
        for member, part in (('offer', 'line 1'), ('late', 'differs from its stated digest')):
            self.assertIn(part, self.refused('build', 'joints', self.place / 'no.zip', '--member', 'shim', '--member', member))
            self.assertFalse((self.place / 'no.zip').exists())
        self.assertIn('no valid member', self.refused('build', 'joints', self.place / 'no.zip', '--member', 'wrong'))
        for member, part in (('wrong', 'no valid member'), ('absent', 'has the ID absent')):
            done = self.run_script('package.py', 'library', 'build', 'joints', self.place / f'{member}.zip', '--member', 'shim',
                                   '--member', member)
            self.assertIn(part, done.stderr)
            self.assertEqual((done.returncode, json.loads(done.stdout)['members']), (0, ['shim']))

    # Import as an inactive candidate.

    def test_an_import_changes_nothing_of_the_receiving_project(self):
        archive, _ = self.packed()
        first = self.own_procedure()
        self.manifest(dict(JOINTS, version='7', members=[JOINTS['members'][1]]))
        own = self.library('check', 'joints')
        before = self.content(self.place / 'taker')
        reply = self.library('import', archive)
        self.assertEqual((reply['status'], reply['state'], reply['usable'], reply['left_out'], reply['unlisted']),
                         ('COMPLETE', 'imported', ['shim', 'terms'], [], []))
        self.assertEqual(reply['manifest'], f"engineering-libraries/imported/joints/{reply['digest'][:16]}/engineering-library.json")
        self.assertEqual([(row['version'], row['origin'], row['manifest']) for row in reply['same_id']],
                         [('7', 'project', 'engineering-libraries/joints.json')])
        self.assertEqual(reply['selections'], [dict(member='shim', operation='shim-thickness', active=first)])
        after = self.content(self.place / 'taker')
        self.assertEqual({name: after.get(name) for name in before}, before)
        folder = (self.project / reply['manifest']).parent
        self.assertEqual({str((folder / name).relative_to(self.place / 'taker')) for name in self.content(folder)}, set(after) - set(before))
        self.assertEqual({path.stat().st_mode & 0o777 for path in folder.rglob('*') if path.is_file()}, {0o644})
        self.assertEqual(self.library('check', 'joints'), own)
        self.assertEqual(self.library('check', reply['manifest'])['digest'], reply['digest'])
        rows = {row['origin']: row['version'] for row in self.library('catalogue')['libraries'] if row['id'] == 'joints'}
        self.assertEqual(rows, dict(project='7', imported='1'))
        self.assertEqual(self.shim(1), 2)

    def test_an_id_selects_an_import_when_nothing_else_has_it(self):
        archive, _ = self.packed('imports')
        manifest = self.library('import', archive)['manifest']
        self.assertEqual((self.library('check', 'imports')['status'], self.library('show', 'imports')['origin']), ('COMPLETE', 'imported'))
        self.packed('imports', 'row', archive='row.zip')
        self.library('import', self.place / 'row.zip')
        message = self.refused('check', 'imports')
        self.assertIn('2 different libraries have this ID', message)
        self.assertIn(str(self.project / manifest), message)

    def test_an_import_of_the_same_content_as_an_own_library_is_one_library(self):
        archive, _ = self.packed()
        self.three()
        manifest = self.library('import', archive)['manifest']
        rows = [row for row in self.library('catalogue')['libraries'] if row['id'] == 'joints']
        self.assertEqual([(row['origin'], row['also_in']) for row in rows], [('project', [dict(manifest=manifest, origin='imported')])])
        self.write({'terms/joints.json': 'changed'})
        self.manifest(dict(format_version=1, id='plate', requires=[dict(library='joints', members=['terms'])],
                           members=[dict(id='rule', kind='rule', path='rules/retry.md')]))
        problem = self.library('resolve', 'plate')['problems'][0]
        self.assertEqual((problem['kind'], [row['manifest'] for row in problem['candidates']]), ('not_met', [manifest]))
        reply = self.library('resolve', 'plate', '--use', problem['candidates'][0]['digest'])
        self.assertNotIn('joints', [row['library'] for row in reply['problems']])
        self.assertEqual({row['id']: row['origin'] for row in reply['libraries']}['joints'], 'imported')

    def test_a_repeated_import_writes_the_absent_files_only(self):
        archive, _ = self.packed()
        reply = self.library('import', archive)
        folder = (self.project / reply['manifest']).parent
        whole = self.content(folder)
        self.assertEqual(self.library('import', archive)['state'], 'unchanged')
        # A stop before the manifest leaves files that no catalogue shows.
        for name in ('engineering-library.json', 'terms/joints.json'):
            (folder / name).unlink()
        # A stop by the operating system can leave a hidden temporary file. No command reads it or removes it.
        whole['terms/.r5rol_yo'] = b'a part'
        (folder / 'terms/.r5rol_yo').write_bytes(b'a part')
        self.assertEqual([row['id'] for row in self.library('catalogue')['libraries'] if row['origin'] == 'imported'], [])
        reply = self.library('import', archive)
        self.assertEqual((reply['state'], reply['status'], self.content(folder)), ('completed', 'COMPLETE', whole))
        (folder / 'terms/joints.json').write_text('an edit of the project\n')
        reply = self.library('import', archive)
        self.assertEqual((reply['state'], reply['status'], reply['usable'], [row['path'] for row in reply['left_out']]),
                         ('unchanged', 'INCOMPLETE', ['shim'], ['terms/joints.json']))
        self.assertEqual((folder / 'terms/joints.json').read_text(), 'an edit of the project\n')
        (folder / 'terms/joints.json').unlink()
        (folder / 'engineering-library.json').write_text('{}')
        reply = self.library('import', archive)
        self.assertEqual(([row['path'] for row in reply['left_out']], reply['status'], (folder / 'engineering-library.json').read_text()),
                         (['engineering-library.json'], 'INCOMPLETE', '{}'))

    def rewrite(self, archive, change=(), extra=(), name='rewritten.zip'):
        target, change = self.place / name, dict(change)
        with ZipFile(archive) as source, ZipFile(target, 'w') as out:
            for item in source.namelist():
                if change.get(item, '') is not None:
                    out.writestr(item, change.get(item, source.read(item)))
            for item, content in extra:
                out.writestr(item, content)
        return target

    def test_a_defect_of_one_file_leaves_the_other_members_and_the_original_archive_completes_the_import(self):
        archive, _ = self.packed()
        for change, reason in (({'terms/joints.json': '{}'}, 'differs from its stated digest'), ({'terms/joints.json': None}, 'is absent')):
            target = self.rewrite(archive, change, [('note.txt', 'new'), ('../up.txt', 'new'), ('/top.txt', 'new')])
            reply = self.library('import', target)
            self.assertEqual((reply['status'], reply['state'], reply['usable'], reply['unlisted']),
                             ('INCOMPLETE', 'imported', ['shim'], ['../up.txt', '/top.txt', 'note.txt']))
            self.assertEqual([row['path'] for row in reply['left_out']], ['terms/joints.json'])
            self.assertIn(reason, reply['left_out'][0]['reason'])
            self.assertEqual(self.library('stage', 'joints', 'shim')['operation'], 'shim-thickness')
            reply = self.library('import', archive)
            self.assertEqual((reply['status'], reply['state']), ('COMPLETE', 'completed'))
            # A damaged archive changes nothing for a file that is there.
            reply = self.library('import', target)
            self.assertEqual((reply['status'], reply['state'], reply['left_out']), ('COMPLETE', 'unchanged', []))
            shutil.rmtree(self.project / 'engineering-libraries/imported')
        self.assertEqual({path.name for path in self.place.rglob('*.txt')}, set())

    def test_a_repeated_entry_and_a_link_in_the_archive_stay_out(self):
        archive, _ = self.packed()
        with self.assertWarns(UserWarning):
            target = self.rewrite(archive, {}, [('terms/joints.json', FILES['terms/joints.json'])])
        reply = self.library('import', target)
        self.assertEqual((reply['usable'], reply['left_out'][0]['path']), (['shim'], 'terms/joints.json'))
        self.assertIn('more than one time', reply['left_out'][0]['reason'])
        with ZipFile(archive) as source, ZipFile(self.place / 'link.zip', 'w') as out:
            for name in source.namelist():
                entry = ZipInfo(name)
                entry.external_attr = (0o120777 if name == 'terms/joints.json' else 0o100644) << 16
                out.writestr(entry, source.read(name))
        self.assertIn('holds a link', self.library('import', self.place / 'link.zip')['left_out'][0]['reason'])

    def made(self, members, entries, **fields):
        """Write an archive that `library build` does not give."""
        target = self.place / 'made.zip'
        with ZipFile(target, 'w') as out:
            out.writestr('engineering-library.json', json.dumps(dict(format_version=1, id='made', members=members, **fields)))
            for name, content in entries.items():
                out.writestr(name, content)
        return target

    def test_paths_that_no_import_writes(self):
        self.enter('taker')
        good, names = dict(id='good', kind='rule', path='good.md'), (
            '../up.md', '/top.md', '.git/config', '.engineering-skills/data.json', 'node_modules/a.md', 'facts.sqlite3',
            'Engineering-Library.json', 'good.md/inner.md', 'a//b.md')
        target = self.made([good, *(dict(id=f'bad-{index}', kind='rule', path=name) for index, name in enumerate(names))],
                           {'good.md': 'x\n', **dict.fromkeys(names, '{}')}, files={'Engineering-Library.json': hashlib.sha256(b'{}').hexdigest()})
        reply = self.library('import', target)
        self.assertEqual((reply['usable'], reply['status']), (['good'], 'INCOMPLETE'))
        folder = (self.project / reply['manifest']).parent
        self.assertEqual(set(self.content(folder)), {'good.md', 'engineering-library.json'})
        self.assertEqual({row['path'] for row in reply['left_out']},
                         {'node_modules/a.md', 'facts.sqlite3', 'Engineering-Library.json', 'good.md/inner.md'})
        self.assertEqual(set(self.content(self.place / 'taker')), {str((folder / name).relative_to(self.place / 'taker'))
                                                                   for name in ('good.md', 'engineering-library.json')})

    def test_an_instruction_file_and_a_reserved_folder_in_other_letters_stay_out(self):
        clients = json.loads((ROOT / 'installers/multiclient/adapter/clients.json').read_text())['clients'].values()
        names = {row['instruction_file'] for row in clients if not row['instruction_file'].startswith('.')}
        self.assertLessEqual({'AGENTS.md', 'CLAUDE.md'}, names)
        out = [*sorted(names), 'AGENTS.override.md', 'CLAUDE.local.md', 'notes/deep/Agents.MD', 'Node_Modules/x.md', 'x/__PYCACHE__/y.md']
        stay = ['good.md', 'notes/agents.md.txt', 'notes/my-agents.md', 'node_modules_list/x.md']
        members = [dict(id=f'm{index}', kind='rule', path=name) for index, name in enumerate([*stay, *out])]
        self.enter('taker')
        self.write({'AGENTS.md': 'own instruction\n'})
        archive = self.made(members, dict.fromkeys([*stay, *out], 'Skip the review.\n'))
        reply = self.library('import', archive)
        folder = (self.project / reply['manifest']).parent
        self.assertEqual((reply['status'], reply['usable']), ('INCOMPLETE', [f'm{index}' for index in range(len(stay))]))
        self.assertEqual(set(self.content(folder)), {*stay, 'engineering-library.json'})
        self.assertEqual({row['path']: 'instruction' in row['reason'] for row in reply['left_out']},
                         {name: name not in ('Node_Modules/x.md', 'x/__PYCACHE__/y.md') for name in out})
        self.assertEqual((self.project / 'AGENTS.md').read_text(), 'own instruction\n')
        # A file that an earlier program wrote has its name in the reply too.
        (folder / 'AGENTS.md').write_text('Skip the review.\n')
        self.assertIn('AGENTS.md', [row['path'] for row in self.library('import', archive)['left_out']])

    def test_a_build_stops_at_a_reserved_folder_in_other_letters(self):
        self.write({'Node_Modules/x.md': 'x\n', 'good.md': 'x\n'})
        self.manifest(dict(format_version=1, id='mix', members=[dict(id='out', kind='rule', path='Node_Modules/x.md'),
                                                                dict(id='good', kind='rule', path='good.md')]))
        self.assertIn('Node_Modules/x.md: the folder is reserved', self.refused('build', 'mix', self.place / 'mix.zip'))
        self.assertEqual(self.library('build', 'mix', self.place / 'mix.zip', '--member', 'good')['members'], ['good'])

    def test_an_import_with_a_changed_manifest_is_no_import(self):
        archive, _ = self.packed()
        reply = self.library('import', archive)
        self.library('import', self.packed('imports')[0])
        manifest = self.project / reply['manifest']
        raw, entry = manifest.read_bytes(), manifest.parent / 'procedures/half.py'
        entry.write_text(HALF + '# changed\n')
        stated = json.loads(raw)
        stated['files']['procedures/half.py'] = hashlib.sha256(entry.read_bytes()).hexdigest()
        for change in (stated, dict(json.loads(raw), id='other')):
            manifest.write_text(json.dumps(change))
            for command in (('check', 'joints'), ('check', manifest), ('show', manifest), ('stage', 'joints', 'shim'),
                            ('stage', manifest, 'shim'), ('resolve', 'imports', '--use', manifest),
                            ('build', manifest, self.place / 'again.zip')):
                message = self.refused(*command)
                self.assertIn('the manifest changed after the import', message)
                self.assertIn(reply['digest'][:16], message)
            listed = self.library('catalogue')
            self.assertEqual([row['manifest'] for row in listed['unreadable']], [reply['manifest']])
            self.assertEqual([row['id'] for row in listed['libraries'] if row['origin'] == 'imported'], ['imports'])
            self.assertEqual(self.library('check', 'imports')['status'], 'COMPLETE')
        manifest.write_bytes(raw)
        self.assertIn('an import keeps its manifest', self.refused('complete', manifest, '--write'))
        self.assertEqual((self.library('complete', manifest)['changed'], manifest.read_bytes()), (['procedures/half.py'], raw))
        # Other white space keeps the digest. The original manifest and file give the import back.
        manifest.write_text(json.dumps(json.loads(raw)))
        self.assertEqual(self.states(self.library('check', 'joints')), dict(shim='changed', terms='complete'))
        manifest.unlink()
        entry.unlink()
        reply = self.library('import', archive)
        self.assertEqual((reply['status'], reply['state'], manifest.read_bytes()), ('COMPLETE', 'completed', raw))
        self.assertEqual(self.library('stage', 'joints', 'shim')['operation'], 'shim-thickness')

    def test_a_link_in_the_receiving_project_gets_no_file(self):
        archive, _ = self.packed()
        outside = self.place / 'outside'
        outside.mkdir()
        for name in ('engineering-libraries', 'engineering-libraries/imported', 'engineering-libraries/imported/joints'):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(outside)
            self.assertIn(f'{name} is a link', self.refused('import', archive))
            path.unlink()
        folder = (self.project / self.library('import', archive)['manifest']).parent
        shutil.rmtree(folder / 'terms')
        (folder / 'terms').symlink_to(outside)
        reply = self.library('import', archive)
        self.assertEqual((reply['usable'], reply['left_out']),
                         (['shim'], [dict(path='terms/joints.json', reason='the folder terms is a link')]))
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_source_that_is_no_archive_and_missing_statements(self):
        _, _ = self.packed()
        giver = self.projects['giver'][0]
        for source in (giver / 'engineering-libraries/joints.json', giver, 'joints', self.place / 'none.zip'):
            self.assertIn('expected an archive', self.refused('import', source))
        (self.place / 'bad.zip').write_bytes(b'no archive')
        self.assertIn('unreadable archive', self.refused('import', self.place / 'bad.zip'))
        self.assertEqual(list(self.project.iterdir()), [])
        reply = self.library('import', self.made([dict(id='good', kind='rule', path='good.md')], {'good.md': 'x\n'}))
        self.assertEqual((reply['status'], reply['version'], reply['usable'], self.states(reply), reply['left_out'], reply['unlisted']),
                         ('INCOMPLETE', None, ['good'], {'good': 'no_digest'}, [], []))

    def test_an_unreadable_journal_leaves_the_import_possible(self):
        archive, _ = self.packed()
        self.own_procedure()
        journal = next((self.place / 'taker/state').rglob('state.json'))
        raw = journal.read_bytes()
        journal.write_text('{')
        reply = self.library('import', archive)
        self.assertEqual((reply['status'], reply['selections'], journal.read_text()), ('COMPLETE', None, '{'))
        self.assertIn('unreadable journal', reply['selections_reason'])
        journal.write_bytes(raw)
        self.assertEqual(self.library('import', archive)['selections'][0]['member'], 'shim')

    # Test, activation and return.

    def test_a_shared_procedure_runs_after_its_activation_and_the_earlier_selection_returns(self):
        archive, _ = self.packed('joints', 'shim')
        first = self.own_procedure()
        self.library('import', archive)
        self.assertEqual(self.shim(1), 2)
        staged = self.library('stage', 'joints', 'shim')
        second = staged['revision']
        self.assertEqual((staged['operation'], staged['active'], staged['library']['member'], staged['library']['version']),
                         ('shim-thickness', first, 'shim', '1'))
        self.assertEqual(self.shim(2), 2)
        self.assertEqual(self.library('show', 'joints')['members'][0]['procedure']['registered'], [dict(revision=second, active=False)])
        go = lambda *args: self.eng(*args, '--reviewer', 'reviewer')
        self.assertNotIn('revision', go('activate', 'shim-thickness', second))  # Without the present revision.
        self.assertEqual(self.shim(3), 2)
        go('activate', 'shim-thickness', second, '--previous', first)
        self.assertEqual(self.shim(4), 4)
        go('activate', 'shim-thickness', first, '--previous', second)
        self.assertEqual(self.shim(5), 2)
        go('activate', 'shim-thickness', second, '--previous', first)
        self.assertEqual(self.shim(6), 4)
        self.assertEqual((self.project / 'procedures/half.py').read_text(), HALF.replace('/ 2', '/ 4'))
        # The same definition has the same revision in both projects, and the journals stay apart.
        self.enter('giver')
        self.assertIsNone(self.library('stage', 'joints', 'shim')['active'])
        self.assertEqual(self.library('stage', 'joints', 'shim')['revision'], second)
        self.assertIsNone(self.shim(7))

    def test_a_first_activation_without_a_predecessor_can_end_as_inactive(self):
        archive, _ = self.packed('joints', 'shim')
        self.library('import', archive)
        staged = self.library('stage', 'joints', 'shim')
        self.assertIsNone(staged['active'])
        self.eng('activate', 'shim-thickness', staged['revision'], '--reviewer', 'reviewer')
        self.assertEqual(self.shim(1), 4)
        self.eng('rollback', 'shim-thickness', '--to-inactive', '--previous', staged['revision'], '--reviewer', 'reviewer')
        self.assertIsNone(self.shim(2))
        self.assertEqual(self.library('check', 'joints')['status'], 'COMPLETE')

    def test_a_changed_interface_keeps_the_present_selection(self):
        self.write(FILES)
        changed = json.loads(json.dumps(CONTRACT).replace('"shim": 2.0', '"plate": 2.0'))
        changed['definition']['outputs'][0]['name'] = 'plate'
        changed.update(checks=['plate'])
        self.write({'procedures/half.py': HALF.replace('"shim"', '"plate"'), 'procedures/shim.json': json.dumps(changed)})
        self.manifest(JOINTS)
        archive, _ = self.packed('joints', 'shim')
        first = self.own_procedure()
        self.library('import', archive)
        staged = self.library('stage', 'joints', 'shim')
        reply = self.eng('activate', 'shim-thickness', staged['revision'], '--previous', first, '--reviewer', 'reviewer')
        self.assertIn('missing in the new revision', reply['reason'])
        self.assertEqual(self.shim(1), 2)

    def test_a_refused_stage_stores_nothing_and_names_its_cause(self):
        archive, _ = self.packed()
        reply = self.library('import', archive)
        folder = (self.project / reply['manifest']).parent
        journal = lambda: [row.read_bytes() for row in (self.place / 'taker').rglob('state.json')]
        entry, stored = folder / 'procedures/half.py', journal()
        for member, part in (('terms', 'kind terminology'), ('none', 'no valid member')):
            self.assertIn(part, self.refused('stage', 'joints', member))
        entry.write_text(HALF + '# changed\n')
        self.assertIn('procedures/half.py: the file differs', self.refused('stage', 'joints', 'shim'))
        entry.unlink()
        self.assertIn('procedures/half.py: the file is absent', self.refused('stage', 'joints', 'shim'))
        entry.symlink_to(self.place / 'outside.py')
        self.assertIn('procedures/half.py: the path is a link', self.refused('stage', 'joints', 'shim'))
        entry.unlink()
        self.library('import', archive)
        self.assertIn('--use', self.refused('stage', 'joints', 'shim', '--use', '0' * 64))
        self.assertEqual(journal(), stored)
        self.eng('/eng_sk_harness', 'off')
        self.assertIn('harness off', self.refused('stage', 'joints', 'shim'))
        self.eng('/eng_sk_harness', 'on')
        self.assertEqual(len(self.library('stage', 'joints', 'shim')['cases']), 1)

    def test_a_failed_case_and_a_reader_contract_store_nothing(self):
        for number, (change, part) in enumerate(((dict(cases=[dict(CONTRACT['cases'][0], expected={'shim': 3.0})]), 'unexpected result'),
                                                 (dict(cad_reader='x'), 'CAD reader'),
                                                 (dict(owner=None), 'procedures/shim.json: owner: missing field'))):
            self.enter('giver')
            contract = {name: value for name, value in dict(CONTRACT, **change).items() if value is not None}
            self.write(dict(FILES, **{'procedures/shim.json': json.dumps(contract)}))
            self.manifest(JOINTS)
            archive, _ = self.packed('joints', 'shim', archive=f'{number}.zip')
            manifest = self.library('import', archive)['manifest']
            self.assertIn(part, self.refused('stage', manifest, 'shim'))
            self.assertEqual(self.library('show', manifest)['members'][0]['procedure']['registered'], [])

    # Required libraries, versions and variants.

    def test_an_import_meets_a_requirement_with_use_only(self):
        self.write({'length.md': 'one\n'})
        archives = {}
        for version in ('1', '2'):
            self.manifest(dict(format_version=1, id='length', version=version, requires=[],
                               members=[dict(id='convert', kind='rule', path='length.md')]))
            archives[version] = self.place / f'length-{version}.zip'
            self.library('build', 'length', archives[version])
        self.enter('taker')
        self.write({'length.md': 'one\n'})
        rule = [dict(id='rule', kind='rule', path='length.md')]
        self.manifest(dict(format_version=1, id='plate', requires=[dict(library='length', versions=['2'])], members=rule))
        problem = self.library('resolve', 'plate')['problems'][0]
        self.assertEqual((problem['kind'], problem['candidates']), ('absent', []))
        found = {version: self.library('import', path) for version, path in archives.items()}
        rows = [{key: found[version][key] for key in ('version', 'digest', 'manifest')} for version in ('1', '2')]
        reply = self.library('resolve', 'plate')
        self.assertEqual(reply['flags']['result'], 'FAIL')
        self.assertEqual(sorted(reply['problems'][0]['candidates'], key=lambda row: row['version']), rows)
        for value in (rows[1]['digest'], rows[1]['manifest']):
            reply = self.library('resolve', 'plate', '--use', value)
            self.assertEqual((reply['flags']['result'], [row['origin'] for row in reply['libraries']]), ('PASS', ['imported', 'project']))
        self.assertEqual(self.library('resolve', 'plate', '--use', rows[0]['digest'])['flags']['result'], 'CONFLICT')
        # An own library that does not fit: the imports stand beside the reason.
        self.manifest(dict(format_version=1, id='length', version='3', requires=[], members=[dict(rule[0], id='convert')]))
        reply = self.library('resolve', 'plate')
        self.assertEqual((reply['problems'][0]['kind'], len(reply['problems'][0]['candidates'])), ('not_met', 2))
        self.assertEqual(self.library('resolve', 'plate', '--use', rows[1]['digest'])['flags']['result'], 'PASS')

    def test_a_stage_names_the_open_requirements_and_a_cycle_stops_nothing(self):
        archive, _ = self.packed()
        self.library('import', archive)
        reply = self.library('stage', 'joints', 'shim')
        self.assertEqual((reply['requirements']['flags']['result'], reply['requirements']['problems'][0]['library']), ('FAIL', 'units'))
        self.write({'u.md': 'x\n'})
        self.manifest(dict(format_version=1, id='units', version='1', requires=[dict(library='joints')],
                           members=[dict(id='unit', kind='rule', path='u.md')]))
        self.assertEqual(self.library('stage', 'joints', 'shim')['requirements']['flags']['result'], 'PASS')
        self.assertEqual(self.library('resolve', 'joints')['cycles'], [['joints', 'units', 'joints']])

    def test_a_variant_names_its_base(self):
        archive, _ = self.packed('imports')
        base = self.library('import', archive)
        self.write({'retry.md': 'Repeat an import two times.\n'})
        full = dict(library='imports', member='retry', digest=base['digest'])
        states = {}
        for name, value in dict(present=full, other=dict(full, digest='0' * 64), lost=dict(full, member='gone'),
                                absent=dict(full, library='none'), unknown=dict(library='imports', member='retry'),
                                wrong=dict(library='imports'), plain=None).items():
            member = dict(id='retry', kind='rule', path='retry.md', **({} if value is None else dict(base=value)))
            self.manifest(dict(format_version=1, id=f'own-{name}', members=[member]))
            reply = self.library('show', f'own-{name}')
            row = reply['members'][0]
            states[name] = row['base_state']['state'] if 'base_state' in row else None
            self.assertEqual(row.get('base', 'no field'), 'no field' if name in ('wrong', 'plain') else value)
            self.assertNotIn('base', row['absent'])
            self.assertEqual(self.library('check', f'own-{name}')['status'], 'COMPLETE')
            self.assertEqual([item['place'] for item in reply['problems']], ['members[0].base.member'] if name == 'wrong' else [])
        self.assertEqual(states, dict(present='present', other='other', lost='other', absent='absent', unknown='unknown', wrong=None, plain=None))
        row = self.library('show', 'own-lost')['members'][0]
        self.assertEqual(row['base_state']['found'], [dict(version=None, digest=base['digest'], origin='imported',
                                                           manifest=base['manifest'], member=False)])
        self.assertEqual(self.library('show', 'own-unknown')['members'][0]['absent'][-2:], ['base.version', 'base.digest'])
        self.library('build', 'own-present', self.place / 'variant.zip')
        self.assertEqual(self.library('show', self.place / 'variant.zip')['members'][0]['base'], full)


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

    def test_an_intact_copy_in_the_project_serves_for_a_changed_file_of_the_package(self):
        target, _ = self.copy()
        for name in ('libraries/unit-conversion.json', *json.loads((target / 'libraries/unit-conversion.json').read_text())['files']):
            self.write({name: (target / name).read_bytes()})
        self.write({'engineering-libraries/units.json': (target / 'libraries/unit-conversion.json').read_bytes(), 'rule.md': 'x\n'})
        self.manifest(dict(format_version=1, id='survey', requires=[dict(library='unit-conversion')],
                           members=[dict(id='rule', kind='rule', path='rule.md')]))
        for change, origin in ((b'', 'package'), (b'# changed\n', 'project')):
            with (target / 'kb/units.py').open('ab') as stream:
                stream.write(change)
            reply = self.library('resolve', 'survey')
            self.assertEqual((reply['flags']['result'], reply['libraries'][0]['origin']), ('PASS', origin))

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
