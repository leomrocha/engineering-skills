"""Extract top-level OWL resources of an RDF/XML file: type, label, named superclasses, domain, range, inverse.
Union domains or ranges give the members. Output JSON. No literal text except labels (terms)."""
import json, sys
import xml.etree.ElementTree as ET
RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
RDFS = '{http://www.w3.org/2000/01/rdf-schema#}'
OWL = '{http://www.w3.org/2002/07/owl#}'
OBO = 'http://purl.obolibrary.org/obo/'
root = ET.parse(sys.argv[1]).getroot()
out = []
def ref(el):
    r = el.get(RDF + 'resource')
    if r:
        return [r]
    members = []
    for d in el.iter(RDF + 'Description'):
        if d.get(RDF + 'about'):
            members.append(d.get(RDF + 'about'))
    for c in el.iter(OWL + 'Class'):
        if c.get(RDF + 'about'):
            members.append(c.get(RDF + 'about'))
    return ['union:' + '|'.join(members)] if members else []
for el in root:
    about = el.get(RDF + 'about')
    if not about:
        continue
    rec = dict(iri=about, type=el.tag.split('}')[1], labels=[], sub=[], domain=[], range=[], inverse=[], subprop=[],
               characteristics=[], deprecated=False, disjoint=[], altlabels=[])
    for ch in el:
        tag = ch.tag
        if tag == RDFS + 'label':
            rec['labels'].append([ch.text, ch.get('{http://www.w3.org/XML/1998/namespace}lang')])
        elif tag == RDFS + 'subClassOf' and ch.get(RDF + 'resource'):
            rec['sub'].append(ch.get(RDF + 'resource'))
        elif tag == RDFS + 'subPropertyOf' and ch.get(RDF + 'resource'):
            rec['subprop'].append(ch.get(RDF + 'resource'))
        elif tag == RDFS + 'domain':
            rec['domain'] += ref(ch)
        elif tag == RDFS + 'range':
            rec['range'] += ref(ch)
        elif tag == OWL + 'inverseOf' and ch.get(RDF + 'resource'):
            rec['inverse'].append(ch.get(RDF + 'resource'))
        elif tag == RDF + 'type' and ch.get(RDF + 'resource'):
            rec['characteristics'].append(ch.get(RDF + 'resource'))
        elif tag == OWL + 'disjointWith' and ch.get(RDF + 'resource'):
            rec['disjoint'].append(ch.get(RDF + 'resource'))
        elif tag.endswith('}altLabel') or tag.endswith('#hasExactSynonym') or tag.endswith('}IAO_0000118') or tag.endswith('}hasExactSynonym'):
            rec['altlabels'].append([ch.text, ch.get('{http://www.w3.org/XML/1998/namespace}lang')])
        elif tag == OWL + 'deprecated' and (ch.text or '').strip() == 'true':
            rec['deprecated'] = True
    out.append(rec)
json.dump(out, sys.stdout, indent=0)
