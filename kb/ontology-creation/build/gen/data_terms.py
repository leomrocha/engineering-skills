"""Pointer entries for vocabulary terms that the sources name but that data_standards gives no own-word definition.

terms_auto.json lists each term with the source section where it first occurs (from the unresolved occurrences of
an earlier build). Each entry records the term, its kind and its source section. It holds no own-word definition.
"""
import json
from pathlib import Path
from common import E, FORMS
from data_standards import SPEC

T = 'rdf:type'
VOCAB = {'prov': 'PROV-O', 'sh': 'SHACL', 'lime': 'OntoLex-Lemon lime module', 'synsem': 'OntoLex-Lemon synsem module',
         'decomp': 'OntoLex-Lemon decomp module', 'vartrans': 'OntoLex-Lemon vartrans module',
         'dcterms': 'DCMI Metadata Terms', 'rdf': 'RDF', 'skosxl': 'SKOS-XL'}
HOME = {'prov': 'S021', 'sh': 'S016', 'lime': 'S015', 'synsem': 'S015', 'decomp': 'S015', 'vartrans': 'S015',
        'dcterms': 'S023', 'rdf': 'S001', 'skosxl': 'S013'}
SYNTAX = {'rdf:about', 'rdf:ID', 'rdf:parseType', 'rdf:resource', 'rdf:datatype', 'rdf:nodeID', 'rdf:Description', 'rdf:RDF',
          'rdf:li'}
# Misspelled or truncated forms in the sources: form -> meaning of the intended term.
MISSPELLING = {'prov:use': 'mng:oc.prov-used', 'rdf:AsymmetricProperty': 'mng:oc.owl-AsymmetricProperty',
               'rdf:Lists': 'mng:oc.rdf-List', 'rdf:ObjectProperty': 'mng:oc.owl-ObjectProperty',
               'rdf:PLAINLITERAL': 'mng:oc.rdf-PlainLiteral', 'skosxl:hiddelLabel': 'mng:oc.skosxl-hiddenLabel',
               'skosxl:pref': 'mng:oc.skosxl-prefLabel'}
# Earlier names of terms, kept by the sources in change logs.
FORMER = {'rdf:text': 'rdf:PlainLiteral'}

auto = json.loads((Path(__file__).parent / 'terms_auto.json').read_text())
known = {}
for item in auto:
    term, sid, locator = item['term'], item['sid'], item['locator']
    if term in MISSPELLING:
        continue
    prefix, local = term.split(':')
    cite = f'{sid}:{locator}'
    if term in SYNTAX:
        cls, what = 'oc:LanguageFeature', 'a syntax element or attribute of the RDF/XML serialization'
    elif term in FORMER:
        cls, what = 'oc:ClassTerm', f'a former name of {FORMER[term]}'
    elif local[:1].isupper():
        cls, what = 'oc:ClassTerm', f'a class term of the {VOCAB[prefix]} vocabulary'
    else:
        cls, what = 'oc:PropertyTerm', f'a property term of the {VOCAB[prefix]} vocabulary'
    facts = [(T, cls), ('oc:prefixedName', term, 'literal')]
    if item['home'] or sid == HOME[prefix]:
        facts.append(('oc:definedBy', 'oc:spec-' + sid))
    dom = SPEC[sid][2] if sid in SPEC else 'rdf'
    E(f'oc:{prefix}-{local}', 'individual', dom, term,
      f'{term} is {what}. This pointer entry gives the source section only. It has no own-word definition yet.',
      cite, facts=facts, lang='zxx')
    known[term] = item

for item in auto:
    if item['term'] in MISSPELLING:
        FORMS.append(dict(meaning_id=MISSPELLING[item['term']], written_form=item['term'], language='zxx',
                          form_type='misspelling', cite=f"{item['sid']}:{item['locator']}"))

E('oc:QueryEvaluation', 'individual', 'sparql', 'query evaluation',
  'Query evaluation computes the solutions of a SPARQL algebra expression over an RDF dataset.', 'S018:18',
  forms=[('evaluation', 'synonym')], facts=[(T, 'oc:LanguageFeature'), ('oc:definedBy', 'oc:spec-S018')])

FORMS.append(dict(meaning_id='mng:oc.rdfs-Class', written_form='classes', language='en', form_type='inflection', cite='S005:2.2'))
FORMS.append(dict(meaning_id='mng:oc.prov-Role', written_form='role', language='en', form_type='synonym',
                  cite=f"{known['prov:Role']['sid']}:{known['prov:Role']['locator']}"))
