"""Exercise local discovery, access, scoring and companion recovery."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness import comparison, template_selection as selection


class TemplateSelectionTests(unittest.TestCase):
    def test_existing_guide_and_comparison_route(self):
        found = selection.catalogue()
        self.assertEqual([x['id'] for x in found['entries']], ['solution-design', 'decision-record'])
        use = dict(project='p', reader='engineer', purpose='proposal', medium='markdown',
                   template_scope=dict(purpose='technical proposal'))
        choice = comparison.select_report_choice(use)
        self.assertEqual(choice['templates']['candidates'][0]['id'], 'solution-design')
        self.assertNotIn('choice', choice)
        self.assertEqual(comparison.select_report_choice(dict(use, instruction='custom'))['choice'], 'custom')

    def test_ties_denominators_exclusions_and_independent_display(self):
        scope = dict(purpose='proposal', stage='draft', domain='software', reader='engineer')
        base = dict(purpose='proposal', stage='draft', domain='software', reader='engineer', description='A', not_for='approval')
        rows = [dict(base, id=str(i)) for i in range(6)]
        rows[1].pop('reader')
        rows[2]['reader'] = 'manager'
        rows.append(dict(base, id='private', permitted=False))
        rows.append(dict(base, id='stale', current=False))
        for count in (3, 4, 5):
            value = selection.compare(scope, rows, count)
            self.assertEqual(value['total'], 6)
            self.assertEqual(len(value['displayed']), count)
            self.assertEqual(len(value['candidates']), 6)
            by_id = {row['id']: row for row in value['candidates']}
            self.assertEqual((by_id['0']['numerator'], by_id['0']['denominator']), (4, 4))
            self.assertEqual((by_id['1']['numerator'], by_id['1']['denominator']), (3, 3))
            self.assertEqual((by_id['2']['numerator'], by_id['2']['denominator']), (3, 4))
            self.assertIn('reader', by_id['1']['missing'])
            self.assertIn('reader', by_id['2']['disagreements'])
            self.assertEqual({x['id'] for x in value['excluded']}, {'private', 'stale'})
        blocked = selection.compare(dict(scope, request_kind='approval'), [base])
        self.assertIn('template exclusion applies', blocked['excluded'][0]['reasons'][0])
        self.assertEqual(selection.compare({}, [base])['candidates'], [])

    def test_discovery_missing_companion_and_retry(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            bmad = root / 'bmad'
            bmad.mkdir()
            guide = root / 'guide.md'
            files = {'guidance.md': 'guidance', 'rubric.md': 'rubric'}
            def template(ident):
                return (f'---\ntemplate: {ident}\nversion: 1.0\ndescription: "Document"\n'
                        'not_for: "approval"\nguidance: guidance.md\nrubric: rubric.md\n---\n')
            files['template-solution-design.md'] = template('solution-design')
            def save():
                for name, value in files.items():
                    (bmad / name).write_text(value)
                pins = ''.join(f'| [file](bmad/{name}) | `x` | `{hashlib.sha256(value.encode()).hexdigest()}` |\n'
                               for name, value in files.items())
                guide.write_text('BMAD Method supplies these originals at [commit `' + 'a' * 40 + '`]\n' + pins)
            save()
            with patch.object(selection, 'ROOT', root), patch.object(selection, 'GUIDE', guide), patch.object(selection, 'BMAD', bmad):
                self.assertEqual([r['id'] for r in selection.catalogue()['entries']], ['solution-design'])
                files['template-decision-record.md'] = template('decision-record')
                save()
                self.assertEqual([r['id'] for r in selection.catalogue()['entries']], ['solution-design', 'decision-record'])
                (bmad / 'rubric.md').unlink()
                self.assertEqual(selection.catalogue()['entries'], [])
                self.assertTrue(selection.catalogue()['gaps'])
                (bmad / 'rubric.md').write_text(files['rubric.md'])
                self.assertEqual(len(selection.catalogue()['entries']), 2)

    def test_project_decision_revision_and_explicit_override(self):
        scope = dict(project="p", reader="engineer", purpose="proposal", medium="markdown", source_revision="A")
        decision = dict(id="solution-design", scope=scope, status="adopted", rationale="Project rule")
        context = dict(report_use=scope, report_decisions=[decision], project="p", purpose="proposal",
                       medium="markdown", source_revision="A", stage="draft", domain="software", reader="engineer")
        result = selection.document_guidance("Prepare a technical proposal", context=context)
        self.assertEqual((result["basis"], result["choice"]), ("project decision", "solution-design"))
        explicit = selection.document_guidance("Use decision-record for a technical proposal", context=context)
        self.assertEqual(explicit["choice"], "decision-record")
        self.assertIn("mismatch", explicit)
        context["report_decisions"] = [dict(decision, id="decision-record")]
        conflict = selection.document_guidance("Prepare a technical proposal", context=context)
        self.assertNotIn("choice", conflict)
        self.assertEqual(conflict["project_conflict"][0]["reason"], "template purpose differs from request")
        prior = dict(id="solution-design", scope=scope, current=True, permitted=True)
        context = dict(report_use=scope, prior_template=prior, **scope)
        self.assertEqual(selection.document_guidance("Prepare a document", context=context)["basis"], "revision continuity")
        prior["current"] = False
        self.assertNotIn("choice", selection.document_guidance("Prepare a document", context=context))

    def test_explicit_missing_template_preserves_gap_and_other_guide(self):
        original = selection.catalogue()
        selected = next(row for row in original["entries"] if row["id"] == "solution-design")
        other = next(row for row in original["entries"] if row["id"] == "decision-record")
        failed = dict(original, entries=[other], gaps=[selected["path"] + ": missing companion"])
        with patch.object(selection, "catalogue", return_value=failed):
            value = selection.document_guidance("Use solution-design", 3)
            self.assertEqual(value["choice"], "solution-design")
            self.assertEqual(value["missing_required"], ["solution-design"])
            self.assertTrue(value["gaps"])
            self.assertEqual(selection.document_guidance("Prepare a decision record")["candidates"][0]["id"], "decision-record")
        self.assertEqual(selection.document_guidance("Prepare a technical proposal")["candidates"][0]["id"], "solution-design")

    def test_applicable_template_exclusion(self):
        result = selection.document_guidance("Prepare a decision record asking someone to approve the choice")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(any("template exclusion matches" in reason for row in result["excluded"] for reason in row["reasons"]))
        explicit = selection.document_guidance("Use decision-record asking someone to approve the choice")
        self.assertEqual(explicit["choice"], "decision-record")
        self.assertIn("mismatch", explicit)

    def test_explicit_document_without_task(self):
        result = selection.document_guidance('Prepare a technical proposal', 3)
        self.assertEqual(result['candidates'][0]['id'], 'solution-design')
        named = selection.document_guidance('Use decision-record for a document', 3)
        self.assertEqual(named['explicit'], 'decision-record')


if __name__ == '__main__':
    unittest.main()
