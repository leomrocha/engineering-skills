"""Scoped SKOS evidence must preserve list order and selected ontology behavior."""
from contextlib import closing
from dataclasses import replace
import sqlite3
import unittest

from rdflib import BNode, Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL, RDF, RDFS

from test_ontology import AS_OF, facts, new_db
import ontology
import reasoning
from mcp_catalog import records
from scoped_union import (LEGACY_NODE, MEMBERS, OWNER, PRIVATE_UNION_PREFIX,
                          SCOPES, ordered_source_members)


PROJECTION = (('skos:member', 'rdfs:range', LEGACY_NODE),
              (LEGACY_NODE, 'rdf:type', 'owl:Class'),
              (LEGACY_NODE, 'owl:unionOf', 'skos:Concept'),
              (LEGACY_NODE, 'owl:unionOf', 'skos:Collection'))


def graph_with_list(members, owner=OWNER):
    graph = Graph()
    root = BNode('reused')
    first = BNode('first')
    second = BNode('second')
    graph.add((URIRef(owner), RDFS.range, root))
    graph.add((root, RDF.type, OWL.Class))
    graph.add((root, OWL.unionOf, first))
    graph.add((first, RDF.first, URIRef(members[0])))
    graph.add((first, RDF.rest, second))
    if len(members) > 1:
        graph.add((second, RDF.first, URIRef(members[1])))
    graph.add((second, RDF.rest, RDF.nil))
    return graph


def passage(scope):
    return 'fixture:' + scope.edition_id


def seed(db, scope):
    p = passage(scope)
    pin = scope.pin
    db.execute('INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)', (p, pin.issuer, pin.title))
    db.execute('INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,?,?)',
               (scope.edition_id, p, pin.revision, 'fixture', pin.url))
    db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)',
               (p, scope.edition_id, pin.locator))
    db.execute('INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES(?,?,?)', (p, p, pin.locator))
    db.execute("""INSERT INTO src_extraction_record
                  (edition_id,tool,tool_version,arguments,text_sha256,extracted_on,verified_on)
                  VALUES(?,'kb/passages.py','fixture','cut --format rdf',?, ?, ?)""",
               (scope.edition_id, pin.sha256, AS_OF, AS_OF))


def assertions(triples, pid):
    return [dict(row, passage_id=pid) for row in facts(*triples)]


class ScopedUnionTests(unittest.TestCase):
    def test_raw_graph_order_and_node_labels_are_separate(self):
        left = graph_with_list(MEMBERS)
        right = graph_with_list(MEMBERS)
        self.assertTrue(isomorphic(left, right))
        self.assertEqual(set(left.objects(URIRef(OWNER), RDFS.range)),
                         set(right.objects(URIRef(OWNER), RDFS.range)))
        self.assertNotEqual(SCOPES[0].scope_id, SCOPES[1].scope_id)
        other_edition = replace(SCOPES[0], edition_id='ed:fixture:separate-artifact')
        self.assertNotEqual(SCOPES[0].scope_id, other_edition.scope_id)
        shared = graph_with_list(MEMBERS)
        root, = shared.objects(URIRef(OWNER), RDFS.range)
        shared.add((URIRef('urn:fixture:another-owner'), RDFS.range, root))
        with self.assertRaisesRegex(ValueError, 'scoped class node'):
            ordered_source_members(shared, OWNER)
        self.assertEqual(ordered_source_members(left, OWNER), ordered_source_members(right, OWNER))
        reordered = graph_with_list(MEMBERS[::-1])
        self.assertFalse(isomorphic(left, reordered))
        self.assertNotEqual(ordered_source_members(left, OWNER), ordered_source_members(reordered, OWNER))
        self.assertEqual(set(ordered_source_members(left, OWNER)), set(ordered_source_members(reordered, OWNER)))
        with self.assertRaisesRegex(ValueError, 'source graph edge'):
            ordered_source_members(left, 'urn:fixture:wrong-owner')

    def test_independent_occurrences_keep_proof_export_and_fact_scope(self):
        with closing(new_db()) as db:
            with db:
                for scope in SCOPES:
                    seed(db, scope)
            ontology.load(db, {'facts': assertions(PROJECTION, passage(SCOPES[0]))})
            reasoning.reason(db, AS_OF)
            export = ontology.export_turtle(db, True)
            old = [reasoning.explain(db, reasoning.fact_id(*triple)) for triple in PROJECTION]
            inferred = db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived' ORDER BY 1,2,3").fetchall()
            metadata = [row for scope in SCOPES for row in assertions(scope.triples(), passage(scope))]
            ontology.load(db, {'facts': metadata})
            reasoning.reason(db, AS_OF)
            self.assertEqual(ontology.export_turtle(db, True), export)
            self.assertEqual(db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived' "
                                        "ORDER BY 1,2,3").fetchall(), inferred)
            self.assertEqual([reasoning.explain(db, reasoning.fact_id(*triple)) for triple in PROJECTION], old)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            changed = db.total_changes
            for triple in PROJECTION:
                fid = reasoning.fact_id(*triple)
                hit, = records(db, 'facts', {'term': fid}, alias='ontology-engineering')
                self.assertEqual(hit['passage_id'], passage(SCOPES[0]))
                self.assertEqual(hit['direct_attestations'], [])
                both = hit['scoped_source_occurrences']
                self.assertEqual([entry['edition_id'] for entry in both], [scope.edition_id for scope in SCOPES])
                self.assertEqual([entry['occurrence_id'] for entry in both], [scope.scope_id for scope in SCOPES])
                self.assertEqual([entry['original_passage'] for entry in both], [True, False])
                self.assertTrue(all(entry['ordered_members'] == list(MEMBERS) for entry in both))
                if triple[1] == 'owl:unionOf':
                    position = 1 if triple[2] == 'skos:Concept' else 2
                    self.assertTrue(all(entry['source_list_position'] == position for entry in both))
                self.assertNotIn('scoped_source_occurrences', records(db, 'facts', {'term': fid}, alias='project')[0])
            occurrences = records(db, 'facts', {'term': PRIVATE_UNION_PREFIX}, alias='ontology-engineering')
            self.assertEqual({v.get('record_role') for v in occurrences}, {'source-evidence-occurrence'})
            self.assertEqual(db.total_changes, changed)

    def test_scope_validation_rejects_wrong_owner_members_order_and_passage(self):
        first, second = SCOPES
        for fail in ('owner', 'member', 'missing-member', 'order', 'source'):
            with self.subTest(fail=fail), closing(new_db()) as db:
                with db:
                    seed(db, first)
                    seed(db, second)
                altered = list(second.triples())
                if fail == 'owner':
                    altered[3] = (*altered[3][:2], 'urn:fixture:wrong-owner')
                elif fail == 'member':
                    altered[6] = (*altered[6][:2], 'urn:fixture:wrong-member')
                elif fail == 'missing-member':
                    del altered[6]
                elif fail == 'order':
                    altered[6], altered[8] = (*altered[6][:2], MEMBERS[1]), (*altered[8][:2], MEMBERS[0])
                pid = passage(first if fail == 'source' else second)
                ontology.load(db, {'facts': [*assertions(PROJECTION, passage(first)),
                                             *assertions(first.triples(), passage(first)), *assertions(altered, pid)]})
                db.row_factory = sqlite3.Row
                row, = records(db, 'facts', {'term': reasoning.fact_id(*PROJECTION[0])},
                               alias='ontology-engineering')
                evidence, = row['scoped_source_occurrences']
                self.assertEqual(evidence['edition_id'], first.edition_id)
