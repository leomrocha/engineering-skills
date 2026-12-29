"""Verify the options, the resident process, the vector index and the joined search with an invented small model."""

import base64
from contextlib import closing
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'kb')]

import catalog_search
from harness import commands, local_models, operations, vector_models

try:
    import numpy as np
    from safetensors.numpy import save_file
    from tokenizers import Tokenizer, models, pre_tokenizers
    import embedding
    import vector_index
except ImportError:
    np = None

WORDS = ['queue', 'broker', 'message', 'beam', 'steel', 'load', 'file', 'attente', 'poutre', '[UNK]']


class Folders(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        change = patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root / 'config'), XDG_CACHE_HOME=str(self.root / 'cache'))
        change.start()
        self.addCleanup(change.stop)
        self.addCleanup(local_models.stop)


class Settings(Folders):
    def test_classifier_defaults_on_while_vectors_stay_off_without_a_file(self):
        self.assertEqual(local_models.settings(), local_models.DEFAULTS)
        self.assertTrue(local_models.settings()['classifier'])
        self.assertFalse(local_models.settings()['vectors'])
        local_models.change(vectors=True, unknown=1)
        self.assertTrue(local_models.settings()['vectors'])
        self.assertNotIn('unknown', json.loads(local_models.settings_path().read_text()))
        local_models.settings_path().write_text('{')
        value = local_models.settings()
        self.assertFalse(value['vectors'] or value['classifier'])
        self.assertIn('error', value)

    def test_a_cache_folder_that_the_training_writes_again_ends_the_process(self):
        import model_worker
        cache = local_models.cache_folder()
        with patch.object(local_models, 'socket_path', return_value=self.root / 'sockets' / 'classifier.sock'), \
                patch.object(local_models.subprocess, 'Popen') as process:
            local_models.start('classifier')
        process.assert_called_once()
        self.assertTrue(cache.is_dir(), 'the start made no cache folder')
        worker = model_worker.Worker()
        self.assertTrue(worker.present())
        shutil.rmtree(self.root / 'cache')
        self.assertFalse(worker.present())
        self.assertFalse(model_worker.Worker().present(), 'a process without its cache folder stays')
        (cache / 'models').mkdir(parents=True)      # request_model.load makes this folder before the training.
        self.assertFalse(worker.present(), 'a new folder stands for the deleted one')

    def test_the_process_encodes_texts_with_a_model_that_it_loads_one_time(self):
        import numpy as np
        import embedding
        import model_worker
        loads, name = [], local_models.registry()['default']

        class Encoder:
            def texts(self, texts, task):
                return np.array([[len(text), task == 'query'] for text in texts], dtype=np.float32)

        with patch.object(embedding, 'load', lambda model, device: loads.append(model['name']) or Encoder()):
            worker, message = model_worker.Worker(), dict(operation='encode', model=name, texts=['a', 'bcd'])
            until = time.monotonic() + 20
            while (answer := worker.answer(message))['state'] == 'loading' and time.monotonic() < until:
                time.sleep(.01)
            self.assertEqual(answer, dict(state='ready', vectors=[[1, 1], [3, 1]]))
            worker.answer(message)
        self.assertEqual(loads, [name])

    def test_explicitly_disabled_classifier_starts_no_process(self):
        local_models.change(classifier=False)
        with patch.object(local_models, 'start') as start:
            self.assertIsNone(local_models.classify('why does the service stop'))
            local_models.status()
        start.assert_not_called()

    def test_size_and_model_commands_accept_registered_values_only(self):
        value = local_models.control('vectors', 'size', '128')['settings']
        self.assertEqual((value['model'], value['size']), (local_models.registry()['default'], 128))
        self.assertEqual(local_models.vector_model(value, self.root / 'x')['full_size'], 384)
        value = local_models.control('vectors', 'full_size', '0')['settings']
        self.assertIsNone(local_models.vector_model(value, self.root / 'x')['full_size'])
        for action, argument in (('size', '100'), ('size', 'all'), ('model', 'absent')):
            with self.subTest(argument=argument), self.assertRaises(ValueError):
                local_models.control('vectors', action, argument)

    def test_an_installation_without_the_library_in_this_interpreter_names_both(self):
        done = subprocess.CompletedProcess([], 0, '', '')
        with patch.dict(local_models.LIBRARIES, classifier=['no_such_library_here']):
            with self.assertRaisesRegex(ValueError, 'no_such_library_here absent in .* after uv sync in '):
                local_models.install('classifier', run=lambda *_, **__: done)

    def test_the_state_and_the_installation_of_the_postgresql_driver_concern_the_registered_interpreter(self):
        def fake(*answers):
            calls, left = [], list(answers)
            def run(command, **_):
                calls.append(command)
                answer = left.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                code, text = answer
                return subprocess.CompletedProcess(command, code, text if not code else '', text if code else '')
            return calls, run
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop('UV_PROJECT_ENVIRONMENT', None)
        root = str(self.root)
        change = patch.object(local_models, 'ROOT', self.root)
        change.start()
        self.addCleanup(change.stop)
        calls, run = fake()
        self.assertIn('.venv is absent', local_models.driver_state(run)['reason'])        # uv run would make an environment
        self.assertEqual(calls, [])
        (self.root / '.venv').mkdir()
        (self.root / 'uv.lock').write_text('')
        there = 0, json.dumps(dict(driver='3.3.0', interpreter='/env/python'))
        absent = 0, json.dumps(dict(interpreter='/env/python', reason='the import of psycopg fails: no module'))
        calls, run = fake(there)
        state = local_models.driver_state(run)
        self.assertEqual((state['driver'], state['interpreter']), ('3.3.0', '/env/python'))
        self.assertNotIn('reason', state)
        self.assertEqual(calls[0][:8], ['uv', 'run', '--no-sync', '--offline', '--no-cache', '--project', root, 'python'])
        self.assertEqual(state['install'], f'uv sync --locked --inexact --extra postgresql --project {local_models.shlex.quote(root)}')
        for answer, reason in ((absent, 'no module'), ((2, 'no interpreter'), 'no interpreter'), ((0, ''), 'test of the driver failed'),
                               (FileNotFoundError('uv'), 'the command uv is absent'), (subprocess.TimeoutExpired('uv', 1), 'timed out')):
            with self.subTest(reason=reason):
                state = local_models.driver_state(fake(answer)[1])
                self.assertIsNone(state['driver'])
                self.assertIn(reason, state['reason'])
                self.assertIn('--extra postgresql', state['install'])

        calls, run = fake(there)
        self.assertEqual((local_models.install('postgresql', run), len(calls)), ([], 1))
        limits = []
        for seconds in (7, 0):
            local_models.driver_state(lambda command, **more: limits.append(more['timeout']) or fake(there)[1](command), seconds=seconds)
        self.assertEqual(limits, [7, None])         # 0 sets no limit
        other = self.root / 'other'
        (other / '.venv').mkdir(parents=True)
        calls, run = fake(there)
        self.assertIn(f'--project {local_models.shlex.quote(str(other))}', local_models.driver_state(run, root=other)['install'])
        self.assertEqual(calls[0][6], str(other))
        calls, run = fake(absent, (0, ''), there)
        self.assertEqual(local_models.install('postgresql', run), ['psycopg'])
        self.assertEqual(calls[1], ['uv', 'sync', '--locked', '--inexact', '--extra', 'postgresql', '--project', root])
        for answers, reason in (((absent, (1, 'no network')), 'no network'), ((absent, (0, ''), absent), 'psycopg absent in /env/python after uv sync'),
                                ((absent, FileNotFoundError('uv')), 'installation failed')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                local_models.install('postgresql', fake(*answers)[1])

    def test_the_driver_test_names_the_interpreter_with_and_without_the_driver(self):
        folder = self.root / 'no-driver/psycopg'
        folder.mkdir(parents=True)
        (folder / '__init__.py').write_text('raise ImportError("no libpq library")\n')
        def run(command, **_):
            return subprocess.run([sys.executable, *command[command.index('python') + 1:]], capture_output=True, text=True,
                                  env={**os.environ, 'PYTHONPATH': str(folder.parent)})
        (self.root / 'environment').mkdir()
        with patch.dict(os.environ, UV_PROJECT_ENVIRONMENT=str(self.root / 'environment')):
            state = local_models.driver_state(run)
        self.assertEqual((state['driver'], state['interpreter']), (None, sys.executable))
        self.assertIn('no libpq library', state['reason'])

    def test_failed_classifier_installation_preserves_the_default_setting(self):
        failed = type('Done', (), dict(returncode=1, stderr='no network'))()
        with patch('importlib.util.find_spec', return_value=None):
            with self.assertRaisesRegex(ValueError, 'no network'):
                local_models.install('classifier', run=lambda *_, **__: failed)
        with patch.object(local_models, 'install', side_effect=ValueError('no network')):
            with self.assertRaises(ValueError):
                local_models.control('classifier', 'on')
        self.assertTrue(local_models.settings()['classifier'])

    def test_both_families_parse_with_a_write_effect_for_each_change(self):
        for line, expected in (('/eng_sk_classifier on', ('classifier', 'on', None, 'write')),
                               ('/eng_sk_vectors status', ('vectors', 'status', None, 'read')),
                               ('/eng_sk_vectors size 128', ('vectors', 'size', '128', 'write')),
                               ('/eng_sk_vectors full size 384', ('vectors', 'full_size', '384', 'write'))):
            command = commands.parse(line)
            self.assertEqual((command.family, command.action, command.argument, command.effect), expected)


class Suggestion(unittest.TestCase):
    ANSWER = dict(question_type='design', question_probability=.8, discipline='software-engineer',
                  discipline_probability=.7)

    def route(self, prompt, answer):
        class Store:
            def snapshot(self):
                return {}
        with patch.object(local_models, 'classify', return_value=answer) as classify, \
                patch.object(operations, 'resolve', return_value=dict(harness=True)), \
                patch.object(operations.components, 'effective', return_value=True):
            return json.dumps(operations.suggestion_route(Store(), prompt)), classify.call_count

    def test_the_model_fills_an_empty_part_only(self):
        text, _ = self.route('please look at my little thing', self.ANSWER)
        self.assertIn('software-engineer', text)
        self.assertIn('The local classifier gave: question type (probability 0.80), discipline', text)
        self.assertEqual(self.route('please look at my little thing', None)[0], '{}')
        prompt = 'why does the unit test of the REST API and the database migration fail'
        with_model, calls = self.route(prompt, self.ANSWER)
        self.assertEqual((with_model, calls), (self.route(prompt, None)[0], 0))


SUBJECTS = ('queue', 'broker', 'message', 'attente'), ('beam', 'steel', 'load', 'poutre')


def write_model(folder, order=1, subjects=SUBJECTS):
    """Write the files of an invented static model with 8 values, and return its definition.

    Words of one subject share a direction. "attente" is near "queue", and "poutre" is near "beam". order=-1 reverses
    the values of each vector, and the similarities stay. Other subjects give other similarities."""
    folder.mkdir(parents=True)
    table = np.eye(len(WORDS), 8, dtype=np.float32) * .2
    for place, words in enumerate(subjects):
        for word in words:
            table[WORDS.index(word), place] += 1
    save_file({'embeddings': np.ascontiguousarray(table[:, ::order])}, folder / 'model.safetensors')
    tokenizer = Tokenizer(models.WordLevel({word: n for n, word in enumerate(WORDS)}, unk_token='[UNK]'))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.save(str(folder / 'tokenizer.json'))
    files = [dict(path=name, bytes=(folder / name).stat().st_size, sha256=embedding.file_sha256(folder / name))
             for name in ('model.safetensors', 'tokenizer.json')]
    return dict(type='static', weights='model.safetensors', tensor='embeddings', tokenizer='tokenizer.json',
                unknown='[UNK]', repository='example/small', commit='1' * 40, sizes=[4, 8], size=4, full_size=8,
                files=files, languages='invented', license='none')


class VectorCase(Folders):
    """A registry with the model `small`, and an invented knowledge base with three pages."""

    def setUp(self):
        super().setUp()
        self.spec = write_model(embedding.model_folder('small'))
        self.registry = self.root / 'models.json'
        self.registry.write_text(json.dumps(dict(version=1, default='small', models=dict(small=self.spec))))
        change = patch.object(vector_models, 'REGISTRY', self.registry)
        change.start()
        self.addCleanup(change.stop)
        self.path = self.root / 'demo.sqlite3'
        from discovery import SCHEMA
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA.read_text())
        for ident, text in (('p1', 'queue broker message'), ('p2', 'beam steel load'), ('p3', 'steel beam ' * 200)):
            self.page(ident, text)
        self.db.commit()

    def page(self, ident, text):
        columns = dict(discovery_id=ident, source_id='s', edition_id='e', source_sha256='a' * 64, source_kind='document',
                       locator=ident, content=text, discovery_status='discovered', text_status='extracted',
                       ocr_status='not_needed', created_at='2026-01-01')
        self.db.execute(f"INSERT OR REPLACE INTO discovery_record({','.join(columns)}) "
                        f"VALUES({','.join('?' * len(columns))})", tuple(columns.values()))

    def search(self, text, model='small', size=4, **options):
        from model_worker import Parts
        record = vector_models.resolve(model)
        parts, searcher = Parts(), vector_index.Searcher()
        end = time.monotonic() + 20
        while time.monotonic() < end:
            result = searcher.search(parts, str(vector_index.index_path(self.path, record['key'])), record, size, text, **options)
            if result is not None:
                return result
            time.sleep(.01)
        self.fail('no answer')


@unittest.skipIf(np is None, 'numpy, safetensors or tokenizers is absent')
class Vectors(VectorCase):
    def test_build_adds_absent_vectors_only_and_removes_vectors_of_changed_text(self):
        first = vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        self.assertEqual(first['status'], 'ready')
        self.assertGreater(first['encoded'], 3)
        again = vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        self.assertEqual((again['encoded'], again['parts']), (0, first['parts']))
        self.page('p1', 'message broker')
        self.db.commit()
        changed = vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        self.assertEqual((changed['encoded'], changed['parts']), (1, first['parts']))
        with closing(sqlite3.connect(vector_index.index_path(self.path))) as index:
            sizes = dict(index.execute('SELECT size,count(*) FROM embedding GROUP BY size'))
            self.assertEqual(set(sizes), {4, 8})
            digests = index.execute('SELECT count(DISTINCT digest) FROM record_part').fetchone()[0]
            self.assertEqual(set(sizes.values()), {digests})
            self.assertEqual(index.execute('SELECT DISTINCT length(value)-2*size FROM embedding').fetchall(), [(0,)])

    def test_numbers_name_the_same_records_as_the_full_answer(self):
        vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        with closing(sqlite3.connect(vector_index.index_path(self.path))) as index:
            names = catalog_search._vector_records(index)
        for text, kinds in (('queue', None), ('steel beam', ['discovery']), ('queue', ['fact'])):
            with self.subTest(text=text, kinds=kinds):
                full = self.search(text, kinds=kinds, full_size=8)
                short = self.search(text, kinds=kinds, full_size=8, numbers=True)
                numbers = np.frombuffer(base64.b64decode(short['numbers']), np.int32)
                values = np.frombuffer(base64.b64decode(short['similarities']), np.float32)
                self.assertEqual([names[number][:2] for number in numbers],
                                 [(row[0], row[1]) for row in full['records']])
                np.testing.assert_allclose(values, [row[3] for row in full['records']], atol=1e-5)
                self.assertEqual(short['known'], len(names))

    def test_vector_search_returns_every_record_and_refuses_numbers_of_another_file(self):
        vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        answer = self.search('queue', full_size=8, numbers=True)
        local_models.change(vectors=True)
        for name, reply, index, count in (('all', answer, 'ready', 3), ('replaced', dict(answer, known=9), 'semantic-loading', 0),
                                          ('no process', None, 'semantic-loading', 0)):
            with self.subTest(name=name), patch.object(local_models, 'request', return_value=reply):
                rows, state = catalog_search.vector_search(self.db, 'queue', None)
                self.assertEqual((state['index'], len(rows)), (index, count))
                if rows:
                    self.assertEqual(rows[0][:3], ('discovery', 'p1', None))

    def test_stopped_build_keeps_its_vectors_and_is_not_ready(self):
        part = vector_index.build(self.path, 'small', [4], kinds=('discovery',), seconds=0)
        self.assertEqual((part['status'], part['encoded']), ('partial', 1))
        answer = self.search('queue')
        self.assertEqual(answer['state'], 'missing')
        self.assertRegex(answer['reason'], 'no complete vectors of size 4 for small')
        self.assertEqual(vector_index.build(self.path, 'small', [4], kinds=('discovery',))['status'], 'ready')

    def test_search_finds_another_language_and_repeats_its_order(self):
        vector_index.build(self.path, 'small', [4, 8], kinds=('discovery',))
        for full_size in (None, 8):
            result = self.search('file attente', full_size=full_size)
            self.assertEqual(result['records'][0][:2], ['discovery', 'p1'])
            self.assertEqual(result, self.search('file attente', full_size=full_size))
            self.assertEqual([row[1] for row in result['records']].count('p3'), 1)
        self.assertEqual(self.search('poutre', kinds=['fact'])['records'], [])
        self.assertEqual(len(self.search('poutre', limit=1)['records']), 1)

    def test_picture_gets_a_vector_of_its_media_record_and_a_damaged_picture_a_report(self):
        self.db.execute('CREATE TABLE media_reference(media_reference_id TEXT, metadata_json TEXT)')
        folder = self.root / 'pictures'
        folder.mkdir()
        for name in ('beam', 'damaged'):
            (folder / name).write_text(name)
        (self.root / 'outside').write_text('outside')
        self.db.executemany('INSERT INTO media_reference VALUES(?,?)', [
            (name, json.dumps(dict(image_file=file))) for name, file in
            (('m1', 'beam'), ('m2', 'damaged'), ('m3', '../outside'), ('m4', 'absent'))])
        self.db.commit()

        class Pictures(embedding.StaticEncoder):
            def pictures(self, paths):
                if paths[0].name == 'damaged':
                    raise OSError('no image')
                return self.texts([path.read_text() for path in paths])

        self.spec['type'] = 'image_text'
        self.registry.write_text(json.dumps(dict(version=1, default='small', models=dict(small=self.spec))))
        encoder = Pictures(embedding.model_folder('small'), self.spec)
        for encoded in (4, 0):
            result = vector_index.build(self.path, 'small', [4, 8], kinds=('discovery', 'media'), images=folder,
                                        encoder=encoder)
            self.assertEqual((result['encoded'], result['failed']), (encoded + (encoded and result['parts'] - 4),
                                                                    [dict(id='m2', reason='no image')]))
        with patch.dict(embedding.ENCODERS, image_text=Pictures):
            self.assertEqual(self.search('poutre', kinds=['media'])['records'][0][1], 'm1')

    def test_records_come_in_parts_with_each_record_once(self):
        self.db.execute('CREATE TABLE src_source_passage(passage_id TEXT, statement_id TEXT, locator TEXT, summary TEXT)')
        self.db.executemany('INSERT INTO src_source_passage VALUES(?,NULL,?,?)', [
            (f'n{number}', f'page {number}', 'beam steel') for number in range(5)])
        self.db.commit()
        expected = [row[1] for row in vector_index.search_index._documents(self.db)]
        for count in (1, 2, 5, 50):
            with patch.object(vector_index, 'READ', count):
                rows = list(vector_index.record_texts(self.db, ('passage', 'fact')))
            self.assertEqual([row[1] for row in rows], expected)
            self.assertEqual(rows[0], ('passage', 'n0', 0, '', 'beam steel page 0'))
        self.assertEqual(len(expected), 5)

    def test_facts_with_a_language_can_give_their_text_alone(self):
        self.db.execute('CREATE TABLE kb_fact(fact_id TEXT, subject TEXT, predicate TEXT, object TEXT, language TEXT)')
        self.db.executemany('INSERT INTO kb_fact VALUES(?,?,?,?,?)', [
            ('f1', 's:1', 'rdfs:label', 'beam', 'en'), ('f2', 's:1', 'rdf:type', 's:2', None),
            ('f3', 's:2', 'rdfs:label', ' ', 'en'), ('f4', 's:2', 'rdfs:label', 'queue', 'en')])
        self.db.commit()
        plain = [(row[0], row[1], row[2] or 0, row[6], row[7]) for row in vector_index.search_index._documents(self.db)]
        self.assertEqual(list(vector_index.record_texts(self.db, ('fact',))), plain)
        self.assertEqual([row[1:] for row in vector_index.record_texts(self.db, ('fact',), 'text')],
                         [('f1', 0, '', 'beam'), ('f4', 0, '', 'queue')])
        for options, count in ((dict(facts='text'), 2), ({}, 2), (dict(facts='all'), 4), ({}, 4)):
            with self.subTest(options):
                self.assertEqual(vector_index.build(self.path, 'small', [4], kinds=('fact',), **options)['parts'], count)

    def test_a_label_fact_can_hold_the_vectors_of_the_further_names(self):
        self.db.executescript("""
            CREATE TABLE kb_fact(fact_id TEXT, subject TEXT, predicate TEXT, object TEXT, language TEXT);
            CREATE TABLE kb_meaning(meaning_id TEXT, entity_id TEXT, valid_until TEXT);
            CREATE TABLE kb_meaning_form(meaning_id TEXT, form_id TEXT, form_type TEXT);
            CREATE TABLE kb_lexical_form(form_id TEXT, written_form TEXT, language TEXT);
            INSERT INTO kb_fact VALUES('f1','s:1','rdfs:label','beam','en'),('f2','s:1','rdfs:label','column','fr'),
              ('f3','s:1','skos:definition','steel','en'),('f4','s:2','rdfs:label','column','en');
            INSERT INTO kb_meaning VALUES('m1','s:1',NULL),('m2','s:1','2020-01-01'),('m3','s:3',NULL);
            INSERT INTO kb_lexical_form VALUES('w1',' beam ','en'),('w2','queue','FR'),('w3','poutre','de'),('w4','old','en');
            INSERT INTO kb_meaning_form VALUES('m1','w1','canonical'),('m1','w2','synonym'),('m1','w3','synonym'),
              ('m2','w4','synonym'),('m3','w2','synonym');""")
        rows = {row[1]: row[4] for row in vector_index.record_texts(self.db, ('fact',), 'names')}
        self.assertEqual(rows, dict(f1=('beam', 'poutre'), f2=('column', 'queue'), f3='steel', f4='column'))
        for count in (1, 3):
            with patch.object(vector_index, 'READ', count):
                self.assertEqual({row[1]: row[4] for row in vector_index.record_texts(self.db, ('fact',), 'names')}, rows)
        self.assertEqual([vector_index.build(self.path, 'small', [4], kinds=('fact',), facts=facts)['parts']
                          for facts in ('text', 'names', None)], [4, 6, 6])
        self.assertEqual(self.search('poutre', kinds=['fact'])['records'][0][1], 'f1')
        self.assertEqual(self.search('queue', kinds=['fact'])['records'][0][1], 'f2')

    def test_download_with_another_digest_is_refused(self):
        import io
        (embedding.model_folder('small') / 'tokenizer.json').unlink()
        with self.assertRaisesRegex(ValueError, 'another SHA-256'):
            vector_index.get_model('small', opener=lambda *_, **__: io.BytesIO(b'other'))
        self.assertEqual(embedding.missing_files('small'), ['tokenizer.json'])
        self.assertEqual(list(embedding.model_folder('small').glob('*.part')), [])

    def test_text_parts_cover_the_whole_text(self):
        text = ' '.join(f'word{n}.' for n in range(900))
        parts = embedding.split_text(text)
        self.assertEqual(' '.join(parts), text)
        self.assertLessEqual(max(map(len, parts)), embedding.PART_CHARACTERS)


@unittest.skipIf(np is None, 'numpy is absent')
class Process(Folders):
    def test_one_process_answers_keeps_its_models_and_ends(self):
        first = local_models.request('warm', 20, wait=True, parts=[])
        self.assertEqual(first, dict(state='ready'))
        process = local_models.status()['process']
        self.assertTrue(process['same_code'])
        for _ in range(3):
            local_models.request('warm', 5, wait=True, parts=[])
        self.assertEqual(local_models.status()['process']['process'], process['process'])
        self.assertEqual(local_models.socket_path('vectors').parent.stat().st_mode & 0o077, 0)
        with self.assertRaisesRegex(ValueError, 'unknown operation'):
            local_models.request('other', 5, wait=True)
        with patch.object(local_models, 'code_version', return_value='changed'):
            self.assertIsNone(local_models.request('warm', 0.2, parts=[]))
        end = time.monotonic() + 10
        while time.monotonic() < end and local_models.status()['process']['state'] != 'stopped':
            time.sleep(.05)
        self.assertEqual(local_models.status()['process']['state'], 'stopped')

    def ended(self, process):
        end = time.monotonic() + 30
        while time.monotonic() < end:
            try:
                if os.waitpid(process, os.WNOHANG)[0]:
                    return True
            except ChildProcessError:
                return True
            time.sleep(.05)
        return False

    def test_a_process_without_its_cache_folder_ends_without_a_request(self):
        with tempfile.TemporaryDirectory(prefix='a-long-folder-name-for-a-socket-in-the-temporary-directory-') as folder:
            with patch.dict(os.environ, XDG_CACHE_HOME=folder):
                local_models.request('warm', 20, wait=True, parts=[])
                process, sockets = local_models.status()['process']['process'], local_models.socket_folder()
                self.assertEqual(sockets.parent, Path('/tmp'))
        self.assertTrue(self.ended(process), 'the process still runs')
        self.assertFalse(sockets.exists())

    def test_a_process_without_its_socket_ends_without_a_request(self):
        local_models.request('warm', 20, wait=True, parts=[])
        process = local_models.status()['process']['process']
        local_models.socket_path('vectors').unlink()
        self.assertTrue(self.ended(process), 'the process still runs')


if __name__ == '__main__':
    unittest.main()
