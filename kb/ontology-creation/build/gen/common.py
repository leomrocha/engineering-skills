"""Authoring helpers for the ontology of ontology creation. The helpers read the source files of SOURCE_DIR (paths.py)."""
import hashlib, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import REPO, SOURCE_DIR as SOURCES, WORK_DIR, AS_OF  # noqa: E402
sys.path.insert(0, str(REPO / 'kb'))
import passages as cutter  # noqa: E402
from relational import identity  # noqa: E402

RETRIEVED = '2026-12-07'

# Source register: SID -> metadata. Titles and editions follow the publisher; claims are own words.
DOCS = {}


def doc(sid, file, issuer, title, revision, url, kind, domain, claim, watch_uri, watch_method, content_type='text/html'):
    file = f'OC-{sid}{Path(file).suffix}'  # local source file name in SOURCES
    DOCS[sid] = dict(sid=sid, file=file, issuer=issuer, title=title, revision=revision, url=url, kind=kind,
                     domain=domain, claim=claim, watch_uri=watch_uri, watch_method=watch_method,
                     content_type=content_type)


ENTITIES, MEANINGS, FORMS, FACTS, RULES, PASSAGE_SUMMARY, MANUAL_PASSAGES, DOMAINS = [], [], [], [], [], {}, {}, []


def domain(domain_id, label, parent=None):
    DOMAINS.append(dict(domain_id=domain_id, label=label, parent_domain_id=parent))


def summary(key, text):
    """Own-word summary of a passage. key is SID:section-number, SID:anchor or SID:heading text."""
    if key in PASSAGE_SUMMARY and PASSAGE_SUMMARY[key] != text:
        raise ValueError('two summaries for ' + key)
    PASSAGE_SUMMARY[key] = text


def manual(key, locator, text=None):
    """A passage of a source without a cut (PDF or OWL file)."""
    MANUAL_PASSAGES[key] = locator
    if text:
        summary(key, text)


def E(entity_id, kind, dom, label, definition, cite, forms=(), facts=(), iri=None, meaning_suffix='', lang='en',
      authority='domain_passage'):
    """One entity with one meaning. forms: (written, type[, language]). facts: (predicate, object[, kind[, cite]])."""
    ENTITIES.append(dict(entity_id=entity_id, kind=kind, iri=iri))
    mid = 'mng:' + entity_id.replace(':', '.') + meaning_suffix
    MEANINGS.append(dict(meaning_id=mid, entity_id=entity_id, domain_id=dom, definition=definition, cite=cite,
                         authority=authority))
    FORMS.append(dict(meaning_id=mid, written_form=label, language=lang, form_type='canonical', cite=cite))
    for f in forms:
        written, ftype = f[0], f[1]
        language = f[2] if len(f) > 2 else ('zxx' if re.fullmatch(r'[A-Za-z]+:[A-Za-z_][\w.-]*', written) else lang)
        FORMS.append(dict(meaning_id=mid, written_form=written, language=language, form_type=ftype, cite=cite))
    for f in facts:
        p, o = f[0], f[1]
        kind_ = f[2] if len(f) > 2 and f[2] else ('literal' if not re.fullmatch(r'[A-Za-z][\w-]*:[^\s]+', str(o)) else 'entity')
        F(entity_id, p, o, kind_, f[3] if len(f) > 3 else cite)
    return entity_id


def F(s, p, o, kind='entity', cite=None):
    FACTS.append(dict(triple=[s, p, str(o)], object_kind=kind, cite=cite))


def R(rule_id, cite, condition, action, body, head, negated=(), exceptions=(), stratum=1, priority=0, body_sql=None,
      head_predicate=None):
    rule = dict(rule_id=rule_id, version=1, kind='kb', stratum=stratum, priority=priority, condition=condition,
                action=action, cite=cite, exceptions=[dict(e) for e in exceptions])
    if body_sql:
        rule.update(body_sql=body_sql, head_predicate=head_predicate)
    else:
        rule.update(body=body, head=head, negated=list(negated))
    RULES.append(rule)


def slug(text):
    return re.sub(r'[^A-Za-z0-9_.-]+', '-', text).strip('-')[:60] or 'x'


def span_keys(sid, span):
    keys = []
    m = re.match(r'(\d+(\.\d+)*)\.?\s', span['locator'])
    if m:
        keys.append(f'{sid}:{m.group(1)}')
    if span['anchor']:
        keys.append(f'{sid}:{span["anchor"]}')
    keys.append(f'{sid}:{span["locator"]}')
    return keys
