import itertools
import json
import shlex
import unittest

from test_instruction_gbnf_native import CASES, GRAMMARS


def expand_finite_grammar(grammar):
    """Enumerate the literal, alternative and rule-reference subset used by the fixtures."""
    rules = dict(line.split(" ::= ") for line in grammar.read_text("utf-8").splitlines())

    def expand(symbol):
        if symbol.startswith('"'):
            return [json.loads(symbol)]
        sentences = []
        for alternative in rules[symbol].split(" | "):
            tokens = shlex.split(alternative, posix=False)
            expansions = (expand(token) for token in tokens)
            sentences.extend("".join(parts) for parts in itertools.product(*expansions))
        return sentences

    return expand("root")


class FiniteGrammarCoverageTest(unittest.TestCase):
    def test_complete_sentence_sets(self):
        for filename, examples in CASES.items():
            with self.subTest(grammar=filename):
                self.assertCountEqual(expand_finite_grammar(GRAMMARS / filename), examples[True])

    def test_documented_english_observations_resolve(self):
        repo = GRAMMARS.parents[1]
        observations = [
            ("skills/knowledge-curation/agents/meanings.md", "Read the page."),
            ("skills/knowledge-curation/agents/meanings.md", "Read the page of the reference work."),
            ("kb/engineering/markdown/R-SEH-NTRS-DETAIL-ILLUSTRATIVE-COMMITTED-v1.md",
             "Check the denominator."),
        ]
        accepted = expand_finite_grammar(GRAMMARS / "en-imperative.gbnf")
        for source, sentence in observations:
            with self.subTest(source=source, sentence=sentence):
                self.assertIn(sentence, (repo / source).read_text("utf-8"))
                self.assertIn(sentence, accepted)
