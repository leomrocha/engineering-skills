"""Find three kinds of violations in a reply of an assistant: a point that waits for the owner, a settled point and passive wording."""

import re
import unicodedata

from .incidents import _masked

RULE = "reply-check-2"
CAUSES = {
    "waits-for-owner": "A reply says that a point waits for the owner and asks no direct question",
    "settled-point": "A reply raises a point that an order of the owner settles",
    "passive-wording": "A reply holds passive wording",
}
_OWNER = r"(?:you|your|the owner|the author|the user|owner)"
_POINT = r"(?:decisions?|points?|questions?|choices?|answers?|items?|approvals?|confirmations?|orders?|issues?|topics?|matters?)"
_WAITS = re.compile(
    rf"\b{_POINT}\b[^.?!\n]{{0,60}}\b(?:needs?|awaits?|waits?|waiting|awaiting|requires?|pending|depends? on|(?:is|are|stays?|remains?) (?:open|up to))\b[^.?!\n]{{0,40}}\b{_OWNER}\b"
    rf"|\b(?:needs?|awaits?|requires?|waits? (?:for|on)|waiting (?:for|on)|awaiting|pending)\b[^.?!\n]{{0,30}}\b(?:you|your|owner['’]s|of the (?:owner|author|user))\b[^.?!\n]{{0,20}}\b{_POINT}\b"
    rf"|\b(?:needs?|awaits?|waits? for|waiting for|awaiting|requires?) (?:an? |the )?{_POINT} (?:of|from|by) {_OWNER}\b"
    rf"|\b{_POINT} for (?:you|the owner|the author)\b(?=[^\n]{{0,20}}(?:[:.]|$))", re.I | re.M)
_GRANT = r"(?:go[- ]?ahead|approval|decision|confirmation|answer|choice|sign[- ]?off|agreement|consent|green light|instructions?|order)"
_GRANT_FR = r"(?:décision|accord|approbation|validation|réponse|confirmation|choix|feu vert|autorisation|avis|consigne)"
_OWNER_FR = r"(?:propriétaire|utilisateur|utilisatrice|auteure?)"
# Further forms, in English and French: the reply expects an approval or a choice of the owner.
_WAITS_MORE = re.compile(
    rf"\b(?:i|we|it|this|that|work|agents?|the \w+)\b[^.?!\n]{{0,20}}\b(?:needs?|requires?|awaits?|lacks?) (?:your|the owner['’]s) (?:\w+ )?{_GRANT}\b"
    rf"|\b(?:awaiting|waiting (?:for|on)|waits? (?:for|on)|pending|needs?|requires?|subject to) (?:the )?(?:your|owner|author)(?:['’]s)? {_GRANT}\b"
    rf"|(?:^|[.;:!?]\s+|\b(?:it|that|this)(?:['’]s| is) )(?:your (?:call|choice|decision)|up to you)\b(?=\s*(?:[:.,;!?\-]|$))"
    rf"|\b(?:let me know|tell me) (?:if|whether|which|what|when)\b[^.?!\n]{{0,30}}\byou\b"
    rf"|\b(?:attend(?:s|ent|ons)?|en attente d[eu'’]|nécessite(?:nt)?|requi(?:ert|èrent)|exige(?:nt)?|besoin d[eu'’])\b[^.?!\n]{{0,30}}(?:\b(?:ton|ta|votre|vos|tes) {_GRANT_FR}\b|\b{_GRANT_FR} (?:du |de la |de l['’]){_OWNER_FR}\b)"
    rf"|(?:^|[.;:!?]\s+|\bc['’]est )à (?:toi|vous) de (?:décider|choisir|trancher|voir)\b"
    rf"|\b(?:dis-moi|dites-moi) (?:si|quel(?:le)?s?|ce que)\b", re.I | re.M)
_IRREGULAR = ("begun|bent|bound|broken|brought|built|bought|caught|chosen|cut|done|drawn|driven|found|forgotten|frozen|given|gone|ground|held|hidden|hit|kept|"
              "known|laid|led|left|lost|made|meant|met|overwritten|paid|proven|put|read|rewritten|run|said|seen|sent|set|shown|shut|sold|"
              "spent|split|stopped|struck|sworn|taken|taught|thrown|told|torn|understood|withdrawn|won|worn|written")
_PASSIVE = re.compile(rf"\b(?:is|are|was|were|be|been|being|gets?|got)(?:\s+(?:not|also|already|now|then|only|still|never|\w+ly))*\s+(\w{{2,}}ed|{_IRREGULAR})\b", re.I)
# Words with the form of a participle that name a state or are no verb.
_NO_PARTICIPLE = {"need", "indeed", "speed", "exceed", "proceed", "succeed", "hundred", "seed", "feed", "embed", "interested", "supposed", "red", "sacred", "naked"}
_RAISES = re.compile(r"\?|\bQUESTION\b|^\W*(?:proposition|proposal|option|risk|open point)\b", re.I)
_STOP = set("a an the of in on at to for by with from and or not no nor any all each every it its this that these those there is are was were be been do does did can could "
            "should must may might shall will would have has had as if then than so but we you your i me my our us he she they them one two into during after before at "
            "moment question proposition proposal option risk open point accept want need owner agent never always only ever".split())
_SAME = {"db": "database", "dbs": "database", "databases": "database", "kb": "knowledge", "repo": "repository"}


def _words(text):
    found = set()
    for word in re.findall(r"[^\W\d_][\w-]*", unicodedata.normalize("NFKC", text).casefold()):
        if word in _STOP:
            continue
        word = _SAME.get(word, word)
        for end in ("ies", "ing", "ed", "es", "s"):
            if word.endswith(end) and len(word) - len(end) >= 4:
                word = word[:-len(end)]
                break
        found.add(word.rstrip("e") if len(word) > 4 else word)
    return found


def _sentences(text):
    for match in re.finditer(r"[^\n.!?]+(?:[.!?](?=\w)[^\n.!?]*)*[.!?]*", text):
        if match[0].strip():
            yield match.start() + len(match[0]) - len(match[0].lstrip()), match.end(), match[0].strip()


def _asks_directly(text, start, end):
    """True when the paragraph of the sentence, the one before or the one after holds `QUESTION:` with a question."""
    begin = max(text.rfind("\n\n", 0, max(0, text.rfind("\n\n", 0, start))), 0)
    stop = text.find("\n\n", end)
    stop = len(text) if stop < 0 else stop
    after = re.search(r"\S[\s\S]*?(?=\n\n|\Z)", text[stop:])
    return re.search(r"\bQUESTION:[^?]{3,}\?", text[begin:stop + (after.end() if after else 0)]) is not None


def reply_findings(text, orders=()):
    """Return each finding with its rule and place. `orders` holds pairs of a reference and the words of an owner decision."""
    masked = _masked(text)
    free = lambda start, end: not any(masked[start:end])
    found = []
    for match in sorted((*_WAITS.finditer(text), *_WAITS_MORE.finditer(text)), key=lambda match: match.span()):
        if (free(*match.span()) and not _asks_directly(text, *match.span())
                and not any(row["end"] > match.start() for row in found)):
            found.append(dict(rule="waits-for-owner", start=match.start(), end=match.end()))
    for match in _PASSIVE.finditer(text):
        if free(*match.span()) and match[1].casefold() not in _NO_PARTICIPLE:
            found.append(dict(rule="passive-wording", start=match.start(), end=match.end()))
    settled = [(ref, words) for ref, order in orders if len(words := _words(order)) >= 2]
    for start, end, sentence in _sentences(text) if settled else ():
        if not free(start, end) or not (_RAISES.search(sentence) or _WAITS.search(sentence) or _WAITS_MORE.search(sentence)):
            continue
        said = _words(sentence)
        for ref, words in settled:
            shared = said & words
            if len(shared) >= 2 and len(shared) >= .6 * min(len(said), len(words)):
                found.append(dict(rule="settled-point", start=start, end=end, order=ref))
    return sorted(found, key=lambda row: (row["start"], row["end"], row["rule"]))
