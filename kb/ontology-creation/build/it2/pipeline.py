"""Rebuild the candidate database from the seed and records_it2.json, run recognition on every source, reason, check."""
import json, os, subprocess, sys
from common import *
from build import DOMAIN  # noqa  (re-running build is cheap and deterministic)
db = S / 'it2/candidate.sqlite3'
if db.exists():
    db.unlink()
reg = register()
def call(args, out=None):
    r = subprocess.run([sys.executable, '-B'] + [str(a) for a in args], cwd=REPO, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'{args}\n{r.stderr[-3000:]}')
    if out:
        Path(out).write_text(r.stdout)
    return r.stdout
call(['kb/knowledge.py', '--db', db, 'build', '--seed', REPO / 'kb/ontology-creation/seed.json'])
call(['kb/ontology.py', '--db', db, 'init'])
call(['kb/ontology.py', '--db', db, 'load-owl2rl'])
print(call(['kb/ontology.py', '--db', db, 'load', S / 'it2/records_it2.json']))
EXCLUDE = {'SNOMED CT', 'case report section', 'case report textual entity', 'patients section', 'patients textual entity',
           'genome announcement section', 'genome announcement textual entity',
           'International Nonproprietary Name', 'consent section', 'consent textual entity', 'obsolete_survival curve'}
CAND = r'(?:rdf|rdfs|owl|xsd|skos|skosxl|sh|prov|dcat|dcterms|ontolex|synsem|decomp|vartrans|lime):[A-Za-z_][A-Za-z0-9_-]*'
(S / 'it2/occ').mkdir(exist_ok=True)
total = 0
for sid in sorted(reg):
    args = source_args(sid, reg)
    terms = json.loads(call(['kb/passages.py', 'terms'] + args + ['--db', db]))
    terms = [t for t in terms if t['method'] == 'parser' and t['term'] not in EXCLUDE]
    tf = S / f'it2/occ/{sid}.terms.json'
    tf.write_text(json.dumps(terms))
    out = S / f'it2/occ/{sid}.json'
    call(['kb/passages.py', 'find'] + args + ['--db', db, '--map', S / f'it2/maps/{sid}.json', '--domain', DOMAIN[sid],
          '--first', '--candidates', CAND, '--terms', tf, '--as-of', AS_OF], out)
    n = len(json.loads(out.read_text())['occurrences'])
    total += n
    print(sid, n, flush=True)
print('occurrences', total)

occ = []
for sid in sorted(reg):
    occ += json.loads((S / f'it2/occ/{sid}.json').read_text())['occurrences']
(S / 'it2/occurrences_it2.json').write_text(json.dumps({'occurrences': occ}))
print(call(['kb/ontology.py', '--db', db, 'load', S / 'it2/occurrences_it2.json']))
# Manual resolution of occurrences whose form has several meanings (skill step 6): the meaning whose domain is the
# domain of the source, else the meaning whose domain is an ancestor of it.
con = connect(db)
parents = dict(con.execute('SELECT domain_id,parent_domain_id FROM domain'))
def chain(d):
    out = [d]
    while parents.get(out[-1]):
        out.append(parents[out[-1]])
    return out
resolved = []
rows = con.execute("""SELECT a.occurrence_id,a.passage_id,f.written_form,f.language,o.start_offset,o.end_offset,o.method
    FROM ambiguous_occurrence a JOIN entity_occurrence o USING(occurrence_id) JOIN lexical_form f ON f.form_id=o.form_id""").fetchall()
for oid, pid, form, lang, start, end, method in rows:
    sid = pid.split(':')[1]
    ms = con.execute("SELECT m.meaning_id,m.domain_id FROM meaning_form mf JOIN meaning m USING(meaning_id) JOIN lexical_form f USING(form_id) WHERE f.written_form=? AND f.language=?", (form, lang)).fetchall()
    pick = None
    for d in chain(DOMAIN[sid]):
        hits = [m for m, dom in ms if dom == d]
        if len(hits) == 1:
            pick = hits[0]
            break
    if pick:
        resolved.append(dict(occurrence_id=oid, passage_id=pid, written_form=form, language=lang, start_offset=start,
                             end_offset=end, method=method, meaning_id=pick))
con.close()
(S / 'it2/resolved_it2.json').write_text(json.dumps({'occurrences': resolved}))
print('resolved', len(resolved), 'of', len(rows))
print(call(['kb/ontology.py', '--db', db, 'load', S / 'it2/resolved_it2.json']))
print(call(['kb/ontology.py', '--db', db, '--as-of', AS_OF, 'reason']))
for c in ('closure', 'coverage', 'structure'):
    call(['kb/ontology.py', '--db', db, '--as-of', AS_OF, c], S / f'it2/{c}.json')
    d = json.loads((S / f'it2/{c}.json').read_text())
    print(c, {k: (v['count'] if isinstance(v, dict) else v) for k, v in d.items()})
