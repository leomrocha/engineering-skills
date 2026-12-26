"""Parse complete direct operator orders and evaluate effective policy at each effect."""

import json
import os
from pathlib import Path
import re
import time
from .state import FUNCTION_WORDS, _word_forms, digest, object_terms, require, text

from . import commands

# These views preserve the public policy parser's existing family groupings.
ORDERS = {
    name: (family["routes"][0]["aliases"][0].rsplit(" ", 1)[0],
           [route["action"] for route in family["routes"]])
    for name, family in commands.FAMILIES.items() if family["handler"] == "policy"
}
GROUPS = tuple(name for name, family in commands.FAMILIES.items() if family["handler"] == "registry")
VIEWS = tuple(name for name in commands.FAMILIES if name in {"routing", "usage", "refresh"})


def parse_control(line, *, origin):
    require(origin == "operator", "only a direct operator may change controls")
    command = commands.parse(line)
    return command.family, command.action, command.argument


SYSTEM_POLICY = Path("/etc/engineering-skills/policy.json")


def json_rule_paths(store):
    return SYSTEM_POLICY, store.project / ".engineering-skills/policy.json"


VPN = re.compile(r"\bvpns?\b")
# A noun beside VPN names a thing, such as a control or a page. The sentence then says nothing readable about its use.
VPN_THING = re.compile(
    r"\bvpns?(?:'s)? (?:(?!(?:for|to|in|on|at|of|by|with|from|before|after|during|and|or|pour|avant|après|pendant|sur|dans|avec|et|ou)\b)\w+ )?(?:controls?|commands?|settings?|status|states?|menus?|options?|switch(?:es)?|flags?|fields?|"
    r"documentation|docs?|pages?|sections?|sentences?|rules?|code|modules?|tests?|clients?|servers?|providers?|keys?|tokens?|"
    r"passwords?|logs?|scripts?|icons?|names?|address(?:es)?)\b"
    r"|\b(?:status|state|logs?|names?|password|configuration|address|settings?) of (?:the |a )?vpns?\b"
    r"|\b(?:commandes?|statut|état|menus?|options?|réglages?|paramètres?|clients?|serveurs?|clés?|journal|adresse|"
    r"mot de passe) (?:du |de la |des |de |d'un )?vpns?\b")
NEGATION = re.compile(
    r"\b(?:no|not|never|nothing|without|optional(?:ly)?|unnecessary|needless|cannot|ne|pas|non|sans|aucune?|jamais|"
    r"facultati(?:f|ve|vement)|optionnel(?:le|lement)?|inutile)\b|n't\b|\bn'")
# Words that start a condition or a relative clause. A negation after them says nothing about the order before them.
CONDITION = (r"(?:if|when|whenever|unless|while|where|until|except|because|since|whether|that|which|who|whose|si|quand|"
             r"lorsque|lorsqu'|sauf|tant que|à moins|parce|car|qui|dont)")
# An exception reverses a sentence without a requirement: "no VPN unless the site is external".
EXCEPTION = re.compile(r"\b(?:unless|except|until|only|sauf|à moins|jusqu'|uniquement|seulement|hors)\b")
VPN_VERB = (r"(?:(?:re)?connect(?: to)?|use|enable|activate|confirm|check|verify|start|turn on|switch on|open|join|establish|"
            r"require|ensure|make sure|ask(?: \w+){0,2}? for|(?:re)?connecte[zr]?(?:-vous)?|utilise[zr]?|active(?:[zr]|(?= (?:le|mon|ton|votre|un) vpn))|confirme[zr]?|vérifie[zr]?|"
            r"lance[zr]?|démarre[zr]?|allume[zr]?|établi(?:r|ssez)|assure[zr]?(?:-vous)?)")
VPN_OFF = (r"(?:off|down|disconnected|disabled|inactive|unavailable|(?:not|n't|not yet) (?:on|up|connected|active|enabled|running)|"
           r"éteint|coupé|déconnecté|désactivé|inactif|pas (?:connecté|actif|activé))")
VPN_STATE_OFF = re.compile(rf"\bvpns?\b(?: \S+){{0,3}}? {VPN_OFF}\b|\bvpn isn't (?:on|up|connected|active)\b")
# Two negations that leave a requirement: "never search without the VPN", "do not forget to connect the VPN".
VPN_KEPT = re.compile(
    r"\b(?:no|not|never|nothing|cannot|ne|pas|jamais|aucune?|interdite?s?|forbidden|prohibited|refuse)\b.*"
    r"\b(?:without|unless|until|before|except|sans|avant|sauf|tant que)\b.*\bvpn"
    r"|(?:\b(?:not|never|ne|jamais)\b|\bn').{0,24}\b(?:forget|omit|skip|bypass|disable|disconnect|(?:turn|switch) off|oubli\w+|désactiv\w+|"
    r"déconnect\w+|contourn\w+|coup(?:e[zr]?|ons)|étei\w+|quitte[zr]?)\b.*\bvpn"
    r"|\b(?:not|never)\b.{0,16}\b(?:turn|switch) (?:\S+ ){0,2}?vpn off\b|\bn'oubli\w+\b.*\bvpn"
    r"|\bvpn\b.*\b(?:not optional|never optional|pas (?:facultatif|optionnel)|non facultatif)\b"
    r"|\bvpn\b.*\b(?:not|never|ne|jamais)\b.{0,16}\b(?:(?:be|stay|remain) (?:off|disabled|disconnected|skipped|bypassed|turned off)|"
    r"(?:être|rester) (?:désactivé|déconnecté|contourné))\b"
    r"|\bno vpn, no\b|\bpas de vpn, pas\b"
    r"|\b(?:without|sans) (?:the |a |an |le |un )?(?:active )?vpn\b.*\b(?:forbidden|prohibited|refused|denied|blocked|"
    r"not (?:allowed|permitted)|interdite?s?|refusée?s?)\b")
# A stop of the web work while the VPN is off is a requirement: "it is forbidden to search while the VPN is off".
STOP = re.compile(r"\b(?:no|not|never|cannot|forbidden|prohibited|stop|refuse|ne|jamais|aucune?|interdite?s?|arrête[zr]?)\b|n't\b|\bn'")
WEB_WORK = re.compile(
    r"\b(?:search\w*|brows\w+|access\w*|research\w*|download\w*|connect|start|fetch\w*|open\w*|send\w*|work\w*|upload\w*|request\w*|"
    r"visit\w*|quer(?:y|ies)|cherche\w*|recherche\w*|navigu\w+|télécharge\w*|accès|accède\w*|travaille\w*)\b")
WHILE_VPN_OFF = re.compile(
    r"\b(?:while|when|whenever|if|as long as|with|si|quand|lorsque|tant que|avec) (?:the |a |le |un )?"
    rf"vpn\b(?: \S+){{0,2}}? {VPN_OFF}\b")
PLACE = re.compile(r"\b(?:for|on|in|at|to|with|before|during|pour|sur|dans|avec|avant|à)\b")
VPN_FREE = re.compile(r"\b(?:no need|not? need|not? necessary|not? required|not? mandatory|not? needed|not? obligatory|need not|"
                      r"needn't|pas besoin|pas nécessaire|pas obligatoire|pas requis|pas exigé)\b|n't (?:need|required|necessary)\b")
# A negation on the VPN itself. Another negation beside a VPN stays undecided.
VPN_NONE = re.compile(
    r"\b(?:optional(?:ly)?|unnecessary|needless|facultati(?:f|ve|vement)|optionnel(?:le|lement)?|inutile)\b"
    r"|\b(?:no|aucune?|pas de|pas d'|non) (?:\w+ ){0,2}?vpn"
    rf"|(?:\b(?:not|never|cannot|ne|jamais|pas) |n't |\bn')(?:\S+ ){{0,2}}?{VPN_VERB}\b(?: (?!{CONDITION}\b)\S+){{0,4}}? vpn"
    r"|\bvpn\b(?: \S+){0,3}? (?:not|never|jamais|pas)\b(?: \S+){0,2}? (?:used?|necessary|allowed|permitted|nécessaire|"
    r"obligatoire|utilisé|autorisé)\b|\b(?:n'est|n'est pas|ne sont pas) .{0,16}\bvpn")
VPN_ONLY = re.compile(r"\b(?:only|exclusively|uniquement|seulement|exclusivement)\b.*\bvpn|"
                      r"\b(?:over|through|via|with|par|avec|sur) (?:the |a |le |un )?vpn (?:only|uniquement|seulement)\b")
VPN_WISH = re.compile(r"\bif (?:you |the \w+ )?(?:want|like|prefer|wish)|\bsi (?:vous|tu) (?:voulez|veux|préfér\w+)")
VPN_CHOICE = re.compile(
    rf"\b(?:can|may|might|could|peut|peuvent|pouvez|peux) (?:\w+ )?(?:{VPN_VERB}|skip|omit)\b(?: (?!{CONDITION}\b)\S+){{0,3}}? vpn"
    r"|\bvpn\b(?: \w+){0,2}? (?:can|may|might|could|peut)\b")
VPN_DUTY = re.compile(
    r"\b(?:must|shall|should|mandatory|required|obligatory|compulsory|needed|necessary|essential|have to|has to|needs? to|"
    r"always|doit|doivent|devez|dois|devrai(?:t|ent)|obligatoires?|requise?s?|exigée?s?|nécessaires?|indispensables?|"
    r"il faut|impérati\w+|toujours)\b"
    r"|\b(?:requires?|needs?|exige(?:nt)?|nécessite(?:nt)?|demande(?:nt)?) (?:\w+ ){0,3}vpn")
VPN_LEAD = (r"(?:(?:please|first|then|always|and|also|you|veuillez|d'abord|puis|ensuite|et|toujours|pensez à|"
            r"remember to|be sure to|(?:remind|ask|tell|instruct) (?:\w+ ){1,3}?to|"
            r"(?:rappelez|demandez|dites) (?:à |au |aux )?(?:\w+ ){1,3}?(?:de|d')) )*")
# Words before the order. A subject or a negation directly before the verb makes no order: "when you connect the VPN".
VPN_START = (r"^(?P<lead>(?:(?:before|for|after|during|pour|avant|après|pendant) (?:\S+ ){1,8}?"
             r"|(?:when|if|si|quand|lorsque) (?:\S+ ){1,8}?(?:is|are|has|have|exists?|needs?|est|sont) (?:\S+ ){1,6}?)"
             r"(?<!you )(?<!they )(?<!we )(?<!not )(?<!never )(?<!to )(?<!vous )(?<!pas )(?<!de ))?" + VPN_LEAD)
VPN_ORDER = re.compile(rf"{VPN_START}{VPN_VERB}\b(?! of\b)"
                       r"(?: (?!vpn|when\b|while\b|unless\b|before\b|after\b|until\b|without\b|instead\b)\S+){0,6}? ?\bvpn")
VPN_SET = re.compile(
    VPN_START + r"(?:(?:turn|switch|put|get|bring|keep|leave|have|hold) (?:\S+ ){0,2}?vpns? (?:\w+ ){0,2}?"
    r"(?:on|up|connected|active|activated|enabled|running|open|started)"
    r"|(?:stay|remain|keep|work|search|browse|go|route|do|run|navigate|download) (?:\S+ ){0,4}?"
    r"(?:on|behind|over|through|via|inside|within|with|to) (?:the |a |an )?(?:active )?vpns?(?! (?:is|are|was|has)\b)"
    r"|(?:mett(?:ez|re)|mets|garde[zr]?|laisse[zr]?|maint(?:enez|enir|iens)) (?:\S+ ){0,2}?vpn (?:\w+ )?"
    r"(?:en marche|en route|en service|actif|activé|connecté|allumé|ouvert)"
    r"|(?:reste[zr]?|passe[zr]?|travaille[zr]?|navigue[zr]?|cherche[zr]?) (?:\S+ ){0,4}?"
    r"(?:sur|par|via|avec|derrière) (?:le |un )?vpn(?! est\b))(?!\w)")
VPN_END = re.compile(
    rf"^{VPN_LEAD}(?:(?:turn off|switch off|disconnect|disable|deactivate|stop|close|leave|exit|quit|éteign\w+|éteindre|coupe[zr]?|"
    r"désactive[zr]?|déconnecte[zr]?|quitte[zr]?)\b(?: from)? (?:\w+ ){0,2}?vpn"
    r"|(?:turn|switch|put|keep|leave) (?:\S+ ){0,2}?vpn off\b)")
VPN_DESCRIBED = re.compile(
    r"\b(?:describes?|shows?|displays?|lists?|contains?|explains?|mentions?|includes?|documents|décri(?:t|vent)|affichent?|"
    r"montrent?|contient|contiennent|expliquent?|mentionnent?)\b(?: \S+){0,6}? ?\bvpn")
VPN_YES = {"yes", "on", "true", "required", "mandatory", "always", "oui", "obligatoire", "requis"}
VPN_NO = {"no", "off", "false", "none", "optional", "never", "non", "aucun", "facultatif"}
VPN_UNREAD = re.compile(rf"\b{VPN_VERB}\b")


# The start of a condition on the work: "before each download", "when you read the price list".
VPN_WORK = (r"(?:before|prior to|for|during|while|when|whenever|if|(?:each|every|any) time|avant|pour|pendant|durant|lors d|quand|"
            r"lorsque|lorsqu|si|chaque fois)")
VPN_WORK_START = re.compile(rf"\b{VPN_WORK}\b")
VPN_WHEN = re.compile(r"(?:while|when|whenever|if|(?:each|every|any) time|quand|lorsque|lorsqu|si|chaque fois)\b")
# Web work in general. The field research_scope of a request marks this work, so each scope belongs to the condition.
VPN_GENERAL = re.compile(
    r"\b(?:web\w*|internet|online|network|search\w*|research\w*|brows\w+|external\w*|en ligne|recherche\w*|cherche\w*|navigu\w+|"
    r"navigation|réseau|externes?|llms?|language models?|models? (?:requests?|calls?|providers?)|"
    r"(?:requests?|calls?) (?:to|of) (?:an? |the |each |any )?models?|requêtes? (?:au|à un|aux) modèles?)\b")
VPN_ACTION = re.compile(
    r"\b(?:access\w*|download\w*|upload\w*|fetch\w*|send\w*|visit\w*|quer(?:y|ies)|deploy\w*|releas\w*|install\w*|publish\w*|"
    r"push\w*|pull\w*|cop(?:y|ies)|run|build\w*|test\w*|call\w*|transfer\w*|sync\w*|read\w*|writ\w+|updat\w+|export\w*|import\w*|"
    r"migrat\w+|order\w*|print\w*|télécharge\w*|accè\w*|déploi\w*|déploye\w*|install\w*|publi\w+|envo\w+|copi\w+|li[srt]\w*|"
    r"écri\w+|transf\w+|command\w+|(?:you|we|vous) (?:open|enter|use|ouvrez|utilisez)|connect(?:ez-vous)? (?:to|à|au))\b")
# A time, a place or a reason. The launcher cannot check these states, so the order stays complete.
VPN_STATE = re.compile(
    r"\b(?:always|stay|remain|times|everything|anything|everywhere|every(?:one|body)|hours?|days?|nights?|mornings?|evenings?|afternoons?|weekends?|"
    r"weeks?|months?|years?|minutes?|midnight|noon|lunch|today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day|trips?|travel\w*|"
    r"(?:on|off)[- ]site|office|home|hotel|abroad|airport|train|reasons?|security|safety|privacy|compliance|protection|confidentiality|"
    r"staff|employees?|users?|team|members?|toujours|heures?|jours?|nuits?|matin|soir|semaines?|mois|midi|minuit|voyages?|déplacements?|"
    r"sur site|bureau|maison|hôtel|étranger|raisons?|sécurité|sûreté|confidentialité|conformité|utilisateurs?|équipes?|tous|tout)\b")
# Words that name each work. "Before you start the work" limits nothing.
VPN_EACH_WORK = frozenset("""
action actions activity activities anything begin beginning job jobs open opening proceed proceeding request requests session sessions start
starting task tasks thing things use using work working connect connecting each every any all other activite commencer debut debuter demarrer
project projects projet projets repository checkout computer machine seance taches travail travailler chaque toute toutes autre autres vous tu
""".split())
# A thing that a work can use: "for the supplier portal".
VPN_OBJECT = re.compile(
    r"\b(?:portals?|archives?|catalog(?:ue)?s?|databases?|registr(?:y|ies)|mirrors?|librar(?:y|ies)|servers?|services?|hosts?|sites?|"
    r"websites?|pages?|repositor(?:y|ies)|stores?|shops?|director(?:y|ies)|folders?|drives?|wikis?|trackers?|mailbox(?:es)?|lists?|"
    r"documents?|files?|drawings?|plans?|records?|datasets?|mail|portails?|catalogues?|bases?|registres?|miroirs?|bibliothèques?|"
    r"serveurs?|dépôts?|boutiques?|dossiers?|fichiers?|dessins?|listes?|courriers?)\b")
# Words that need another word to name a separate work: "any connection", "each step", "all agents". Accents are folded.
VPN_WIDE_WORD = re.compile(
    r"(?:access|call|run|command|connect|contact|quer(?:y|ies)|send|visit|fetch|transfer|execut|invocation|operat|process|"
    r"communicat|exchange|interact|exploit|lookup|read|writ|lire|ecri|acces|appel|envo[iy]|commande|requet|transfer|echange)\w*"
    r"|(?:https?|apis?|urls?|tcp|ip|traffic|packets?|data|remote|outside|outgoing|outbound|inbound|local|public|private|company|corporate|"
    r"steps?|prompts?|turns?|phases?|stages?|files?|documents?|servers?|services?|hosts?|sites?|websites?|pages?|systems?|resources?|"
    r"address(?:es)?|endpoints?|terminals?|shells?|editors?|browsers?|programs?|applications?|apps?|devices?|laptops?|environments?|"
    r"models?|tools?|scripts?|agents?|code|outils?|keep|leave|stay|do|doing|go|going|on|own|whole|entire|full|complete|duration|rest|kinds?|sorts?|types?|"
    r"trafic|donnees|distante?s?|sortante?s?|entrante?s?|entreprise|etapes?|fichiers?|serveurs?|adresses?|"
    r"systemes?|ressources?|terminal|navigateur|ordinateurs?|programmes?|modeles?|depots?|duree|entiere?|garde\w*|laisse\w*)")
VPN_PERSON = (r"(?:agents?|assistants?|bots?|contributors?|developers?|engineers?|partners?|operators?|authors?|maintainers?|reviewers?|"
              r"colleagues?|people|persons?|clients?|customers?|compan(?:y|ies)|organi[sz]ations?|departments?|groups?|tools?|scripts?|"
              r"contributeurs?|développeurs?|ingénieurs?|partenaires?|opérateurs?|auteurs?|collègues?|personnes?|entreprises?|"
              r"organisations?|outils?)")
# A person or a tool after "for" says who obeys the order: "for all agents and tools". "For the client portal" names a portal.
VPN_WHO = re.compile(
    rf"^(?:for|pour) (?:(?!(?:by|from|to|of|in|on|de|du|des|par)\b)\S+ ){{0,3}}?{VPN_PERSON}"
    r"(?=$|[,;)]| (?:and|or|who|that|which|of|on|at|in|with|when|et|ou|qui|de|du|des|sur|dans|avec)\b)")
# The condition gives an example or one part of a wider duty: "for downloads and otherwise", "for example for downloads".
VPN_OPEN = re.compile(
    r"^(?:for example|for instance)\b|\b(?:otherwise|elsewhere|too|as well|et cetera|etc|et ailleurs|(?:and|or) (?:\w+ ){0,2}?(?:others?|else|more)|"
    r"(?:et|ou) (?:\w+ ){0,2}?autres?)\b")
VPN_WIDER = re.compile(
    r"\b(?:also|even|including|especially|particularly|notably|in particular|for example|for instance|such as|e\.g|aussi|même|notamment|"
    r"y compris|surtout|en particulier|par exemple|comme)[ ,.:]*$"
    r"|\b(?:at all times|all the time|everywhere|en permanence|en tout temps|partout)\b")
# The words between the order and the condition start a reason or a remark: "mandatory because we download files for the hospital".
VPN_REMARK = re.compile(r"\b(?:because|since|as|so|until|car|parce|puisque|comme|donc|jusqu)\b|\(\s*\w")
# "Never disconnect the VPN before the release ends" keeps the VPN on for each work up to this event.
VPN_KEEP_UP = re.compile(
    r"\b(?:disconnect\w*|disabl\w*|deactivat\w*|clos(?:e|ing)|stop\w*|leav\w*|exit\w*|quit\w*|off|déconnect\w*|désactiv\w*|"
    r"coupe\w*|étei\w*|quitte\w*)\b")
VPN_TELL = r"(?:tell|ask|inform|notify|warn|write|send|obtain|make|get|remember|please|then|prévenez|demandez|informez|avertissez)"
# Another order in the text of a condition: "before a release tell the owner".
VPN_SECOND_ORDER = re.compile(
    rf"(?<!^)(?<!\bto )(?<!\byou )(?<!\bwe )(?<!\bthey )(?<!\bbefore )(?<!\bafter )(?<!\bduring )(?<!\bfor )\b{VPN_TELL}\b"
    r"|(?:\b(?!(?:you|we|they|to|before|after|during|for|prior|while|when|whenever|if|time|and|or|the|a|an|each|every|any)\b)[\w'-]+,? )"
    r"(?!(?:from|to|of|in|on|at|with|by|for|and|or|into|onto|over|through|via|during|before|after|near|under|between|against|about|within|"
    r"without|behind|is|are|as|if|that|than|when|while|avant|dans|sur|par|avec|pour|vers|chez)\b|\w*(?:s|ed|ing)\b)[a-z]+ "
    r"(?:the|a|an|your|it|them|us)\b"
    r"|(?<!\bvous )\b(?!chez\b|assez\b)\w+ez\b")


# A second order that still belongs to the VPN: "connect the VPN and confirm it before the download".
VPN_SAME_ORDER = re.compile(r"\b(?:confirm\w*|it|connection|connexion|log ?in|sign in|authenticate|authentifi\w+)\b")


VPN_NAMED_WORK = "a research scope that holds a word of the condition"


def _condition_words(condition):
    return {term.text for term in object_terms(condition)
            if not term.number and term.text not in FUNCTION_WORDS and term.text not in VPN_EACH_WORK
            and not VPN_WORK_START.fullmatch(term.text)}


def _specific(part):
    """The words of a condition that can separate one work from each other work."""
    return {word for word in _condition_words(part) if not VPN_WIDE_WORD.fullmatch(word)}


def _names_work(condition):
    """True when a condition names a separate work. A state, a time, a person, a reason and a wide word name none.

    An unknown noun names no work: a doubt keeps the order complete, because a confirmation costs one command.
    """
    line = " ".join(re.split(r"\b(?:unless|except|sauf|à moins|hors)\b", condition.lower())[0].split())
    if VPN.search(line) or NEGATION.search(line) or VPN_STATE.search(line) or VPN_OPEN.search(line) or not _condition_words(line):
        return False
    if VPN_GENERAL.search(line):
        return True
    # "Before a download and for each contributor" holds two conditions. Each one names a work, or the order is complete.
    for part in re.split(rf"(?:[,;]| and| or| et| ou) +(?={VPN_WORK}\b)", line):
        main = re.split(r"\b(?:who|that|which|qui|dont)\b", part)[0]
        if VPN_WHO.search(part) or not (VPN_ACTION.search(main) or not VPN_WHEN.match(part) and VPN_OBJECT.search(main)):
            return False
    # "Before any download or any command" holds each command. "The portal and its pages" stays one named thing.
    return all(_specific(part) or not _condition_words(part) or re.match(r"\s*(?:its|their|ses|leurs)\b", part)
               for part in re.split(r"[,;]|\b(?:and|or|et|ou)\b", line))


def vpn_condition(sentence):
    """Return the text of the condition of a VPN order, or None for an order without one.

    A condition stands before or after the order: "before web access", "for the supplier portal", "when you download a file".
    When a second order can own the condition, the VPN order has none: "keep the VPN on and ask the owner before a release",
    "the VPN is mandatory, and before a release tell the owner".
    """
    line = " ".join(sentence.replace("\u2019", "'").replace("*", " ").replace("`", " ").replace("_", " ").split())
    line = re.sub(r"^(?:[-+#>|\s]+|\d+[.)]\s+)+", "", line).rstrip(" .!;|")
    low = line.lower()
    if len(low) != len(line):
        return None
    edges = [0, *(edge for mark in re.finditer(r"[,;:]| (?:but|mais|–|—|-) ", low) for edge in mark.span()), len(low)]
    clauses, found = list(zip(edges[::2], edges[1::2])), []
    for number, (start, end) in enumerate(clauses):
        clause = low[start:end]
        name = VPN.search(clause)
        if not name or not vpn_rule(clause):
            continue
        parts, order = [], VPN_ORDER.search(clause.strip()) or VPN_SET.search(clause.strip())
        lead = order["lead"] if order else None
        before = low[:start].rstrip(" ,;:")
        if lead and VPN_WORK_START.match(lead):
            if VPN_SECOND_ORDER.search(lead) and not VPN_WHEN.match(lead):
                return None
            begin = start + len(clause) - len(clause.lstrip())
            parts.append(line[begin:begin + len(lead)].strip())
        elif number and VPN_WORK_START.match(before) and not VPN.search(before) and not re.match(r"\s*(?:and|then|et|puis)\b", clause) \
                and all(len(low[left:right].split()) < 4 for left, right in clauses[1:number]) \
                and (VPN_WHEN.match(before) or not VPN_SECOND_ORDER.search(before)):
            parts.append(line[:len(before)])
        if after := VPN_WORK_START.search(low, start + name.end()):
            between = low[start + name.end():after.start()]
            second = re.search(r"\b(?:and|then|et|puis)\b(.*)", between)
            foreign = second and not (order and VPN_SAME_ORDER.search(second[1]))
            foreign = foreign or VPN_REMARK.search(between)
            if not foreign and re.search(r"[,:(]| (?:–|—|-) ", between):
                # A separate clause can hold its own order: "mandatory, when a download fails, stop". A short list is one condition.
                rest = re.split(r"[,:] ", low[after.start():])
                foreign = VPN_SECOND_ORDER.search(low, after.start()) or len(rest) > 1 and (
                    VPN_WHEN.match(after[0]) or any(len(part.split()) > 5 or re.match(r"(?:the|you|we|le|la|vous)\b", part) for part in rest[1:]))
            foreign = foreign or re.match(r"(?:before|prior to|avant)\b", after[0]) and VPN_KEEP_UP.search(low, start, after.start())
            wider = VPN_WIDER.search(between)
            if not foreign and (parts or not wider and not between.strip(" ").endswith(";")):
                parts.append(line[after.start():])
        if not parts:
            return None
        found += parts
    return "; ".join(found) or None


def _stops_without_vpn(line):
    condition = WHILE_VPN_OFF.search(line)
    stop = STOP.search(line, 0, condition.start()) if condition else None
    return bool(stop and WEB_WORK.search(line, stop.end(), condition.start()))


def _vpn_clause(clause, earlier):
    """Read one clause that names a VPN. `earlier` says that a negation stands in a clause before it."""
    first = VPN.search(clause)
    cut = re.search(rf"\b{CONDITION}\b", clause[first.end():])
    main = clause[:first.end() + cut.start()].strip() if cut else clause
    order = VPN_ORDER.search(main) or VPN_SET.search(main)
    if VPN_WISH.search(clause):
        return False
    if order and order["lead"]:
        main = main[len(order["lead"]):]
        order = VPN_ORDER.search(main) or VPN_SET.search(main)
    elif re.match(rf"{CONDITION}\b", main) and not VPN_ONLY.search(clause):
        return None
    if VPN_ONLY.search(clause) and not NEGATION.search(main):
        return True
    if VPN_NONE.search(main) or VPN_FREE.search(main):
        return None if EXCEPTION.search(clause) else False
    if VPN_END.search(main) and not VPN_SET.search(main):
        return False
    if order and not NEGATION.search(order.group()):
        return None if earlier or VPN_STATE_OFF.search(main) else True
    negation, duty = NEGATION.search(main), VPN_DUTY.search(main)
    if VPN_STATE_OFF.search(main):
        return None
    # "The VPN is required for hosts not in the list": the negation stands after the duty and names a place.
    if negation and not (duty and PLACE.search(main, duty.end(), negation.start())):
        return None
    if VPN_CHOICE.search(main):
        return False
    if duty:
        return None if earlier else True
    return False if VPN_DESCRIBED.search(main) else None


def vpn_rule(sentence):
    """Read one sentence on a VPN: True for an order or an obligation, False for none, None when the code cannot decide.

    False needs a sentence that the code understands: a negation of the VPN, a free choice, an order to end the
    connection, a heading or a description. Each other sentence gives None. The words are English and French.
    """
    line = " ".join(sentence.casefold().replace("\u2019", "'").replace("*", " ").replace("`", " ").replace("_", " ").split())
    line = re.sub(r"\b(do|does|did|must|should|need)n't\b", r"\1 not", line)
    heading = line.startswith("#")
    line = re.sub(r"^(?:[-+#>|\s]+|\d+[.)]\s+)+", "", line)
    if not VPN.search(line):
        return False
    if value := re.fullmatch(r"vpn ?[:=|] ?(\w+)[ .!|]*", line):
        return True if value[1] in VPN_YES else False if value[1] in VPN_NO else None
    line = re.sub(r"\bvpn ?[:=|] ?", "vpn is ", line).rstrip(" .!|")
    if line.endswith("?"):
        return None
    if VPN_THING.search(line):
        rest = VPN_THING.sub("it", line)
        if not VPN.search(rest):
            if VPN_DESCRIBED.search(line) or not any(rule.search(line) for rule in (VPN_DUTY, NEGATION, VPN_UNREAD)):
                return False
            return False if re.match(r"optional\b", line) else None
        line = rest
    # "Not only A but B" states both. "Without delay" and "no exception" deny nothing on the VPN.
    line = re.sub(r"\b(?:not only|non seulement) (.{1,60}?),? (?:but|mais)\b", r"\1 and", line)
    line = re.sub(r"\b(?:without (?:delay|exceptions?|fail)|no exceptions?|sans (?:délai|exceptions?|faute))\b", "", line).strip()
    if _stops_without_vpn(line) or VPN_KEPT.search(line) and not VPN_FREE.search(line):
        return True
    found, earlier = [], False
    for clause in re.split(r"[,;:]| (?:but|mais|–|—|-) ", line):
        clause = clause.strip()
        if VPN.search(clause):
            found.append(_vpn_clause(clause, earlier))
        else:
            earlier = earlier or bool(NEGATION.search(re.split(rf"\b{CONDITION}\b", clause)[0]))
    if True in found:
        return True
    return None if None in found and not (heading and len(line.split()) < 5) else False


def split_sentences(source):
    """The sentences of a text. A line break inside a paragraph ends no sentence."""
    blocks, open_block = [], False
    for line in source.splitlines():
        start = re.match(r"\s*(?:[-*+>|#]|\d+[.)]\s)", line)
        if not line.strip():
            open_block = False
        elif open_block and not start:
            blocks[-1] += " " + line.strip()
        else:
            blocks.append(line.strip())
            open_block = not re.match(r"\s*[#|]", line)
    return [sentence for block in blocks for sentence in re.split(r"(?<=[.!?;])\s+", block)]


def vpn_sentences(source):
    """The sentences of an instruction file that name a VPN."""
    return [sentence for sentence in split_sentences(source) if VPN.search(sentence.casefold())]


# A complete statement of the present: "yes, I am on the VPN now". A condition or a further word gives no confirmation.
VPN_NOW = r"(?: (?:now|already|just|finally|currently|definitely))?"
VPN_OPENER = r"(?:(?:yes|ok|okay|fine|done|now|and|so|please|oui|voilà|veuillez) )*"
VPN_PRESENT = re.compile(
    VPN_OPENER + rf"(?:(?P<user>(?:i am|i'm|we are|we're){VPN_NOW} (?:on|behind|connected to|using) (?:the |a |my |our )?(?:\w+ )?vpn"
    r"|(?:i|we)(?: have|'ve)?(?: just| already| now)? (?:connected(?: to)?|activated|started|enabled|confirm|turned on|switched on) (?:the |my |our )?vpn"
    r"|(?:i|we)(?: have|'ve)?(?: just| already| now)? (?:turned|switched) (?:the |my |our )?vpn on"
    r"|je suis(?: déjà| bien)? (?:sur le|connectée? au|derrière le) vpn|j'ai(?: déjà| bien)? (?:connecté|activé|lancé|démarré) (?:le |mon )?vpn)"
    rf"|(?:the |my |our )?vpn(?: is|'s){VPN_NOW} (?:on|up|connected|active|enabled|running|confirmed)"
    r"|(?:the )?vpn (?:connected|confirmed)"
    r"|(?:le |mon )?vpn est(?: déjà| bien)? (?:connecté|actif|activé|allumé|en marche|confirmé))"
    r"(?: (?:now|already|again|today|here|on this machine|maintenant|déjà))*")
VPN_WITHOUT = re.compile(
    r"(?:(?:please|now|just|i|we|will|you can|we can|let us|let's) )*(?:work|go(?: on| ahead)?|continue|proceed|search|browse|run|start|do it|travaille[zr]?|"
    r"continue[zr]?|cherche[zr]?)(?: \w+){0,3}? (?:without|sans) (?:the |a |any |le )?vpn(?: check)?")
# A complete order or statement that ends the check: "no VPN needed", "I don't need the VPN today", "turn the VPN off".
VPN_ENDED = re.compile(
    VPN_OPENER + r"(?:no vpn(?: check)?(?:(?: is)? (?:needed|required|necessary))?|(?:there is )?no need (?:for|of|to use|to connect(?: to)?) (?:the |a |any )?vpn"
    r"|(?:the |a |my |our )?vpn(?: check)? is (?:(?:not|no longer) (?:needed|required|necessary|mandatory|obligatory)|optional|unnecessary)"
    r"|(?:the |a )?vpn need not be (?:used|on)"
    r"|(?:(?:i|we|you) )?(?:do not|no longer) (?:need|require|want|use|(?:have|need) to use|connect(?: to)?)(?: to use)? (?:the |a |any |my |our )?vpn"
    r"|(?:(?:turn|switch) off|disconnect(?: from)?|disable|deactivate|stop|close|leave|exit|quit) (?:the |my |our )?vpn(?: check)?"
    r"|(?:turn|switch|put|keep|leave) (?:the |my |our )?vpn (?:check )?off"
    r"|pas (?:besoin )?de vpn|aucun vpn(?: n'est)? (?:nécessaire|requis)|(?:le )?vpn n'est (?:pas|plus) (?:nécessaire|obligatoire|requis|utile)"
    r"|(?:le )?vpn est (?:facultatif|inutile)|(?:je n'ai|nous n'avons|tu n'as|vous n'avez|on n'a) (?:pas|plus) besoin (?:du|de|d'un) vpn"
    r"|(?:n'utilise[zr]?|n'active[zr]?|ne connecte[zr]?) (?:pas|plus) (?:le |de |mon )?vpn"
    r"|ne (?:pas|plus) (?:utiliser|activer|connecter) (?:le |de |mon )?vpn"
    r"|(?:éteins|éteignez|éteindre|coupe[zr]?|désactive[zr]?|déconnecte[zr]?|quitte[zr]?) (?:le |mon |ton |votre )?vpn)"
    r"(?: (?:now|today|here|again|any ?more|any longer|at the moment|for now|please|maintenant|ici|aujourd'hui"
    r"|(?:for|in) (?:this|it|(?:this|the|my|our) (?:work|task|job|project|session|search(?:es)?|downloads?|requests?|discussion))"
    r"|pour (?:ce travail|cette tâche|ce projet)))*")
VPN_ASKED = re.compile(r"(?:is|are|was|does|do (?:i|we|you)|did|should|can|could|would|what|which|who|why|how|where|when|qui|quel\w*|"
                       r"pourquoi|comment|est-ce|faut-il|dois-je)\b"
                       # One check of the connection is a task, and it sets nothing.
                       r"|(?:please )?(?:check|verify|vérifie[zr]?) (?:the |le |my )?vpn\b")
# An order on a VPN as the object of the work: "connect the VPN of the plant to the router", "enable the VPN in the installer".
VPN_OBJECT_OF_WORK = re.compile(r"\bvpns? (?:(?:to|of|between|from|du|des|de la|entre|vers)\b|(?:tunnels?|topolog\w+|gateways?|services?|throughput)\b"
                                r"|(?:in|on) (?:the|a|an|router) (?!background\b|session\b|project\b))")
# A doubt, or a sentence that gives the words of another text or person. None of them states what the user sets.
VPN_DOUBT = re.compile(
    r"\b(?:probably|possibly|maybe|perhaps|likely|presumably|supposedly|apparently|normally|almost|nearly|seems?|unsure|(?:not|never) (?:sure|certain)"
    r"|(?:i|we) (?:think|guess|believe|hope|suppose|assume)|might|peut-être|probablement|normalement|presque|sans doute|semble|je (?:crois|pense|suppose)"
    r"|j'espère|pas sûre?)\b")
VPN_REPORTED = re.compile(
    r"\b(?:says?|said|stat(?:es|ed)|claims?|writes?|wrote|text|sentence|title|label|heading|wording|replace|rename|rewrite|translate|quote|"
    r"specif(?:y|ies|ied|ication)|requirement|dit|écri\w+|texte|phrase|titre|remplace\w*|tradui\w+)\b")
# The words after a statement on "the VPN" take it as an object: "the VPN is running, review its firewall load".
VPN_ITS = re.compile(r"[\s,;.!:-]*(?:(?:and|then|please|et|puis) )*(?!(?:and|or|et|ou)\b)[\w-]+ (?:its|son|sa|ses)\b")
VPN_PERSON_DUTY = re.compile(
    r"^(?:please )?(?:(?:you|we|i|(?:all |the |each |every |my |your )?agents?|everyone|tu|vous|nous|je|on)(?: all| always| also)? (?:must|shall|should|"
    r"have to|has to|need to|needs to|dois|doit|devez|devons)(?: always| also| toujours)?|(?:i|we) want (?:you|the agents|all agents) to) ")
# Web work beside a duty: "each download needs the VPN", "no web search without VPN". "Each technician" names a person.
VPN_USE = rf"(?:{VPN_GENERAL.pattern}|\b(?:access|downloads?|uploads?|requests?|work)\b)"
VPN_STATEMENT = re.compile(
    r"(?:(?:the|a|le|un) )?vpn\b"
    rf"|(?:(?:never|always|do not|toujours|jamais|ne)\b|n').*(?:{WEB_WORK.pattern}|{VPN_KEEP_UP.pattern}|\b(?:skip|bypass|forget|omit|oubli\w*)\b)"
    rf"|(?:web|internet|online|network|no|pas|each|every|any|all)\b.*{VPN_USE}"
    r"|[\w ]*\b(?:over|through|via|by|par) (?:the |le )?vpn only")


def _spoken(sentence):
    """Return one sentence of a prompt in the form that the patterns of the live discussion read."""
    line = " ".join(sentence.casefold().replace("\u2019", "'").replace("*", " ").replace("_", " ").split()).rstrip(" .!;")
    line = re.sub(r"^(?:[-+#>|\s]+|\d+[.)]\s+)+", "", line)
    line = re.sub(r"\b(do|does|did|must|should|need|is)n't\b", r"\1 not", line)
    if duty := VPN_PERSON_DUTY.match(line):
        line = re.sub(r"^(?:not|pas) ", "do not ", line[duty.end():])
    return line


def vpn_setting(sentence, after=""):
    """Read one sentence of the user in the live discussion: `on`, `off`, `confirmed`, or None for each other sentence.

    `vpn_rule` decides if a sentence orders the VPN. `off` and `confirmed` need a complete known statement, because a wrong one
    ends a check. A question, a doubt, a description, a text to write and a VPN as an object of the work set nothing. `after` holds
    the words after the sentence.
    """
    line = _spoken(sentence)
    if not VPN.search(line) or line.endswith("?") or VPN_ASKED.match(line) or VPN_OBJECT_OF_WORK.search(line) or VPN_DOUBT.search(line):
        return None
    if value := re.fullmatch(r"vpn ?[:=|]? ?(\w+)", line):
        return "on" if value[1] in VPN_YES else "off" if value[1] in VPN_NO else "confirmed" if VPN_PRESENT.fullmatch(line) else None
    if re.search(r":.*\bvpn", line):
        return None  # "Write a test: the VPN is connected" gives a text and states nothing.
    parts = [part.strip() for part in re.split(r"[,;:]| (?:and|but|so|et|mais|donc|–|—|-) ", line)]
    named = [part for part in parts if VPN.search(part)]
    if VPN_REPORTED.search(line[:VPN.search(line).start()]):
        return None
    required, conditional = vpn_rule(line) is True, re.search(rf"\b{CONDITION}\b", line)
    if not conditional and len(named) == 1:
        present = VPN_PRESENT.fullmatch(named[0])
        if present and present["user"]:
            return "confirmed"
        # "The old design is simple, no VPN needed": the sentence starts with another subject.
        subject = named[0] != parts[0] and re.match(r"(?:the|this|that|these|those|an?|each|every|its|le|la|les|une?|ce|cette)\b", parts[0])
        rest = line[line.index(named[0]) + len(named[0]):] + " " + " ".join(after.casefold().split())
        ended = not required and (VPN_WITHOUT.fullmatch(named[0]) or VPN_ENDED.fullmatch(named[0]))
        if present or ended:
            return None if subject or VPN_ITS.match(rest) else "confirmed" if present else "off"
    if not required:
        return None
    before = re.search(rf"\b{CONDITION}\b", line[:VPN.search(line).start()])
    return "on" if VPN_ORDER.search(line) or VPN_SET.search(line) or VPN_STATEMENT.match(line) and not before else None


def vpn_settings(source):
    """Read the text of a prompt: the settings of its sentences, and the sentences on the use of a VPN that set nothing.

    The second list holds an order that the code cannot give to the user, and a doubt on the connection.
    """
    found, unread, sentences = [], [], split_sentences(source)
    for number, sentence in enumerate(sentences):
        if not VPN.search(sentence.casefold()):
            continue
        if setting := vpn_setting(sentence, " ".join(sentences[number + 1:number + 2])):
            found.append(setting)
            continue
        line = _spoken(sentence)
        if line.endswith("?") or ":" in line or VPN_ASKED.match(line) or VPN_OBJECT_OF_WORK.search(line) or VPN_REPORTED.search(line):
            continue
        # "The VPN is running, review its firewall load" can state the connection of the user or describe an object.
        doubt = VPN_PRESENT.match(line) or VPN_DOUBT.search(line) and re.search(r"\b(?:on|up|connected|behind|using|sur|connectée?)\b", line)
        if doubt or vpn_rule(line) is True and not re.search(rf"\b{CONDITION}\b", line[:VPN.search(line).start()]):
            unread.append(sentence)
    return found, unread


def resolve(store, state):
    settings = dict(harness=True, llm=False, vpn=False, location="any")
    settings.update(state["preferences"])
    if store.session:
        settings.update(state["sessions"].get(store.session, {}))
    # The user sets the VPN in the live discussion. The setting decides before an instruction file and after a policy file.
    chosen = state["sessions"].get(store.session, {}).get("vpn", state["preferences"].get("vpn"))
    mandatory = False
    restrictions, conditional = [], []
    pins = {}
    locations = {"local", "host", "lan", "external"}
    stage_control = None
    for path in (
        *json_rule_paths(store),
        *(p / "AGENTS.md" for p in (store.project, *store.project.parents)),
    ):
        if not path.exists() and not path.is_symlink():
            continue
        data = path.read_bytes()
        pins[str(path)] = digest(data)
        if path.name == "AGENTS.md":
            read = [(sentence, vpn_rule(sentence)) for sentence in vpn_sentences(data.decode())]
            orders = [(sentence, vpn_condition(sentence)) for sentence, required in read if required]
            rules = {"require_vpn": any(condition is None for _, condition in orders)}
            for sentence, condition in orders:
                if condition is not None:
                    conditional.append(dict(
                        rule="require_vpn", source=str(path), condition=condition, text=sentence, applies=
                        "each research scope: the launcher cannot check the condition" if not _names_work(condition) else
                        "each research scope" if VPN_GENERAL.search(condition.lower()) else
                        VPN_NAMED_WORK))
            restrictions += [dict(rule="vpn_sentence", source=str(path), state="not decided", text=sentence)
                             for sentence, required in read if required is None]
        else:
            rules = json.loads(data)
            require(
                type(rules) is dict
                and not rules.keys()
                - {
                    "require_vpn",
                    "deny_llm",
                    "require_harness",
                    "locations",
                    "stage_control",
                },
                "invalid policy",
            )
            mandatory = mandatory or rules.get("require_vpn") is True
            if "stage_control" in rules:
                info = path.stat()
                require(
                    path.resolve() == path
                    and info.st_uid in (0, os.getuid())
                    and not info.st_mode & 0o022,
                    "untrusted stage policy",
                )
                require(stage_control is None, "choose one trusted stage policy")
                stage_control = rules["stage_control"]
                require(
                    type(stage_control) is dict
                    and type(stage_control.get("operator_uid")) is int
                    and isinstance(stage_control.get("project"), str)
                    and isinstance(stage_control.get("journal"), str)
                    and Path(stage_control["journal"]).is_absolute()
                    and type(stage_control.get("governed_operations")) is dict
                    and all(
                        mode in {"local", "cad", "model"}
                        for mode in stage_control["governed_operations"].values()
                    ),
                    "invalid stage policy",
                )
            if "locations" in rules:
                require(type(rules["locations"]) is list, "invalid locations")
                locations.intersection_update(rules["locations"])
        for rule, name, value in (
            ("require_vpn", "vpn", True),
            ("deny_llm", "llm", False),
            ("require_harness", "harness", True),
        ):
            require(type(rules.get(rule, False)) is bool, "invalid policy flag")
            if rules.get(rule):
                if rule != "require_vpn" or chosen is None or mandatory:
                    settings[name] = value
                restrictions.append(dict(rule=rule, source=str(path)))
    if conditional:
        if chosen is None:
            settings["vpn"] = settings["vpn"] or any(row["applies"] != VPN_NAMED_WORK for row in conditional)
        restrictions += conditional
    if chosen is False and not mandatory:
        for row in restrictions:
            if row["rule"] == "require_vpn":
                row["overridden"] = "the user set the VPN check to off"
    if settings["location"] != "any":
        locations.intersection_update([settings["location"]])
    if not settings["harness"]:
        settings["llm"] = False
    settings.update(
        locations=sorted(locations),
        restrictions=restrictions,
        project=store.key,
        actor=store.actor,
        session=store.session,
        generation=state["generation"],
        enforcement="launcher only",
        rule_files=pins,
    )
    if stage_control is not None:
        settings["stage_control"] = stage_control
    # A change of the VPN setting holds no request, so the revision that a request compares leaves it out.
    settings["revision"] = digest({**{key: value for key, value in settings.items() if key != "vpn"},
                                   "restrictions": [row for row in restrictions if row["rule"] not in ("require_vpn", "vpn_sentence")]})
    settings["vpn_confirmed"] = bool(state.get("vpn", {}).get("confirmed"))
    return settings


def resolve_decision_rule(state, *, project, domain, operation, field, purpose,
                          conditions=None, now=None):
    """Return the latest active exact-field owner rule and its source revision.

    A domain or a purpose of None is absent in the request. `rule_missing` names the absent values of the rule that
    decides. A rule for one stated purpose decides nothing without the purpose of the request: `undetermined` holds it.
    """
    conditions = {} if conditions is None else conditions
    now = time.time() if now is None else now
    matched, undetermined, absent = [], [], []
    for revisions in state.get("decision_rules", {}).values():
        for item in revisions:
            rule = item.get("rule", {})
            if not item.get("active"):
                continue
            if any(rule.get(key) != value for key, value in
                   (("project", project), ("operation", operation), ("field", field))):
                continue
            missing = _absent_scope(rule, dict(domain=domain, purpose=purpose))
            if missing is None:
                continue
            expiry = rule.get("expiry")
            if isinstance(expiry, (int, float)) and expiry <= now:
                continue
            if any(conditions.get(key) != value for key, value in rule.get("conditions", {}).items()):
                continue
            if any(all(conditions.get(key) == value for key, value in exclusion.items())
                   for exclusion in rule.get("exclusions", [])):
                continue
            (undetermined if "purpose" in missing else matched).append(item)
            absent += [] if "purpose" in missing else [name for name in missing if name not in absent]
    if not matched:
        return dict(rule=None, matches=[], undetermined=undetermined, rule_missing=["purpose"] if undetermined else [],
                    reason="no active applicable project rule" + (
                        "; a rule for one purpose can apply, and the request gives no purpose" if undetermined else ""))
    if len(matched) != 1:
        return dict(rule=None, matches=matched, undetermined=undetermined, rule_missing=absent,
                    reason="multiple current rules match; owner decision required")
    return dict(rule=matched[0]["rule"], matches=matched, undetermined=undetermined, rule_missing=absent,
                reason="one current rule matches the exact typed field and conditions" + (
                    "; the request does not give: " + ", ".join(absent) if absent else ""))


def _absent_scope(rule, given):
    """The absent values that decide the scope of a rule, or None when a given value differs from the rule.

    A rule with the purpose `unspecified` limits no purpose, so an absent purpose decides nothing there."""
    missing = []
    for key, value in given.items():
        if value is None:
            if key != "purpose" or rule.get(key) != "unspecified":
                missing.append(key)
        elif rule.get(key) != value:
            return None
    return missing


def rule_applicability(rule, given, conditions, *, objects=None, now):
    """Compare one owner rule with a request that can leave values out.

    `given` holds project, domain, operation and purpose; None marks a value that the request does not give.
    `objects` gives the match of a named object with the request. Return None when the rule does not apply, or the list
    of the values that decide it and that the request does not give. An empty list means that the rule applies.
    """
    expiry = rule.get("expiry")
    if isinstance(expiry, (int, float)) and expiry <= now:
        return None
    missing = _absent_scope(rule, {key: given.get(key) for key in ("project", "domain", "operation", "purpose")})
    if missing is None:
        return None

    def compare(key, value):
        """Return True or False, or None and the name of the value that decides."""
        if key == "object" and objects is not None:
            match = objects[value] if isinstance(value, str) else None
            if match is None:
                return False, None
            return (True, None) if match["rank"] < 2 else (None, f"object ({match['reason']})")
        if conditions.get(key) is None:
            return (None, key) if value is not None else (True, None)
        return conditions[key] == value, None

    for key, value in rule.get("conditions", {}).items():
        equal, name = compare(key, value)
        if equal is False:
            return None
        if equal is None:
            missing.append(name)
    for exclusion in rule.get("exclusions", []):
        results = [compare(key, value) for key, value in exclusion.items()]
        if any(equal is False for equal, _ in results):
            continue
        if all(equal for equal, _ in results):
            return None
        missing += [name for equal, name in results if equal is None]
    return list(dict.fromkeys(missing))


def change(store, state, name, action):
    if name == "vpn" and action != "status":
        state["preferences"]["vpn"] = action == "on"
        for entry in state["sessions"].values():
            entry.pop("vpn", None)
        # A switch starts a new setting, so an earlier confirmation ends.
        state["vpn"] = {}
    elif action != "status":
        key = "location" if action in ("local", "host", "any") else name
        selected = state["sessions"].get(store.session, {}) if store.session else state["preferences"]
        default = {"harness": True, "llm": False, "location": "any"}[key]
        current = selected.get(key, state["preferences"].get(key, default))
        # A stop holds and cancels requests. It changes no saved permission.
        value = action if key == "location" else current if action == "stop" else action == "on"
        overrides = ([entry for entry in state["sessions"].values() if key in entry]
                     if not store.session and action != "stop" else [])
        changed = current != value or bool(overrides)
        if changed:
            target = state["sessions"].setdefault(store.session, {}) if store.session else state["preferences"]
            target[key] = value
            for entry in overrides:
                entry.pop(key)
        should_hold = action == "stop" or (
            action == "off" and name in ("llm", "harness") and not resolve(store, state)[name]
        )
        if should_hold:
            for attempt in state["attempts"].values():
                if store.session and attempt["session"] != store.session:
                    continue
                if attempt["status"] in ("PENDING", "CLAIMED"):
                    attempt.update(status="HELD", reservation=0)
                    changed = True
                if action == "stop" and attempt["status"] == "SENT" and not attempt.get("cancel_requested"):
                    attempt["cancel_requested"] = True
                    changed = True
        if changed:
            state["generation"] += 1
    policy = resolve(store, state)
    return dict(
        **(dict(detail=f"The command holds queued requests and asks for the cancellation of sent requests. The model "
                       f"permission stays " + ("on. The command /eng_sk_llm off sets it to off." if policy["llm"] else "off."))
           if action == "stop" else {}),
        policy=policy,
        outstanding=[
            dict(
                attempt_id=k,
                status=v["status"],
                cancel_requested=v.get("cancel_requested", False),
            )
            for k, v in state["attempts"].items()
            if v["status"] in ("SENT", "UNKNOWN", "HELD")
        ],
    )


def confirm(store, state, scope=None, *, source="command"):
    """Store the confirmation of the user that the VPN is connected. One confirmation holds for the project."""
    if scope is not None:
        text(scope)
    state.setdefault("vpn", {})["confirmed"] = dict(time=time.time(), source=source)


def vpn_state(policy, scope):
    """The VPN setting that one model request records: `off`, `on, confirmed` or `on, not confirmed`. It holds no request."""
    named = [row["condition"] for row in policy["restrictions"]
             if row.get("applies") == VPN_NAMED_WORK and "overridden" not in row]
    words = set().union(*map(_word_forms, _condition_words(scope))) if named and scope else set()
    if not policy["vpn"] and not any(words & _word_forms(word) for condition in named for word in _condition_words(condition)):
        return "off"
    return "on, confirmed" if policy["vpn_confirmed"] else "on, not confirmed"


def vpn_orders(policy):
    """The rows that ask for the VPN and that no setting of the user overrides."""
    return [row for row in policy["restrictions"] if row["rule"] == "require_vpn" and "overridden" not in row]
