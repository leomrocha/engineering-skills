"""Exact quantities, sound marks and joined ranks in the search of knowledge. Every row is invented."""
from fractions import Fraction
import json
from pathlib import Path
import sqlite3
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_search_pages import Case
import catalog_ranking
from catalog_ranking import asked, joined_points, judge, named_quantities, quantities, sentence_points
import catalog_search
import discovery
import search_index


def note(value, unit):
    return dict(schema_version=1, quantities=[dict(name='value', value=value, unit=unit)])


class Quantities(unittest.TestCase):
    def test_numbers_and_units_of_a_text(self):
        for text, expected in (
                ('7 MΩ', [(7, 'MΩ')]), ('7 M\u2126', [(7, 'MΩ')]), ('2.4 bar', [('12/5', 'bar')]), ('-20 °C', [(-20, '°C')]),
                ('\u221220℃', [(-20, '°C')]), ('5 \u00b5F', [(5, 'μF')]), ('5 uF', [(5, 'μF')]), ('5V.', [(5, 'V')]),
                ('圧力5MPaの', [(5, 'MPa')]), ('5 Nm', [(5, 'N·m')]), ('10 N/mm²', [(10, 'N/mm2')]), ('5 mm/side', [(5, 'mm')]),
                ('1,250 kg', [('5/4', 'kg'), (1250, 'kg')]), ('1 250,5 kg', [('2501/2', 'kg'), ('501/2', 'kg')]),
                ('7 ± 0.1 mΩ', [(7, 'mΩ')]), ('version 1.2.3 V', []), ('M8 bolt', []), ('5 équipes', [])):
            with self.subTest(text=text):
                self.assertEqual([(number, unit) for number, unit, _ in quantities(text)],
                                 [(Fraction(number), unit) for number, unit in expected])

    def test_a_range_is_no_single_number(self):
        for text in ('2-4 bar', '2 to 4 bar', '2\u20134 bar', '2...4 bar'):
            with self.subTest(text=text):
                self.assertEqual([number for number, _, _ in quantities(text)], [(2, 4)])
                self.assertEqual(judge(asked('2-4 bar'), text)[0], 1)
                for other in ('2.4 bar', '4 bar', '-4 bar'):
                    self.assertEqual(judge(asked(other), text), (0, []))

    def test_a_warning_names_both_units(self):
        for request, text, names in (('7 MΩ', 'has 7 mΩ', ('milliohm', 'megaohm')), ('80 mW', 'gives 80 MW', ('megawatt', 'milliwatt')),
                                     ('10 Mbit/s', 'gives 10 Mbit/s or 10 mbit/s', ('no known unit', 'megabit per second')),
                                     ('5 nm', 'torque 5 Nm', ('newton metre', 'nanometre')), ('MΩ range', 'the mΩ range', ('milliohm', 'megaohm'))):
            with self.subTest(request=request):
                warning, = judge(asked(request), text)[1]
                for name in names:
                    self.assertIn(name, warning)

    def test_no_warning_without_a_case_difference(self):
        for request, text in (('7 MΩ', '7 M\u2126 and 8 mΩ'), ('5 kV', '5000 V'), ('5 ml', '5 mL'), ('-20 °C', '20 °C'),
                              ('minutes of the meeting', '5 min'), ('pump seal', '7 mΩ')):
            with self.subTest(request=request):
                self.assertEqual(judge(asked(request), text)[1], [])

    def test_a_spelled_unit_in_another_case_has_a_warning(self):
        for request, text in (('100 kOhm', 'rc 100 KOhm'), ('100 kΩ', 'rc 100 KOhm'), ('10 uF', '10 UF'), ('10 \u00b5F', '10 UF'),
                              ('20 degC', '20 DEGC'), ('5 N·m', '5 n·m'), ('50 Mohm', '50 mΩ')):
            with self.subTest(request=request):
                count, warnings = judge(asked(request), text)
                self.assertEqual((count, len(warnings)), (0, 1))
        for request, text in (('100 kOhm', '100 kΩ'), ('10 uF', '10 \u00b5F'), ('20 degC', '20 ℃'), ('5 Nm', '5 N·m')):
            with self.subTest(request=request):
                self.assertEqual(judge(asked(request), text), (1, []))

    def test_names(self):
        self.assertEqual(named_quantities(['7 mΩ, 7 mΩ and 5 a']), [dict(symbol='mΩ', name='milliohm', text='7 mΩ')])
        from units import UNITS
        # The symbol "in" of the inch is a word of most texts, so the search takes only inch and inches.
        plain = [unit for unit in UNITS if unit != 'in' and unit[0] not in '[1' and not unit.startswith('delta') and not unit.endswith(('By', 'ibit'))]
        self.assertEqual([unit for unit in plain if not catalog_ranking.unit_name(catalog_ranking.unit_key(unit))], [])

    def test_a_long_text_takes_bounded_time(self):
        for part in ('123 456 789 ', '1', '5 a/', '5 V ', 'a', ' '):
            with self.subTest(part=part):
                start = time.process_time()
                quantities((part * 100_000)[:100_000])
                self.assertLess(time.process_time() - start, 3)


class JoinedRanks(unittest.TestCase):
    def test_joined_points(self):
        points = joined_points([(1, 'ab'), (.5, 'bcb')], 10)
        self.assertEqual(points, dict(a=1 / 10, b=1 / 11 + .5 / 10, c=.5 / 11))
        self.assertEqual(joined_points([], 10), {})

    def test_sentence_points(self):
        # a: best text 1/20 plus half of 1/20. b: best 1/20 in the second sentence plus half of 1/21. c: only in a sentence.
        points = sentence_points([[(1, 'ab')], [(1, 'a')], [(1, 'bc')]])
        self.assertEqual(points, dict(a=1 / 20 + .5 / 20, b=1 / 20 + .5 / 21, c=1 / 21))
        self.assertEqual(sentence_points([[(1, 'ab')]], 1), dict(a=1.5, b=.75))


class ExactOrder(Case):
    def fill(self, alias, facts, pages=(), index=True):
        """facts and pages hold (ID, text) or (ID, text, annotations)."""
        self.add(alias, index=False, facts=0, pages=0)
        for ident, text, *notes in facts:
            self.write(alias, ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id,annotations) "
                               "VALUES(?,'part','hasNote',?,'literal','en','asserted','p',?)",
                               (ident, text, json.dumps(notes[0], ensure_ascii=False) if notes else None)))
        for number, (ident, text) in enumerate(pages, 1):
            self.write(alias, ("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,page_number,locator,"
                               "title,content,ngram_text,discovery_status,text_status,ocr_status,created_at) VALUES(?,'manual','ed',?,"
                               "'pdf',?,?,'',?,?,'ready','extracted_text','not_applicable','t')",
                               (ident, 'a' * 64, number, f'page {number}', text, discovery._ngram_text(text))))
        if index:
            search_index.build_index(self.paths[alias])

    def ids(self, term, **args):
        return [row['id'] for row in self.call(term, **args)['matches']]

    def warned(self, term, **args):
        return {row['id'] for row in self.call(term, **args)['matches'] if 'warnings' in row['match_explanation']}

    def test_the_exact_unit_comes_first_in_three_subjects(self):
        # In each subject the other record is shorter, so its BM25 is better.
        cases = (('7 MΩ', '7 mΩ', '7 MΩ'), ('80 mW', '80 MW', '80 mW'), ('200 Mbit/s', '200 mbit/s', '200 Mbit/s'))
        for ready in (True, False):
            for number, (term, other, exact) in enumerate(cases):
                with self.subTest(term=term, index=ready):
                    alias = f'kb{ready}{number}'
                    self.fill(alias, [('a-other', f'Value {other}'), ('b-exact', f'Value {exact} after the last revision of the long sheet')],
                              [('page-other', f'Sheet {other}'), ('page-exact', f'Sheet {exact} after the last revision of the long sheet')], ready)
                    rows = self.ids(term, sources=[alias])
                    self.assertEqual({*rows[:2]}, {'b-exact', 'page-exact'})
                    self.assertEqual({*rows[2:]}, {'a-other', 'page-other'})
                    self.assertEqual(self.warned(term, sources=[alias]), {'a-other', 'page-other'})

    def test_the_exact_unit_comes_first_in_each_spelling_of_the_record(self):
        cases = (('50 Mohm', '50 mohm', '50 Mohm'), ('250 mOhm', '250 MOhm', '250 mOhm'), ('5 uM', '5 um', '5 uM'), ('10 uF', '10 UF', '10 uF'),
                 ('12 N·m', '12 N and 3 m', '12 N·m'), ('5 mm^2', '5 MM^2', '5 mm^2'), ('20 degC', '20 DEGC', '20 degC'),
                 ('1e-3 V', '1e-3 v', '1e-3 V'), ('٧ MΩ', '٧ mΩ', '٧ MΩ'), ('1,250,000 V', '1,250,000 v', '1,250,000 V'),
                 ('.5 V', '.5 v', '.5 V'), ('80mW', '80MW', '80mW'))
        tail = ' after the last revision of the long sheet'
        for ready in (True, False):
            alias = f'kb{ready}'
            self.fill(alias, [row for number, (_, other, exact) in enumerate(cases)
                              for row in ((f'a{number}', f'Case{number} {other}'), (f'b{number}', f'Case{number} {exact}{tail}'))],
                      [row for number, (_, other, exact) in enumerate(cases)
                       for row in ((f'page-a{number}', f'Case{number} {other}'), (f'page-b{number}', f'Case{number} {exact}{tail}'))], ready)
            for number, (term, other, _) in enumerate(cases):
                for kind, prefix in (('fact', ''), ('discovery', 'page-')):
                    with self.subTest(term=term, index=ready, kind=kind):
                        term_of_case = f'case{number} {term}'
                        self.assertEqual(self.ids(term_of_case, sources=[alias], kinds=[kind])[0], f'{prefix}b{number}')
                        self.assertEqual(self.warned(term_of_case, sources=[alias], kinds=[kind]),
                                         set() if ' and ' in other else {f'{prefix}a{number}'})

    def test_the_index_match_finds_each_written_number(self):
        texts = ('1250 kg', '1 250 kg', '1,250 kg', '1.25e3 kg', '1250kg', '1,250kg', '1.25e+3 kg', '1250.0 kg')
        self.fill('one', [(str(number), text) for number, text in enumerate(texts)] + [('other', '7 kg')])
        with sqlite3.connect(self.paths['one']) as source:
            found = search_index.records_with(source, catalog_search.quantity_match(asked('1250 kg'), '1250 kg'))
        self.assertEqual({ident for _, ident, _ in found}, {str(number) for number in range(len(texts))})

    def test_sign_decimal_and_range(self):
        self.fill('one', [('a-range', 'opens at 2-4 bar'), ('b-exact', 'opens at 2.4 bar in the revised edition of the sheet'),
                          ('c-plus', 'soft at 20 °C'), ('d-minus', 'soft at -20 °C in the store of the plant')])
        self.assertEqual(self.ids('2.4 bar'), ['b-exact', 'a-range'])
        self.assertEqual(self.ids('-20 °C'), ['d-minus', 'c-plus'])
        self.assertEqual(self.ids('20 °C')[0], 'c-plus')

    def test_the_annotations_of_a_fact_count(self):
        self.fill('one', [('a', 'winding', note(7, 'mΩ')), ('b', 'winding of the machine after the bake', note(7, 'M\u2126'))])
        rows = self.call('winding 7 MΩ')['matches']
        self.assertEqual([row['id'] for row in rows], ['b', 'a'])
        self.assertEqual(rows[0]['match_explanation']['quantities'][0], dict(symbol='MΩ', name='megaohm', text='7 M\u2126'))
        self.assertIn('milliohm', rows[1]['match_explanation']['warnings'][0])
        self.assertEqual(rows[0]['record']['annotations']['quantities'][0]['unit'], 'M\u2126')

    def test_the_unit_filter_reads_both_code_points_and_keeps_the_case(self):
        self.fill('one', [('a', 'x', note(7, 'mΩ')), ('b', 'x', note(7, 'MΩ')), ('c', 'x', note(7, 'M\u2126'))])
        for unit in ('MΩ', 'M\u2126'):
            self.assertEqual(set(self.ids('', annotation_filters=dict(unit=unit), kinds=['fact'])), {'b', 'c'})

    def test_exact_rows_of_all_sources_come_first_and_the_pages_hold_each_row_once(self):
        self.fill('one', [(f'one-{n:02}', f'supply {"5 kV" if n % 10 == 9 else "5 KV"} row {n}') for n in range(40)])
        self.fill('two', [(f'two-{n:02}', f'supply 5 KV row {n}') for n in range(15)])
        rows = self.union('5 kV', page_size=7)
        self.assertEqual(len(rows), 55)
        self.assertEqual({row[2] for row in rows[:4]}, {'one-09', 'one-19', 'one-29', 'one-39'})
        self.assertEqual(rows, self.union('5 kV', page_size=100))
        self.assertEqual(len(self.warned('5 kV')), 51)

    def test_an_older_index_and_an_absent_source(self):
        self.fill('one', [('a', 'Value 7 mΩ')])
        self.write('one', ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                           "VALUES('z','part','hasNote','Value 7 MΩ in a later row of the sheet','literal','en','asserted','p')",))
        page = self.call('7 MΩ', sources=['one', 'absent'])
        self.assertEqual([row['id'] for row in page['matches']], ['z', 'a'])
        self.assertEqual([state['outcome'] for state in page['sources']], ['complete_with_results', 'unavailable'])

    def test_a_reached_time_limit_keeps_the_rows_and_states_the_gap(self):
        self.fill('one', [('a', 'Value 7 mΩ'), ('b', 'Value 7 MΩ')])
        with patch.object(catalog_search, 'exact_matches', side_effect=sqlite3.OperationalError('interrupted')):
            page = self.call('7 MΩ')
        self.assertEqual({row['id'] for row in page['matches']}, {'a', 'b'})
        self.assertEqual((page['outcome'], page['page']['snapshot']), ('incomplete', None))
        self.assertIn('exact-order-incomplete', page['sources'][0]['indexes'])
        self.assertEqual(self.warned('7 MΩ'), {'a'})

    def test_a_compact_reply_keeps_the_warning_and_a_plain_request_has_none(self):
        self.fill('one', [('a', 'pump 7 mΩ'), ('b', 'pump seal')])
        row, = self.call('7 MΩ', sources=['one'], detail='references', page_size=5)['matches']
        self.assertIn('megaohm', row['match_explanation']['warnings'][0])
        with patch.object(catalog_search, 'exact_matches', side_effect=AssertionError('no source text is necessary')):
            self.assertEqual(len(self.ids('pump')), 2)
            self.assertEqual(self.warned('pump'), set())

    def test_a_search_without_pages_uses_the_same_order(self):
        self.fill('one', [('a', 'Value 7 mΩ'), ('b', 'Value 7 MΩ after the last revision of the long sheet')])
        rows = self.dispatch(self.databases, 'search_kbs', dict(term='7 MΩ', sources=['one']))['matches']
        rows = [row for row in rows if row['kind'] == 'fact']
        self.assertEqual([row['id'] for row in rows], ['b', 'a'])
        self.assertIn('milliohm', rows[1]['match_explanation']['warnings'][0])

    def test_a_word_inside_a_run_without_spaces(self):
        self.fill('one', [('cylinder', '油圧シリンダ取付手順'), ('pump', '水泵停止说明'), ('valve', '밸브점검절차'), ('latin', 'cylinder')])
        for term, ident in (('シリンダ', 'cylinder'), ('取付', 'cylinder'), ('停止', 'pump'), ('シリンダ 手順', 'cylinder'), ('점검절', 'valve')):
            with self.subTest(term=term):
                self.assertEqual(self.ids(term), [ident])
        # The changed records of an older index have no trigram index.
        self.write('one', ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                           "VALUES('late','part','hasNote','空圧シリンダ点検','literal','ja','asserted','p')",))
        self.assertEqual(set(self.ids('シリンダ')), {'cylinder', 'late'})
        self.assertEqual(self.ids('シリンダ 点検'), ['late'])

    def test_a_word_inside_a_khmer_a_lao_and_a_burmese_run(self):
        words = dict(km=('ការផ្លាស់ប្តូរស្នប់', 'ស្នប់'), lo=('ການປ່ຽນປັ໊ມນ້ຳ', 'ປັ໊ມ'), my=('ရေပန့်ပြုပြင်ခြင်း', 'ပန့်'))
        for ready in (True, False):
            alias = f'kb{ready}'
            self.fill(alias, [(ident, text) for ident, (text, _) in words.items()], index=ready)
            for ident, (_, term) in words.items():
                with self.subTest(term=term, index=ready):
                    self.assertEqual(self.ids(term, sources=[alias]), [ident])

    def test_the_typed_sound_mark_comes_first(self):
        self.fill('one', [('a-kasu', 'カス漏れ'), ('b-gas', 'ガス漏れ'), ('c-kasu', '管のカス漏れ検査')])
        self.assertEqual(self.ids('ガス')[0], 'b-gas')
        self.assertEqual(set(self.ids('カス')[:2]), {'a-kasu', 'c-kasu'})
        self.assertEqual(len(self.ids('カス')), 3)

    def test_a_long_term_gives_an_answer(self):
        self.fill('one', [('a', 'pump seal'), ('b', 'gear')], [('page', 'pump seal')])
        for mode in ('auto', 'exact', 'phrase', 'prefix', 'substring', 'wildcard', 'typo'):
            with self.subTest(mode=mode):
                page = self.call('pump seal ' * 4000, mode=mode)
                self.assertNotIn('unavailable', page['sources'][0]['indexes'], page['sources'][0])
        self.assertEqual(self.ids('pump seal ' * 60, kinds=['fact']), ['a'])
        with self.assertRaisesRegex(ValueError, 'term must be a string'):
            self.call(5)

    def test_a_long_text_finds_the_page_that_holds_it(self):
        text = ' '.join(f'word{number}' for number in range(60))
        self.fill('one', [], [('whole', f'Start. {text} End.'), ('other-end', text.replace('word59', 'gear')), ('gear', 'gear')])
        for query, first in ((text, 'whole'), ('- * ' + text, 'whole'), (text.replace('word59', 'gear'), 'other-end')):
            with self.subTest(query=query[:12]):
                self.assertEqual(self.ids(query, kinds=['discovery'])[0], first)
        self.assertEqual(self.ids(text.replace('word0 ', 'absent '), kinds=['discovery'], mode='phrase'), [])

    def test_a_rule_has_the_warning_and_the_state_of_the_vectors(self):
        self.fill('one', [])
        self.write('one', ("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) "
                           "VALUES('r',1,'case','The insulation has 7 mΩ.','Dry the winding.','p')",))
        page = self.call('insulation 7 MΩ', kinds=['rule'])
        self.assertIn('milliohm', page['matches'][0]['match_explanation']['warnings'][0])
        self.assertEqual(page['sources'][0]['vectors'], 'vector search is OFF')

    def test_rules_use_the_vectors_when_the_user_turned_them_on(self):
        import rule_search
        from test_rule_search import RULES, Encoder, vectors
        self.fill('one', [])
        self.write('one', ("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) "
                           "VALUES('r',1,'case','x','y','p')",))
        # The encoder joins "machine" and "build". No word of the request is in the rule "general".
        task = 'We build a machine.'
        words = [RULES[number]['rule_id'] for number in rule_search.reading_order(RULES, task)]
        catalog_search.option_settings().change(vectors=True)
        with patch.object(rule_search, '_prepared', lambda *_: (RULES, vectors(RULES), None)), \
                patch.object(rule_search, '_LoadedModel', lambda name: Encoder()):
            page = self.call(task, kinds=['rule'])
        self.assertEqual(page['sources'][0]['vectors'], 'on')
        self.assertEqual(page['matches'][0]['id'], 'general')
        self.assertNotEqual(words[0], 'general')
        catalog_search.RANKINGS.clear()
        with patch.object(rule_search, '_prepared', lambda *_: (RULES, 'no vectors: build them', None)):
            page = self.call(task, kinds=['rule'])
        self.assertEqual(page['sources'][0]['vectors'], 'no vectors: build them')
        self.assertEqual([row['id'] for row in page['matches']], words)


class RequestedForms(Case):
    def test_the_documents_of_requested_facts_equal_the_documents_of_all_facts(self):
        self.add('one', index=False, facts=5, pages=0)
        for entity in ('part', 'other'):
            for meaning in ('2', '1'):
                self.write('one', ("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                                   "VALUES(?,?,'d','x','domain_passage','p')", (entity + meaning, entity)))
                for form in ('b', 'a'):
                    self.write('one', ('INSERT OR IGNORE INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,?,?)',
                                       (form + meaning, f'{form} form {meaning}', 'en', form)))
                    self.write('one', ('INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,?)',
                                       (entity + meaning, form + meaning, 'synonym')))
        rows = {row[1]: row for row in search_index._documents(self.databases['one']) if row[0] == 'fact'}
        self.assertTrue(rows['f00001'][8])
        for ids in (['f00001'], ['f00001', 'f00003'], list(rows), ['absent']):
            with self.subTest(ids=ids):
                self.assertEqual(list(search_index._documents(self.databases['one'], {'fact': ids})),
                                 [rows[ident] for ident in ids if ident in rows])


if __name__ == '__main__':
    unittest.main()
