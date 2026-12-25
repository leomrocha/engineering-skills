"""Verify the choice of a vector model for one knowledge base, its files, its vectors and the processes. All data is invented."""

from contextlib import closing
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_local_models import Folders, ROOT, VectorCase, np, write_model
import catalog_search
from harness import local_models, vector_models
import model_worker

if np is not None:
    import embedding
    import vector_index

EXAMPLE = json.loads("""{
 "version": 1, "name": "demo-bridge-encoder", "repository": "example-org/demo-bridge-encoder",
 "commit": "1111111111111111111111111111111111111111", "license": "Example-1.0", "languages": "French, English",
 "type": "transformer", "pooling": "cls", "max_tokens": 64, "lowercase": true, "part_characters": 240,
 "query_prefix": "", "passage_prefix": "", "dense": "projection.safetensors",
 "sizes": [128, 256, 512], "size": 256, "full_size": null,
 "files": [
  {"path": "config.json", "bytes": 700, "sha256": "A"},
  {"path": "tokenizer.json", "bytes": 17000000, "sha256": "B",
   "repository": "example-org/demo-tokenizer", "commit": "2222222222222222222222222222222222222222"},
  {"path": "model.safetensors", "bytes": 1100000000, "sha256": "C"},
  {"path": "projection.safetensors", "bytes": 2400000, "sha256": "D", "local": true}]}
""".replace('"A"', '"%s"' % ('a' * 64)).replace('"B"', '"%s"' % ('b' * 64)).replace('"C"', '"%s"' % ('c' * 64))
   .replace('"D"', '"%s"' % ('d' * 64)))
# The digest of each entry of kb/vector-models.json. An entry with another digest needs a new name, because the vector
# files of the users hold vectors under the present name.
REGISTRY_DIGESTS = {
    'multilingual-small': '4de5a17a802026e24e6dff2fc3cac5d743203b603f7de408dddd9a4af3023ff6',
    'multilingual-large': 'ade18021b07381bae50bae48903633a2bb4585fe4f61811d077a372043336719',
    'english-small': '88accf12a546aeb0ddb10419d34ee78745aa2cd03befb6ac7ea7341b806ecdc6',
    'multilingual-static': '86d92333ca4bdca62a9291199d92a90fb72cb4562d8cc462eefa6fdd1b9c0d33',
    'text-image': '9dda013b798277931bc83944cff7c190430c19c809fcc3d9c03f8e51bbb744ae',
}


def changed(**fields):
    """The example with other fields. None removes a field, except for full_size."""
    value = {**json.loads(json.dumps(EXAMPLE)), **fields}
    return {key: item for key, item in value.items() if item is not None or key == 'full_size'}


def changed_file(**fields):
    value = changed()
    value['files'][2].update(fields)
    return value


class Definitions(Folders):
    def test_the_complete_example_gives_one_record(self):
        record = vector_models.resolve(changed())
        self.assertEqual((record['name'], record['size'], record['full_size']), ('demo-bridge-encoder', 256, None))
        self.assertEqual(record['key'], 'sha256:' + record['digest'][:32])
        self.assertEqual(record['label'], 'demo-bridge-encoder#' + record['digest'][:12])
        self.assertRegex(Path(record['folder']).name, r'^files-[0-9a-f]{32}$')
        self.assertIs(vector_models.resolve(record), record)

    def test_only_a_field_that_changes_a_vector_changes_the_digest(self):
        first = vector_models.resolve(changed())
        for name, value, same in (('license', 'Other', True), ('languages', 'French', True), ('name', 'other', True),
                                  ('sizes', [256, 512], True), ('unknown', None, True), ('pooling', 'mean', False),
                                  ('max_tokens', 25, False), ('lowercase', False, False), ('part_characters', 80, False),
                                  ('query_prefix', 'q: ', False), ('dense', None, False)):
            with self.subTest(name=name):
                other = vector_models.resolve(changed(**{name: value}))
                self.assertEqual(other['digest'] == first['digest'], same)
                self.assertEqual(other['folder'], first['folder'])
        self.assertEqual(vector_models.resolve(changed(part_characters=1200))['digest'],
                         vector_models.resolve(changed(part_characters=None))['digest'])
        other = vector_models.resolve(changed_file(sha256='e' * 64))
        self.assertNotEqual((other['digest'], other['folder']), (first['digest'], first['folder']))

    def test_a_faulty_definition_names_its_first_fault(self):
        static = dict(type='static', weights='model.safetensors', tensor='t', tokenizer='tokenizer.json', pooling=None,
                      max_tokens=None, dense=None)
        image = dict(type='image_text', image_side=896, pooling=None, max_tokens=None, dense=None)
        vector_models.check(changed(**static))
        vector_models.check(changed(**image))
        cases = [
            (changed_file(path='../x.safetensors'), r'files\[2\]\.path "\.\./x\.safetensors" leaves the model folder'),
            (changed_file(path='/x.safetensors'), 'leaves the model folder'),
            (changed_file(path='a//x.safetensors'), 'empty part'), (changed_file(path='x y.json'), 'another character'),
            (changed_file(path='x.bin'), 'ends with none of'), (changed_file(path='config.json'), 'stands twice'),
            (changed_file(sha256='C' * 64), 'sha256'), (changed_file(bytes=0), 'bytes'), (changed_file(bytes=True), 'bytes'),
            (changed_file(commit='2' * 40), 'belong together'), (changed_file(other=1), r'files\[2\]\.other is no field'),
            (changed(pooling='last'), "pooling 'last'"), (changed(type='other'), "type 'other'"), (changed(type=['static']), 'type'),
            (changed(other=1), 'other is no field'), (changed(size=100), 'size 100 is not in sizes'),
            (changed(full_size=256), 'full_size 256'), (changed(full_size=1024), 'full_size 1024'),
            (changed(sizes=[256, 128]), 'ascending'), (changed(sizes=[]), 'ascending'), (changed(name='A b'), 'name'),
            (changed(repository='x'), 'repository'), (changed(repository='../x'), 'repository'),
            (changed(commit='main'), 'commit'), (changed(version=2), 'version'), (changed(part_characters=39), 'part_characters'),
            (changed(lowercase=1), 'lowercase'), (changed(max_tokens=0), 'max_tokens'), (changed(dense='x.json'), 'dense'),
            (changed(files=[]), 'files names no file'), (changed(**{**static, 'max_tokens': 5}), 'max_tokens is no field'),
            ([], 'no JSON object'), ({'version': 1, 'model': 'absent'}, 'unknown vector model absent'),
            ({'version': 1, 'model': 'multilingual-large', 'part_characters': 80}, 'part_characters is no field'),
            ({'version': 1, 'model': 'multilingual-large', 'size': 100}, 'size 100')]
        for base, needed in ((changed(), ('pooling', 'max_tokens', 'license', 'size', 'files', 'type')),
                             (changed(**static), ('weights', 'tensor', 'tokenizer')), (changed(**image), ('image_side',))):
            cases += [({key: value for key, value in base.items() if key != name}, f'the field {name} is absent')
                      for name in needed]
        for value, reason in cases:
            with self.subTest(reason=reason):
                path = self.root / 'definition.json'
                path.write_text(json.dumps(value))
                with self.assertRaisesRegex(ValueError, reason) as caught:
                    vector_models.resolve(path)
                self.assertIn(f'the vector definition {path} has a fault: ', str(caught.exception))

    def test_a_definition_is_a_regular_file(self):
        real, link = self.root / 'real.json', self.root / 'link.json'
        real.write_text(json.dumps(EXAMPLE))
        link.symlink_to(real)
        self.assertEqual(vector_models.resolve(str(real))['base'], str(self.root))
        for path in (link, self.root, self.root / 'absent.json'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'no regular file'):
                vector_models.resolve(path)

    def test_the_short_form_takes_a_model_of_the_registry_with_its_own_vectors(self):
        model = vector_models.resolve('multilingual-large')
        for value, sizes in ((dict(), (256, 768)), (dict(size=512), (512, 768)), (dict(size=768), (768, None)),
                             (dict(size=128, full_size=None), (128, None))):
            with self.subTest(value):
                path = self.root / 'short.json'
                path.write_text(json.dumps(dict(version=1, model='multilingual-large', **value)))
                record = vector_models.resolve(path)
                self.assertEqual((record['size'], record['full_size']), sizes)
                self.assertEqual((record['folder'], record['digest']), (model['folder'], model['digest']))
                self.assertEqual(record['key'], 'sha256:' + model['digest'][:32])
        self.assertRegex(model['key'], '^multilingual-large@[0-9a-f]{40}$')

    def test_a_changed_registry_entry_needs_a_new_name(self):
        self.assertEqual({name: vector_models.resolve(name)['digest'] for name in vector_models.registry()['models']},
                         REGISTRY_DIGESTS)

    @unittest.skipIf(np is None, 'numpy is absent')
    def test_each_type_has_an_encoder(self):
        self.assertEqual(set(vector_models.TYPES), set(embedding.ENCODERS))


class Choice(Folders):
    """The order of the decision for one knowledge base."""

    def setUp(self):
        super().setUp()
        self.folder = self.root / 'kb'
        self.folder.mkdir()
        self.source = self.folder / 'bridges.sqlite3'
        self.source.touch()
        self.value = dict(local_models.DEFAULTS, vectors=True, model='multilingual-large', size=512, full_size=768)
        (self.root / 'a.json').write_text(json.dumps(EXAMPLE))
        (self.root / 'b.json').write_text('{"version": 1, "model": "english-small", "size": 128, "full_size": null}')

    def declare(self, vectors):
        (self.folder / 'kb.json').write_text(json.dumps(dict(domain='bridges', vectors=vectors)))

    def model(self, source=None):
        return local_models.vector_model(self.value, source or self.source)

    def test_the_choice_of_the_project_comes_before_the_settings(self):
        self.declare('../a.json')
        record = self.model()
        self.assertEqual((record['name'], record['size'], record['full_size']), ('demo-bridge-encoder', 256, None))
        self.assertEqual(record['model'], record['label'])
        own = local_models.vector_index_path(self.source)
        self.assertEqual(Path(record['index']).name, f"{own.stem}-{record['key'][7:]}.sqlite3")
        json.dumps(record)      # the client sends the record to the process
        self.declare('../b.json')
        record = self.model()
        self.assertEqual((record['name'], record['size'], record['full_size']), ('english-small', 128, None))
        self.assertNotEqual(record['index'], str(own))

    def test_without_a_choice_the_settings_and_then_the_registry_decide(self):
        for text in (None, '{"domain": "bridges"}', '[]', '{"vectors": {"roads.sqlite3": "../a.json"}}'):
            with self.subTest(text=text):
                if text:
                    (self.folder / 'kb.json').write_text(text)
                record = self.model()
                self.assertEqual((record['name'], record['size'], record['full_size']), ('multilingual-large', 512, 768))
                choice = local_models.vector_choice(self.value, self.source)
                self.assertEqual(choice, (record['model'], record['size'], record['full_size'], Path(record['index'])))
        record = local_models.vector_model(local_models.DEFAULTS, self.source)
        default = local_models.registry()['default']
        self.assertEqual((record['name'], record['index']), (default, str(local_models.vector_index_path(self.source))))

    def test_two_files_of_one_folder_have_two_definitions(self):
        self.declare({'bridges.sqlite3': '../a.json', 'roads.sqlite3': '../b.json'})
        self.assertEqual(self.model()['name'], 'demo-bridge-encoder')
        self.assertEqual(self.model(self.folder / 'roads.sqlite3')['name'], 'english-small')
        self.assertEqual(self.model(self.folder / 'rails.sqlite3')['name'], 'multilingual-large')

    def test_a_symbolic_link_gives_the_choice_beside_the_real_file(self):
        self.declare('../a.json')
        other = self.root / 'other'
        other.mkdir()
        (other / 'kb.json').write_text('{"vectors": "../b.json"}')
        (other / 'link.sqlite3').symlink_to(self.source)
        self.assertEqual(self.model(other / 'link.sqlite3'), self.model())

    def test_a_faulty_choice_gives_a_reason_and_no_other_model(self):
        (self.root / 'folder').mkdir()
        (self.root / 'link.json').symlink_to(self.root / 'a.json')
        (self.root / 'text.json').write_text('{')
        for vectors, reason in (('../absent.json', r'^kb\.json names the vector definition \.\./absent\.json, and this file '
                                 'does not exist$'), ('../folder', 'no regular file'), ('../link.json', 'no regular file'),
                                ('../text.json', 'has a fault'), (str(self.root / 'a.json'), 'not relative'), (5, 'names no'),
                                ('', 'names no'), ({'../bridges.sqlite3': '../a.json'}, 'no file name'),
                                ({'bridges.sqlite3': 5}, 'names no')):
            with self.subTest(vectors=vectors):
                self.declare(vectors)
                with self.assertRaisesRegex(ValueError, reason):
                    self.model()
        (self.folder / 'kb.json').write_text('{')
        with self.assertRaisesRegex(ValueError, r'kb\.json has a fault'):
            self.model()

    def test_vector_search_off_reads_no_choice(self):
        self.declare('../absent.json')
        with closing(sqlite3.connect(self.source)) as db, \
                patch.object(vector_models, 'declared', side_effect=AssertionError), \
                patch.object(local_models, 'declared', side_effect=AssertionError):
            rows, state = catalog_search.vector_search(db, 'queue', None)
            local_models.warm(lambda: [self.source])
        self.assertEqual((rows, state['index']), ([], 'semantic-off'))
        self.assertEqual(local_models.sockets(), [])


class DefinedCase(VectorCase):
    """Definition files with the invented model beside them."""

    def define(self, name='demo', order=1, folder=None, **fields):
        """Write a definition file with local model files. Return its path."""
        base = self.root / 'definitions' / (folder or name)
        spec = write_model(base, order) if not base.exists() else self.specs[base]
        self.specs = {**getattr(self, 'specs', {}), base: spec}
        files = [dict(row, local=True) for row in spec['files']]
        path = base / f'{name}-{len(list(base.iterdir()))}.json'
        path.write_text(json.dumps({**spec, 'version': 1, 'name': name, 'files': files, **fields}))
        return path

    def declare(self, path):
        (self.root / 'kb.json').write_text(json.dumps(dict(vectors=os.path.relpath(path, self.root))))

    def ready(self, name='demo', order=1, sizes=(4, 8), **fields):
        """A definition with its files in place and its vectors."""
        path = self.define(name, order, **fields)
        vector_index.get_model(path)
        self.assertEqual(vector_index.build(self.path, path, sizes, kinds=('discovery',))['status'], 'ready')
        return vector_models.resolve(path)

    def index(self, record):
        return vector_index.index_path(self.path, record['key'])

    def rows(self, path, sql, *values):
        with closing(sqlite3.connect(path)) as db:
            return db.execute(sql, values).fetchall()


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class Files(DefinedCase):
    def test_download_link_and_local_file_of_two_definitions(self):
        source, asked, reports = self.define(), [], []
        value = json.loads(source.read_text())
        files = {row['path']: (source.parent / row['path']).read_bytes() for row in value['files']}
        value['files'][0].pop('local')
        value['files'][1].pop('local')
        value['files'][1].update(repository='example/words', commit='2' * 40)
        shutil.rmtree(embedding.model_folder('small'))       # it holds equal files

        def opener(request, timeout):
            asked.append(request.full_url)
            return io.BytesIO(files[request.full_url.rsplit('/', 1)[1]])
        folder = Path(vector_index.get_model(value, opener=opener, report=reports.append))
        self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, files)
        self.assertEqual([url.split('.co/')[1] for url in asked],
                         [f"example/small/resolve/{'1' * 40}/model.safetensors", f"example/words/resolve/{'2' * 40}/tokenizer.json"])
        self.assertEqual({key: reports[0][key] for key in ('repository', 'license', 'folder')},
                         dict(repository='example/small', license='none', folder=str(folder)))
        self.assertEqual(vector_index.get_model(value, opener=opener), str(folder))
        self.assertEqual(len(asked), 2)
        # The second definition has one new local file. The other files are links.
        (source.parent / 'projection.safetensors').write_bytes(b'invented')
        value['files'].append(dict(path='projection.safetensors', bytes=8, local=True,
                                   sha256=embedding.file_sha256(source.parent / 'projection.safetensors')))
        second = source.with_name('second.json')
        second.write_text(json.dumps(value))
        other = Path(vector_index.get_model(second, opener=opener))
        self.assertEqual(len(asked), 2)
        self.assertNotEqual(other, folder)
        self.assertEqual((other / 'projection.safetensors').read_bytes(), b'invented')
        self.assertTrue(os.path.samefile(other / 'model.safetensors', folder / 'model.safetensors'))
        self.assertEqual(vector_models.missing_files(second), [])
        with patch.object(vector_index.os, 'link', side_effect=OSError('no link')):
            shutil.rmtree(other)
            vector_index.get_model(second, opener=opener)
        self.assertFalse(os.path.samefile(other / 'model.safetensors', folder / 'model.safetensors'))
        self.assertEqual((len(asked), vector_models.missing_files(second)), (2, []))

    def test_a_faulty_download_leaves_no_file(self):
        value = json.loads(self.define().read_text())
        for row in value['files']:
            row.pop('local')
        size = value['files'][0]['bytes']
        # An equal size with another content in another folder gives no link.
        (embedding.model_folder('small') / 'model.safetensors').write_bytes(b'x' * size)
        folder = Path(vector_models.resolve(value)['folder'])
        for content, reason in ((b'y' * size, 'another SHA-256 than its definition states'), (b'y', 'another SHA-256'),
                                (b'y' * (size + 1), f'longer than {size} bytes')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                vector_index.get_model(value, opener=lambda *_, **__: io.BytesIO(content))
            self.assertEqual(list(folder.iterdir()), [])
        calls = []
        with patch.object(vector_index.shutil, 'disk_usage', return_value=SimpleNamespace(free=size - 1)), \
                self.assertRaisesRegex(ValueError, r'needs \d+ bytes and the disk has \d+ free\. No download started'):
            vector_index.get_model(value, opener=lambda *_, **__: calls.append(1))
        self.assertEqual(calls, [])

    def test_a_model_folder_with_a_link_to_another_place_gets_no_file(self):
        path = self.define()
        value = json.loads(path.read_text())
        value['files'][1].update(path='words/tokenizer.json')
        value['tokenizer'] = 'words/tokenizer.json'
        folder = Path(vector_models.resolve(value)['folder'])
        folder.mkdir(parents=True)
        (folder / 'words').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'leaves the model folder'):
            vector_index.get_model(value)

    def test_a_correct_file_behind_a_link_stays_in_use(self):
        file, content = embedding.model_folder('small') / 'model.safetensors', self.root / 'content'
        file.rename(content)
        file.symlink_to(content)
        vector_index.get_model('small', opener=lambda *_, **__: self.fail('a download started'))
        self.assertTrue(file.is_symlink())
        # A link to another content gives way to the correct file, and the other content stays.
        right = content.read_bytes()
        content.write_bytes(b'x' * len(right))
        vector_index.get_model('small', opener=lambda *_, **__: io.BytesIO(right))
        self.assertEqual((file.is_symlink(), file.read_bytes(), content.read_bytes()), (False, right, b'x' * len(right)))

    def test_two_calls_for_one_folder_download_each_file_once(self):
        path = self.define()
        value = json.loads(path.read_text())
        files = {row['path']: (path.parent / row['path']).read_bytes() for row in value['files']}
        for row in value['files']:
            row.pop('local')
        shutil.rmtree(embedding.model_folder('small'))       # it holds equal files
        asked, planned, results, both = [], [], [], threading.Event()

        def report(row):
            if 'files' in row:              # both calls found the files absent before one of them downloads
                planned.append(row)
                if len(planned) == 2:
                    both.set()
                both.wait(20)

        def opener(request, timeout):
            asked.append(request.full_url.rsplit('/', 1)[1])
            time.sleep(.1)
            return io.BytesIO(files[asked[-1]])

        def call():
            try:
                results.append(vector_index.get_model(value, opener=opener, report=report))
            except Exception as error:
                results.append(error)
        threads = [threading.Thread(target=call) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        folder = vector_models.resolve(value)['folder']
        self.assertEqual((results, len(planned), sorted(asked)), ([folder] * 2, 2, sorted(files)))
        self.assertEqual({path.name: path.read_bytes() for path in Path(folder).iterdir()}, files)

    def test_a_local_file_is_a_regular_file_beside_the_definition(self):
        path = self.define()
        shutil.rmtree(embedding.model_folder('small'))
        real = path.with_name('model.safetensors')
        real.rename(path.with_name('real.safetensors'))
        real.symlink_to(path.with_name('real.safetensors'))
        with self.assertRaisesRegex(ValueError, 'no regular file model.safetensors'):
            vector_index.get_model(path)
        # A folder that is a link leads to a file outside the folder of the definition.
        value = json.loads(path.read_text())
        (path.parent / 'linked').symlink_to(self.root / 'outside')
        (self.root / 'outside').mkdir()
        shutil.copy(path.with_name('real.safetensors'), self.root / 'outside/model.safetensors')
        value['files'][0]['path'] = value['weights'] = 'linked/model.safetensors'
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'no regular file linked/model.safetensors'):
            vector_index.get_model(path)


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class TextRules(DefinedCase):
    def encoder(self, **fields):
        return embedding.StaticEncoder(embedding.model_folder('small'), dict(self.spec, **fields))

    def test_lower_case_and_prefix_belong_to_each_encoder(self):
        plain, lower = self.encoder(), self.encoder(lowercase=True)
        self.assertEqual(plain.texts(['BEAM']).any(), False)
        np.testing.assert_array_equal(lower.texts(['BEAM']), plain.texts(['beam']))
        prefixed = self.encoder(query_prefix='steel ', passage_prefix='queue ')
        np.testing.assert_array_equal(prefixed.texts(['beam'], 'query'), plain.texts(['steel beam']))
        np.testing.assert_array_equal(prefixed.texts(['beam']), plain.texts(['queue beam']))

    def test_the_registry_entries_give_the_same_prepared_texts(self):
        for name, spec in json.loads((ROOT / 'kb/vector-models.json').read_text())['models'].items():
            for task in ('query', 'passage'):
                encoder, seen = embedding.Encoder(spec), []
                encoder.encode = lambda texts, task, batch: seen.extend(texts)
                encoder.texts(['Beam A', ' x'], task)
                prefix = spec.get(task + '_prefix', '')
                self.assertEqual(seen, [prefix + 'Beam A', prefix + ' x'], name)

    def test_part_characters_give_the_parts_and_keep_the_text(self):
        body = ' '.join(f'word{number}.' for number in range(900))
        counts = {}
        for limit in (40, 240, 1200):
            parts = vector_index.text_parts('A title ' * 50, body, limit)
            title = ('A title ' * 50).strip()[:limit // 6]
            self.assertTrue(all(part.startswith(title + '\n') for part in parts))
            self.assertEqual(' '.join(part[len(title) + 1:] for part in parts), body)
            self.assertLessEqual(max(len(part) - len(title) - 1 for part in parts), limit)
            counts[limit] = len(parts)
        self.assertGreater(counts[40], counts[240])
        self.assertGreater(counts[240], counts[1200])
        self.assertEqual(vector_index.text_parts('t', body), vector_index.text_parts('t', body, 1200))

    def test_an_unknown_pooling_is_an_error_of_the_encoder(self):
        with self.assertRaisesRegex(ValueError, "pooling 'last'"):
            embedding.TransformerEncoder(self.root, dict(pooling='last', max_tokens=8))

    def test_a_model_with_fewer_values_than_the_size_stores_no_row(self):
        import rule_search
        path = self.define(sizes=[4, 16], size=4, full_size=16)
        vector_index.get_model(path)
        with self.assertRaisesRegex(ValueError, 'gives 8 values, and the definition names the size 16'):
            vector_index.build(self.path, path, [4, 16], kinds=('discovery',))
        self.assertEqual(self.rows(self.index(vector_models.resolve(path)), 'SELECT count(*) FROM embedding'), [(0,)])
        self.spec['sizes'] = [4, 16]
        self.registry.write_text(json.dumps(dict(version=1, default='small', models=dict(small=self.spec))))
        with self.assertRaisesRegex(ValueError, 'gives 8 values'):
            rule_search.build_vectors(self.path, [dict(condition='beam', action='steel')])
        self.assertEqual(self.rows(rule_search.vector_file(self.path), 'SELECT count(*) FROM embedding'), [(0,)])

    def test_golden_vectors(self):
        """A changed calculation fails here. Then raise PROTOCOL in harness/local_models.py and change these numbers."""
        self.assertEqual(local_models.PROTOCOL, 2)
        full = self.encoder().texts(['queue beam', 'attente unknown', 'file'])
        np.testing.assert_allclose(embedding.cut(full, 4), [
            [.76200080, .63500065, 0, .12700012], [1, 0, 0, 0], [0, 0, 0, 0]], atol=1e-6)

    def test_golden_pooling_of_the_transformer(self):
        try:
            import torch
        except ImportError:
            self.skipTest('torch is absent')

        class Inputs(dict):
            def to(self, device):
                return self
        hidden = torch.tensor([[[1., 2.], [3., 6.], [9., 9.]]])
        for pooling, dense, expected in (('cls', None, [1, 2]), ('mean', None, [2, 4]),
                                         ('mean', dict(weight=torch.tensor([[1., 1.]]), bias=torch.tensor([.5])), [6.5])):
            with self.subTest(pooling=pooling, dense=dense):
                encoder = object.__new__(embedding.TransformerEncoder)
                calls = []
                encoder.__dict__.update(
                    torch=torch, spec=dict(pooling=pooling, max_tokens=7), device='cpu', dense=dense,
                    tokenizer=lambda texts, **options: calls.append((texts, options['max_length'])) or Inputs(
                        attention_mask=torch.tensor([[1, 1, 0]])),
                    model=lambda **_: SimpleNamespace(last_hidden_state=hidden))
                np.testing.assert_allclose(encoder.texts(['beam']), [expected])
                self.assertEqual(calls, [(['beam'], 7)])


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class Build(DefinedCase):
    def fact_table(self, count=3):
        self.db.execute('CREATE TABLE kb_fact(fact_id TEXT, subject TEXT, predicate TEXT, object TEXT, language TEXT)')
        self.db.executemany("INSERT INTO kb_fact VALUES(?,'s','label',?,'en')",
                            [(f'f{number}', f'beam load {number}') for number in range(count)])
        self.db.commit()

    def build(self, model='small', kinds=('discovery',), sizes=(4,), **options):
        return vector_index.build(self.path, model, sizes, kinds=kinds, **options)

    def state(self, path=None):
        return vector_index.read_state(path or vector_index.index_path(self.path))

    def test_a_definition_and_the_short_form_write_their_own_files(self):
        self.build()
        path = vector_index.index_path(self.path)
        before = path.read_bytes()
        short = self.root / 'short.json'
        short.write_text('{"version": 1, "model": "small"}')
        for model in (self.define(), short):
            with self.subTest(model=model.name):
                record = vector_models.resolve(model)
                if model != short:
                    vector_index.get_model(model)
                result = self.build(model)
                self.assertEqual((result['status'], result['model']), ('ready', record['label']))
                self.assertEqual(result['index'], str(self.index(record)))
                state = self.state(self.index(record))
                self.assertEqual(state['source_path'], str(self.path))
                self.assertEqual(state[f"definition:{record['key']}"], record['digest'])
                self.assertEqual(json.loads(state[f"definition_text:{record['key']}"])['name'], record['name'])
                self.assertEqual(self.search('attente', record)['records'][0][:2], ['discovery', 'p1'])
        self.assertEqual(path.read_bytes(), before)

    def test_another_pooling_or_text_rule_reuses_no_vector(self):
        first = self.ready()
        second = self.define(folder='demo', lowercase=True)
        self.assertEqual(vector_models.resolve(second)['folder'], first['folder'])
        result = self.build(second)
        self.assertGreater(result['encoded'], 0)
        self.assertNotEqual(result['index'], str(self.index(first)))

    def test_a_complete_pass_keeps_the_vectors_of_an_open_pass(self):
        self.fact_table(vector_index.BATCH + 5)
        with patch.object(vector_index, 'READ', 4):
            stopped = self.build(kinds=('fact',), seconds=0)
        self.assertEqual((stopped['status'], stopped['encoded']), ('partial', 1))
        self.assertIn(f"pass:small@{'1' * 40}:fact", self.state())
        self.page('p1', 'message broker')
        self.db.commit()
        self.build()
        self.page('p1', 'queue')            # its earlier text loses its vector, although a pass of facts is open
        self.db.commit()
        changed = self.build()
        self.assertEqual(changed['encoded'], 1)
        path = vector_index.index_path(self.path)
        self.assertEqual(self.rows(path, 'SELECT count(*) FROM embedding WHERE digest NOT IN (SELECT digest FROM record_part)'), [(1,)])
        complete = self.build(kinds=('fact',))
        self.assertEqual((complete['status'], complete['reused']), ('ready', 1))
        self.assertEqual([key for key in self.state() if key.startswith('pass:')], [])

    def test_a_build_that_never_encodes_leaves_no_open_pass(self):
        self.two_models()
        self.build()
        shutil.rmtree(embedding.model_folder('second'))
        with self.assertRaisesRegex(ValueError, 'the model second has no local file'):
            self.build('second')
        self.assertEqual([key for key in self.state() if key.startswith('pass:')], [])

    def test_a_text_that_changes_during_a_stopped_pass_leaves_no_vector(self):
        self.build(seconds=0)
        self.page('p1', 'another load')
        self.db.commit()
        self.build()
        path = vector_index.index_path(self.path)
        self.assertEqual(self.rows(path, 'SELECT count(*) FROM embedding WHERE digest NOT IN (SELECT digest FROM record_part)'), [(0,)])

    def two_models(self):
        """A registry with a second model of the same files."""
        models = dict(small=self.spec, second=dict(self.spec, commit='2' * 40, lowercase=True))
        self.registry.write_text(json.dumps(dict(version=1, default='small', models=models)))
        shutil.copytree(embedding.model_folder('small'), embedding.model_folder('second'))
        return f"ready:small@{'1' * 40}:4", f"ready:second@{'2' * 40}:4"

    def test_a_mark_stands_only_with_a_vector_for_each_text(self):
        self.fact_table()
        small, second = self.two_models()
        self.build(kinds=('discovery', 'fact'))
        result = self.build('second')               # the facts have no vector of the second model
        self.assertEqual((result['status'], result['kinds_to_build']), ('incomplete', ['fact']))
        self.assertEqual({key for key in self.state() if key.startswith('ready:')}, {small})
        answer = self.search('queue', 'second')
        self.assertEqual(answer['state'], 'missing')
        self.assertIn('rows of the kind fact have no vector of this model', answer['reason'])
        self.assertEqual(self.build('second', ('fact',))['status'], 'ready')
        self.assertEqual({key for key in self.state() if key.startswith('ready:')}, {small, second})
        self.db.execute("UPDATE kb_fact SET object='steel queue'")
        self.db.commit()
        self.build('second', ('fact',))
        self.assertEqual({key for key in self.state() if key.startswith('ready:')}, {second})
        self.assertEqual(self.search('queue')['state'], 'missing')

    def test_a_model_without_any_vector_left_loses_its_mark(self):
        small, second = self.two_models()
        self.build()
        for ident in ('p1', 'p2', 'p3'):
            self.page(ident, f'other {ident}')
        self.db.commit()
        self.build('second')
        self.assertEqual({key for key in self.state() if key.startswith('ready:')}, {second})

    def test_a_changed_registry_entry_with_the_same_name_ends_the_build(self):
        self.build()
        self.spec['lowercase'] = True
        self.registry.write_text(json.dumps(dict(version=1, default='small', models=dict(small=self.spec))))
        before = vector_index.index_path(self.path).read_bytes()
        with self.assertRaisesRegex(ValueError, 'another definition of small.*a new name'):
            self.build()
        self.assertEqual(vector_index.index_path(self.path).read_bytes(), before)
        answer = self.search('queue')
        self.assertEqual(answer['state'], 'missing')
        self.assertIn('another definition of small', answer['reason'])

    def test_an_earlier_file_without_the_digest_stays_in_use(self):
        self.build()
        path = vector_index.index_path(self.path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM vector_state WHERE key GLOB 'definition*' OR key='source_path'")
        self.assertEqual(self.search('queue')['records'][0][1], 'p1')
        self.assertEqual(self.build()['encoded'], 0)
        self.assertIn(f"definition:small@{'1' * 40}", self.state())

    def test_rename_keeps_the_vectors_of_a_moved_knowledge_base(self):
        record = self.ready()
        self.build()
        self.db.close()
        moved = self.root / 'moved.sqlite3'
        self.path.rename(moved)
        files = [vector_index.index_path(self.path), self.index(record)]
        notes = vector_index.describe(moved)
        self.assertEqual({Path(row['file']) for row in notes['other_files']}, set(files))
        self.assertIn('rename --from', notes['other_files'][0]['note'])
        for path in files:
            self.assertEqual(vector_index.rename(path.name, moved)['removed_marks'], [])
        self.path = moved
        self.assertEqual(self.search('attente', record)['records'][0][1], 'p1')
        self.assertEqual(self.build()['encoded'], 0)
        self.assertEqual(vector_index.describe(moved)['other_files'], [])

    def test_rename_with_another_source_state_leaves_no_mark(self):
        self.build()
        path = vector_index.index_path(self.path)
        other = self.root / 'other.sqlite3'
        shutil.copyfile(self.path, other)       # an invented database of three pages
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'belongs to .* this knowledge base exists. The program changed no file'):
            vector_index.rename(path, other)
        self.assertEqual((path.read_bytes(), vector_index.index_path(other).exists()), (before, False))
        self.db.close()
        self.path.unlink()
        target = vector_index.index_path(other)
        target.write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'exists'):
            vector_index.rename(path, other)
        target.unlink()
        result = vector_index.rename(path, other)
        self.assertEqual((len(result['removed_marks']), 'note' in result), (1, False))
        self.path = other
        self.assertEqual(self.search('queue')['state'], 'missing')
        self.assertEqual((self.build()['encoded'], self.search('queue')['records'][0][1]), (0, 'p1'))
        for name in ('x.sqlite3', str(self.path), '../' + target.name, 'a' * 24 + '.sqlite3'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'no vector file'):
                vector_index.rename(name, other)

    def test_rename_of_a_file_without_a_source_path_says_so(self):
        self.build()
        path = vector_index.index_path(self.path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM vector_state WHERE key='source_path'")
        moved = self.root / 'moved.sqlite3'
        self.db.close()
        self.path.rename(moved)
        self.assertIn('did not check the earlier path', vector_index.rename(path, moved)['note'])

    def command(self, *arguments):
        output = io.StringIO()
        with patch('sys.stdout', output), patch('sys.stderr', io.StringIO()) as errors:
            try:
                vector_index.main([str(value) for value in arguments])
            except SystemExit as error:
                return error.code, errors.getvalue()
        return json.loads(output.getvalue())

    def test_the_commands_take_the_choice_of_the_knowledge_base(self):
        path = self.define()
        self.assertEqual(self.command('models')['small']['downloaded'], True)
        shown = self.command('models', '--db', self.path)
        self.assertEqual((shown['model'], shown['origin'], shown['state']), ('small', 'the default of the registry', 'missing'))
        self.declare(path)
        label = vector_models.resolve(path)['label']
        shown = self.command('models', '--db', self.path)
        self.assertEqual((shown['model'], shown['origin'], shown['missing_files']),
                         (label, 'kb.json', ['model.safetensors', 'tokenizer.json']))
        self.command('get-model', '--db', self.path)
        result = self.command('build', '--db', self.path, '--kind', 'discovery')
        self.assertEqual((result['model'], result['sizes'], result['status']), (label, [4, 8], 'ready'))
        shown = self.command('models', '--db', self.path)
        self.assertEqual((shown['state'], shown['missing_files'], len(shown['files'])), ('ready', [], 1))
        self.assertEqual((shown['files'][0]['rows'], shown['files'][0]['vectors_without_a_row'],
                          shown['files'][0]['open_passes'], shown['files'][0]['models']),
                         ({'discovery': result['parts']}, 0, [], ['demo']))
        # A named model wins, and a full size of 0 in the settings removes the second size.
        local_models.change(size=8, full_size=0)
        result = self.command('build', '--db', self.path, '--kind', 'discovery', '--model', 'small')
        self.assertEqual((result['model'], result['sizes']), ('small', [8]))
        self.assertEqual(self.command('models', '--db', self.path, '--model', path)['origin'], 'the option --model')

    def test_a_faulty_choice_ends_a_command_with_its_reason(self):
        self.declare(self.root / 'absent.json')
        for command in (('build', '--db', self.path), ('get-model', '--db', self.path)):
            code, text = self.command(*command)
            self.assertEqual(code, 1)
            self.assertIn('this file does not exist', text)
        self.assertEqual(self.command('models', '--db', self.path)['state'], 'fault')
        self.assertFalse(vector_index.index_path(self.path).exists())


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class Order(Folders):
    """The order of many records against a plain calculation: sort all rows, then keep the first row of each record."""

    def matrix(self, count, seed=3):
        random = np.random.default_rng(seed)
        values, records, first = [], [], []
        for number in range(count):
            first.append(len(values))
            records.append((('discovery', 'fact')[number * 2 // max(count, 1)], f'r{number:05}', 0))
            values += [random.integers(-2, 3, 4) for _ in range(random.integers(1, 4))]     # small numbers give equal values
        matrix = object.__new__(vector_index.Matrix)
        kinds = np.array([row[0] for row in records])
        matrix.values = np.array(values, dtype=np.float32).reshape(-1, 4)
        matrix.records, matrix.first, matrix.token = records, np.array(first, dtype=np.int64), 'token'
        matrix.kinds = {kind: kinds == kind for kind in sorted(set(kinds.tolist()))}
        return matrix

    def search(self, matrix, **options):
        encoder = SimpleNamespace(texts=lambda texts, task: np.array([[1, 2, 0, 1]], dtype=np.float32))
        parts = SimpleNamespace(lock=threading.Lock(), values={}, threads={}, errors={}, seconds={},
                                get=lambda name, make: encoder if name.startswith('encoder|') else matrix)
        index = self.root / 'index'
        index.touch()
        with patch.object(vector_index, 'not_ready', return_value=None), patch.object(vector_index, 'read_state', return_value={}):
            return vector_index.Searcher().search(parts, str(index), 'multilingual-small', 4, 'text', **options)

    def plain(self, matrix, kinds=None):
        scores = np.round(matrix.values @ embedding.cut([[1, 2, 0, 1]], 4)[0], 6).tolist()
        owner = np.searchsorted(matrix.first, np.arange(len(scores)), side='right') - 1
        result = {}
        for row in sorted(range(len(scores)), key=lambda row: (-scores[row], row)):
            record = matrix.records[owner[row]]
            if kinds is None or record[0] in kinds:
                result.setdefault(record[1], [record[0], record[1], None, scores[row]])
        return list(result.values())

    def test_order_equals_the_plain_calculation(self):
        for count in (1, 2, 700):
            matrix = self.matrix(count)
            for kinds in (None, ['fact'], ['fact', 'discovery'], ['media']):
                expected = self.plain(matrix, kinds)
                for limit in (None, 1, 5, 349, 350, 5000):
                    with self.subTest(count=count, kinds=kinds, limit=limit):
                        answer = self.search(matrix, kinds=kinds, limit=limit)
                        self.assertEqual(answer['records'], expected[:limit])
                        self.assertEqual(answer['total'], len(expected))

    def test_an_empty_file_gives_no_record(self):
        answer = self.search(self.matrix(0), numbers=True)
        self.assertEqual((answer['numbers'], answer['known'], answer['total']), ('', 0, 0))

    def test_a_limit_below_one_gives_an_error_text(self):
        for limit in (0, -1, 'all', True):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, 'limit must be a positive whole number'):
                self.search(self.matrix(3), limit=limit)


def copy_package(target):
    """The programs of the process, in another folder."""
    for name, patterns in (('harness', ['*.py']), ('kb', ['*.py', '*.json', '*.jsonl', '*.sql'])):
        (target / name).mkdir(parents=True)
        for pattern in patterns:
            for path in (ROOT / name).glob(pattern):
                shutil.copy(path, target / name)
    return target


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class Processes(DefinedCase):
    def ask(self, record, text='queue', size=4, **options):
        answer = local_models.request('search', 30, wait=True, missing=True, index=str(self.index(record)), model=record,
                                      size=size, text=text, **options)
        self.assertIsNotNone(answer, 'no answer')
        return answer

    def process(self, option='vectors'):
        answer = local_models.request('warm', 20, wait=True, option=option, parts=[])
        self.assertEqual(answer, dict(state='ready'))
        return local_models.exchange(local_models.socket_path(option), dict(operation='status'), 2)['process']

    def wait_end(self, process):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if subprocess.run(['ps', '-o', 'stat=', '-p', str(process)], capture_output=True, text=True).stdout.strip()[:1] in ('', 'Z'):
                return
            time.sleep(.05)
        self.fail('the process did not end')

    def test_two_definitions_with_one_name_answer_with_their_own_vectors(self):
        first = self.ready('demo', sizes=(4,), full_size=None)
        second = self.ready('demo', order=-1, folder='turned', sizes=(8,), size=8, full_size=None)
        self.assertEqual((first['name'], second['name']), ('demo', 'demo'))
        for _ in range(2):
            self.assertEqual(self.ask(first)['records'][0][1], 'p1')
            self.assertEqual(self.ask(second, size=8)['records'][0][1], 'p1')
        vectors = [local_models.request('encode', 10, wait=True, model=record, texts=['queue'])['vectors'][0]
                   for record in (first, second)]
        self.assertEqual(vectors[0], vectors[1][::-1])
        self.assertNotEqual(vectors[0], vectors[1])
        self.assertEqual(sum(name.startswith('encoder|') for name in local_models.status()['process']['loaded']), 2)

    def test_absent_files_of_one_folder_stop_no_equal_model_of_another_folder(self):
        path = self.define()
        own = vector_models.resolve(path)
        small = vector_models.resolve('small')
        self.assertEqual(own['digest'], small['digest'])
        self.assertNotEqual(own['folder'], small['folder'])
        with self.assertRaisesRegex(ValueError, 'has no local file'):
            local_models.request('encode', 30, wait=True, model=own, texts=['queue'])
        self.assertEqual(local_models.request('encode', 30, wait=True, model='small', texts=['queue'])['state'], 'ready')

    def test_two_registry_versions_with_one_name_have_two_encoders(self):
        vectors = []
        for lower in (False, True):
            self.spec['lowercase'] = lower
            self.registry.write_text(json.dumps(dict(version=1, default='small', models=dict(small=self.spec))))
            vectors.append(local_models.request('encode', 30, wait=True, model='small', texts=['QUEUE'])['vectors'][0])
        self.assertFalse(any(vectors[0]))
        self.assertTrue(any(vectors[1]))

    def test_a_vector_file_without_the_mark_loads_no_encoder(self):
        path = self.define()
        vector_index.get_model(path)
        vector_index.build(self.path, path, [4], kinds=('discovery',), seconds=0)
        answer = self.ask(vector_models.resolve(path))
        self.assertEqual(answer['state'], 'missing')
        self.assertIn('Build them', answer['reason'])
        self.assertEqual(list(local_models.status()['process']['loaded']), ['vectors'])
        with self.assertRaisesRegex(ValueError, 'no complete vectors'):
            local_models.request('search', 5, wait=True, index=str(self.index(vector_models.resolve(path))), model=str(path),
                                 size=4, text='queue')

    def test_warm_loads_both_sizes(self):
        local_models.change(vectors=True)
        vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        local_models.warm(lambda: [self.root / 'absent.sqlite3', self.path])
        self.process()
        local_models.warm(lambda: [self.path])
        end = time.monotonic() + 30
        while time.monotonic() < end:
            loaded = [name.split('|')[2] for name in local_models.status()['process'].get('loaded', {}) if name.count('|') == 3]
            if sorted(loaded) == ['4', '8']:
                return
            time.sleep(.05)
        self.fail(f'loaded: {loaded}')

    def test_package_copies_share_one_process_and_a_changed_copy_ends_it(self):
        process, copy = self.process(), copy_package(self.root / 'copy')
        with patch.object(local_models, 'ROOT', copy):
            self.assertEqual(self.process(), process)
            local_models.stop()
            self.wait_end(process)
            own = self.process()
        self.assertEqual(self.process(), own)
        with patch.object(local_models, 'ROOT', copy):
            with (copy / 'kb/embedding.py').open('a') as stream:
                stream.write('# changed\n')
            changed = self.process()
            self.assertNotEqual(changed, own)
            # An absent program file ends the process, and the next caller starts its own one.
            (copy / 'kb/model_worker.py').unlink()
        self.assertNotIn(self.process(), (changed, own, process))
        self.wait_end(changed)

    def test_another_set_of_library_versions_has_another_process(self):
        first = self.process()
        with patch('importlib.metadata.version', lambda name: '0'), patch.dict(local_models._VERSIONS, clear=True):
            self.assertNotEqual(self.process(), first)
            self.assertEqual(len(local_models.sockets('vectors')), 2)
        self.assertEqual(self.process(), first)
        self.assertEqual(len(local_models.status()['processes']), 2)
        self.assertTrue(local_models.stop('vectors'))
        self.wait_end(first)
        self.assertEqual(local_models.sockets(), [])

    def test_two_classifiers_never_answer_for_each_other(self):
        local_models.change(classifier=True)
        answers = {}
        vectors = self.process()
        for name in ('design', 'cause'):
            copy = copy_package(self.root / name)
            (copy / 'kb/request_model.py').write_text(f"def load(folder):\n    return lambda text: dict(question_type='{name}')\n")
            with patch.object(local_models, 'ROOT', copy):
                self.assertEqual(local_models.request('classify', 20, wait=True, text='x')['question_type'], name)
                answers[name] = local_models.socket_path('classifier'), copy
        self.assertEqual(len(local_models.sockets('classifier')), 2)
        for name, (_, copy) in answers.items():
            with patch.object(local_models, 'ROOT', copy):
                self.assertEqual(local_models.classify('x', 5)['question_type'], name)
        local_models.control('classifier', 'off')
        self.assertEqual(local_models.sockets('classifier'), [])
        self.assertEqual(self.process(), vectors)       # the other option keeps its process
        with patch.object(local_models, 'ROOT', answers['design'][1]):
            self.process('classifier')
        self.assertTrue(local_models.stop())            # without an option: both
        self.wait_end(vectors)
        self.assertEqual(local_models.sockets(), [])

    def test_a_process_of_an_earlier_version_stops_no_new_process(self):
        folder, seen = local_models.private_folder(local_models.socket_folder()), []

        class Earlier(socketserver.StreamRequestHandler):
            def handle(self):
                seen.append(json.loads(self.rfile.readline())['operation'])
                self.wfile.write(b'{"state": "stopped"}\n')
        with open(folder / 'start.lock', 'a') as lock, \
                socketserver.ThreadingUnixStreamServer(str(folder / local_models.EARLIER_SOCKET), Earlier) as server:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.05), daemon=True).start()
            self.assertEqual(self.ask(self.ready())['records'][0][1], 'p1')
            self.assertEqual(seen, [])
            local_models.control('vectors', 'off')
            self.assertEqual(seen[0], 'stop')
            server.shutdown()

    def test_the_program_refuses_a_caller_with_earlier_code(self):
        folder = local_models.private_folder(local_models.socket_folder())
        path = folder / local_models.EARLIER_SOCKET
        with open(folder / 'start.lock', 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'kb/model_worker.py'), str(path), str(lock.fileno())],
                                       pass_fds=(lock.fileno(),))
        self.addCleanup(process.wait, 10)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            try:
                state = local_models.exchange(path, dict(operation='status'), 2)
                break
            except OSError:
                time.sleep(.05)
        self.assertEqual((state['process'], state['loaded']), (process.pid, {}))
        import socket
        with socket.socket(socket.AF_UNIX) as link:
            link.connect(str(path))
            link.sendall(b'{"operation": "search", "version": "0", "index": "x", "model": "small", "size": 4, "text": "x"}\n')
            answer = json.loads(link.makefile().readline())
        self.assertEqual(answer, dict(error=model_worker.EARLIER_CALLER))
        self.assertEqual(process.wait(10), 0)
        with open(folder / 'start.lock', 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_failed_load_gets_another_attempt(self):
        path = self.define()
        record, parts, searcher = vector_models.resolve(path), model_worker.Parts(), vector_index.Searcher()

        def encode():
            end = time.monotonic() + 10
            while time.monotonic() < end:
                vectors = searcher.encode(parts, record, ['queue'])
                if vectors is not None:
                    return vectors
                time.sleep(.01)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, 'the model demo did not load: .*no local file model.safetensors.*'
                                        'interpreter is .*tries again after 30 seconds'):
                encode()
        vector_index.get_model(path)
        with self.assertRaisesRegex(ValueError, 'did not load'):
            encode()
        with patch.object(model_worker, 'RETRY_SECONDS', 0):
            self.assertEqual(encode().shape, (1, 8))
        self.assertEqual((parts.errors, parts.failed), ({}, {}))

    def test_a_call_waits_longer_for_a_calculation_than_for_a_load(self):
        states = []
        with patch.object(local_models, 'exchange', lambda *_: states.append(1) or dict(state='loading')):
            started = time.monotonic()
            self.assertIsNone(local_models.request('search', 5, wait=True, loading=.2, text='x'))
            self.assertLess(time.monotonic() - started, 2)
        with patch.object(local_models, 'exchange', lambda path, message, timeout: dict(state='ready', timeout=timeout)):
            self.assertGreater(local_models.request('search', 5, wait=True, loading=.2, text='x')['timeout'], 4)

    def test_a_long_cache_path_gets_a_folder_in_tmp(self):
        for length, short in ((70, False), (71, True)):
            base = '/' + 'c' * (length - len('/engineering-skills/worker') - 1)
            with self.subTest(length=length), patch.dict(os.environ, XDG_CACHE_HOME=base):
                self.assertEqual(len(str(local_models.cache_folder() / 'worker')), length)
                self.assertEqual(str(local_models.socket_folder()).startswith('/tmp/'), short)
                for option in local_models.OPTIONS:
                    self.assertLessEqual(len(os.fsencode(local_models.socket_path(option))), 103)


if __name__ == '__main__':
    unittest.main()
