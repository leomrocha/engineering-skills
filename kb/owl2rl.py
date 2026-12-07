"""OWL 2 RL/RDF rules as SQL rules of the forward-chaining engine (reasoning.py).

Source: OWL 2 Web Ontology Language Profiles (Second Edition), W3C Recommendation 2012-12-11,
https://www.w3.org/TR/owl2-profiles/, section 4.3, tables 4 to 9. The rule names are the names of the
source tables. Conditions and actions are written in own words. A rule that the source marks as an
inconsistency produces the fact (x, kb:violates, rule ID) in place of 'false'.

Not implemented in this version: eq-ref, eq-diff2, eq-diff3, prp-ap, prp-spo2, prp-adp, prp-key,
prp-npa2, cls-thing, cls-nothing1, cls-maxqc1 to cls-maxqc4, cls-oo, cax-adc, dt-type1, dt-type2,
dt-eq, dt-diff, scm-cls, scm-op, scm-dp. See kb/ONTOLOGY.md.
"""
from reasoning import VIOLATION

TITLE = 'OWL 2 Web Ontology Language Profiles (Second Edition)'
URI = 'https://www.w3.org/TR/owl2-profiles/'
EDITION = 'W3C Recommendation 2012-12-11'
TABLES = {4: 'equality', 5: 'axioms about properties', 6: 'classes', 7: 'class axioms', 9: 'schema vocabulary'}
T = 'rdf:type'


def violation(name, subject='?x'):
    return [subject, VIOLATION, 'owl2rl:' + name, 'literal']


def transitive_sql(predicate=None):
    """Transitive closure through a recursive CTE.

    With predicate None, the closure covers every property declared owl:TransitiveProperty and the
    declaration fact is the first premise. Each derived pair (x, z) cites the first edge (x, y) and the
    pair (y, z), which is a stored fact or a fact of the same batch.
    """
    if predicate is None:
        declared = ("SELECT subject AS p,fact_id AS decl FROM active_fact WHERE predicate='rdf:type' "
                    "AND object='owl:TransitiveProperty' AND object_kind='entity'")
        lead = 'min(decl),'
    else:
        declared = "SELECT '" + predicate.replace("'", "''") + "' AS p,NULL AS decl"
        lead = ''
    return f"""WITH RECURSIVE tp(p,decl) AS ({declared}),
edge(x,p,y,decl) AS (SELECT f.subject,f.predicate,f.object,tp.decl FROM active_fact f JOIN tp ON f.predicate=tp.p WHERE f.object_kind='entity'),
reach(x,p,z,y,decl) AS (SELECT x,p,y,y,decl FROM edge UNION SELECT e.x,e.p,r.z,e.y,e.decl FROM edge e JOIN reach r ON r.x=e.y AND r.p=e.p)
SELECT x AS subject,p AS predicate,z AS object,'entity' AS object_kind,
 json_array({lead}fact_id(x,p,min(y),'entity'),fact_id(min(y),p,z,'entity')) AS premises
FROM reach GROUP BY x,p,z"""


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
  JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.ci AND t.object_kind='entity')
SELECT x,'rdf:type',c,'entity',json_insert(json_group_array(fid),'$[#]',owner) FROM typed y GROUP BY x,c,owner
HAVING count(DISTINCT ci)=(SELECT count(DISTINCT ci) FROM member m2 WHERE m2.owner=y.owner)"""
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
      [['?x', 'owl:maxCardinality', '0', 'literal'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x'], ['?u', '?p', '?y']],
      violation('cls-maxc1', '?u')),
    P('cls-maxc2', 6, 'Restriction x allows at most one value for property p, u is an instance of x, and u has values y1 and y2 for p.',
      'y1 is the same as y2.',
      [['?x', 'owl:maxCardinality', '1', 'literal'], ['?x', 'owl:onProperty', '?p'], ['?u', T, '?x'], ['?u', '?p', '?y1'],
       ['?u', '?p', '?y2']], ['?y1', 'owl:sameAs', '?y2'], [['?y1', '<>', '?y2']]),
    P('cax-sco', 7, 'c1 is a subclass of c2, and x is an instance of c1.', 'x is an instance of c2.',
      [['?c1', 'rdfs:subClassOf', '?c2'], ['?x', T, '?c1']], ['?x', T, '?c2']),
    P('cax-eqc1', 7, 'c1 is equivalent to c2, and x is an instance of c1.', 'x is an instance of c2.',
      [['?c1', 'owl:equivalentClass', '?c2'], ['?x', T, '?c1']], ['?x', T, '?c2']),
    P('cax-eqc2', 7, 'c1 is equivalent to c2, and x is an instance of c2.', 'x is an instance of c1.',
      [['?c1', 'owl:equivalentClass', '?c2'], ['?x', T, '?c2']], ['?x', T, '?c1']),
    P('cax-dw', 7, 'c1 and c2 are disjoint, and x is an instance of both.', 'Record an inconsistency on x.',
      [['?c1', 'owl:disjointWith', '?c2'], ['?x', T, '?c1'], ['?x', T, '?c2']], violation('cax-dw')),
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


def source_seed():
    """Statement-layer seed records that cite tables 4 to 9 of the source. Summaries are own words."""
    evidence = []
    for number, topic in sorted(TABLES.items()):
        evidence.append(dict(id=f'W3C-OWL2-RL-T{number}', issuer='W3C', title=TITLE, revision=EDITION, type='standard',
                             url=URI, locator=f'Section 4.3, Table {number}', statement_kind='requirement',
                             claim=f'The OWL 2 RL/RDF rules for {topic} are implications over triples. A rule engine applies them '
                                   'to a fixed point. A rule with an empty conclusion marks an inconsistency.',
                             scope='OWL 2 RL reasoning over RDF graphs', limits='Rule names and content paraphrased; '
                             'the source tables are normative.', status='active', acquisition='local reading of the publisher HTML'))
    return dict(evidence=evidence, rules=[])
