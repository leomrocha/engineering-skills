"""Regression checks for premise producers and updated stored rule versions."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from test_ontology import AS_OF, facts, new_db
import ontology
import reasoning
import owl2rl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'kb-identity'))
from premise_gate import KNOWN, inventory, qualify_sql


def historical_sql(predicate):
    if predicate is None:
        declared = ("SELECT subject AS p,fact_id AS decl FROM active_fact WHERE predicate='rdf:type' "
                    "AND object='owl:TransitiveProperty' AND object_kind='entity'")
        lead = 'min(decl),'
    else:
        declared = "SELECT '" + predicate + "' AS p,NULL AS decl"
        lead = ''
    return f"""WITH RECURSIVE tp(p,decl) AS ({declared}),
edge(x,p,y,decl) AS (SELECT f.subject,f.predicate,f.object,tp.decl FROM active_fact f JOIN tp ON f.predicate=tp.p WHERE f.object_kind='entity'),
reach(x,p,z,y,decl) AS (SELECT x,p,y,y,decl FROM edge UNION SELECT e.x,e.p,r.z,e.y,e.decl FROM edge e JOIN reach r ON r.x=e.y AND r.p=e.p)
SELECT x AS subject,p AS predicate,z AS object,'entity' AS object_kind,
 json_array({lead}fact_id(x,p,min(y),'entity'),fact_id(min(y),p,z,'entity')) AS premises
FROM reach GROUP BY x,p,z"""


def retro_version(db):
    for rule_id, (predicate, digest) in KNOWN.items():
        sql = historical_sql(predicate)
        assert hashlib.sha256(sql.encode()).hexdigest() == digest
        db.execute('UPDATE kb_inference_rule SET body_sql=? WHERE rule_id=?', (sql,rule_id))
    db.commit()


def replace_asserted_ids(db):
    mapping = {row[0]: f'reidentified-{i}' for i, row in enumerate(
        db.execute("SELECT fact_id FROM kb_fact WHERE origin='asserted' ORDER BY fact_id"), 1)}
    db.executemany('UPDATE kb_fact SET fact_id=? WHERE fact_id=?', [(v,k) for k,v in mapping.items()])
    db.commit()
    return mapping


def conclusions(db):
    return {tuple(row) for row in db.execute(
        'SELECT subject,predicate,object,object_kind,datatype,language FROM kb_fact')}


def proof(db, triple):
    return [r[0] for r in db.execute("""SELECT p.premise_fact_id FROM kb_fact f
        JOIN kb_fact_premise p USING(fact_id) WHERE f.subject=? AND f.predicate=? AND f.object=?
        ORDER BY p.position""", triple)]


class RemappedPremiseTests(unittest.TestCase):
    def test_rule_versions_retain_old_bodies_and_use_reidentified_exact_edges(self):
        chain = [('ex:a','ex:p','ex:b'),('ex:b','ex:p','ex:c'),('ex:c','ex:p','ex:d')]
        decl = ('ex:p','rdf:type','owl:TransitiveProperty')
        with closing(new_db()) as db:
            retro_version(db)
            self.assertEqual({r['rule_id'] for r in inventory(db)
                              if r['disposition']=='version-upgrade-required'}, set(KNOWN))
            added = ontology.load_owl2rl(db, valid_from=AS_OF)['added']
            self.assertEqual(set(added), {f'{name} v2' for name in KNOWN})
            for row in inventory(db):
                self.assertEqual((row['version'],row['valid_until'],row['disposition']),
                                 (1, AS_OF, 'retain-historical-rule-and-proof'))
            ontology.load(db, {'facts':facts(decl,*chain)})
            ids = replace_asserted_ids(db)
            reasoning.reason(db, AS_OF)
            self.assertEqual(proof(db,('ex:a','ex:p','ex:c')),
                             [ids[reasoning.fact_id(*triple)] for triple in (decl,*chain[:2])])
            end = proof(db,('ex:a','ex:p','ex:d'))
            self.assertEqual(end[0],ids[reasoning.fact_id(*decl)])
            self.assertTrue(any(item not in ids.values() for item in end[1:]))
            self.assertEqual(db.execute("SELECT DISTINCT version FROM kb_fact_trace WHERE rule_id='owl2rl:prp-trp'").fetchall(), [(2,)])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_fixed_point_and_competency_match_historical_rules(self):
        source = [
            ('ex:a','rdfs:subClassOf','ex:b'), ('ex:b','rdfs:subClassOf','ex:c'),
            ('ex:c','rdfs:subClassOf','ex:a'), ('ex:a','rdfs:subClassOf','ex:z'),
            ('ex:b','rdfs:subClassOf','ex:z'),
            ('ex:p','rdfs:subPropertyOf','ex:q'), ('ex:q','rdfs:subPropertyOf','ex:r'),
            ('ex:individual','rdf:type','ex:a'),
        ]
        with closing(new_db()) as old, closing(new_db()) as new, TemporaryDirectory() as temp:
            retro_version(old)
            for db in (old,new):
                ontology.load(db, {'facts':facts(*source)})
            ids = replace_asserted_ids(new)
            reasoning.reason(old,AS_OF)
            reasoning.reason(new,AS_OF)
            self.assertEqual(conclusions(new), conclusions(old))
            self.assertEqual(proof(new,('ex:p','rdfs:subPropertyOf','ex:r')),
                             [ids[reasoning.fact_id(*triple)] for triple in source[5:7]])
            edges = {(a,b) for a,b in new.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise')}
            remaining = set(edges)
            while remaining:
                premises_with_proof = {a for a,_ in remaining}
                finite = {(a,b) for a,b in remaining if b not in premises_with_proof}
                self.assertTrue(finite,remaining)
                remaining -= finite
            cq = Path(temp)/'cq.sql'
            cq.write_text('''-- CQ: TEST-REMAP-1
-- expect: [["ex:b"],["ex:c"],["ex:z"]]
SELECT object FROM kb_fact WHERE subject='ex:individual' AND predicate='rdf:type'
AND origin='derived' ORDER BY object;
-- CQ: TEST-REMAP-2
-- expect: [["ex:r"]]
SELECT object FROM kb_fact WHERE subject='ex:p' AND predicate='rdfs:subPropertyOf'
AND origin='derived' ORDER BY object;
''')
            before, after = [ontology.competency(db,cq) for db in (old,new)]
            self.assertEqual(after,before)
            self.assertEqual([(r['id'],r['status']) for r in after],
                             [('TEST-REMAP-1','PASS'),('TEST-REMAP-2','PASS')], after)


    def test_filtered_premise_preview_finds_an_alternate_for_the_same_conclusion(self):
        p = 'rdfs:subClassOf'
        triples = [('ex:a', p, 'ex:b'), ('ex:b', p, 'ex:d'),
                   ('ex:a', p, 'ex:c'), ('ex:c', p, 'ex:d')]
        with closing(new_db()) as db:
            ontology.load(db, {'facts': facts(*triples)})
            reasoning.reason(db, AS_OF)
            held = reasoning.fact_id(*triples[0])
            ids = {key: ('proj-' + key, 'reviewable' if key != held else 'held')
                   for key, in db.execute('SELECT fact_id FROM kb_fact')}
            result = qualify_sql(db, ids)['rules']['owl2rl:scm-sco']
            candidate = sorted(ids[reasoning.fact_id(*triple)][0] for triple in triples[2:])
            self.assertIn(candidate, [sorted(row['alternate_premises']) for row in result['alternate_witnesses']])
            self.assertGreaterEqual(result['held_primary_with_identity_qualified_alternate'], 1)

    def test_expired_assertion_reuses_exact_row_when_rederived(self):
        p = lambda a,b: (a,'ex:p',b)
        desired = p('ex:a','ex:c')
        with closing(new_db()) as db:
            base = facts(('ex:p','rdf:type','owl:TransitiveProperty'),p('ex:a','ex:b'),p('ex:b','ex:c'))
            expired = dict(facts(desired)[0],valid_until=AS_OF)
            ontology.load(db, {'facts':[*base,expired]})
            ids = replace_asserted_ids(db)
            reasoning.reason(db,AS_OF)
            self.assertEqual(db.execute("SELECT fact_id,origin FROM kb_fact WHERE subject=? AND predicate=? AND object=?",
                                        desired).fetchall(), [(ids[reasoning.fact_id(*desired)],'asserted')])
            self.assertEqual(proof(db,desired),[ids[reasoning.fact_id(*f['triple'])] for f in base])

    def test_missing_or_expired_edge_or_declaration_has_no_proof(self):
        declaration = ('ex:p','rdf:type','owl:TransitiveProperty')
        edge_one, edge_two = ('ex:a','ex:p','ex:b'),('ex:b','ex:p','ex:c')
        for unavailable in (edge_two,declaration):
            for expiry in (False, True):
                with self.subTest(unavailable=unavailable,expiry=expiry), closing(new_db()) as db:
                    source = facts(*[x for x in (declaration,edge_one,edge_two) if x != unavailable])
                    if expiry:
                        source.append(dict(facts(unavailable)[0],valid_until=AS_OF))
                    ontology.load(db,{'facts':source})
                    replace_asserted_ids(db)
                    reasoning.reason(db,AS_OF)
                    self.assertEqual(proof(db,('ex:a','ex:p','ex:c')),[])
                    self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject='ex:a' AND predicate='ex:p' AND object='ex:c'").fetchone(),(0,))

    def test_typed_conclusion_lookup_rejects_ambiguity_and_keeps_literal_identity(self):
        with closing(new_db()) as db:
            row = dict(facts(('ex:a','ex:p','ex:b','literal'))[0],language='en')
            ontology.load(db,{'facts':[row]})
            ids = replace_asserted_ids(db)
            exact = ('ex:a','ex:p','ex:b','literal',None,'en')
            self.assertEqual(reasoning.stored_fact_id(db,exact),ids[reasoning.fact_id(*exact)])
            self.assertIsNone(reasoning.stored_fact_id(db,(*exact[:-1],'fr')))
            db.execute("""INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id)
                         VALUES('ambiguous','ex:a','ex:p','ex:b','literal','en','asserted','psg:TEST-OD101-S3')""")
            with self.assertRaisesRegex(ValueError, 'one stored typed fact'):
                reasoning.stored_fact_id(db,exact)
