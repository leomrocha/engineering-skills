"""kb/loop_statistics.py: the rows of a report, the SQLite file, the comparison and the page. Each value is invented."""
from contextlib import closing
import html.parser
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT)]
import loop_statistics as statistics  # noqa: E402


def measure(name='seal_leaks', moment='after', value=4, **fields):
    return dict(dict(name=name, moment=moment, definition_version=1, value=value, unit='leaks', cases=20,
                     conditions=dict(pressure='6 bar'), better='lower', absent_cause=None), **fields)


def report(number, *measures, **fields):
    return dict(statistics=dict(iteration=dict(area='engine', target='pump', number=number, commit='c', start=None, end=None),
                                measure=list(measures), issue=[], change=[], **fields))


OLD = dict(
    identity=dict(kb='kb/pump', iteration=1, target_name='pump:seal', commit_at_end='abc'),
    measures=dict(before=dict(competency_queries={'source.cq': dict(status='FAIL', blocks=19, not_passed=15)},
                              tests=dict(ran=9, failures=0, errors=0)),
                  after=dict(competency_queries='unavailable', tests='unavailable')),
    findings=dict(opened=[], closed=[], reopened=[dict(check='c', item='i', affected=2, status='reopened')]),
    changes_and_proposals=dict(builder_changes=[dict(status='applied', commit='d', proposal=None, cause='x')]),
    missing_inputs=dict(unavailable_measures=[dict(step='measure-after', measure='competency_queries', error='the check stopped')]),
    tasks=dict(tasks=[dict(task_id='start', difficulty_level=1, result='done')]))


class StatisticsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.loops = self.root / 'tmp/improvement-loop/loops'

    def write(self, value, number=None, loop='pump', cleanup=None):
        number = number or value['statistics']['iteration']['number']
        folder = self.loops / loop / f'iteration-{number}'
        (folder / 'report').mkdir(parents=True, exist_ok=True)
        (folder / 'report.json').write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')
        if cleanup is not None:
            (folder / 'report/cleanup.json').write_text(json.dumps(cleanup), encoding='utf-8')
        return folder

    def call(self, *args, code=0):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/loop_statistics.py'), '--root', str(self.root), *map(str, args)],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout) if done.stdout else None

    def rows(self, table='measure'):
        with closing(sqlite3.connect(self.root / statistics.FILE)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(f'SELECT * FROM {table}')]

    def pairs(self, *args):
        return {(item['measure'], item['pair']): item for item in self.call('show', *args)['comparisons']}


class RowsTest(StatisticsCase):
    def test_an_absent_value_stays_null_with_its_cause_and_zero_stays_zero(self):
        self.write(report(1, measure('a', value=0), measure('b', value=None, absent_cause='the sensor is absent'), measure('c', value=None)))
        self.call('build')
        self.assertEqual([(row['name'], row['value'], row['absent_cause']) for row in self.rows()],
                         [('a', 0, None), ('b', None, 'the sensor is absent'), ('c', None, statistics.NO_CAUSE)])

    def test_a_wrong_row_is_refused_with_its_name(self):
        for wrong in ([measure(value='4')], [measure(value=True)], [measure(value=float('nan'))], [measure(), measure()],
                      [measure(cases='20')], [measure(conditions='6 bar')], [measure(moment='later')], [measure(better='less')]):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, 'seal_leaks'):
                statistics.rows_of_report(report(1, *wrong))
        with self.assertRaisesRegex(ValueError, 'no iteration number'):
            statistics.rows_of_report(report(None))

    def test_a_report_of_an_earlier_version_gives_the_values_that_it_holds(self):
        rows = statistics.rows_of_report(OLD, 'tmp/l/iteration-1')
        values = {(row['name'], row['moment']): row for row in rows['measure']}
        first, second = (values['failing_questions.source.cq', moment] for moment in ('before', 'after'))
        self.assertEqual((first['value'], first['cases'], json.loads(first['conditions'])), (15, 19, dict(kb='kb/pump', check='source.cq')))
        self.assertEqual((second['value'], second['absent_cause']), (None, 'the check stopped'))
        self.assertEqual((values['failing_tests', 'before']['value'], values['failing_tests', 'before']['conditions']), (0, None))
        self.assertIsNone(values['level_1_tasks_by_program', 'after']['value'])
        done = statistics.rows_of_report(dict(OLD, tasks=dict(OLD['tasks'], by_program=1)))['measure']
        self.assertEqual([(row['value'], row['cases']) for row in done if row['name'] == 'level_1_tasks_by_program'], [(1.0, 1)])
        self.assertEqual(values['agent_tool_calls', 'after']['absent_cause'], 'not measured')
        self.assertEqual((rows['iteration'][0]['area'], rows['iteration'][0]['target'], rows['iteration'][0]['started']),
                         ('knowledge', 'pump:seal', None))
        self.assertEqual([(row['ref'], row['returns']) for row in rows['issue']], [('c i', 1)])
        self.assertEqual([(row['commit_id'], row['result'], row['test']) for row in rows['change']], [('d', 'applied', None)])


class BuildTest(StatisticsCase):
    def test_a_second_build_gives_equal_rows_also_beside_the_rows_of_an_iteration(self):
        folder = self.write(report(1, measure()), cleanup=dict(classes=[{'class': 'duplicate', 'files': 2, 'bytes': 9}]))
        rows, _ = statistics.read_report(self.root, folder / 'report.json')
        rows['cleanup'] = statistics.read_cleanup(self.root, folder / 'report/cleanup.json')
        statistics.store(self.root / statistics.FILE, 'tmp/improvement-loop/loops/pump/iteration-1', rows)
        stored = {table: self.rows(table) for table in statistics.COLUMNS}
        for _ in range(2):
            self.call('build')
            self.assertEqual({table: self.rows(table) for table in statistics.COLUMNS}, stored)

    def test_an_unreadable_report_stops_no_other_one_and_keeps_its_stored_rows(self):
        self.write(report(1, measure()))
        self.write(report(2, measure()))
        self.call('build')
        self.write('{', number=1)
        reply = self.call('build', code=1)
        self.assertEqual([Path(row['path']).parent.name for row in reply['unreadable']], ['iteration-1'])
        self.assertEqual([Path(name).name for name in reply['kept_without_report']], ['iteration-1'])
        self.assertEqual(len(self.rows()), 2)

    def test_no_wrong_value_of_one_report_stops_the_others(self):
        self.write(report(1, measure()))
        wrong = [json.dumps(value) for value in (
            report(2, measure(value=2 ** 70)), report(2, measure(value=10 ** 400)), report(2, measure(cases=2 ** 63)),
            report(2, measure(definition_version=2 ** 64)), report(2, measure(unit='\ud800')),
            dict(identity=dict(iteration=2), findings=dict(reopened=['x'])), dict(identity=dict(iteration=2), findings=dict(reopened=5)))]
        for text in (*wrong, '[' * 200_000):
            with self.subTest(text=text[:200]):
                self.write(text, number=2)
                reply = self.call('build', code=1)
                self.assertEqual([Path(row['path']).parent.name for row in reply['unreadable']], ['iteration-2'])
                self.assertEqual([row['value'] for row in self.rows()], [measure()['value']])
        self.write(report(2, measure(value=2 ** 63 - 1)), cleanup=dict(classes=[{'class': 'duplicate', 'files': 1, 'bytes': 1}] * 2))
        reply = self.call('build', code=1)
        self.assertEqual([Path(row['path']).name for row in reply['unreadable']], ['cleanup.json'])
        self.assertEqual([row['value'] for row in self.rows()], [measure()['value'], 2 ** 63 - 1])

    def test_a_damaged_file_stays_beside_the_new_one(self):
        self.write(report(1, measure()))
        file = self.root / statistics.FILE
        file.parent.mkdir(parents=True)
        file.write_bytes(b'no database' * 100)
        self.call('build', code=1)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(file.with_name(file.name + '.unreadable').read_bytes(), b'no database' * 100)

    def test_a_cleanup_of_an_earlier_version_gives_one_class(self):
        self.write(report(1), cleanup=dict(removed=[dict(path='a', bytes=5), dict(path='b', bytes=6)], bytes=11))
        self.call('build')
        self.assertEqual([(row['class'], row['files'], row['bytes']) for row in self.rows('cleanup')], [('iteration-file', 2, 11)])

    def test_wrong_input(self):
        self.assertIn('build writes it', self.call('show', code=1)['cause'])
        self.call('page', code=1)
        self.call('build', '--loops', self.root / 'absent', code=2)
        self.call('show', '--limit', '0', code=2)


class ComparisonTest(StatisticsCase):
    def test_each_result(self):
        cases = {
            'improvement': (measure(value=5), measure(value=3)), 'regression': (measure(value=3), measure(value=5)),
            'equal': (measure(), measure()), 'changed': (measure(value=1, better=None), measure(value=2, better=None)),
            'not measured': (measure(value=None, absent_cause='no sensor'), measure())}
        for result, (first, second) in cases.items():
            with self.subTest(result=result):
                self.write(report(1, dict(first, moment='before'), second))
                self.call('build')
                item = self.pairs()['seal_leaks', 'before-after']
                self.assertEqual(item['assessment'], 'UNKNOWN')
                self.assertEqual(item['result'], 'changed' if result in ('improvement', 'regression') else result)
                if result != 'not measured':
                    self.assertEqual(item['historical'], dict(version=1, direction_only=result))
                if result == 'not measured':
                    self.assertIn('no sensor', item['reason'])

    def test_single_sample_supports_a_change_only(self):
        self.write(report(1, measure("cpu", moment="before", value=10.870, unit="ms", cases=1),
                             measure("cpu", value=17.385, unit="ms", cases=1)))
        self.call("build")
        item = self.pairs()["cpu", "before-after"]
        self.assertAlmostEqual(item["change"], 6.515)
        self.assertEqual(item["assessment"], "UNKNOWN")
        self.assertEqual(item["result"], "changed")
        self.assertEqual(item["historical"]["direction_only"], "regression")
        self.assertTrue(item["from"]["source_sha256"])

    def test_higher_is_better_turns_the_direction(self):
        self.write(report(1, measure(moment='before', value=0.4, better='higher'), measure(value=0.6, better='higher')))
        self.call('build')
        self.assertEqual(self.pairs()['seal_leaks', 'before-after']['historical']['direction_only'], 'improvement')

    def test_one_different_or_unknown_field_gives_no_difference_and_both_values(self):
        for key, value in (('definition_version', 2), ('unit', 'drops'), ('cases', 21), ('conditions', dict(pressure='7 bar')),
                           ('cases', None), ('conditions', None)):
            with self.subTest(key=key, value=value):
                self.write(report(1, measure(value=5)))
                self.write(report(2, measure(value=3, **{key: value})))
                self.call('build')
                item = self.pairs()['seal_leaks', 'iterations']
                self.assertEqual((item['result'], item['difference'], item['different'], item['from']['value'], item['to']['value']),
                                 ('not comparable', None, [key], 5, 3))

    def test_two_unknown_values_are_not_equal_and_an_empty_object_is_known(self):
        for conditions, result in ((None, 'not comparable'), ({}, 'changed')):
            self.write(report(1, measure(value=5, conditions=conditions)))
            self.write(report(2, measure(value=3, conditions=conditions)))
            self.call('build')
            self.assertEqual(self.pairs()['seal_leaks', 'iterations']['result'], result)

    def test_the_latest_earlier_value_of_the_same_loop_and_target_counts(self):
        self.write(report(2, measure(value=5)))
        self.write(report(9, measure(value=None)))
        self.write(report(10, measure(value=4)))
        self.write(report(9, measure(value=1)), loop='other')
        self.call('build')
        found = [item for item in self.call('show')['comparisons'] if item['pair'] == 'iterations']
        self.assertEqual([(Path(item['from']['iteration']).name, Path(item['to']['iteration']).name, item['result']) for item in found],
                         [('iteration-2', 'iteration-9', 'not measured'), ('iteration-2', 'iteration-10', 'changed')])

    def test_filters_limit_and_returned_issues(self):
        value = report(1, measure('a'), measure('b'))
        value['statistics']['issue'] = [dict(ref='1:4', count_before=2, count_after=3, returns=1, state='not fixed'),
                                        dict(ref='1:5', count_before=2, count_after=2, returns=0, state='fixed')]
        self.write(value)
        self.call('build')
        reply = self.call('show', '--limit', '1')
        self.assertEqual((reply['total'], reply['shown'], [row['ref'] for row in reply['returned']]), (2, 1, ['1:4']))
        self.assertIn('--limit all', reply['next'])
        self.assertEqual({key[0] for key in self.pairs('--measure', 'b')}, {'b'})
        self.assertEqual(self.pairs('--area', 'knowledge'), {})


class PageTest(StatisticsCase):
    def test_the_page_needs_no_network_and_escapes_each_text(self):
        self.write(report(1, measure('<script>x</script>', value=None, absent_cause='<b>no</b>'), measure('seal')))
        self.write(report(2, measure('seal', value=9), measure('<script>x</script>')), cleanup=dict(
            classes=[{'class': 'duplicate', 'files': 1, 'bytes': 77}]))
        self.call('build')
        text = (self.root / self.call('page')['page']).read_text(encoding='utf-8')
        found, ids = [], []

        class Reader(html.parser.HTMLParser):
            def handle_starttag(self, tag, values):
                found.append(tag)
                ids.extend(value for key, value in values if key == 'id')
                for key, value in values:
                    if key in ('src', 'href', 'data', 'action'):
                        found.append((key, value))

        Reader().feed(text)
        self.assertEqual({item for item in found if isinstance(item, tuple)} | ({'script', 'link', 'img', 'b'} & set(
            item for item in found if isinstance(item, str))), set())
        self.assertEqual(len(ids), len(set(ids)))
        for part in ('Change', 'Assessment', '&lt;script&gt;', 'not available', '77', '<svg'):
            self.assertIn(part, text)


class DreamOnStatisticsTest(StatisticsCase):
    def projection(self, *runs):
        from kb.dreamon_report import render
        return render(self.root, list(runs), persist=True)['stats']

    def test_build_reads_summary_only_and_show_keeps_filters_on_loop_rows(self):
        self.write(report(1, measure()))
        expected = self.projection(dict(id='sample-run', stages=[dict(stage='analyse', seconds=2)]))
        result = self.call('build')
        stored = self.call('show')['dreamon']
        self.assertEqual(stored['summary'], expected['summary'])
        self.assertEqual(stored['source_sha256'], result['dreamon']['source_sha256'])
        self.assertNotIn('iterations', stored)
        self.assertNotIn('dreamon', self.call('show', '--area', 'engine'))
        self.assertEqual(len(self.rows('iteration')), 1)

    def test_rebuild_updates_projection_and_retains_it_when_source_disappears(self):
        self.projection(dict(id='first', stages=[]))
        first = self.call('build')['dreamon']['source_sha256']
        expected = self.projection(dict(id='first', stages=[]), dict(id='second', stages=[]))
        current = self.call('build')['dreamon']['source_sha256']
        self.assertNotEqual(first, current)
        (self.root / statistics.DREAMON).unlink()
        self.assertTrue(self.call('build')['dreamon']['retained'])
        self.assertEqual(self.call('show')['dreamon']['summary'], expected['summary'])

    def test_show_and_build_support_legacy_statistics_files(self):
        self.write(report(1, measure()))
        self.call('build')
        with closing(sqlite3.connect(self.root / statistics.FILE)) as db:
            db.execute('DROP TABLE dreamon_summary')
        self.assertNotIn('dreamon', self.call('show'))
        self.projection()
        self.call('build')
        self.assertEqual(self.call('show')['dreamon']['summary']['iterations'], 0)
        self.assertEqual(len(self.rows()), 1)

    def test_invalid_projection_keeps_last_valid_snapshot_and_independent_measures(self):
        self.projection(dict(id='first', stages=[]))
        baseline = self.call('build')['dreamon']['source_sha256']
        path = self.root / statistics.DREAMON
        for damaged in ('{', '{"schema_version":2,"summary":{"iterations":1,"work":{}}}',
                        '{"schema_version":1,"summary":{"iterations":1,"work":{}}}'):
            with self.subTest(damaged=damaged):
                path.write_text(damaged)
                self.write(report(1, measure(value=8)))
                reply = self.call('build', code=1)
                self.assertEqual(reply['unreadable'][0]['path'], str(statistics.DREAMON))
                self.assertEqual(reply['dreamon']['source_sha256'], baseline)
                self.assertEqual(self.rows()[0]['value'], 8)
        self.projection(dict(id='recovered', stages=[]))
        self.assertNotEqual(self.call('build')['dreamon']['source_sha256'], baseline)

    def test_indirect_projection_is_not_read(self):
        self.projection(dict(id='first', stages=[]))
        path = self.root / statistics.DREAMON
        indirect = path.with_suffix('.copy')
        path.rename(indirect)
        path.symlink_to(indirect)
        reply = self.call('build', code=1)
        self.assertIn('symbolic link', reply['unreadable'][0]['reason'])
        self.assertNotIn('dreamon', self.call('show'))


if __name__ == '__main__':
    unittest.main()
