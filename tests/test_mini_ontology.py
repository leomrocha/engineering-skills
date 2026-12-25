"""The subset of the software engineering knowledge base that Git holds, and the choice between it and the complete file.

The tests of MiniOntology and CatalogChoice always run. The tests of CompleteOntology read the complete database, which
stays outside Git: they are skipped when this checkout does not have it. Each test opens both files read-only.
"""
from contextlib import ExitStack, closing
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'kb'), str(ROOT/'tests/software-engineering')]
import mcp_catalog  # noqa: E402
import ontology  # noqa: E402

MINI = ROOT/'kb/software-engineering/mini-ontology.sqlite3'
COMPLETE = ROOT/'kb/software-engineering/ontology.sqlite3'
QUESTIONS = ROOT/'tests/software-engineering'
SIZE_LIMIT = 50_000_000
ENGLISH_WORD = re.compile(r'\b(the|a|an|of|to|is|are|must|should|shall|may|and|in|for|with|not|or|be|that|this|by|on|as|it)\b', re.I)
# Words that carry the grammar of other languages. An English text holds more English words than words of this list.
OTHER_WORD = re.compile(r"\b(les?|la|des|du|une?|est|sont|doit|doivent|dans|pour|avec|qui|que|der|die|das|dem|den|und|ist|sind|muss|"
                        r"müssen|soll|sollten?|nicht|werden|wird|eine?[rnms]?|mit|von|el|els|los|las|para|por|una|del|gli|della|il|"
                        r"och|att|som|een|het|voor|niet|worden|kell|egy|hogy|duhet|dhe|trebuie|este|ja|tai|tulee|han)\b", re.I)
OTHER_SCRIPT = re.compile(r'[\u0400-\u06ff\u0900-\u0dff\u0e00-\u0e7f\u10a0-\u10ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]')
ACCENTED = re.compile(r'\b\w*[àâçèêëîïôùûœäöüßñãõéóíá]\w*\b', re.I)
WEB_ADDRESS = re.compile(r'https?://[^\s"<>]+', re.I)
LOCAL_PATH = re.compile(r'(?<![\w.])/(users|home|private)/\w|\bfile:/', re.I)
MARKS = {'definition_damaged', 'definition_missing', 'definition_not_english', 'name_translated', 'rule_reworded'}


def reader(path):
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)
    db.execute('PRAGMA query_only=ON')
    return closing(db)


def short(kind, value):
    """An identifier of the subset: a prefix and the start of the SHA-256 of the identifier in the complete file."""
    return None if value is None else kind+hashlib.sha256(value.encode()).hexdigest()[:12]


def answer(task):
    """The status of one question: PASS when the rows of its query are the expected rows."""
    path, block = task
    expect = json.loads(re.search(r'-- expect:\s*(.+)', block).group(1))
    sql = '\n'.join(line for line in block.splitlines() if not line.startswith('--')).strip().rstrip(';')
    with closing(ontology.open_db(path, 'read')) as db:
        ontology.use_as_of(db, json.loads((MINI.parent/'checks.json').read_text())['as_of'])
        return block.split()[2], 'PASS' if ontology.query(db, sql) == expect else 'FAIL'


def other_language(text):
    """The text is in another language than English: another script, or no more English words than words of OTHER_WORD."""
    other, english = len(OTHER_WORD.findall(text)), len(ENGLISH_WORD.findall(text))
    return bool(OTHER_SCRIPT.search(text)) or 1 < other >= english or bool(ACCENTED.search(text)) and other >= english


def competency(path):
    """Answer the questions in four processes: one query reads all current facts and takes some seconds."""
    text = (QUESTIONS/'competency_queries.sql').read_text(encoding='utf-8')
    blocks = [block for block in re.split(r'(?m)^(?=-- CQ:)', text) if block.startswith('-- CQ:')]
    with get_context('spawn').Pool(4) as pool:
        return dict(pool.map(answer, [(path, block) for block in blocks], chunksize=1))


class MiniOntology(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        opened = reader(MINI)
        cls.db = opened.__enter__()
        cls.addClassCleanup(cls.db.close)

    def none(self, sql):
        self.assertEqual(self.db.execute(sql).fetchmany(5), [])

    def test_the_file_is_small_and_whole(self):
        self.assertLess(MINI.stat().st_size, SIZE_LIMIT)
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
        self.none('PRAGMA foreign_key_check')
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0], ontology.SCHEMA_VERSION)

    def test_the_file_holds_no_page_text_no_media_and_no_local_path(self):
        tables = {name for (name,) in self.db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.assertFalse([name for name in tables if name.startswith('discovery_')])
        for name in tables & {'media_reference', 'media_segment', 'src_document_item'}:
            self.none(f'SELECT 1 FROM {name}')
        for name in tables:
            for column in [row[1] for row in self.db.execute(f'PRAGMA table_info("{name}")')]:
                with self.subTest(table=name, column=column):
                    rows = self.db.execute(f"""SELECT "{column}" FROM "{name}" WHERE "{column}" LIKE '%/users/%'
                      OR "{column}" LIKE '%/home/%' OR "{column}" LIKE '%/private/%' OR "{column}" LIKE '%file:%'""")
                    self.assertEqual([value for (value,) in rows if LOCAL_PATH.search(WEB_ADDRESS.sub('', value))][:5], [])

    def test_each_fact_rule_and_definition_names_its_source(self):
        for table, where in (('kb_fact', "origin='asserted'"), ('kb_inference_rule', "kind='case'"),
                             ('kb_meaning', "definition<>'' AND reference_uri IS NULL")):
            with self.subTest(table=table):
                self.none(f"""SELECT r.rowid FROM {table} r LEFT JOIN src_source_passage p USING(passage_id)
                  LEFT JOIN document_section s USING(section_id) LEFT JOIN document_edition e USING(edition_id)
                  LEFT JOIN source_document d USING(document_id)
                  WHERE {where} AND (coalesce(p.locator,'')='' OR coalesce(d.title,'')='' OR coalesce(e.url,'')='')""")
        self.none("""SELECT edition_id FROM document_edition LEFT JOIN src_edition_evidence USING(edition_id)
          WHERE coalesce(json_extract(rights_json,'$.licence'),'')=''""")

    def test_the_text_is_english(self):
        self.none("SELECT written_form,language FROM kb_lexical_form WHERE lower(language) NOT LIKE 'en%' AND language NOT IN ('und','zxx')")
        self.none("""SELECT m.meaning_id,j.value FROM kb_meaning m,json_each(m.definitions) j
          WHERE lower(json_extract(j.value,'$."@language"')) NOT LIKE 'en%' AND json_extract(j.value,'$."@language"') NOT IN ('und','zxx')""")
        rules = self.db.execute("SELECT rule_id,condition,action FROM kb_inference_rule WHERE kind='case'")
        self.assertEqual([row for row in rules if other_language(row[1]+' '+row[2]) or not ENGLISH_WORD.search(row[1]+' '+row[2])], [])
        for sql in ("SELECT meaning_id,definition FROM kb_meaning WHERE definition<>''",
                    "SELECT passage_id,summary FROM src_source_passage WHERE summary<>''",
                    'SELECT rule_id,description FROM kb_rule_exception'):
            with self.subTest(sql=sql):
                self.assertEqual([row for row in self.db.execute(sql) if other_language(row[1])], [])

    def test_the_language_check_finds_text_of_other_languages(self):
        for text in ('Die SBOM muss den Ersteller angeben.', 'Le compteur ne doit pas changer dans la boucle.', '团队不能发布该条目。',
                     'A Scrum Teamnek meg kell valósítania a célt, hogy egy terméket adjon.'):
            self.assertTrue(other_language(text), text)
        self.assertFalse(other_language('The team must not release the item.'))

    def test_the_path_check_ignores_case_and_reads_no_web_address(self):
        for text in ('/Users/name/file', 'see /users/name/file', 'FILE:/tmp/x', '"/Home/name"'):
            self.assertTrue(LOCAL_PATH.search(WEB_ADDRESS.sub('', text)), text)
        self.assertFalse(LOCAL_PATH.search(WEB_ADDRESS.sub('', 'https://www.cs.example.edu/users/name/x.PDF')))

    def test_each_entity_has_a_name(self):
        self.none("""SELECT entity_id FROM kb_entity WHERE entity_id NOT IN
          (SELECT m.entity_id FROM kb_meaning m JOIN kb_meaning_form f USING(meaning_id) WHERE f.form_type='canonical')""")

    def test_each_changed_or_absent_text_has_a_mark(self):
        self.assertLessEqual({case for (case,) in self.db.execute('SELECT DISTINCT case_id FROM kb_vocabulary_gap')}, MARKS)
        self.none("""SELECT meaning_id FROM kb_meaning WHERE definition='' AND definition_kind IS NOT 'logical'
          AND meaning_id NOT IN (SELECT record_id FROM kb_vocabulary_gap WHERE record_table='kb_meaning')""")
        self.none("""SELECT g.record_id FROM kb_vocabulary_gap g LEFT JOIN kb_inference_rule r ON r.rule_id=g.record_id
          WHERE g.case_id='rule_reworded' AND (r.version IS NULL OR r.version<2)""")

    def test_the_competency_questions_give_the_expected_answers(self):
        status = competency(MINI)
        self.assertEqual(len(status), 56)
        self.assertEqual({key: value for key, value in status.items() if value == 'FAIL'}, {})


@unittest.skipUnless(COMPLETE.is_file(), f'the complete knowledge base is not in this checkout: {COMPLETE.relative_to(ROOT)}')
class CompleteOntology(unittest.TestCase):
    def rows(self, path, sql):
        with reader(path) as db:
            return db.execute(sql).fetchall()

    def test_each_fact_of_the_subset_is_in_the_complete_file(self):
        sql = 'SELECT passage_id,fact_id,subject,predicate,object,object_kind,origin,valid_from,valid_until FROM kb_fact'
        complete = {(short('psg:', row[0]), *row[1:]) for row in self.rows(COMPLETE, sql)}
        self.assertEqual([row for row in self.rows(MINI, sql) if row not in complete][:5], [])

    def test_each_definition_of_the_subset_is_word_for_word_the_definition_of_the_complete_file(self):
        complete = {}
        for ident, text, items in self.rows(COMPLETE, "SELECT meaning_id,definition,definitions FROM kb_meaning WHERE definition<>''"):
            # The subset joins a word that a line break of the source page divides, for example "Sys- tems".
            complete[short('m-', ident)] = {value.replace('- ', '') for value in (text, *(item['@value'] for item in json.loads(items)))}
        subset = self.rows(MINI, "SELECT meaning_id,definition FROM kb_meaning WHERE definition<>''")
        self.assertEqual([row for row in subset if row[1].replace('- ', '') not in complete.get(row[0], ())][:5], [])

    def test_each_rule_is_equal_or_marked_and_names_an_earlier_version(self):
        sql = 'SELECT rule_id,version,passage_id,condition,action FROM kb_inference_rule'
        complete = {row[:2]: (short('psg:', row[2]), *row[3:]) for row in self.rows(COMPLETE, sql)}
        marked = {ident for (ident,) in self.rows(MINI, "SELECT record_id FROM kb_vocabulary_gap WHERE case_id='rule_reworded'")}
        for ident, version, passage, *text in self.rows(MINI, sql):
            if ident in marked:
                self.assertEqual(complete[ident, version-1][0], passage, ident)
            else:
                self.assertEqual(complete[ident, version], (passage, *text), ident)

    def test_the_competency_questions_give_the_expected_answers(self):
        self.assertEqual({key: value for key, value in competency(COMPLETE).items() if value == 'FAIL'}, {})

    def test_the_page_search_finds_the_expected_pages(self):
        import run_search_questions
        questions = json.loads((QUESTIONS/'search_questions.json').read_text(encoding='utf-8'))
        with reader(COMPLETE) as db:
            db.row_factory = sqlite3.Row
            results = run_search_questions.run(db, questions)
        self.assertEqual([row for row in results if row['status'] != 'PASS'], [])


class CatalogChoice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root/'.git').mkdir()
        self.complete = self.root/COMPLETE.relative_to(ROOT)
        self.mini = self.root/MINI.relative_to(ROOT)
        cache = patch.dict('os.environ', XDG_CACHE_HOME=str(self.root/'cache'))
        cache.start()
        self.addCleanup(cache.stop)

    def alias(self):
        path = mcp_catalog.catalog_metadata(None, self.root)[1]['software-engineering']
        with ExitStack() as stack:
            catalog, _ = mcp_catalog.open_catalog(None, stack, self.root)
        return path, catalog['software-engineering']

    def test_the_subset_answers_when_the_complete_file_is_absent(self):
        ontology.open_db(self.mini, 'init').close()
        path, info = self.alias()
        self.assertEqual(path, self.mini)
        self.assertNotIn('error', info)
        self.assertEqual(info['subset'], mcp_catalog.SUBSET.format(file=MINI.relative_to(ROOT).as_posix()))

    def test_the_complete_file_answers_when_both_exist(self):
        for path in (self.mini, self.complete):
            ontology.open_db(path, 'init').close()
        path, info = self.alias()
        self.assertEqual(path, self.complete)
        self.assertNotIn('error', info)
        self.assertNotIn('subset', info)

    def test_a_damaged_complete_file_gives_an_error_and_no_subset(self):
        ontology.open_db(self.mini, 'init').close()
        self.complete.write_bytes(b'damaged')
        path, info = self.alias()
        self.assertEqual(path, self.complete)
        self.assertIn('error', info)
        self.complete.unlink()
        self.complete.symlink_to(self.root/'gone.sqlite3')
        self.assertEqual(self.alias()[0], self.complete)

    def test_an_absent_pair_names_the_complete_file(self):
        path, info = self.alias()
        self.assertEqual(path, self.complete)
        self.assertIn('error', info)

    def test_the_repository_holds_the_file_of_the_alias(self):
        self.assertTrue(mcp_catalog.installed_file(COMPLETE).is_file())
        self.assertEqual(mcp_catalog.mini_file(COMPLETE), MINI)


if __name__ == '__main__':
    unittest.main()
