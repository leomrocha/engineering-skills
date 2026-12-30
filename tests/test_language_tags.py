"""Language tags: kb/acquire.py --language, the order of the tag of a text (the tag of the literal, the language of the
source, the sure result of build step language-check, und), build step language-check with its modes wait and log,
and no code path that gives a text the tag en by default."""
import contextlib
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import acquire  # noqa: E402
import build  # noqa: E402
import checks  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
import rdfimport  # noqa: E402
import table_import  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))

URL = 'local file: test source'
TURTLE = """@prefix ex: <http://e.example/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
ex:Pompe a owl:Class ; rdfs:label "pompe" ; rdfs:label "pump"@en ;
    skos:definition "Une machine qui déplace un fluide." ; skos:example "une pompe de voiture" .
ex:Vanne a owl:Class ; rdfs:label "vanne" ; rdfs:comment "Un organe qui règle un débit." .
"""


def kb_keys():
    """The keys of kb/ontology-engineering/kb.json without the key extractions (a build in a temporary folder writes
    no copy outside it)."""
    keys = json.loads((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text(encoding='utf-8'))
    keys.pop('extractions', None)
    return json.dumps(keys)


class AcquireLanguage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.listing = self.work / 'sources.jsonl'
        self.path = self.work / 'spec.html'
        self.path.write_bytes(b'<p>texte</p>')

    def test_language_option_writes_the_key_language_in_lowercase(self):
        with mock.patch('sys.stdout'):
            acquire.main([URL, '--path', str(self.path), '--source-list', str(self.listing), '--id', 'S1',
                          '--language', 'fr-CA'])
        [entry] = acquire.read_source_list(self.listing)
        self.assertEqual(entry['language'], 'fr-ca')
        self.assertEqual(json.loads(self.listing.read_text(encoding='utf-8'))['language'], 'fr-ca')

    def test_call_without_language_keeps_the_language_and_an_entry_without_language_holds_no_key(self):
        acquire.fetch(URL, self.path, self.listing, 'S1')
        self.assertNotIn('language', acquire.read_source_list(self.listing)[0])
        acquire.fetch(URL, self.path, self.listing, 'S1', language='fr')
        acquire.fetch(URL, self.path, self.listing, 'S1', title='Spec')
        self.assertEqual(acquire.read_source_list(self.listing)[0]['language'], 'fr')

    def test_text_without_the_shape_of_a_tag_is_refused_before_the_list_changes(self):
        for text in ('french', 'f', 'fr_FR', '', 'fr--ca'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                acquire.fetch(URL, self.path, self.listing, 'S1', language=text)
        self.assertFalse(self.listing.exists())

    def test_member_of_an_archive_takes_the_language_of_the_archive(self):
        archive = self.work / 'bundle.zip'
        with zipfile.ZipFile(archive, 'w') as bundle:
            bundle.writestr('a.md', '# Titre\n')
        acquire.fetch(URL, archive, self.listing, 'B', language='de')
        self.assertEqual({entry['id']: entry.get('language') for entry in acquire.read_source_list(self.listing)},
                         {'B': 'de', 'B--a.md': 'de'})


class RdfImportLanguage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / 'pompe.ttl'
        self.file.write_text(TURTLE, encoding='utf-8')

    def parse(self, language=None):
        parsed = rdfimport.Parsed(self.file, language=language)
        self.addCleanup(parsed.close)
        return parsed

    def test_untagged_literal_of_a_source_without_language_gets_und(self):
        parsed = self.parse()
        iri = 'http://e.example/Pompe'
        self.assertEqual(sorted(parsed.labels[iri]), [('pompe', 'und'), ('pump', 'en')])
        self.assertEqual(parsed.language_definitions[iri],
                         [{'@value': 'Une machine qui déplace un fluide.', '@language': 'und'}])
        self.assertEqual(parsed.examples[iri], [{'@value': 'une pompe de voiture', '@language': 'und'}])
        self.assertEqual(parsed.definitions['http://e.example/Vanne'], ('Un organe qui règle un débit.', 'und'))

    def test_untagged_literal_of_a_french_source_gets_fr_and_a_tagged_literal_keeps_its_tag(self):
        parsed = self.parse('fr')
        iri = 'http://e.example/Pompe'
        self.assertEqual(sorted(parsed.labels[iri]), [('pompe', 'fr'), ('pump', 'en')])
        self.assertEqual(parsed.language_definitions[iri],
                         [{'@value': 'Une machine qui déplace un fluide.', '@language': 'fr'}])
        self.assertEqual(parsed.examples[iri], [{'@value': 'une pompe de voiture', '@language': 'fr'}])
        records = rdfimport.records(parsed, 'S1')
        forms = {(f['written_form'], f['language'], f['form_type']) for f in records['forms']}
        self.assertIn(('pompe', 'fr', 'canonical'), forms)
        self.assertIn(('pump', 'en', 'canonical'), forms)

    def test_fact_of_an_untagged_text_literal_takes_the_language_of_the_source(self):
        self.file.write_text(TURTLE + 'ex:Vanne rdfs:label "7"^^<http://www.w3.org/2001/XMLSchema#integer> .\n',
                             encoding='utf-8')

        def facts(language):
            return {(f['predicate'], f['object']): f['language'] for f in self.parse(language).facts.values()
                    if f['object_kind'] == 'literal'}
        french = facts('fr')
        self.assertEqual(french[('rdfs:label', 'pompe')], 'fr')
        self.assertEqual(french[('skos:definition', 'Une machine qui déplace un fluide.')], 'fr')
        self.assertEqual(french[('rdfs:label', 'pump')], 'en')
        self.assertIsNone(french[('rdfs:label', '7')])
        # Without a language of the source, the fact of an untagged literal has no language (as kb/table_import.py).
        self.assertIsNone(facts(None)[('rdfs:label', 'pompe')])

    def test_definition_of_the_source_language_comes_first(self):
        self.file.write_text(TURTLE.replace('skos:definition "Une machine qui déplace un fluide."',
                                            'skos:definition "A machine that moves a fluid."@en, '
                                            '"Une machine qui déplace un fluide."@fr'), encoding='utf-8')
        iri = 'http://e.example/Pompe'
        self.assertEqual(self.parse('fr').definitions[iri], ('Une machine qui déplace un fluide.', 'fr'))
        self.assertEqual(self.parse('en').definitions[iri], ('A machine that moves a fluid.', 'en'))
        # Without a language of the source, the order of the earlier imports keeps the key definition (and the
        # meaning ID): a text without a tag or with the tag en, then the code-point order of the text.
        self.assertEqual(self.parse().definitions[iri], ('A machine that moves a fluid.', 'en'))
        self.assertEqual([v['@language'] for v in self.parse('fr').language_definitions[iri]], ['fr', 'en'])
        self.file.write_text(TURTLE.replace('skos:definition "Une machine qui déplace un fluide."',
                                            'skos:definition "Zu Maschine."@en, "Ab Maschine."@de'), encoding='utf-8')
        self.assertEqual(self.parse().definitions[iri], ('Zu Maschine.', 'en'))
        self.assertEqual(self.parse('de').definitions[iri], ('Ab Maschine.', 'de'))


class NoEnglishDefault(unittest.TestCase):
    # Python forms of a default tag en: `x or 'en'`, `language='en'` (not the SQL column l.language='en'),
    # `default='en'`, `.get('language', 'en')` and `.setdefault('language', 'en')`.
    PATTERNS = (r"""or\s+['"]en['"]""", r"""(?<![.\w])language\s*=\s*['"]en['"]""",
                r"""default\s*=\s*['"]en['"]""", r"""\.get\(\s*['"]language['"]\s*,\s*['"]en['"]\s*\)""",
                r"""\.setdefault\(\s*['"]language['"]\s*,\s*['"]en['"]""")

    def test_no_code_path_writes_en_by_default(self):
        found = []
        for path in sorted((ROOT / 'kb').glob('*.py')):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                if any(re.search(pattern, line) for pattern in self.PATTERNS):
                    found.append(f'{path.name}:{number}: {line.strip()}')
        self.assertEqual(found, [])

    def test_term_and_candidate_without_language_get_und(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = Path(tmp) / 'a.md'
            text.write_text('# Head\n\n' + 'flow meter reading. ' * 4 + '\n', encoding='utf-8')
            terms = passages.terms(text, 'markdown')
            self.assertTrue(terms)
            self.assertEqual({t['language'] for t in terms}, {'und'})
            self.assertEqual({t['language'] for t in passages.terms(text, 'markdown', language='fr')}, {'fr'})
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'passages.py'), 'terms', str(text),
                                     '--format', 'markdown'], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual({t['language'] for t in json.loads(result.stdout)}, {'und'})


class LanguageCheckStep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        (self.tmp / 'src').mkdir()
        (self.tmp / 'src' / 'p.ttl').write_text(TURTLE, encoding='utf-8')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl')])
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text(kb_keys(), encoding='utf-8')
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}), encoding='utf-8')
        self.out = self.tmp / 'out'

    def build(self, **options):
        return build.build(self.db, self.listing, self.out, 3, **options)

    def write_result(self, **result):
        (self.out / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {'p': result}}), encoding='utf-8')

    def forms(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return set(db.execute("SELECT f.written_form,f.language FROM kb_lexical_form f"))

    def test_source_without_language_and_without_mode_stops_with_the_question(self):
        state = self.build()
        # The question comes at the start of the build, before step init.
        self.assertEqual(state['finished'], [])
        self.assertEqual(state['next']['step'], 'language-check')
        inputs = state['next']['inputs']
        self.assertIsNone(inputs['mode'])
        self.assertEqual(inputs['question'], build.LANGUAGE_QUESTION)
        self.assertEqual(inputs['modes'], ['wait', 'log'])
        self.assertEqual(inputs['sources'], ['p'])
        self.assertTrue((ROOT / inputs['prompt']).is_file())

    def test_sure_result_gives_the_language_of_the_source_to_the_import(self):
        state = self.build(language_check='log')
        self.assertEqual(state['language_check'], 'log')
        [source] = state['next']['inputs']['sources']
        self.assertEqual((source['id'], source['class'], source['source']),
                         ('p', 'structured', str(self.tmp / 'src' / 'p.ttl')))
        self.assertEqual(state['next']['inputs']['result'], str(self.out / build.LANGUAGE_RESULT))
        self.write_result(language='FR', sure=True, by='agent', reason='the labels and definitions are French')
        state = self.build()
        self.assertEqual(state['records']['language-check'],
                         {'mode': 'log', 'languages': {'p': 'fr'}, 'undetermined': []})
        self.assertEqual(state['next']['step'], 'terms')
        self.assertTrue(state['imported']['p'].endswith(' language fr'))
        self.assertIn(('pompe', 'fr'), self.forms())
        self.assertIn(('pump', 'en'), self.forms())
        documents = {d['id']: d for d in build.term_documents(self.out, self.listing, self.db)}
        self.assertEqual(documents['p']['language'], 'fr')

    def test_mode_log_with_a_result_that_is_not_sure_logs_the_warning_and_gives_und(self):
        self.build(language_check='log')
        self.write_result(language='fr', sure=False, by='agent', reason='too few words')
        state = self.build()
        record = state['records']['language-check']
        self.assertEqual((record['undetermined'], record['warning']), (['p'], build.LANGUAGE_WARNING))
        self.assertEqual(state['next']['step'], 'terms')
        self.assertIn(('pompe', 'und'), self.forms())
        self.assertNotIn(('pompe', 'en'), self.forms())
        self.assertEqual(build.term_documents(self.out, self.listing, self.db)[0]['language'], 'und')

    def test_mode_wait_stops_until_the_user_gives_the_language(self):
        self.build(language_check='wait')
        self.write_result(language=None, sure=False, by='agent', reason='too few words')
        state = self.build()
        self.assertEqual(state['next']['step'], 'language-check')
        [unsure] = state['next']['inputs']['unsure']
        self.assertEqual((unsure['id'], unsure['result']['sure']), ('p', False))
        self.write_result(language='fr', sure=True, by='user', reason='the user states the language')
        state = self.build()
        self.assertEqual(state['records']['language-check']['languages'], {'p': 'fr'})
        self.assertIn(('pompe', 'fr'), self.forms())

    def test_key_language_of_the_source_list_wins_and_needs_no_check(self):
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl', language='fr')])
        state = self.build()
        self.assertEqual(state['records']['language-check'], {'mode': None, 'languages': {'p': 'fr'},
                                                              'undetermined': []})
        self.assertIn(('pompe', 'fr'), self.forms())

    def test_result_without_the_shape_stops_the_build(self):
        self.build(language_check='log')
        for result in (dict(language='french', sure=True), dict(language='fr')):
            with self.subTest(result=result):
                self.write_result(**result)
                with self.assertRaises(ValueError):
                    self.build()
        # A sure result without a language gives a warning, and the source keeps its unknown language.
        self.write_result(language=None, sure=True)
        with checks.collected_warnings() as warnings:
            self.build()
        self.assertIn('a sure result needs a language', warnings[0])
        self.assertIn(('pompe', 'und'), self.forms())

    def definitions(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return {entity: (json.loads(definitions), json.loads(examples)) for entity, definitions, examples in
                    db.execute('SELECT entity_id,definitions,examples FROM kb_meaning WHERE valid_until IS NULL')}

    def label_facts(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return set(db.execute("SELECT object,language FROM kb_fact WHERE predicate='rdfs:label' "
                                  "AND valid_until IS NULL"))

    def test_language_change_after_an_import_replaces_the_tag_und(self):
        self.build(language_check='log')
        self.write_result(language=None, sure=False, by='agent', reason='too few words')
        self.build()
        self.assertIn(('pompe', 'und'), self.forms())
        self.assertIn(('pompe', None), self.label_facts())
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl', language='fr')])
        # Without --rerun, the finished steps stay.
        self.build()
        self.assertIn(('pompe', 'und'), self.forms())
        # The command of LANGUAGE_WARNING.
        state = self.build(rerun='language-check')
        self.assertEqual(state['records']['language-check']['languages'], {'p': 'fr'})
        self.assertEqual(state['records']['import']['files'], ['p'])
        forms = self.forms()
        self.assertTrue({('pompe', 'fr'), ('vanne', 'fr'), ('pump', 'en')} <= forms)
        self.assertEqual({form for form in forms if form[1] == 'und'}, set())
        definitions, examples = self.definitions()['ex:Pompe']
        self.assertEqual(definitions, [{'@value': 'Une machine qui déplace un fluide.', '@language': 'fr'}])
        self.assertEqual(examples, [{'@value': 'une pompe de voiture', '@language': 'fr'}])
        self.assertEqual(self.definitions()['ex:Vanne'][0],
                         [{'@value': 'Un organe qui règle un débit.', '@language': 'fr'}])
        self.assertEqual(self.label_facts(), {('pompe', 'fr'), ('pump', 'en'), ('vanne', 'fr')})
        with closing(ontology.open_db(self.db, 'read')) as db:
            withdrawn = {table for table, in db.execute('SELECT table_name FROM hist_record_withdrawal')}
        self.assertEqual(withdrawn, {'kb_meaning_form', 'kb_lexical_form'})

    def test_build_state_before_step_language_check_finishes_the_step_without_a_check(self):
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl', language='fr')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        digest = state['imported']['p']
        stored = json.loads((self.out / build.STATE_FILE).read_text(encoding='utf-8'))
        stored['finished'].remove(build.LANGUAGE_STEP)
        stored['records'].pop(build.LANGUAGE_STEP)
        (self.out / build.STATE_FILE).write_text(json.dumps(stored), encoding='utf-8')
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['records'][build.LANGUAGE_STEP],
                         dict(mode=None, languages={}, undetermined=[], reason=build.LANGUAGE_EARLIER_STATE))
        self.assertEqual(state['imported']['p'], digest)

    def test_key_language_of_the_source_list_without_the_shape_of_a_tag_gives_a_warning(self):
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl', language='french')])
        with checks.collected_warnings() as warnings:
            self.assertIsNone(build.source_language(dict(id='p', language='french'), {}))
            self.assertEqual(build.source_language(dict(id='p', language='french'), dict(p=dict(sure=True, language='de'))), 'de')
            self.assertEqual(build.source_language(dict(id='p', language='FR'), {}), 'fr')
            self.build()
        self.assertIn('source list entry p: key language: ', warnings[0])
        # The step language-check asks for the language of this source, as for a source without the key language.
        self.assertEqual(self.build()['next']['inputs']['sources'], ['p'])
        self.assertEqual(self.build(language_check='wait')['next']['step'], 'language-check')
        self.assertEqual(build.unsure_language_results(self.out, self.listing), ['p'])
        self.write_result(language='fr', sure=True)
        self.build()
        self.assertIn(('pompe', 'fr'), self.forms())

    def test_markdown_source_is_checked_and_a_knowledge_base_source_is_not(self):
        (self.tmp / 'src' / 'a.md').write_text('# Titel\n\nDie Pumpe fördert das Wasser.\n', encoding='utf-8')
        ontology.open_db(self.tmp / 'src' / 'other.sqlite3', 'init').close()
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl'), dict(id='a', path='src/a.md'),
                                                 dict(id='k', path='src/other.sqlite3')])
        state = self.build(language_check='log')
        sources = {source['id']: source for source in state['next']['inputs']['sources']}
        self.assertEqual(sorted(sources), ['a', 'p'])
        self.assertEqual(sources['a']['class'], 'docling')
        self.assertTrue(Path(sources['a']['text']).is_file())
        (self.out / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {
            'p': dict(language=None, sure=False, by='agent', reason='too few words'),
            'a': dict(language='de', sure=True, by='agent', reason='the text is German')}}), encoding='utf-8')
        state = self.build()
        self.assertEqual(state['records']['language-check'],
                         dict(mode='log', languages={'a': 'de'}, undetermined=['p'], warning=build.LANGUAGE_WARNING))
        documents = {d['id']: d['language'] for d in build.term_documents(self.out, self.listing, self.db)}
        self.assertEqual((documents['a'], documents['p']), ('de', 'und'))

    def test_unsure_results_of_an_automated_build_let_the_build_pass_the_step(self):
        acquire.write_source_list(self.listing, [dict(id='p', path='src/p.ttl'), dict(id='q', path='src/p.ttl',
                                                                                         language='fr')])
        self.assertEqual(build.unsure_language_results(self.out, self.listing), ['p'])
        self.assertEqual(build.unsure_language_results(self.out, self.listing), [])
        self.assertEqual(build.read_language_results(self.out)['p'],
                         dict(language=None, sure=False, by='code', reason=build.AUTOMATED_LANGUAGE_REASON))
        state = self.build(language_check='log')
        self.assertEqual(state['records']['language-check']['undetermined'], ['p'])
        self.assertNotEqual(state['next']['step'], 'language-check')

    def test_improvement_loop_waits_for_the_result_file_of_step_language_check(self):
        import improve
        state = self.build()
        result = str(self.out / build.LANGUAGE_RESULT)
        state['next']['inputs']['result'] = result
        self.assertEqual(improve.build_wait(state, self.out / build.STATE_FILE), [result])

    def test_option_stores_the_mode_and_refuses_another_value(self):
        with self.assertRaises(ValueError):
            self.build(language_check='ask')
        with mock.patch('sys.stdout'):
            build.main(['--db', str(self.db), '--source-list', str(self.listing), '--out', str(self.out),
                        '--max-ocr-agents', '3', '--language-check', 'wait'])
        state = json.loads((self.out / build.STATE_FILE).read_text(encoding='utf-8'))
        self.assertEqual(state['language_check'], 'wait')
        self.assertEqual(self.build()['next']['inputs']['mode'], 'wait')


class TableSourceLanguage(unittest.TestCase):
    """A database source through its map: labels without a tag take the language of the source, else und; a new
    language replaces the tag und."""

    def setUp(self):
        from test_table_import import database_map, make_database
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        (self.tmp / 'src').mkdir()
        make_database(self.tmp / 'src' / 's.sqlite3')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id='s', path='src/s.sqlite3')])
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text(kb_keys(), encoding='utf-8')
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}), encoding='utf-8')
        self.out = self.tmp / 'out'
        path = table_import.map_path(self.tmp, 's')
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(database_map(acquire.sha256_file(self.tmp / 'src' / 's.sqlite3'))),
                        encoding='utf-8')

    def build(self, **options):
        return build.build(self.db, self.listing, self.out, 3, **options)

    def forms(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return set(db.execute('SELECT f.written_form,f.language FROM kb_meaning_form mf JOIN kb_lexical_form f '
                                  'USING(form_id)'))

    def test_label_takes_the_sure_language_else_und_and_a_new_language_replaces_und(self):
        self.build(language_check='log')
        (self.out / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {'s': dict(
            language=None, sure=False, by='agent', reason='codes and short labels only')}}), encoding='utf-8')
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(self.forms(), {('tank', 'und'), ('Pipe', 'und')})
        (self.out / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {'s': dict(
            language='fr', sure=True, by='user', reason='the user states the language')}}), encoding='utf-8')
        state = self.build(rerun='language-check')
        self.assertEqual(state['records']['import']['files'], ['s'])
        self.assertEqual(self.forms(), {('tank', 'fr'), ('Pipe', 'fr')})


class SkillText(unittest.TestCase):
    def test_skill_and_prompt_state_the_question_the_modes_and_the_order_of_the_tag(self):
        skill = (ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md').read_text(encoding='utf-8')
        for text in ('At the start of the build, the coordinator asks the user to choose the mode of the language '
                     'check for the whole run: "wait for the user" (`--language-check wait`) or "log only" '
                     '(`--language-check log`).',
                     '`skills/knowledge-curation/agents/language-check.md`',
                     'else the language of the build step `language-check` when its result is sure; else `und`',
                     'No code gives a text the tag `en` without one of these sources.'):
            with self.subTest(text=text):
                self.assertIn(text, skill)
        self.assertNotIn('This behavior is open work.', skill)
        prompt = (ROOT / build.LANGUAGE_PROMPT).read_text(encoding='utf-8')
        self.assertIn('`wait` means "wait for the user". `log` means "log only".', prompt)
        terms = (ROOT / build.TERMS_PROMPT).read_text(encoding='utf-8')
        self.assertIn('--language LANGUAGE', terms)


if __name__ == '__main__':
    unittest.main()
