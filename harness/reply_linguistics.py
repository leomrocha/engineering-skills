"""Local spaCy evidence for unquoted English passive constructions."""

from functools import lru_cache
import re

from .incidents import _masked

_PASSIVE_AUXILIARY = re.compile(r"\b(?:am|is|are|was|were|be|been|being|get|gets|got|getting)\b|['’](?:m|s|re)\b", re.I)


@lru_cache(maxsize=1)
def _parser():
    try:
        import spacy

        return spacy.load("en_core_web_md", enable=["tok2vec", "tagger", "parser"])
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def passive_findings(text):
    """Return syntactic evidence and its coverage receipt."""
    masked = _masked(text)
    prose = "".join(" " if skip and char != "\n" else char for char, skip in zip(text, masked))
    if not _PASSIVE_AUXILIARY.search(prose):
        return [], "no_english_passive_auxiliary"
    parser = _parser()
    if parser is None:
        return [], "unavailable"
    if len(prose) > parser.max_length:
        return [], "input_exceeds_parser_limit"
    try:
        document = parser(prose)
    except (ValueError, RuntimeError):
        return [], "parser_error"
    found = []
    for token in document:
        if token.dep_ == "auxpass" and token.head.idx > token.idx:
            found.append(dict(rule="passive-wording", start=token.idx, end=token.head.idx + len(token.head),
                              detector="spacy-en-dependency"))
    return found, "spacy-en-dependency"
