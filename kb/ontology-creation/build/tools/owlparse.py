import sys, json, xml.etree.ElementTree as ET
NS={'rdf':'http://www.w3.org/1999/02/22-rdf-syntax-ns#','rdfs':'http://www.w3.org/2000/01/rdf-schema#','owl':'http://www.w3.org/2002/07/owl#','obo':'http://purl.obolibrary.org/obo/','skos':'http://www.w3.org/2004/02/skos/core#'}
R='{%s}'%NS['rdf']
t=ET.parse(sys.argv[1]).getroot()
out=[]
for kind in ('Class','ObjectProperty','DatatypeProperty','AnnotationProperty','NamedIndividual'):
    for e in t.findall('owl:'+kind,NS):
        iri=e.get(R+'about')
        if not iri: continue
        labels=[(l.text,l.get('{http://www.w3.org/XML/1998/namespace}lang')) for l in e.findall('rdfs:label',NS)]
        sup=[s.get(R+'resource') for s in e.findall('rdfs:subClassOf',NS) if s.get(R+'resource')]
        sup+=[s.get(R+'resource') for s in e.findall('rdfs:subPropertyOf',NS) if s.get(R+'resource')]
        inv=[s.get(R+'resource') for s in e.findall('owl:inverseOf',NS) if s.get(R+'resource')]
        dom=[s.get(R+'resource') for s in e.findall('rdfs:domain',NS) if s.get(R+'resource')]
        rng=[s.get(R+'resource') for s in e.findall('rdfs:range',NS) if s.get(R+'resource')]
        types=[s.get(R+'resource') for s in e.findall('rdf:type',NS)]
        dep=[s.text for s in e.findall('owl:deprecated',NS)]
        out.append(dict(kind=kind,iri=iri,labels=labels,sup=sup,inv=inv,dom=dom,rng=rng,types=types,deprecated=dep))
print(json.dumps(out,ensure_ascii=False))
