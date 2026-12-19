"""OWL 2 RL/RDF rules as SQL rules of the forward-chaining engine (reasoning.py).

Source: OWL 2 Web Ontology Language Profiles (Second Edition), W3C Recommendation 2012-12-11,
https://www.w3.org/TR/owl2-profiles/, section 4.3, tables 4 to 9. The rule names are the names of the
source tables. Conditions and actions are structured fields taken from the source tables. A rule that the source marks as an
inconsistency produces the fact (x, kb:violates, rule ID) in place of 'false'.

Not implemented: eq-ref (one sameAs fact per term; the store compares terms by identity), cls-thing,
cls-nothing1 and prp-ap (axiomatic triples without premises), dt-type1, dt-type2, dt-eq, dt-diff and dt-not-type
(they need the value spaces of the datatypes). See kb/ONTOLOGY.md.
"""
from reasoning import VIOLATION

TITLE = 'OWL 2 Web Ontology Language Profiles (Second Edition)'
URI = 'https://www.w3.org/TR/owl2-profiles/'
EDITION = 'W3C Recommendation 2012-12-11'
TABLES = {4: 'equality', 5: 'axioms about properties', 6: 'classes', 7: 'class axioms', 8: 'datatypes', 9: 'schema vocabulary'}
T = 'rdf:type'


def violation(name, subject='?x'):
    return [subject, VIOLATION, 'owl2rl:' + name, 'literal']


def transitive_sql(predicate=None):
    """Compose two active edges. The engine's rounds compute the full closure.

    Every premise comes from an active row before this rule's batch. For a
    declared transitive property the declaration is also a premise.
    """
    if predicate is None:
        declared = ("SELECT subject AS p,fact_id AS decl FROM active_fact WHERE predicate='rdf:type' "
                    "AND object='owl:TransitiveProperty' AND object_kind='entity' "
                    "AND datatype IS NULL AND language IS NULL")
        lead = 'decl,'
    else:
        declared = "SELECT '" + predicate.replace("'", "''") + "' AS p,NULL AS decl"
        lead = ''
    return f"""WITH tp(p,decl) AS ({declared}),
edge(s,p,o,id) AS (SELECT subject,predicate,object,fact_id FROM active_fact
  WHERE object_kind='entity' AND datatype IS NULL AND language IS NULL),
witness(s,p,o,decl,left_id,right_id,n) AS (
  SELECT l.s,l.p,r.o,tp.decl,l.id,r.id,
    row_number() OVER (PARTITION BY l.s,l.p,r.o ORDER BY l.o,l.id,r.id,tp.decl)
  FROM tp JOIN edge l ON l.p=tp.p JOIN edge r ON r.s=l.o AND r.p=l.p)
SELECT s,p,o,'entity',json_array({lead}left_id,right_id) FROM witness WHERE n=1 ORDER BY s,p,o"""

def _members(list_predicate):
    """CTE: members of the RDF lists that are values of list_predicate, with the list facts walked."""
    return f"""WITH RECURSIVE walk(c,owner,node,chain) AS (
  SELECT o.subject,o.fact_id,o.object,json_array(o.fact_id) FROM active_fact o WHERE o.predicate='{list_predicate}' AND o.object_kind='entity'
  UNION
  SELECT w.c,w.owner,r.object,json_insert(w.chain,'$[#]',r.fact_id) FROM walk w JOIN active_fact r
    ON r.subject=w.node AND r.predicate='rdf:rest' AND r.object_kind='entity'
  WHERE r.object<>'rdf:nil' AND json_array_length(w.chain)<1000),
member(c,owner,ci,chain) AS (SELECT w.c,w.owner,f.object,json_insert(w.chain,'$[#]',f.fact_id) FROM walk w JOIN active_fact f
  ON f.subject=w.node AND f.predicate='rdf:first' AND f.object_kind='entity')
"""


def merge(*arrays):
    """SQL expression: one JSON array with the distinct elements of the given JSON array expressions."""
    parts = ' UNION '.join(f'SELECT value FROM json_each({a})' for a in arrays)
    return f'(SELECT json_group_array(value) FROM ({parts}))'


ALL_CHAINS = "(SELECT json_group_array(value) FROM (SELECT DISTINCT j.value FROM member mm, json_each(mm.chain) j WHERE mm.owner={owner}))"


def pair_sql(list_predicate, declared_type, join, head):
    """Two different members ci and cj of a list of a declared type, joined by the facts of join.

    join: SQL that joins f1 and f2 to the members m1 and m2. head: SQL of the subject column.
    The premises are the type fact, the list facts of both members, f1 and f2.
    """
    return _members(list_predicate) + f""", hit(z,prem) AS (SELECT {head},{merge('json_array(a.fact_id)', 'm1.chain', 'm2.chain', 'json_array(f1.fact_id)', 'json_array(f2.fact_id)')}
  FROM member m1 JOIN member m2 ON m1.owner=m2.owner AND m1.ci<>m2.ci
  JOIN active_fact a ON a.subject=m1.c AND a.predicate='rdf:type' AND a.object='{declared_type}' AND a.object_kind='entity'
  {join})
SELECT z,'{VIOLATION}',{{name}},'literal',min(prem) FROM hit GROUP BY z"""


def list_sql(name):
    if name == 'scm-int':
        return _members('owl:intersectionOf') + "SELECT c,'rdfs:subClassOf',ci,'entity',min(chain) FROM member GROUP BY c,ci"
    if name == 'scm-uni':
        return _members('owl:unionOf') + "SELECT ci,'rdfs:subClassOf',c,'entity',min(chain) FROM member GROUP BY c,ci"
    if name == 'cls-int2':
        return _members('owl:intersectionOf') + """SELECT t.subject,'rdf:type',m.ci,'entity',min(json_insert(m.chain,'$[#]',t.fact_id))
FROM member m JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.c AND t.object_kind='entity' GROUP BY t.subject,m.ci"""
    if name == 'cls-uni':
        return _members('owl:unionOf') + """SELECT t.subject,'rdf:type',m.c,'entity',min(json_insert(m.chain,'$[#]',t.fact_id))
FROM member m JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.ci AND t.object_kind='entity' GROUP BY t.subject,m.c"""
    if name == 'cls-int1':
        return _members('owl:intersectionOf') + """, typed(x,c,owner,ci,fid) AS (SELECT DISTINCT t.subject,m.c,m.owner,m.ci,t.fact_id FROM member m
  JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.ci AND t.object_kind='entity'),
hit(x,c,owner) AS (SELECT x,c,owner FROM typed y GROUP BY x,c,owner
  HAVING count(DISTINCT ci)=(SELECT count(DISTINCT ci) FROM member m2 WHERE m2.owner=y.owner))
SELECT h.x,'rdf:type',h.c,'entity',(SELECT json_group_array(value) FROM (
  SELECT DISTINCT j.value FROM member mm, json_each(mm.chain) j WHERE mm.owner=h.owner
  UNION SELECT y.fid FROM typed y WHERE y.x=h.x AND y.owner=h.owner)) FROM hit h"""
    if name == 'cls-oo':
        return _members('owl:oneOf') + "SELECT ci,'rdf:type',c,'entity',min(chain) FROM member GROUP BY c,ci"
    if name == 'cax-adc':
        return pair_sql('owl:members', 'owl:AllDisjointClasses', """JOIN active_fact f1 ON f1.predicate='rdf:type' AND f1.object=m1.ci AND f1.object_kind='entity'
  JOIN active_fact f2 ON f2.predicate='rdf:type' AND f2.object=m2.ci AND f2.subject=f1.subject AND f2.object_kind='entity'""",
                        'f1.subject').replace('{name}', "'owl2rl:cax-adc'")
    if name == 'prp-adp':
        return pair_sql('owl:members', 'owl:AllDisjointProperties', """JOIN active_fact f1 ON f1.predicate=m1.ci
  JOIN active_fact f2 ON f2.predicate=m2.ci AND f2.subject=f1.subject AND f2.object=f1.object AND f2.object_kind=f1.object_kind""",
                        'f1.subject').replace('{name}', "'owl2rl:prp-adp'")
    if name in ('eq-diff2', 'eq-diff3'):
        members = 'owl:members' if name == 'eq-diff2' else 'owl:distinctMembers'
        return pair_sql(members, 'owl:AllDifferent', """JOIN active_fact f1 ON f1.subject=m1.ci AND f1.predicate='owl:sameAs' AND f1.object=m2.ci AND f1.object_kind='entity'
  JOIN active_fact f2 ON f2.fact_id=f1.fact_id""", 'm1.c').replace('{name}', f"'owl2rl:{name}'")
    if name == 'prp-spo2':
        return _members('owl:propertyChainAxiom') + """, n(owner,c,len) AS (SELECT owner,c,count(*) FROM member GROUP BY owner),
path(owner,start,node,k,prem) AS (
  SELECT m.owner,f.subject,f.object,0,json_array(f.fact_id) FROM member m
    JOIN active_fact f ON f.predicate=m.ci AND f.object_kind='entity' WHERE json_array_length(m.chain)=2
  UNION
  SELECT p.owner,p.start,f.object,p.k+1,json_insert(p.prem,'$[#]',f.fact_id) FROM path p
    JOIN member m ON m.owner=p.owner AND json_array_length(m.chain)=p.k+3
    JOIN active_fact f ON f.subject=p.node AND f.predicate=m.ci AND f.object_kind='entity')
SELECT p.start,n.c,p.node,'entity',min((SELECT json_group_array(value) FROM (
  SELECT DISTINCT j.value FROM member mm, json_each(mm.chain) j WHERE mm.owner=p.owner
  UNION ALL SELECT value FROM json_each(p.prem))))
FROM path p JOIN n ON n.owner=p.owner AND p.k=n.len-1 GROUP BY p.start,n.c,p.node"""
    if name == 'prp-key':
        return _members('owl:hasKey') + """, n(owner,len) AS (SELECT owner,count(DISTINCT ci) FROM member GROUP BY owner),
pair(owner,c,x,y,ci,f1,f2) AS (SELECT m.owner,m.c,f1.subject,f2.subject,m.ci,min(f1.fact_id),min(f2.fact_id) FROM member m
  JOIN active_fact f1 ON f1.predicate=m.ci
  JOIN active_fact f2 ON f2.predicate=m.ci AND f2.object=f1.object AND f2.object_kind=f1.object_kind AND f2.subject<>f1.subject
  GROUP BY m.owner,m.c,f1.subject,f2.subject,m.ci),
hit(owner,c,x,y) AS (SELECT owner,c,x,y FROM pair p GROUP BY owner,c,x,y
  HAVING count(DISTINCT ci)=(SELECT len FROM n WHERE n.owner=p.owner))
SELECT h.x,'owl:sameAs',h.y,'entity',(SELECT json_group_array(value) FROM (
  SELECT DISTINCT j.value FROM member mm, json_each(mm.chain) j WHERE mm.owner=h.owner
  UNION SELECT tx.fact_id UNION SELECT ty.fact_id
  UNION SELECT f1 FROM pair q WHERE q.owner=h.owner AND q.x=h.x AND q.y=h.y
  UNION SELECT f2 FROM pair q WHERE q.owner=h.owner AND q.x=h.x AND q.y=h.y))
FROM hit h JOIN active_fact tx ON tx.subject=h.x AND tx.predicate='rdf:type' AND tx.object=h.c AND tx.object_kind='entity'
  JOIN active_fact ty ON ty.subject=h.y AND ty.predicate='rdf:type' AND ty.object=h.c AND ty.object_kind='entity'
GROUP BY h.x,h.y"""
    raise KeyError(name)


def P(name, table, condition, action, body, head, filters=()):
    return dict(name=name, table=table, condition=condition, action=action, body=body, head=head, filters=list(filters))


def S(name, table, condition, action, sql, head_predicate):
    return dict(name=name, table=table, condition=condition, action=action, body_sql=sql, head_predicate=head_predicate)


RULES = [
    P('eq-sym', 4, 'x is the same individual as y.', 'y is the same individual as x.',
      [['?x', 'owl:sameAs', '?y']], ['?y', 'owl:sameAs', '?x']),
    P('eq-trans', 4, 'x is the same as y, and y is the same as z.', 'x is the same as z.',
      [['?x', 'owl:sameAs', '?y'], ['?y', 'owl:sameAs', '?z']], ['?x', 'owl:sameAs', '?z']),
    P('eq-rep-s', 4, 's is the same as s2, and s has value o for property p.', 's2 has value o for property p.',
      [['?s', 'owl:sameAs', '?s2'], ['?s', '?p', '?o']], ['?s2', '?p', '?o']),
    P('eq-rep-p', 4, 'p is the same as p2, and s has value o for property p.', 's has value o for property p2.',
      [['?p', 'owl:sameAs', '?p2'], ['?s', '?p', '?o']], ['?s', '?p2', '?o']),
    P('eq-rep-o', 4, 'o is the same as o2, and s has value o for property p.', 's has value o2 for property p.',
      [['?o', 'owl:sameAs', '?o2'], ['?s', '?p', '?o']], ['?s', '?p', '?o2']),
    P('eq-diff1', 4, 'x is stated to be the same as y and also different from y.', 'Record an inconsistency on x.',
      [['?x', 'owl:sameAs', '?y'], ['?x', 'owl:differentFrom', '?y']], violation('eq-diff1')),
    S('eq-diff2', 4, 'x declares a group of different individuals (members), and two members are the same.',
      'Record an inconsistency on x.', list_sql('eq-diff2'), VIOLATION),
    S('eq-diff3', 4, 'x declares a group of different individuals (distinct members), and two members are the same.',
      'Record an inconsistency on x.', list_sql('eq-diff3'), VIOLATION),
    P('prp-dom', 5, 'Property p has domain c, and x has a value for p.', 'x is an instance of c.',
      [['?p', 'rdfs:domain', '?c'], ['?x', '?p', '?y']], ['?x', T, '?c']),
    P('prp-rng', 5, 'Property p has range c, and an entity y is a value of p.', 'y is an instance of c.',
      [['?p', 'rdfs:range', '?c'], ['?x', '?p', '?y']], ['?y', T, '?c']),
    P('prp-fp', 5, 'p is functional, and x has two different values y1 and y2 for p.', 'y1 is the same as y2.',
      [['?p', T, 'owl:FunctionalProperty'], ['?x', '?p', '?y1'], ['?x', '?p', '?y2']], ['?y1', 'owl:sameAs', '?y2'],
      [['?y1', '<>', '?y2']]),
    P('prp-ifp', 5, 'p is inverse functional, and two different subjects x1 and x2 have the same value y for p.',
      'x1 is the same as x2.',
      [['?p', T, 'owl:InverseFunctionalProperty'], ['?x1', '?p', '?y'], ['?x2', '?p', '?y']], ['?x1', 'owl:sameAs', '?x2'],
      [['?x1', '<>', '?x2']]),
    P('prp-irp', 5, 'p is irreflexive, and x relates to itself through p.', 'Record an inconsistency on x.',
      [['?p', T, 'owl:IrreflexiveProperty'], ['?x', '?p', '?x']], violation('prp-irp')),
    P('prp-symp', 5, 'p is symmetric, and x relates to y through p.', 'y relates to x through p.',
      [['?p', T, 'owl:SymmetricProperty'], ['?x', '?p', '?y']], ['?y', '?p', '?x']),
    P('prp-asyp', 5, 'p is asymmetric, x relates to y, and y relates to x through p.', 'Record an inconsistency on x.',
      [['?p', T, 'owl:AsymmetricProperty'], ['?x', '?p', '?y'], ['?y', '?p', '?x']], violation('prp-asyp')),
    S('prp-adp', 5, 'x declares a group of pairwise disjoint properties, and u relates to v through two of them.',
      'Record an inconsistency on u.', list_sql('prp-adp'), VIOLATION),
    S('prp-spo2', 5, 'p is the property chain p1 ... pn, and u0 reaches un through p1 to pn in order.',
      'u0 relates to un through p.', list_sql('prp-spo2'), None),
    S('prp-key', 5, 'Class c has the key properties p1 ... pn, x and y are instances of c, and they have the same value '
      'for each key property.', 'x is the same as y.', list_sql('prp-key'), 'owl:sameAs'),
    S('prp-trp', 5, 'p is transitive, x relates to y, and y relates to z through p.', 'x relates to z through p.',
      transitive_sql(), None),
    P('prp-spo1', 5, 'p1 is a sub-property of p2, and x relates to y through p1.', 'x relates to y through p2.',
      [['?p1', 'rdfs:subPropertyOf', '?p2'], ['?x', '?p1', '?y']], ['?x', '?p2', '?y']),
    P('prp-eqp1', 5, 'p1 is equivalent to p2, and x relates to y through p1.', 'x relates to y through p2.',
      [['?p1', 'owl:equivalentProperty', '?p2'], ['?x', '?p1', '?y']], ['?x', '?p2', '?y']),
    P('prp-eqp2', 5, 'p1 is equivalent to p2, and x relates to y through p2.', 'x relates to y through p1.',
      [['?p1', 'owl:equivalentProperty', '?p2'], ['?x', '?p2', '?y']], ['?x', '?p1', '?y']),
    P('prp-pdw', 5, 'p1 and p2 are disjoint properties, and x relates to y through both.', 'Record an inconsistency on x.',
      [['?p1', 'owl:propertyDisjointWith', '?p2'], ['?x', '?p1', '?y'], ['?x', '?p2', '?y']], violation('prp-pdw')),
    P('prp-inv1', 5, 'p1 is the inverse of p2, and x relates to y through p1.', 'y relates to x through p2.',
      [['?p1', 'owl:inverseOf', '?p2'], ['?x', '?p1', '?y']], ['?y', '?p2', '?x']),
    P('prp-inv2', 5, 'p1 is the inverse of p2, and x relates to y through p2.', 'y relates to x through p1.',
      [['?p1', 'owl:inverseOf', '?p2'], ['?x', '?p2', '?y']], ['?y', '?p1', '?x']),
    P('prp-npa1', 5, 'A negative property assertion states that i1 does not relate to i2 through p, and i1 relates to i2 through p.',
      'Record an inconsistency on the assertion.',
      [['?x', 'owl:sourceIndividual', '?i1'], ['?x', 'owl:assertionProperty', '?p'], ['?x', 'owl:targetIndividual', '?i2'],
       ['?i1', '?p', '?i2']], violation('prp-npa1')),
    P('prp-npa2', 5, 'A negative property assertion states that i does not have the literal value lt for p, and i has '
      'value lt for p.', 'Record an inconsistency on the assertion.',
      [['?x', 'owl:sourceIndividual', '?i'], ['?x', 'owl:assertionProperty', '?p'], ['?x', 'owl:targetValue', '?lt', 'literal'],
       ['?i', '?p', '?lt']], violation('prp-npa2')),
    P('cls-nothing2', 6, 'x is an instance of the empty class.', 'Record an inconsistency on x.',
      [['?x', T, 'owl:Nothing']], violation('cls-nothing2')),
    S('cls-int1', 6, 'x is an instance of every member class of the intersection that defines c.', 'x is an instance of c.',
      list_sql('cls-int1'), T),
    S('cls-int2', 6, 'c is the intersection of a list of classes, and x is an instance of c.',
      'x is an instance of each class of the list.', list_sql('cls-int2'), T),
    S('cls-uni', 6, 'c is the union of a list of classes, and x is an instance of one class of the list.',
      'x is an instance of c.', list_sql('cls-uni'), T),
    P('cls-com', 6, 'c1 is the complement of c2, and x is an instance of both.', 'Record an inconsistency on x.',
      [['?c1', 'owl:complementOf', '?c2'], ['?x', T, '?c1'], ['?x', T, '?c2']], violation('cls-com')),
    P('cls-svf1', 6, 'Restriction x requires some value of class y for property p, and u relates through p to an instance v of y.',
      'u is an instance of x.',
      [['?x', 'owl:someValuesFrom', '?y'], ['?x', 'owl:onProperty', '?p'], ['?u', '?p', '?v'], ['?v', T, '?y']], ['?u', T, '?x']),
    P('cls-svf2', 6, 'Restriction x requires some value of any kind for property p, and u has a value for p.',
      'u is an instance of x.',
      [['?x', 'owl:someValuesFrom', 'owl:Thing'], ['?x', 'owl:onProperty', '?p'], ['?u', '?p', '?v']], ['?u', T, '?x']),
    P('cls-avf', 6, 'Restriction x requires all values of property p to be of class y, u is an instance of x, and v is a value of p for u.',
      'v is an instance of y.',
      [['?x', 'owl:allValuesFrom', '?y'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x'], ['?u', '?p', '?v']], ['?v', T, '?y']),
    P('cls-hv1', 6, 'Restriction x requires value y for property p, and u is an instance of x.', 'u has value y for p.',
      [['?x', 'owl:hasValue', '?y'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x']], ['?u', '?p', '?y']),
    P('cls-hv2', 6, 'Restriction x requires value y for property p, and u has value y for p.', 'u is an instance of x.',
      [['?x', 'owl:hasValue', '?y'], ['?x', 'owl:onProperty', '?p'], ['?u', '?p', '?y']], ['?u', T, '?x']),
    P('cls-maxc1', 6, 'Restriction x allows no value for property p, u is an instance of x, and u has a value for p.',
      'Record an inconsistency on u.',
      [['?x', 'owl:maxCardinality', '0', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x'], ['?u', '?p', '?y']],
      violation('cls-maxc1', '?u')),
    P('cls-maxc2', 6, 'Restriction x allows at most one value for property p, u is an instance of x, and u has values y1 and y2 for p.',
      'y1 is the same as y2.',
      [['?x', 'owl:maxCardinality', '1', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x'], ['?u', '?p', '?y1'],
       ['?u', '?p', '?y2']], ['?y1', 'owl:sameAs', '?y2'], [['?y1', '<>', '?y2']]),
    P('cls-maxqc1', 6, 'Restriction x allows no value of class c for property p, u is an instance of x, and u has a value '
      'y of class c for p.', 'Record an inconsistency on u.',
      [['?x', 'owl:maxQualifiedCardinality', '0', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?x', 'owl:onClass', '?c'],
       ['?u', T, '?x'], ['?u', '?p', '?y'], ['?y', T, '?c']], violation('cls-maxqc1', '?u')),
    P('cls-maxqc2', 6, 'Restriction x allows no value of any class for property p, u is an instance of x, and u has a '
      'value for p.', 'Record an inconsistency on u.',
      [['?x', 'owl:maxQualifiedCardinality', '0', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?x', 'owl:onClass', 'owl:Thing'],
       ['?u', T, '?x'], ['?u', '?p', '?y']], violation('cls-maxqc2', '?u')),
    P('cls-maxqc3', 6, 'Restriction x allows at most one value of class c for property p, u is an instance of x, and u has '
      'values y1 and y2 of class c for p.', 'y1 is the same as y2.',
      [['?x', 'owl:maxQualifiedCardinality', '1', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?x', 'owl:onClass', '?c'],
       ['?u', T, '?x'], ['?u', '?p', '?y1'], ['?y1', T, '?c'], ['?u', '?p', '?y2'], ['?y2', T, '?c']],
      ['?y1', 'owl:sameAs', '?y2'], [['?y1', '<>', '?y2']]),
    P('cls-maxqc4', 6, 'Restriction x allows at most one value of any class for property p, u is an instance of x, and u '
      'has values y1 and y2 for p.', 'y1 is the same as y2.',
      [['?x', 'owl:maxQualifiedCardinality', '1', 'literal', 'xsd:nonNegativeInteger'], ['?x', 'owl:onProperty', '?p'], ['?x', 'owl:onClass', 'owl:Thing'],
       ['?u', T, '?x'], ['?u', '?p', '?y1'], ['?u', '?p', '?y2']], ['?y1', 'owl:sameAs', '?y2'], [['?y1', '<>', '?y2']]),
    S('cls-oo', 6, 'c is the enumeration of a list of individuals.', 'Each individual of the list is an instance of c.',
      list_sql('cls-oo'), T),
    P('cax-sco', 7, 'c1 is a subclass of c2, and x is an instance of c1.', 'x is an instance of c2.',
      [['?c1', 'rdfs:subClassOf', '?c2'], ['?x', T, '?c1']], ['?x', T, '?c2']),
    P('cax-eqc1', 7, 'c1 is equivalent to c2, and x is an instance of c1.', 'x is an instance of c2.',
      [['?c1', 'owl:equivalentClass', '?c2'], ['?x', T, '?c1']], ['?x', T, '?c2']),
    P('cax-eqc2', 7, 'c1 is equivalent to c2, and x is an instance of c2.', 'x is an instance of c1.',
      [['?c1', 'owl:equivalentClass', '?c2'], ['?x', T, '?c2']], ['?x', T, '?c1']),
    P('cax-dw', 7, 'c1 and c2 are disjoint, and x is an instance of both.', 'Record an inconsistency on x.',
      [['?c1', 'owl:disjointWith', '?c2'], ['?x', T, '?c1'], ['?x', T, '?c2']], violation('cax-dw')),
    S('cax-adc', 7, 'x declares a group of pairwise disjoint classes, and z is an instance of two of them.',
      'Record an inconsistency on z.', list_sql('cax-adc'), VIOLATION),
    P('scm-cls', 9, 'c is a class.', 'c is a subclass of itself.', [['?c', T, 'owl:Class']], ['?c', 'rdfs:subClassOf', '?c']),
    P('scm-cls-equivalent', 9, 'c is a class.', 'c is equivalent to itself.', [['?c', T, 'owl:Class']],
      ['?c', 'owl:equivalentClass', '?c']),
    P('scm-cls-thing', 9, 'c is a class.', 'c is a subclass of the universal class.', [['?c', T, 'owl:Class']],
      ['?c', 'rdfs:subClassOf', 'owl:Thing']),
    P('scm-cls-nothing', 9, 'c is a class.', 'The empty class is a subclass of c.', [['?c', T, 'owl:Class']],
      ['owl:Nothing', 'rdfs:subClassOf', '?c']),
    P('scm-op', 9, 'p is an object property.', 'p is a sub-property of itself.', [['?p', T, 'owl:ObjectProperty']],
      ['?p', 'rdfs:subPropertyOf', '?p']),
    P('scm-op-equivalent', 9, 'p is an object property.', 'p is equivalent to itself.', [['?p', T, 'owl:ObjectProperty']],
      ['?p', 'owl:equivalentProperty', '?p']),
    P('scm-dp', 9, 'p is a datatype property.', 'p is a sub-property of itself.', [['?p', T, 'owl:DatatypeProperty']],
      ['?p', 'rdfs:subPropertyOf', '?p']),
    P('scm-dp-equivalent', 9, 'p is a datatype property.', 'p is equivalent to itself.', [['?p', T, 'owl:DatatypeProperty']],
      ['?p', 'owl:equivalentProperty', '?p']),
    S('scm-sco', 9, 'c1 is a subclass of c2, and c2 is a subclass of c3.', 'c1 is a subclass of c3.',
      transitive_sql('rdfs:subClassOf'), 'rdfs:subClassOf'),
    P('scm-eqc1', 9, 'c1 is equivalent to c2.', 'c1 is a subclass of c2.',
      [['?c1', 'owl:equivalentClass', '?c2']], ['?c1', 'rdfs:subClassOf', '?c2']),
    P('scm-eqc1-inverse', 9, 'c1 is equivalent to c2.', 'c2 is a subclass of c1.',
      [['?c1', 'owl:equivalentClass', '?c2']], ['?c2', 'rdfs:subClassOf', '?c1']),
    P('scm-eqc2', 9, 'c1 is a subclass of c2, and c2 is a subclass of c1.', 'c1 is equivalent to c2.',
      [['?c1', 'rdfs:subClassOf', '?c2'], ['?c2', 'rdfs:subClassOf', '?c1']], ['?c1', 'owl:equivalentClass', '?c2']),
    S('scm-spo', 9, 'p1 is a sub-property of p2, and p2 is a sub-property of p3.', 'p1 is a sub-property of p3.',
      transitive_sql('rdfs:subPropertyOf'), 'rdfs:subPropertyOf'),
    P('scm-eqp1', 9, 'p1 is equivalent to p2.', 'p1 is a sub-property of p2.',
      [['?p1', 'owl:equivalentProperty', '?p2']], ['?p1', 'rdfs:subPropertyOf', '?p2']),
    P('scm-eqp1-inverse', 9, 'p1 is equivalent to p2.', 'p2 is a sub-property of p1.',
      [['?p1', 'owl:equivalentProperty', '?p2']], ['?p2', 'rdfs:subPropertyOf', '?p1']),
    P('scm-eqp2', 9, 'p1 is a sub-property of p2, and p2 is a sub-property of p1.', 'p1 is equivalent to p2.',
      [['?p1', 'rdfs:subPropertyOf', '?p2'], ['?p2', 'rdfs:subPropertyOf', '?p1']], ['?p1', 'owl:equivalentProperty', '?p2']),
    P('scm-dom1', 9, 'p has domain c1, and c1 is a subclass of c2.', 'p has domain c2.',
      [['?p', 'rdfs:domain', '?c1'], ['?c1', 'rdfs:subClassOf', '?c2']], ['?p', 'rdfs:domain', '?c2']),
    P('scm-dom2', 9, 'p2 has domain c, and p1 is a sub-property of p2.', 'p1 has domain c.',
      [['?p2', 'rdfs:domain', '?c'], ['?p1', 'rdfs:subPropertyOf', '?p2']], ['?p1', 'rdfs:domain', '?c']),
    P('scm-rng1', 9, 'p has range c1, and c1 is a subclass of c2.', 'p has range c2.',
      [['?p', 'rdfs:range', '?c1'], ['?c1', 'rdfs:subClassOf', '?c2']], ['?p', 'rdfs:range', '?c2']),
    P('scm-rng2', 9, 'p2 has range c, and p1 is a sub-property of p2.', 'p1 has range c.',
      [['?p2', 'rdfs:range', '?c'], ['?p1', 'rdfs:subPropertyOf', '?p2']], ['?p1', 'rdfs:range', '?c']),
    P('scm-hv', 9, 'Restrictions c1 and c2 require the same value i, c1 on p1 and c2 on p2, and p1 is a sub-property of p2.',
      'c1 is a subclass of c2.',
      [['?c1', 'owl:hasValue', '?i'], ['?c1', 'owl:onProperty', '?p1'], ['?c2', 'owl:hasValue', '?i'],
       ['?c2', 'owl:onProperty', '?p2'], ['?p1', 'rdfs:subPropertyOf', '?p2']], ['?c1', 'rdfs:subClassOf', '?c2']),
    P('scm-svf1', 9, 'Restrictions c1 and c2 on the same property require some value of y1 and y2, and y1 is a subclass of y2.',
      'c1 is a subclass of c2.',
      [['?c1', 'owl:someValuesFrom', '?y1'], ['?c1', 'owl:onProperty', '?p'], ['?c2', 'owl:someValuesFrom', '?y2'],
       ['?c2', 'owl:onProperty', '?p'], ['?y1', 'rdfs:subClassOf', '?y2']], ['?c1', 'rdfs:subClassOf', '?c2']),
    P('scm-svf2', 9, 'Restrictions c1 and c2 require some value of y, c1 on p1 and c2 on p2, and p1 is a sub-property of p2.',
      'c1 is a subclass of c2.',
      [['?c1', 'owl:someValuesFrom', '?y'], ['?c1', 'owl:onProperty', '?p1'], ['?c2', 'owl:someValuesFrom', '?y'],
       ['?c2', 'owl:onProperty', '?p2'], ['?p1', 'rdfs:subPropertyOf', '?p2']], ['?c1', 'rdfs:subClassOf', '?c2']),
    P('scm-avf1', 9, 'Restrictions c1 and c2 on the same property require all values of y1 and y2, and y1 is a subclass of y2.',
      'c1 is a subclass of c2.',
      [['?c1', 'owl:allValuesFrom', '?y1'], ['?c1', 'owl:onProperty', '?p'], ['?c2', 'owl:allValuesFrom', '?y2'],
       ['?c2', 'owl:onProperty', '?p'], ['?y1', 'rdfs:subClassOf', '?y2']], ['?c1', 'rdfs:subClassOf', '?c2']),
    P('scm-avf2', 9, 'Restrictions c1 and c2 require all values of y, c1 on p1 and c2 on p2, and p1 is a sub-property of p2.',
      'c2 is a subclass of c1.',
      [['?c1', 'owl:allValuesFrom', '?y'], ['?c1', 'owl:onProperty', '?p1'], ['?c2', 'owl:allValuesFrom', '?y'],
       ['?c2', 'owl:onProperty', '?p2'], ['?p1', 'rdfs:subPropertyOf', '?p2']], ['?c2', 'rdfs:subClassOf', '?c1']),
    S('scm-int', 9, 'c is the intersection of a list of classes.', 'c is a subclass of each class of the list.',
      list_sql('scm-int'), 'rdfs:subClassOf'),
    S('scm-uni', 9, 'c is the union of a list of classes.', 'Each class of the list is a subclass of c.',
      list_sql('scm-uni'), 'rdfs:subClassOf'),
]


def locator(rule):
    return f"Section 4.3, Table {rule['table']} ({TABLES[rule['table']]}), rule {rule['name']}"


def records(passage_for_table):
    """Rule records for ontology.load_rules. passage_for_table maps a table number to a passage ID."""
    out = []
    for priority, rule in enumerate(RULES):
        record = dict(rule_id='owl2rl:' + rule['name'], version=1, kind='owl2rl', stratum=0, priority=priority,
                      condition=rule['condition'], action=rule['action'], passage_id=passage_for_table[rule['table']])
        if 'body' in rule:
            record.update(body=rule['body'], head=rule['head'], filters=rule['filters'])
        else:
            record.update(body_sql=rule['body_sql'], head_predicate=rule['head_predicate'])
        out.append(record)
    return out


DATATYPE_COVERAGE = {
    name: dict(locator=locator({'table': 8, 'name': name}), supported=False,
               reason='The engine does not implement datatype value spaces.')
    for name in ('dt-type1', 'dt-type2', 'dt-eq', 'dt-diff', 'dt-not-type')
}


def source_seed():
    """Statement-layer seed records that cite tables 4 to 9 of the source. Summaries are index texts that name the topic of each table."""
    evidence = []
    for number, topic in sorted(TABLES.items()):
        evidence.append(dict(id=f'W3C-OWL2-RL-T{number}', issuer='W3C', title=TITLE, revision=EDITION, type='standard',
                             url=URI, locator=f'Section 4.3, Table {number}', statement_kind='requirement',
                             claim=f'The OWL 2 RL/RDF rules for {topic} are implications over triples. A rule engine applies them '
                                   'to a fixed point. A rule with an empty conclusion marks an inconsistency.',
                             scope='OWL 2 RL reasoning over RDF graphs', limits='Rule names and content paraphrased; '
                             'the source tables are normative.', status='active', acquisition='local reading of the publisher HTML'))
        if number == 8:
            evidence[-1]['limits'] = 'The engine omits datatype value-space inference for ' + ', '.join(DATATYPE_COVERAGE) + '.'
    return dict(evidence=evidence, rules=[])
