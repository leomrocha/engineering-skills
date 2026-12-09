"""Build the staged seed, the ontology records and the candidate database of the ontology of ontology creation."""
import hashlib, json, os, re, sqlite3, subprocess, sys
from pathlib import Path

from common import (REPO, SOURCES, WORK_DIR, RETRIEVED, DOCS, ENTITIES, MEANINGS, FORMS, FACTS, RULES, PASSAGE_SUMMARY,
                    MANUAL_PASSAGES, DOMAINS, AS_OF, identity, cutter, slug, span_keys)
import docs  # noqa: F401
import data_methods  # noqa: F401
import data_upper  # noqa: F401
import data_standards  # noqa: F401
import data_terms  # noqa: F401

OUT = REPO / 'kb' / 'ontology-creation'
DB = OUT / 'ontology-creation.sqlite3'
sys.path.insert(0, str(REPO / 'kb'))
import owl2rl  # noqa: E402

NAMESPACES = {'oc': 'urn:engineering-skills:oc:', 'obo': 'http://purl.obolibrary.org/obo/'}
CANDIDATES = r'(?:rdf|rdfs|owl|skos|skosxl|ontolex|synsem|decomp|vartrans|lime|sh|prov|dcat|dcterms):[A-Za-z][A-Za-z0-9_]*'


def section_id(d):
    doc = identity('doc', d['issuer'], d['title'])
    ed = identity('ed', doc, d['revision'])
    return identity('sec', ed, 'whole document'), ed


def seed():
    evidence = []
    for sid, d in sorted(DOCS.items()):
        path = SOURCES / d['file']
        data = path.read_bytes()
        evidence.append(dict(
            id='OC-' + sid, issuer=d['issuer'], title=d['title'], revision=d['revision'], url=d['url'], type=d['kind'],
            locator='whole document', statement_kind='scope_description', claim=d['claim'],
            scope='ontology creation methods, languages and tools', status='active',
            limits='Own-word summary of the whole document. Passages of the ontology layer cite sections.',
            acquisition=f'Local copy retrieved {RETRIEVED} by the source preparation step, read in place. '
                        'SHA-256 and byte count checked locally; the copy is not redistributed.',
            receipt=dict(url=d['url'], sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                         content_type=d['content_type'], retrieved=RETRIEVED)))
    out = owl2rl.source_seed()
    out['evidence'] = evidence + out['evidence']
    return out


def passages():
    rows, keymap, spans_by_sid, used = [], {}, {}, set()
    for sid, d in sorted(DOCS.items()):
        sec, _ = section_id(d)
        path = SOURCES / d['file']
        if path.suffix in ('.html', '.md'):
            _, spans = cutter.spans(path)
            spans_by_sid[sid] = spans
            for s in spans:
                m = re.match(r'(\d+(\.\d+)*)\.?\s', s['locator'])
                base = m.group(1) if m else slug(s['anchor'] or s['locator'])
                pid = f'psg:{sid}:{base}'
                if pid in used:
                    pid = f'{pid}#{s["ordinal"]}'
                used.add(pid)
                keys = span_keys(sid, s)
                text = next((PASSAGE_SUMMARY[k] for k in keys if k in PASSAGE_SUMMARY), None)
                rows.append(dict(passage_id=pid, section_id=sec, ordinal=s['ordinal'], locator=s['locator'][:300],
                                 summary=text, span_sha256=s['span_sha256'], _sid=sid, _anchor=s['anchor'],
                                 _cutlocator=s['locator']))
                for k in keys:
                    keymap.setdefault(k, pid)
    for i, (key, locator) in enumerate(sorted(MANUAL_PASSAGES.items())):
        sid, part = key.split(':', 1)
        sec, _ = section_id(DOCS[sid])
        pid = f'psg:{sid}:{slug(part)}'
        if pid in used:
            pid += '#m'
        used.add(pid)
        rows.append(dict(passage_id=pid, section_id=sec, ordinal=100000 + i, locator=locator,
                         summary=PASSAGE_SUMMARY.get(key), span_sha256=None, _sid=sid))
        keymap[key] = pid
    return rows, keymap, spans_by_sid


def resolver(keymap, rows):
    missing = set()

    def cite(key):
        if key in keymap:
            return keymap[key]
        sid, part = key.split(':', 1)
        for r in rows:
            if r['_sid'] == sid and r.get('_cutlocator', '').startswith(part):
                keymap[key] = r['passage_id']
                return r['passage_id']
        missing.add(key)
        return None
    return cite, missing


def records(rows, keymap):
    cite, missing = resolver(keymap, rows)
    for key in PASSAGE_SUMMARY:
        cite(key)
    seen_entities, entities = set(), []
    for e in ENTITIES:
        if e['entity_id'] in seen_entities:
            raise ValueError('duplicate entity ' + e['entity_id'])
        seen_entities.add(e['entity_id'])
        entities.append({k: v for k, v in e.items() if v is not None})
    meanings = [dict(meaning_id=m['meaning_id'], entity_id=m['entity_id'], domain_id=m['domain_id'], definition=m['definition'],
                     authority=m['authority'], passage_id=cite(m['cite'])) for m in MEANINGS]
    forms, seen = [], set()
    for f in FORMS:
        k = (f['meaning_id'], f['written_form'], f['language'], f['form_type'])
        if k in seen:
            continue
        seen.add(k)
        forms.append(dict(meaning_id=f['meaning_id'], written_form=f['written_form'], language=f['language'],
                          form_type=f['form_type'], passage_id=cite(f['cite'])))
    facts, seen = [], {}
    for f in FACTS:
        k = (*f['triple'], f['object_kind'])
        if k in seen:
            continue
        seen[k] = 1
        facts.append(dict(triple=f['triple'], object_kind=f['object_kind'], passage_id=cite(f['cite'])))
    for e in entities:  # every entity of this ontology is declared in it
        if e['entity_id'].startswith('oc:') and e['kind'] in ('object_property', 'datatype_property', 'class'):
            k = (e['entity_id'], 'oc:declaredIn', 'oc:ThisOntology', 'entity')
            if k not in seen:
                seen[k] = 1
                facts.append(dict(triple=list(k[:3]), object_kind='entity',
                                  passage_id=next(m['passage_id'] for m in meanings if m['entity_id'] == e['entity_id'])))
        kind_type = {'class': 'owl:Class', 'object_property': 'owl:ObjectProperty', 'datatype_property': 'owl:DatatypeProperty',
                     'annotation_property': 'owl:AnnotationProperty', 'individual': 'owl:NamedIndividual'}.get(e['kind'])
        k = (e['entity_id'], 'rdf:type', kind_type, 'entity')
        if kind_type and k not in seen:
            seen[k] = 1
            facts.append(dict(triple=list(k[:3]), object_kind='entity',
                              passage_id=next(m['passage_id'] for m in meanings if m['entity_id'] == e['entity_id'])))
    rules = []
    for r in RULES:
        r = dict(r)
        r['passage_id'] = cite(r.pop('cite'))
        rules.append(r)
    watch = [dict(document_id=identity('doc', d['issuer'], d['title']), announcement_uri=d['watch_uri'], method=d['watch_method'],
                  last_checked=RETRIEVED, last_seen_edition_id=section_id(d)[1]) for _, d in sorted(DOCS.items())]
    if missing:
        raise ValueError('unresolved citations: ' + ', '.join(sorted(missing)))
    clean = [{k: v for k, v in r.items() if not k.startswith('_')} for r in rows]
    return dict(namespaces=NAMESPACES, domains=DOMAINS, passages=clean, entities=entities, meanings=meanings, forms=forms,
                facts=facts, rules=rules, edition_watch=watch)


def run(*args, stdin=None):
    out = subprocess.run([sys.executable, '-B', *args], cwd=REPO, capture_output=True, text=True, input=stdin)
    if out.returncode:
        raise SystemExit(f'{args}: {out.stderr}')
    return out.stdout


def main():
    OUT.mkdir(exist_ok=True)
    rows, keymap, spans_by_sid = passages()
    rec = records(rows, keymap)
    (OUT / 'seed.json').write_text(json.dumps(seed(), indent=1, ensure_ascii=False, sort_keys=True) + '\n')
    (OUT / 'records.json').write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + '\n')
    if DB.exists():
        DB.unlink()
    print(run('kb/knowledge.py', '--db', str(DB), 'build', '--seed', str(OUT / 'seed.json')))
    print(run('kb/ontology.py', '--db', str(DB), 'init')[:400])
    print(run('kb/ontology.py', '--db', str(DB), 'load-owl2rl'))
    print(run('kb/ontology.py', '--db', str(DB), 'load', str(OUT / 'records.json')))
    # named entity recognition over the cut sources
    tmp = WORK_DIR / 'ner'
    tmp.mkdir(exist_ok=True)
    allocc = []
    for sid, d in sorted(DOCS.items()):
        if sid not in spans_by_sid:
            continue
        mapping = {}
        for r in rows:
            if r['_sid'] == sid and 'span_sha256' in r and r['span_sha256']:
                if r.get('_anchor'):
                    mapping.setdefault(r['_anchor'], r['passage_id'])
                mapping.setdefault(r['_cutlocator'], r['passage_id'])
        (tmp / f'{sid}.map.json').write_text(json.dumps(mapping))
        occ = json.loads(run('kb/passages.py', 'find', str(SOURCES / d['file']), '--db', str(DB), '--map', str(tmp / f'{sid}.map.json'),
                             '--domain', d['domain'], '--first', '--candidates', CANDIDATES, '--as-of', AS_OF))
        allocc += occ['occurrences']
    (OUT / 'occurrences.json').write_text(json.dumps(dict(occurrences=allocc), ensure_ascii=False, sort_keys=True) + '\n')
    print(run('kb/ontology.py', '--db', str(DB), 'load', str(OUT / 'occurrences.json')))
    print(run('kb/ontology.py', '--db', str(DB), 'reason', '--as-of', AS_OF))
    closure = json.loads(run('kb/ontology.py', '--db', str(DB), '--as-of', AS_OF, 'closure'))
    print(json.dumps({k: (v['count'] if isinstance(v, dict) else v) for k, v in closure.items()}))
    db = sqlite3.connect(DB)
    db.execute('VACUUM')
    db.close()


if __name__ == '__main__':
    main()
