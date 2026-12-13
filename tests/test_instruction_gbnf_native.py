import os
from pathlib import Path
import subprocess
import tempfile
import unittest


GRAMMARS = Path(__file__).resolve().parents[1] / "kb/controlled-language"
VALIDATOR = os.environ.get("GBNF_VALIDATOR")

CASES = {
    "fr-infinitive-instruction.gbnf": {
        True: ("Lire la page.", "Lire le dénominateur.",
               "Vérifier la page.", "Vérifier le dénominateur."),
        False: ("Vérifiez la page.", "Vérifier le page.", "Lire la dénominateur.",
                "Vérifier dénominateur.", "Verifier la page.", "Lire la page",
                "Lire la page.\n", "Read the page."),
    },
    "fr-present-statement.gbnf": {
        True: ("Le lecteur vérifie la page.", "Le lecteur vérifie le dénominateur.",
               "Les lecteurs vérifient la page.", "Les lecteurs vérifient le dénominateur."),
        False: ("Le lecteur vérifient la page.", "Les lecteurs vérifie la page.",
                "Le lecteurs vérifie la page.", "Les lecteur vérifient la page.",
                "Le lecteur vérifier la page.", "Le lecteur vérifiera la page.",
                "Le lecteur vérifie le page.", "Vérifier la page.",
                "Le lecteur vérifie la page", "Le lecteur vérifie la page.\n"),
    },
    "fr-future-statement.gbnf": {
        True: ("Le lecteur vérifiera la page.", "Le lecteur vérifiera le dénominateur.",
               "Les lecteurs vérifieront la page.", "Les lecteurs vérifieront le dénominateur."),
        False: ("Le lecteur vérifieront la page.", "Les lecteurs vérifiera la page.",
                "Le lecteur vérifie la page.", "Les lecteurs vérifieraient la page.",
                "Le lecteur va vérifier la page.", "Le lecteur vérifiera le page.",
                "Vérifier la page.", "Le lecteur vérifiera la page"),
    },
    "fr-coordinated-objects.gbnf": {
        True: ("Vérifier la page et le dénominateur.",
               "Vérifier le dénominateur et la page."),
        False: ("Vérifier la page et que le lecteur vérifie le dénominateur.",
                "Vérifier que le lecteur vérifie la page et le dénominateur.",
                "Vérifier la page et la page.",
                "Vérifier le dénominateur et page.",
                "Vérifier la page ou le dénominateur.",
                "Verifier la page et le dénominateur.",
                "Vérifier la page et le de\u0301nominateur."),
    },
    "en-imperative.gbnf": {
        True: ("Read the page.", "Read the denominator.",
               "Check the page.", "Check the denominator.",
               "Read the page of the reference work.", "Check the page of the reference work."),
        False: ("read the page.", "Read page.", "Check the pages.",
                "Check the denominator", "Read  the page.", "Lire la page.",
                "Read the denominator of the reference work.", "Read the page of reference work.",
                "Read the page of the reference work of the reference work."),
    },
}


@unittest.skipUnless(VALIDATOR, "set GBNF_VALIDATOR to the llama.cpp validator executable")
class NativeInstructionGrammarTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sentence = Path(directory.name) / "sentence.txt"

    def assert_verdict(self, grammar, example, accepted):
        self.sentence.write_bytes(example.encode("utf-8"))
        result = subprocess.run(
            [VALIDATOR, GRAMMARS / grammar, self.sentence],
            capture_output=True, check=True, timeout=10,
        )
        verdict = b"valid" if accepted else b"invalid"
        self.assertEqual(result.stdout.split(b"\n", 1)[0],
                         b"Input string is " + verdict + b" according to the grammar.")
        return result.stdout

    def test_native_verdicts(self):
        for grammar, groups in CASES.items():
            for accepted, examples in groups.items():
                for example in examples:
                    with self.subTest(grammar=grammar, example=example):
                        self.assert_verdict(grammar, example, accepted)

    def test_current_profiles_have_distinct_sentence_sets(self):
        for source, groups in CASES.items():
            for grammar in CASES:
                if grammar == source:
                    continue
                for example in groups[True]:
                    with self.subTest(source=source, grammar=grammar, example=example):
                        self.assert_verdict(grammar, example, False)

    def test_encoding_controls(self):
        for grammar, groups in CASES.items():
            sentence = groups[True][0]
            controls = {
                "leading BOM": "\ufeff" + sentence,
                "trailing CRLF": sentence + "\r\n",
                "trailing zero-width space": sentence + "\u200b",
            }
            for control, example in controls.items():
                with self.subTest(grammar=grammar, control=control):
                    self.assert_verdict(grammar, example, False)

    def test_each_entry_point_consumes_one_sentence(self):
        for grammar, groups in CASES.items():
            for first in groups[True]:
                for second in groups[True]:
                    with self.subTest(grammar=grammar, first=first, second=second):
                        self.assert_verdict(grammar, first + " " + second, False)

    def test_reference_modifier_must_finish_before_the_period(self):
        for verb in ("Read", "Check"):
            for prefix in ("of", "of the", "of the reference"):
                example = f"{verb} the page {prefix}."
                with self.subTest(example=example):
                    self.assert_verdict("en-imperative.gbnf", example, False)

    def test_english_and_french_verb_object_combinations(self):
        for grammar in ("en-imperative.gbnf", "fr-infinitive-instruction.gbnf"):
            for sample in ("Read la page.", "Lire the page."):
                with self.subTest(grammar=grammar, sample=sample):
                    self.assert_verdict(grammar, sample, False)

    def test_french_coordination_requires_two_noun_phrases(self):
        # Ryan (2009), HAL-SHS halshs-00598892v1, PDF page 10 (printed 9),
        # records the GIFAS maintenance-writing rule on mixed coordination.
        grammar = "fr-coordinated-objects.gbnf"
        self.assert_verdict(grammar, "Vérifier le dénominateur et la page.", True)
        self.assert_verdict(grammar, "Vérifier le dénominateur et lire la page.", False)

    def test_english_before_instruction(self):
        grammar = "en-before-instruction.gbnf"
        examples = {
            True: ("Read the target lines before you repeat a finding of an agent.",
                   "Read the target lines before repeating a finding of an agent.",
                   "Read the scope before selecting one.",
                   "Read the scope before you select one."),
            False: ("Read the target lines before repeat a finding of an agent.",
                    "Read the target lines before you repeating a finding of an agent.",
                    "Read the scope before select one.",
                    "Read the scope before you selecting one."),
        }
        for expected, sentences in examples.items():
            for sentence in sentences:
                with self.subTest(sentence=sentence):
                    self.assert_verdict(grammar, sentence, expected)

    def test_french_avant_de_instruction(self):
        grammar = "fr-avant-de-instruction.gbnf"
        self.assert_verdict(grammar, "Vérifier la page avant de la publier.", True)
        self.assert_verdict(grammar, "Vérifier la page avant la publier.", False)
        self.assert_verdict(grammar, "Vérifier la page avant de la publie.", False)
        self.assert_verdict(grammar, "Vérifier la page.", False)
        self.assert_verdict(grammar, "Vérifier la page avant que le responsable ne la publie.", False)

    def test_german_keypress_directives(self):
        formal = "de-sie-keypress.gbnf"
        infinitive = "de-infinitive-keypress.gbnf"
        cases = [
            ("Drücken Sie die Eingabetaste.", formal),
            ("Bitte die Eingabetaste drücken.", infinitive),
            ("Drücken Sie die Eingabetaste zur Ausführung der Transformation", formal),
            ("Bitte die Bestätigungstaste des Tokens drücken.", infinitive),
            ("Drücken die Eingabetaste Sie.", None),
            ("Drück die Eingabetaste.", None),
            ("Bitte drücken die Eingabetaste.", None),
        ]
        for grammar in (formal, infinitive):
            for sentence, accepted_by in cases:
                with self.subTest(grammar=grammar, sentence=sentence):
                    self.assert_verdict(grammar, sentence, grammar == accepted_by)

    def test_german_separable_input_directive(self):
        grammar = "de-sie-input.gbnf"
        for obj in ("eine Beschreibung für die Markierung", "den neuen Ordnernamen"):
            with self.subTest(obj=obj):
                self.assert_verdict(grammar, f"Geben Sie {obj} ein", True)
                self.assert_verdict(grammar, f"Geben Sie ein {obj}", False)
                self.assert_verdict(grammar, f"Eingeben Sie {obj}", False)
        self.assert_verdict(grammar, "Drücken Sie die Eingabetaste.", False)

    def test_english_technical_prohibitions(self):
        grammar = "en-prohibition.gbnf"
        for action in ("claim acceptance from a calculation",
                       "infer project acceptance from the count of passing items"):
            for prefix, expected in (("Do not ", True), ("Not do ", False), ("Do ", False)):
                with self.subTest(action=action, prefix=prefix):
                    self.assert_verdict(grammar, prefix + action + ".", expected)
        self.assert_verdict(grammar, "Do not claims acceptance from a calculation.", False)
        self.assert_verdict(grammar, "Don't claim acceptance from a calculation.", False)

    def test_english_condition_first_evidence_instruction(self):
        grammar = "en-conditional-evidence.gbnf"
        source_examples = (
            "If the method record is missing, report UNKNOWN and request the observation.",
            "If assignment evidence is missing, report UNKNOWN and request it.",
        )
        procedure = (GRAMMARS.parents[1] / "skills/knowledge-search/SKILL.md").read_text("utf-8")
        for sentence in source_examples:
            self.assertIn(sentence, procedure)
        recombinations = (
            "If the method record is missing, report UNKNOWN and request it.",
            "If the method record is missing, report UNKNOWN and request the method record.",
            "If assignment evidence is missing, report UNKNOWN and request assignment evidence.",
        )
        for sentence in recombinations:
            self.assertNotIn(sentence, procedure)
        controls = (
            "If the method record missing, report UNKNOWN and request it.",
            "If the method record is missing report UNKNOWN and request it.",
            "If assignment evidence is missing, reports UNKNOWN and request it.",
            "If assignment evidence is missing, report UNKNOWN and request.",
            "If it is missing, report UNKNOWN and request it.",
            "If assignment evidence is missing, report UNKNOWN and request the method record.",
            "Report UNKNOWN and request it if assignment evidence is missing.",
        )
        for accepted, examples in ((True, source_examples + recombinations), (False, controls)):
            for sentence in examples:
                with self.subTest(sentence=sentence):
                    self.assert_verdict(grammar, sentence, accepted)

    def test_english_minimum_dimension(self):
        grammar = "en-minimum-dimension.gbnf"
        examples = {
            True: ("The minimum bar diameter is 8 mm.",
                   "The minimum clear distance between bars is 25 mm.",
                   "The minimum guard clearance is 25 mm.",
                   "The minimum guard clearance is 12.5 mm.",
                   "The minimum guard clearance is 25.0 mm.",
                   "The minimum guard clearance is 0 mm.",
                   "The minimum guard clearance is 0.01 mm.",
                   "The minimum guard clearance is 999.99 mm."),
            False: ("The minimum guard clearance is 25.",
                    "The maximum guard clearance is 25 mm.",
                    "The minimum guard clearance is less than 25 mm.",
                    "The minimum guard clearance is 25 cm.",
                    "The minimum guard clearance is 25mm.",
                    "The minimum guard clearance is .5 mm.",
                    "The minimum guard clearance is 12,5 mm.",
                    "The minimum guard clearance is 12. mm.",
                    "The minimum guard clearance is 012.5 mm.",
                    "The minimum guard clearance is -1 mm.",
                    "The minimum guard clearance is 1000 mm.",
                    "The minimum guard clearance is 12.345 mm.",
                    "The minimum bar diameter is 08 mm."),
        }
        for expected, sentences in examples.items():
            for sentence in sentences:
                with self.subTest(sentence=sentence):
                    self.assert_verdict(grammar, sentence, expected)

    def test_english_evidence_review_procedure(self):
        from test_english_imperative_gbnf import expand_finite_grammar

        grammar = "en-evidence-review-procedure.gbnf"
        evidence = expand_finite_grammar(GRAMMARS / "en-conditional-evidence.gbnf")
        prohibitions = expand_finite_grammar(GRAMMARS / "en-prohibition.gbnf")
        expected = [first + " " + second for first in evidence for second in prohibitions]
        self.assertCountEqual(expand_finite_grammar(GRAMMARS / grammar), expected)
        for passage in expected:
            with self.subTest(passage=passage):
                self.assert_verdict(grammar, passage, True)

        first = "If assignment evidence is missing, report UNKNOWN and request it."
        second = "Do not infer project acceptance from the count of passing items."
        for passage in (first, second + " " + first, first + " " + second + " " + second):
            with self.subTest(passage=passage):
                self.assert_verdict(grammar, passage, False)
        malformed = first + " " + second.replace("infer", "infers")
        diagnostic = self.assert_verdict(grammar, malformed, False)
        position = malformed.index("infers") + len("infer")
        self.assertEqual(diagnostic.splitlines()[1],
                         f"Error: Unexpected character 's' at position {position}".encode())

    def test_english_dimension_check_passage(self):
        grammar = "en-dimension-check-passage.gbnf"
        bar = "Check the bar diameter. The minimum bar diameter is 8 mm."
        spacing = ("Check the clear distance between bars. "
                   "The minimum clear distance between bars is 25 mm.")
        for passage in (bar, spacing):
            self.assert_verdict(grammar, passage, True)

        misspelled = bar.replace("Check", "Checks", 1)
        mismatch = bar.replace("minimum bar diameter", "minimum clear distance between bars")
        for passage, offset in ((misspelled, len("Check")), (mismatch, len("Check the bar diameter. The minimum "))):
            with self.subTest(passage=passage):
                diagnostic = self.assert_verdict(grammar, passage, False)
                expected = f"Error: Unexpected character '{passage[offset]}' at position {offset}"
                self.assertEqual(diagnostic.splitlines()[1], expected.encode())

    def test_english_recordkeeping_modal_contrast(self):
        requirement = "en-shall-record.gbnf"
        recommendation = "en-should-record.gbnf"
        for grammar in (requirement, recommendation):
            for modal, accepted_by in (("shall", requirement), ("should", recommendation),
                                       ("may", None), ("shall or should", None)):
                sentence = f"The project manager {modal} maintain the classification records."
                with self.subTest(grammar=grammar, modal=modal):
                    self.assert_verdict(grammar, sentence, grammar == accepted_by)

    def test_english_modal_footing_bounds(self):
        for selected in ("shall", "should"):
            grammar = f"en-{selected}-minimum-footing.gbnf"
            for modal in ("shall", "should"):
                for dimension, value in (("bar diameter", "8"), ("clear distance between bars", "25")):
                    sentence = f"The {dimension} {modal} be at least {value} mm."
                    with self.subTest(grammar=grammar, sentence=sentence):
                        self.assert_verdict(grammar, sentence, modal == selected)
            for bound in ("at most 8 mm", "at least 8 cm", "at least 8", "at least 25 mm"):
                sentence = f"The bar diameter {selected} be {bound}."
                with self.subTest(grammar=grammar, sentence=sentence):
                    self.assert_verdict(grammar, sentence, False)

    def test_english_footing_check_requirement(self):
        from test_english_imperative_gbnf import expand_finite_grammar

        grammar = "en-footing-check-requirement.gbnf"
        # Fix one number in a temporary copy to enumerate the earlier instruction forms.
        # The number occurs only in the second sentence of that grammar.
        earlier = (GRAMMARS / "en-dimension-check-passage.gbnf").read_text()
        bounded = self.sentence.parent / "instruction-witness.gbnf"
        bounded.write_text("\n".join('number ::= "8"' if line.startswith("number ::=") else line
                                     for line in earlier.splitlines()))
        instructions = {text.split(". ", 1)[0] for text in expand_finite_grammar(bounded)}
        requirements = expand_finite_grammar(GRAMMARS / "en-shall-minimum-footing.gbnf")
        expected = []
        for requirement in requirements:
            dimension = requirement.removeprefix("The ").split(" shall ", 1)[0]
            instruction = f"Check the {dimension}"
            self.assertIn(instruction, instructions)
            expected.append(f"{instruction}. {requirement}")
        self.assertCountEqual(expand_finite_grammar(GRAMMARS / grammar), expected)
        for passage in expected:
            self.assert_verdict(grammar, passage, True)

        bar = "Check the bar diameter. The bar diameter shall be at least 8 mm."
        for passage in (bar.replace("shall", "should"),
                        bar.replace("The bar diameter", "The clear distance between bars"),
                        bar.replace("8 mm", "25 mm")):
            self.assert_verdict(grammar, passage, False)
        self.assert_verdict("en-shall-minimum-footing.gbnf", bar, False)
