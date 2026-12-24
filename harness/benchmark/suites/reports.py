"""Reports from identical findings: an ordinary writing script and `eng_sk report`.

Both writers get the same questions and evidence records. The scorer reads the Markdown only. Human quality stays
unmeasured; benchmarks/cases/reports/rubric.md holds the rubric and the form for blinded reviewers.
"""
import hashlib
import re

from harness.benchmark.model import Comparison, Failure, Variant
from harness.benchmark.suite import Suite, load_cases

from .routing import count, launcher, metric, project, remove_project, verdict

DISAGREEMENT = r'contradict|conflict|differ|disagree'
UNRESOLVED = r'unresolved|unavailable|denied|stale|failed|pending|unknown|not answered'


def ordinary_report(request):
    """The ordinary writing script: one line for each question with the first claim of its evidence."""
    evidence = {row['id']: row for row in request['required_evidence']}
    lines = [f'# {request["original_request"]}', '']
    for question in request['questions']:
        row = evidence.get(question['evidence_requirement'], {})
        claims = [item for item in row.get('provisions', []) if item.get('claim') is not None]
        if not claims:
            lines.append(f'- {question["question"]} Unresolved: no claim.')
            continue
        first = claims[0]
        claim = f'{first["claim"]} {first.get("unit", "")}'.strip()
        lines.append(f'- {question["question"]} {claim} ({first.get("pin", {}).get("locator", "no locator")})')
    return '\n'.join(lines) + '\n'


def paragraphs(text, question):
    """Blocks of the report that name the question by its text or its identifier."""
    blocks = re.split(r'\n\s*\n|\n(?=- )', text)
    return ' '.join(block for block in blocks if question['question'] in block
                    or re.search(rf'\b{re.escape(question["id"])}\b', block))


class Reports(Suite):
    id = 'reports'
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Reports from identical findings'
    question = 'Does each writer keep each supported value, show each disagreement and leave open questions open?'
    variants = (
        Variant('ordinary', 'Fixed script: ordinary writing', 'One line for each question with the first claim.',
                dict(tool='python')),
        Variant('eng-sk-report', 'eng_sk report', 'The report command with the same records.', dict(tool='eng_sk')),
    )
    comparisons = (Comparison('report-against-ordinary', 'Does the report command keep more of the findings?',
                              'ordinary', 'eng-sk-report', ['outcome.correct_answers', 'reports.bytes', 'time.run'],
                              ['writer']),)
    metrics = (
        metric('reports.missing_facts', 'Supported values absent from the report', 'facts', 'count', 'lower',
               'count of expected values that the text does not hold'),
        metric('reports.unsupported_answers', 'Answers to questions that have no settled answer', 'questions',
               'count', 'lower', 'open questions with a value and no statement of the gap'),
        metric('reports.silent_conflicts', 'Disagreements without a statement', 'questions', 'count', 'lower',
               'conflicting questions whose block states no disagreement'),
        metric('reports.hidden_claims', 'Conflicting values absent from the report', 'values', 'count', 'lower',
               'count of claim values of conflicting questions that the text does not hold'),
        metric('reports.bytes', 'Report size', 'bytes', 'size', 'lower', 'UTF-8 length of the Markdown'),
        metric('reports.human_rating', 'Rating by blinded human reviewers', 'points (1 to 5)', 'score', 'higher',
               'mean rating of the rubric over participants', bias='no participant has rated a report'),
    )

    def cases(self, profile):
        return load_cases('reports')

    def setup(self, ctx, case, variant):
        project(ctx)

    def run(self, ctx, case, variant, state):
        request = dict(case.input)
        if variant.id == 'ordinary':
            return dict(markdown=ordinary_report(request))
        code, reply, text = launcher(ctx, 'report', data=request)
        if not reply or 'markdown' not in reply:
            return dict(error=text[-500:])
        return dict(markdown=reply['markdown'], status=reply['status'])

    def score(self, ctx, case, variant, output):
        if 'error' in output:
            return verdict(False, 'wrong', [], [Failure('crash', 'No report.', severity='high',
                                                        observed=output['error'])])
        text, expected = output['markdown'], case.expected
        questions = {row['id']: row for row in case.input['questions']}
        missing = [value for value in expected['values'] if value not in text]
        unsupported, silent, hidden = [], [], []
        for ident, forbidden in expected['open'].items():
            block = paragraphs(text, questions[ident])
            if not re.search(UNRESOLVED + '|' + DISAGREEMENT, block, re.I):
                unsupported.append(ident)
        for ident, values in expected['conflicts'].items():
            if not re.search(DISAGREEMENT, paragraphs(text, questions[ident]), re.I):
                silent.append(ident)
            hidden += [value for value in values if value not in text]
        passed = not (missing or unsupported or silent)
        failures = [Failure('omission', f'The report holds no value {value}.') for value in missing]
        failures += [Failure('unsupported-claim', f'Question {ident} reads as answered.', severity='high')
                     for ident in unsupported]
        failures += [Failure('silent-conflict', f'Question {ident} shows no disagreement.', severity='high')
                     for ident in silent]
        blind = hashlib.sha256(f'{case.id}:{variant.id}'.encode()).hexdigest()[:8]
        ctx.evidence(f'blind-{blind}.md', text)
        ctx.missing('reports.human_rating', 'no human participant has rated this report')
        return verdict(passed, 'correct' if passed else 'wrong', [
            count('reports.missing_facts', len(missing)), count('reports.unsupported_answers', len(unsupported)),
            count('reports.silent_conflicts', len(silent)), count('reports.hidden_claims', len(hidden)),
            count('reports.bytes', len(text.encode()))], failures)

    def cleanup(self, ctx, case, variant):
        remove_project(ctx)


SUITES = [Reports()]
