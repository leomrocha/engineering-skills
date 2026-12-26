"""Renderers, export and privacy scan of benchmark pages. Every run directory here is invented TEST DATA.

The static renderer of this file checks the front matter, relative_url and the layout. It is not Jekyll.
"""
import html.parser
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from xml.dom import minidom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.benchmark import model, statistics  # noqa: E402
from harness.benchmark.render import charts, doc, export, scan  # noqa: E402
from harness.benchmark.render.view import collect  # noqa: E402
from harness.benchmark.renderer import Run  # noqa: E402
from harness.benchmark.runner import render  # noqa: E402
from harness.benchmark.text_pages import DISCLOSURE  # noqa: E402
from harness.benchmark.verify import verify  # noqa: E402

QUOTE = DISCLOSURE.removeprefix('> ')
BASE = '/engineering-skills'
NAMES = ('nobody-here',)      # the scan of a test does not depend on the computer


def invented(folder, *, cases=6, profile='standard', cohort='public', private=False, baseline_time=2.0,
             candidate_time=1.0, records=(100, 100), title='Invented lookup', observed='7', version=1, state='complete',
             status=None, kb=None, question='Does the candidate answer in less time?'):
    """Write a run directory of TEST DATA and its pages."""
    folder.mkdir(parents=True)
    variants = [dict(id='scan', title='Scan', description='', settings={}),
                dict(id='index', title='Index', description='', settings={})]
    suite = dict(title='TEST DATA', question=question, version=version, private=private, module_digest='0' * 64,
                 repetitions=1, warmups=0, variants=variants, metrics=[], comparisons=[dict(
                     id='index-against-scan', question=question, baseline='scan', candidate='index',
                     metrics=['time.run', 'memory.peak_tree'], factors=['lookup method'], kind='single-factor',
                     comparison_class='internal', note='')])
    case_rows, plan, attempts, observations, failures = [], [], [], [], []
    for number in range(cases):
        case = model.Case(id=f'case-{number}', title=title, purpose='TEST DATA', task='Invented task',
                          input=dict(records=10 * (number + 1)), expected='7', scoring='Exact', reason='TEST DATA',
                          source=dict(title='Invented test data', license='project license', revision='1'),
                          cohort=cohort, size=dict(records=10 * (number + 1)), profiles=['quick', 'standard', 'full'])
        case_rows.append(dict(suite='invented', digest=case.digest(), variants=['scan', 'index'], case=case.to_json()))
        for place, (variant, seconds) in enumerate((('scan', baseline_time), ('index', candidate_time))):
            ident = model.attempt_id('invented', case.id, variant, 1, 1)
            result = status(number, variant) if status else 'successful'
            plan.append(dict(id=ident, suite='invented', case_id=case.id, variant=variant, repetition=1,
                             order=len(plan), seed=1, required=True))
            reason = '' if result in ('successful', 'failed') else 'invented reason'
            attempts.append(model.Attempt(id=ident, suite='invented', case_id=case.id, variant=variant, repetition=1,
                                          attempt=1, status=result, reason=reason).to_json())
            if result in model.ATTEMPTED:
                for metric, value, method in (('time.run', seconds + number / 100, 'perf_counter'),
                                              ('memory.peak_tree', records[place], 'sampler')):
                    observations.append(model.Observation(metric, value, method=method, attempt_id=ident).to_json())
                observations.append(model.Observation('tokens.input', None, 'unavailable', 'no model ran',
                                                      attempt_id=ident).to_json())
            if result in ('failed', 'error', 'timeout'):
                failures.append(model.Failure('wrong-result', 'The answer differs.', expected='7', observed=observed,
                                              attempt_id=ident, suite='invented', case_id=case.id, variant=variant,
                                              reproduce='eng_sk benchmark --suite invented').to_json())
    suites = {'invented': suite} if cases else {}
    info = dict(schema_version=model.SCHEMA_VERSION, run_id=folder.name[-8:], state=state,
                created_utc='2026-01-01T00:00:00Z', finished_utc='2026-01-01T00:01:00Z', sample_interval_s=0.02,
                options=dict(profile=profile, suites=[], cases=[], seed=1, repetitions=None, warmups=None,
                             concurrency=1, retries=0, role='project', kb_stats='none', run_id=folder.name[-8:]),
                revision=dict(package_version='0.0.0', commit=None, local_changes=None, source_digest='0' * 64),
                suites=suites, problems={}, interruptions=[], sessions=[], kb_statistics=None,
                coverage=[row.to_json() for row in statistics.coverage(plan, attempts)])
    (folder / 'run.json').write_text(json.dumps(info))
    (folder / 'plan.json').write_text(json.dumps(plan))
    (folder / 'system.json').write_text(json.dumps(dict(system='TestOS', hardware=dict(logical_cores=2), software={})))
    for name, rows in (('cases', case_rows), ('attempts', attempts), ('observations', observations),
                       ('failures', failures)):
        (folder / f'{name}.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
    if kb:
        (folder / 'kb').mkdir()
        (folder / 'kb/statistics.json').write_text(json.dumps(kb))
    statistics.write_summary(folder)
    written, problems = render(folder)
    assert not problems, problems
    return folder


class Temporary(unittest.TestCase):
    def setUp(self):
        self.temporary = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temporary)
        self.docs = self.temporary / 'docs'

    def run_folder(self, name='20260101T000000Z-test-aaaaaaaa', **options):
        return invented(self.temporary / 'runs' / name, **options)

    def export(self, folder, **options):
        return export.export(folder, self.docs, names=NAMES, **options)

    def read(self, folder, name):
        return (folder / name).read_text(encoding='utf-8')


def jekyll(source_root, target):
    """Static renderer: front matter, layout, relative_url, page.title. An unknown Liquid tag is an error."""
    layout = (ROOT / 'docs/_layouts/default.html').read_text()
    site = dict(title='Engineering Skills', description='d', repository_url='https://example.org/r')

    def liquid(text, page):
        def condition(match):
            return match[1] if page.get('title') else ''

        def value(match):
            expression = match[1].strip()
            link = re.fullmatch(r"'([^']*)' \| relative_url", expression)
            if link:
                return BASE + link[1]
            name, _, filters = expression.partition('|')
            scope, _, key = name.strip().partition('.')
            found = dict(site=site, page=page)[scope][key]
            assert filters.strip() in ('', 'escape'), expression
            return html.escape(found) if filters else found

        text = re.sub(r'\{% if page\.title %\}(.*?)\{% endif %\}', condition, text)
        assert '{%' not in text, re.findall(r'\{%.*?%\}', text)
        return re.sub(r'\{\{(.*?)\}\}', value, text)

    pages = {}
    for path in sorted(source_root.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(source_root).as_posix()
        text = path.read_text(encoding='utf-8') if path.suffix in ('.html', '.md') else ''
        match = re.match(r'---\n(.*?)\n---\n', text, re.S)
        if not match:
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, target / relative)
            continue
        front = dict(line.split(': ', 1) for line in match[1].splitlines())
        front['title'] = front.get('title', '').strip('"')
        address = front.get('permalink') or ('/' + relative.removesuffix(path.suffix) + '.html').replace('/index.html', '/')
        body = liquid(text[match.end():], front)
        out = target / address.lstrip('/') / ('index.html' if address.endswith('/') else '')
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(liquid(layout.replace('{{ content }}', '\x00'), front).replace('\x00', body), encoding='utf-8')
        pages[address] = out
    return pages


class Parser(html.parser.HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links, self.ids, self.images, self.counts, self.open = [], set(), [], {}, []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.counts[tag] = self.counts.get(tag, 0) + 1
        self.ids.add(attrs.get('id'))
        if tag == 'a' and 'href' in attrs:
            self.links.append(attrs['href'])
        if tag == 'img':
            self.images.append((attrs['src'], attrs['alt']))
        if tag not in ('meta', 'link', 'img', 'br'):
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open and self.open.pop() == tag, f'unbalanced {tag}'


class Pages(Temporary):
    def test_first_page_gives_result_benefit_regression_tradeoff_and_gaps(self):
        folder = self.run_folder(records=(100, 400),
                                 status=lambda n, v: 'unsupported' if (n, v) == (5, 'index') else 'successful')
        text = self.read(folder, 'README.md')
        for part in ('## Question', '## Result', '## Largest benefit', 'time.run', '## Largest regression',
                     'memory.peak_tree', '## Quality trade-off', '## Incomplete coverage', 'unsupported: 1 of 12',
                     'cases.md#case-invented-case-0', QUOTE, 'relative change 300 %'.capitalize()):
            self.assertIn(part, text)
        self.assertEqual(verify(folder)['status'], 'VERIFIED', verify(folder))

    def test_markdown_and_site_show_the_values_of_the_machine_data(self):
        folder = self.run_folder()
        row = next(row for row in json.loads(self.read(folder, 'metrics.json'))['comparisons']
                   if row['metric'] == 'time.run' and row['level'] == 'suite')
        for name in ('comparison.md', 'public/comparison.html'):
            text = self.read(folder, name)
            for value in (row['baseline'], row['candidate'], row['difference']):
                self.assertIn(f'{value:.4g}', text)
            self.assertIn(row['claim'], text)
            self.assertIn(QUOTE, text)

    def test_every_page_and_report_carries_the_disclosure(self):
        folder = self.run_folder()
        names = [path for path in folder.rglob('*.md') if path.name != 'BIBLIOGRAPHY.md']
        names += list((folder / 'public').glob('*.html'))
        self.assertGreaterEqual(len(names), 18)
        for path in names:
            self.assertIn(QUOTE, path.read_text(), path.name)

    def test_a_source_without_an_entry_of_the_bibliography_is_text(self):
        from harness.benchmark.render import pages
        view = dict(sources=[dict(id='trec-eval')])
        self.assertEqual(pages.cited(view, 'trec-eval').anchor, 'source-trec-eval')
        self.assertEqual(pages.cited(view, 'a definition of the project', 'source'), 'a definition of the project')
        self.assertEqual(pages.cited(dict(sources=[]), 'trec-eval'), 'trec-eval')

    def test_first_page_states_the_disturbed_executions(self):
        from unittest import mock
        from harness.benchmark.render import pages
        view = dict(comparisons=[], problems={}, excluded=dict(cases=0, suites=0), external={}, cases=[])
        for marks, expected in (([True, False, True], 'disturbed 2 of 3 executions'), ([True], 'disturbed 1 of 1 executions'),
                                ([False, False], None), ([], None)):
            with self.subTest(marks=marks), mock.patch.object(pages, 'totals', return_value=dict.fromkeys(
                    ('planned', *pages.REPEATS), 0)):
                text = ' '.join(pages.incomplete(dict(view, attempts=[dict(disturbed=mark) for mark in marks])))
                self.assertIn(expected, text) if expected else self.assertNotIn('disturbed', text)

    def test_charts_are_xml_with_text_alternative_axis_and_table(self):
        folder = self.run_folder()
        text = self.read(folder, 'comparison.md')
        drawings = sorted((folder / 'charts').glob('*.svg'))
        self.assertGreaterEqual(len(drawings), 6)
        for path in drawings:
            document = minidom.parse(str(path))
            self.assertTrue(document.getElementsByTagName('title') and document.getElementsByTagName('desc'))
            self.assertIn('Linear axis from 0', path.read_text())
            self.assertIn(f'(charts/{path.name})', text)
        self.assertIn('Values of: invented: quality and time', text)
        self.assertIn('(baseline)', self.read(folder, 'charts/invented-quality-time.svg'))

    def test_missing_data_shows_its_reason_and_no_zero(self):
        folder = self.run_folder()
        text = self.read(folder, 'comparison.md')
        self.assertIn('unavailable: no model ran', text)
        self.assertIn('| Input tokens | scan (baseline) | not available | tokens |', text)

    def test_zero_baseline_gives_no_ratio(self):
        folder = self.run_folder(records=(0, 50))
        text = self.read(folder, 'README.md')
        self.assertIn('not applicable. Class: internal', text)
        self.assertIn('not defined for a baseline of 0', text.lower())

    def test_empty_run_renders_and_states_it(self):
        folder = self.run_folder(cases=0)
        self.assertIn('0 of 0 attempted executions', self.read(folder, 'README.md'))
        self.assertIn('The run holds no planned execution', self.read(folder, 'README.md'))
        self.assertIn('0 cases.', self.read(folder, 'public/cases.html'))

    def test_fewer_correct_results_refuse_a_benefit_and_not_a_regression(self):
        def one_failure(number, variant):
            return 'failed' if (number, variant) == (0, 'index') else 'successful'
        for seconds, claim, reason in ((1.0, 'not supported', 'the candidate gives fewer correct results'), (3.0, 'supported', '')):
            with self.subTest(seconds=seconds):
                folder = self.run_folder(f'20260101T000000Z-test-{int(seconds)}', cases=8, status=one_failure, candidate_time=seconds)
                row = next(row for row in json.loads(self.read(folder, 'metrics.json'))['comparisons']
                           if row['level'] == 'suite' and row['metric'] == 'time.run')
                self.assertEqual((row['claim'], row['claim_reason']), (claim, reason))

    def test_measure_without_a_comparison_stands_at_its_case(self):
        folder = self.run_folder()
        self.assertNotIn('without a comparison\n', self.read(folder, 'cases.md'))
        rows = [json.loads(line) for line in self.read(folder, 'observations.jsonl').splitlines()]
        rows += [model.Observation('work.pages', 1234567, attempt_id=ident).to_json()
                 for ident in {row['attempt_id'] for row in rows}]
        (folder / 'observations.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        statistics.write_summary(folder)
        self.assertEqual(render(folder)[1], {})
        for name in ('cases.md', 'public/cases.html'):
            self.assertEqual(self.read(folder, name).count('1234567'), 36)      # 6 cases, 2 variants, value and both bounds

    def test_run_without_metrics_file_still_renders(self):
        folder = self.run_folder()
        (folder / 'metrics.json').unlink()
        written, problems = render(folder)
        self.assertEqual(problems, {})
        self.assertIn('comparison.md', written)

    def test_long_names_are_complete_and_right_to_left_text_is_isolated(self):
        title, question = 'x' * 400, 'האם האינדקס מהיר יותר؟ هل الفهرس أسرع'
        folder = self.run_folder(title=title, question=question)
        self.assertIn(title, self.read(folder, 'public/cases.html'))
        self.assertIn(f'<bdi>invented: {question}</bdi>', self.read(folder, 'public/index.html'))
        drawing, _ = charts.bars(question, [dict(title=title, unit='s', direction='lower',
                                                 rows=[dict(label=title, value=1)])])
        minidom.parseString(drawing)
        self.assertIn('\u2068', drawing)
        lines = ''.join(re.findall('\u2068(.*?)\u2069', drawing))
        self.assertEqual(lines.count(title), 2)       # the panel heading and the direct label

    def test_one_local_file_holds_its_charts_with_separate_ids(self):
        page = doc.Page('index', 'Title <x>')
        page.text(doc.Link('site', site='/a/'), doc.Link('own', page='index'))
        drawings = {}
        for name in ('1', '2'):
            page.chart(name, 'text')
            drawings[name] = charts.bars('t', [dict(title='m', unit='s', direction='lower', rows=[dict(label='a', value=1, baseline=True)])])[0]
        page.chart('3', 'absent')
        text = doc.local_html([page], drawings)
        ids = re.findall(r' id="([^"]+)"', text)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual((text.count('<svg'), text.count('url(#hatch-1)'), text.count('url(#hatch-2)')), (2, 1, 1))
        self.assertIn('Title &lt;x&gt;', text)
        self.assertIn('absent: not available', text)
        self.assertIn('<a href="#page-index">', text)
        self.assertNotIn('relative_url', text)

    def test_a_higher_cost_reads_as_an_increase(self):
        folder = self.run_folder(records=(100, 400))
        self.assertIn('300% increase', self.read(folder, 'README.md'))
        self.assertNotIn('-300%', self.read(folder, 'comparison.md'))

    def test_negative_and_equal_zero_values_stay_inside_the_chart(self):
        drawing, _ = charts.bars('t', [dict(title='m', unit='bytes', direction='lower', rows=[
            dict(label='a', value=-5), dict(label='b', value=0)])])
        for x, width in re.findall(r'<rect x="([\d.]+)" y="\d+" width="([\d.]+)"', drawing):
            self.assertTrue(0 <= float(x) and float(x) + float(width) <= charts.WIDTH)

    def test_data_text_never_becomes_liquid_or_markup(self):
        folder = self.run_folder(title='{{ site.secret }} {% include x %} <script>a</script> [l](u) |')
        text = self.read(folder, 'public/cases.html')
        self.assertNotIn('<script>', text)
        self.assertNotIn('{% include', text)
        self.assertNotIn('{{ site', text)
        self.assertNotIn('<script>', self.read(folder, 'cases.md'))

    def test_public_pages_count_an_unknown_module_problem_and_hide_its_name(self):
        folder = self.run_folder()
        info = json.loads(self.read(folder, 'run.json'))
        info['problems'] = {'secret_module': 'ValueError: broken', 'invented': 'stopped'}
        (folder / 'run.json').write_text(json.dumps(info))
        render(folder)
        text = self.read(folder, 'public/index.html')
        self.assertNotIn('secret_module', text)
        self.assertIn('1 modules with a problem', text)
        self.assertIn('secret_module', self.read(folder, 'README.md'))

    def test_private_collection_stays_in_the_local_statistics(self):
        unused = dict(value=1)
        saved = dict(
            format='kb-stats', mode='fast', as_of='2026-01-01', generated_at='2026-01-01T00:00:00Z', engine={}, state='complete',
            collections=[dict(alias='client-notes', group='configured', state='missing', reason='missing', store='s1')],
            stores=dict(s1=dict(aliases=['client-notes'], metrics={}, reason='missing', proof={}, indexes={}, ratios={})),
            totals=dict(names=1, physical_stores=1, complete_stores=0, main_bytes=unused, word_index_bytes=unused,
                        vector_index_bytes=unused), reasons=dict(missing='the file is absent'), definitions={},
            overlap=dict(status='unavailable', reason='missing'),
            cost=dict(seconds=1, user_seconds=1, system_seconds=0, process_peak_bytes=1))
        folder = self.run_folder(kb=saved)
        self.assertIn('client-notes', self.read(folder, 'kb/summary.md'))
        self.assertIn(QUOTE, self.read(folder, 'kb/summary.md'))
        public = self.read(folder, 'public/kb.html')
        self.assertNotIn('client-notes', public)
        self.assertIn('leaves out 1 collections', public)
        self.assertNotIn('client-notes', self.read(folder, 'public/metrics.json'))
        self.assertEqual(export.private_labels(Run(folder)), ['client-notes'])
        self.assertEqual(self.export(folder)['state'], 'preview')


@unittest.skipUnless((ROOT / 'docs/_layouts/default.html').is_file(), 'the installed package holds no site layout')
class Site(Temporary):
    def build(self):
        first = self.run_folder(status=lambda n, v: 'failed' if (n, v) == (1, 'index') else 'successful')
        self.export(first, apply=True, reference=True)
        source = self.temporary / 'source'
        shutil.copytree(self.docs, source / 'benchmarks')
        (source / 'assets').mkdir()
        shutil.copy(ROOT / 'docs/assets/style.css', source / 'assets/style.css')
        (source / 'index.md').write_text('---\nlayout: default\n---\n# Home\n')
        for name in ('bibliography.md',):
            shutil.copy(ROOT / 'docs/benchmarks' / name, source / 'benchmarks' / name)
        shutil.copytree(ROOT / 'docs/benchmarks/research', source / 'benchmarks/research')
        out = self.temporary / 'out'
        return jekyll(source, out), out

    def test_every_link_image_and_anchor_resolves_below_the_base_path(self):
        pages, out = self.build()
        parsed = {address: Parser(path.read_text()) for address, path in pages.items()}
        checked = 0
        for address, page in parsed.items():
            if address.endswith('bibliography.html') and '/runs/' not in address:
                continue        # Markdown page of another part; the static renderer does not read Markdown
            for target in [*page.links, *(source for source, _ in page.images)]:
                if target.startswith(('http:', 'https:', '#')):
                    continue
                self.assertTrue(target.startswith(BASE + '/'), (address, target))
                path, _, anchor = target.removeprefix(BASE).partition('#')
                if path in parsed:
                    if anchor and path != '/':
                        self.assertIn(anchor, parsed[path].ids, (address, target))
                else:
                    self.assertTrue((out / path.lstrip('/')).is_file(), (address, target))
                checked += 1
        self.assertGreater(checked, 100)

    def test_navigation_entry_tables_and_alternatives(self):
        pages, _ = self.build()
        entry = Parser(pages['/benchmarks/'].read_text())
        self.assertIn(f'{BASE}/benchmarks/', entry.links)
        run = '/benchmarks/runs/20260101T000000Z-test-aaaaaaaa/'
        for name in ('', 'comparison/', 'failures/', 'methodology/', 'metrics/', 'cases/', 'bibliography/',
                     'reproduction/', 'system/'):
            page = Parser(pages[run + name].read_text())
            self.assertEqual(page.counts.get('table', 0), page.counts.get('caption', 0))
            self.assertTrue(all(alt.strip() for _, alt in page.images))
            self.assertEqual(page.counts['h1'], 1)

    def test_committed_entry_page_holds_no_measured_value(self):
        committed = (ROOT / 'docs/benchmarks/index.html').read_text()
        if not (ROOT / 'docs/benchmarks/runs.json').is_file():
            self.assertEqual(committed, export.entry(dict(reference=None, runs={})))
        self.assertNotIn('TEST DATA', committed)


class Export(Temporary):
    def test_preview_writes_nothing(self):
        result = self.export(self.run_folder())
        self.assertEqual(result['state'], 'preview')
        self.assertFalse(self.docs.exists())

    def test_apply_copies_the_projection_and_sets_the_reference(self):
        folder = self.run_folder()
        self.export(folder, apply=True, reference=True)
        copied = self.docs / 'runs' / folder.name
        self.assertEqual((copied / 'index.html').read_bytes(), (folder / 'public/index.html').read_bytes())
        entry = (self.docs / 'index.html').read_text()
        for part in ('Largest benefit', 'Largest regression', 'Quality trade-off', 'Incomplete coverage', folder.name):
            self.assertIn(part, entry)
        self.assertEqual(self.export(folder, apply=True)['reference'], folder.name)

    def test_a_later_run_keeps_the_reference_run_and_flags_another_method(self):
        first = self.run_folder()
        self.export(first, apply=True, reference=True)
        before = (self.docs / 'runs' / first.name / 'index.html').read_bytes()
        second = self.run_folder('20260102T000000Z-test-bbbbbbbb', version=2)
        self.assertEqual(self.export(second, apply=True)['reference'], first.name)
        self.assertEqual((self.docs / 'runs' / first.name / 'index.html').read_bytes(), before)
        self.assertIn('differs: the values', (self.docs / 'index.html').read_text())

    def refused(self, folder, reason, **options):
        before = sorted(path.as_posix() for path in self.docs.rglob('*'))
        with self.assertRaisesRegex(export.Refused, reason):
            self.export(folder, apply=True, **options)
        self.assertEqual(sorted(path.as_posix() for path in self.docs.rglob('*')), before)

    def test_refuses_an_unverified_run(self):
        folder = self.run_folder()
        with (folder / 'observations.jsonl').open('a') as stream:
            stream.write(model.Observation('time.run', 9, attempt_id='invented:case-0:scan:r1:a1').to_json().__str__())
        self.refused(folder, 'not verified')

    def test_refuses_a_private_run_and_keeps_it_out_of_the_projection(self):
        folder = self.run_folder(cohort='private', private=True, title='secret title')
        self.refused(folder, 'not public')
        for path in (folder / 'public').rglob('*'):
            if path.is_file():
                text = path.read_text()
                self.assertNotIn('secret title', text, path.name)
                self.assertNotIn('case-0', text, path.name)
        self.assertEqual(collect(Run(folder), public=True)['excluded'], dict(suites=1, cases=6))
        self.assertIn('secret title', self.read(folder, 'cases.md'))

    def test_refuses_a_path_an_address_and_a_private_label(self):
        for number, (text, options) in enumerate((('/Users/someone/notes.txt', {}), ('a.person@company.fr', {}),
                                                  ('10.1.2.3', {}), ('acme-archive', dict(terms=['acme-archive'])))):
            folder = self.run_folder(f'20260101T000000Z-test-{number:08d}', observed=text,
                                     status=lambda n, v: 'failed' if v == 'index' else 'successful')
            self.refused(folder, 'private data', **options)

    def test_refuses_another_content_for_an_exported_run(self):
        folder = self.run_folder()
        self.export(folder, apply=True, reference=True)
        shutil.rmtree(folder)
        self.refused(self.run_folder(candidate_time=0.5), 'never changes')

    def test_refuses_an_extra_public_file(self):
        folder = self.run_folder()
        (folder / 'public/extra.txt').write_text('x')
        from harness.benchmark.runner import checksums
        checksums(folder)
        self.refused(folder, 'no renderer made')

    def test_refuses_a_quick_or_incomplete_reference_run(self):
        self.refused(self.run_folder(profile='quick'), 'quick', reference=True)
        self.refused(self.run_folder('20260101T000000Z-test-cccccccc', state='incomplete'), 'incomplete', reference=True)


class Scan(unittest.TestCase):
    def find(self, text, **options):
        return [row['kind'] for row in scan.scan({'f.html': text}, names=['buildhost'], **options)]

    def test_finds_each_kind(self):
        for text, kind in (('see /home/x/y', 'path'), ('C:\\\\Users\\\\x', 'path'), ('a&#64;b.fr', 'email address'),
                           ('http://nas.local/x', 'network address'), ('on buildhost now', 'name of this computer or user'),
                           ('password = "abcdefghijklmnop"', 'secret'), ('<metadata>', 'metadata')):
            self.assertIn(kind, self.find(text), text)

    def test_accepts_public_text(self):
        for text in ('/benchmarks/runs/x/', "{{ '/assets/style.css' | relative_url }}", 'version 0.5.40', '127.0.0.1',
                     'user@example.org', 'https://arxiv.org/abs/2310.06770', 'tokens.input: not available',
                     '<root>/kb/engineering'):
            self.assertEqual(self.find(text), [], text)

    def test_reviewed_text_passes_and_binary_data_does_not(self):
        self.assertEqual(self.find('on buildhost', allow=['buildhost']), [])
        self.assertEqual([row['kind'] for row in scan.scan({'a.bin': b'\xff\xfe'}, names=[])], ['binary file'])


if __name__ == '__main__':
    unittest.main()
