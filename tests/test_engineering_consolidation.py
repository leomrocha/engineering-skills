"""Qualify the in-place import with synthetic schemas and rows in memory."""
from io import StringIO
import json
from pathlib import Path
import re
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools/kb-identity'), str(ROOT/'kb')]
from consolidate_engineering import apply_batch, capture, replay_digest
from in_place import state
from merge_interface import pending_evidence
from mcp_catalog import records
from relational import rebuild_index
from resource_mcp import serve
from resource_store import distribution_digest, rebuild_resource_index, verify_common
from resources import query


def install(db, alias, file):
    # Qualify the real SQL schema without making a second file. SQLite resolves
    # each declared FK to the same schema as its child table.
    text = (ROOT/'kb'/file).read_text()
    if alias != 'main':
        text = re.sub(r'(CREATE (?:TABLE|VIEW|INDEX) IF NOT EXISTS )(\w+)', r'\1incoming.\2', text)
    db.executescript(text)


def seed_document(db, alias, key):
    def insert(body, params):
        db.execute(f'INSERT INTO {alias}.'+body, params)
    insert('source_document(document_id,issuer,title) VALUES(?,?,?)', (key,'Fixture',key))
    insert('document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,?,?)',
           (key,key,'1','manual',f'https://fixture.test/{key}'))
    insert('document_section(section_id,edition_id,locator) VALUES(?,?,?)',(key,key,'§1'))
    insert('source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) '
           'VALUES(?,?,?,?,?,?,?,?)',(key,key,'definition',f'Fixture {key}','fixture','bounded','active','fixture'))


def fixture(db, source=':memory:'):
    db.execute("ATTACH DATABASE ? AS incoming",(str(source),))
    db.create_function('as_of_date', 0, lambda: '2026-01-01')  # fact_source_passage reads it.
    for alias in ('main','incoming'):
        install(db, alias, 'schema.sql')
    install(db, 'main', 'resources.sql')
    install(db, 'incoming', 'ontology.sql')
    seed_document(db, 'main', 'resource')
    seed_document(db, 'incoming', 'ontology')
    db.executescript("""
        INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,content_sha256)
        VALUES('P',1,'protocol','Fixture procedure','fixture','inspect','resource','fixture');
        INSERT INTO resource_dates(resource_id,revision) VALUES('P',1);
        INSERT INTO resource_checklist(resource_id,revision) VALUES('P',1);
        INSERT INTO protocol_step(resource_id,revision,position,step_id,action,required_input,criterion)
        VALUES('P',1,1,'s','Inspect the fixture','inspection','observed');
        INSERT INTO checklist_item(resource_id,revision,position,item_id,action,required_input,criterion,step_id)
        VALUES('P',1,1,'i','Record result','result','recorded','s');
        INSERT INTO resource_snapshot(snapshot_id,base_sha256,input_sha256,reviewer,reviewed_at,rights_basis,review_sha256)
        VALUES('review','prior','given','fixture reviewer','2026-01-01','fixture','test');
        INSERT INTO snapshot_member VALUES('review','P',1,NULL,NULL);
        INSERT INTO incoming.src_source_passage(passage_id,section_id,statement_id,locator)
        VALUES('p','ontology','ontology','§1 a');
        INSERT INTO incoming.kb_fact(fact_id,subject,predicate,object,origin,passage_id)
        VALUES('a','s','p','o','asserted','p');
        INSERT INTO incoming.kb_reasoning_run(run_id,as_of,rule_digest) VALUES('r','2026-01-01','fixture');
        INSERT INTO incoming.kb_inference_rule(rule_id,version,kind,condition,action,passage_id,body_sql)
        VALUES('rule',1,'kb','fixture','fixture','p','SELECT 1');
        INSERT INTO incoming.kb_fact(fact_id,subject,predicate,object,origin,run_id)
        VALUES('d','s','p2','o','derived','r');
        INSERT INTO incoming.kb_fact_trace(fact_id,rule_id,version,run_id,round) VALUES('d','rule',1,'r',1);
        INSERT INTO incoming.kb_fact_premise(fact_id,position,premise_fact_id) VALUES('d',0,'a');
        CREATE VIEW passage_citation AS SELECT title FROM source_document;
        CREATE VIEW legacy_lookup AS SELECT title FROM passage_citation WHERE title='resource';
    """)
    db.execute("CREATE VIEW fact_explanation AS SELECT 'legacy' AS root_id,'legacy' AS fact_id,'legacy' AS passage_id,"
               "'legacy' AS rule_passage_id,'legacy' AS rule_id,'derived' AS origin")
    same_sql, = db.execute("SELECT sql FROM incoming.sqlite_schema WHERE name='fact_source_passage'").fetchone()
    db.execute(same_sql)
    rebuild_resource_index(db)
    rebuild_index(db)
    db.execute("INSERT INTO snapshot_export_seal(snapshot_id,canonical_rows_sha256) VALUES('review',?)",
               (distribution_digest(db),))


class EngineeringConsolidation(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        fixture(self.db)
        self.plan = capture(self.db)

    def test_exact_mapping_and_same_id_conflict(self):
        seed_document(self.db, 'incoming', 'resource')
        table = capture(self.db)['tables']['source_document']
        self.assertEqual((table['new'],table['exact']), (1,1))
        self.db.execute("UPDATE incoming.source_document SET title='different' WHERE document_id='resource'")
        with self.assertRaisesRegex(ValueError,'same typed key'):
            capture(self.db)

    def test_rollback_preserves_objects_and_rows(self):
        original = state(self.db,'main')
        with self.assertRaisesRegex(ValueError,'pending validation'):
            with self.db:
                self.db.execute('BEGIN')
                def fail(db):
                    self.assertEqual(db.execute("SELECT count(*) FROM kb_fact").fetchone(),(2,))
                    raise ValueError('pending validation failure')
                apply_batch(self.db,self.plan,'source','destination',fail)
        self.assertEqual(state(self.db,'main'),original)

    def test_import_keeps_proof_resource_scope_and_exact_source(self):
        db = self.db
        def check(connection):
            self.assertEqual(connection.execute('SELECT * FROM legacy_lookup').fetchall(),[('resource',)])
            self.assertEqual(connection.execute('SELECT * FROM legacy_fact_source_passage').fetchall(), [('legacy','legacy')])
            self.assertEqual(connection.execute('SELECT title FROM legacy_passage_citation ORDER BY title').fetchall(),
                             [('ontology',),('resource',)])
            self.assertEqual(connection.execute("SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id='d'").fetchall(),
                             [('a',)])
            if connection.in_transaction:
                report = pending_evidence(connection, {'facts':['a','d'],'resources':[['P',1]]})
                self.assertEqual(report['resources'][0]['checklist'][0]['id'],'i')
            connection.row_factory = sqlite3.Row
            try:
                tool_calls = [
                    dict(jsonrpc='2.0',id=1,method='initialize',params={'protocolVersion':'2025-06-18'}),
                    dict(jsonrpc='2.0',method='notifications/initialized'),
                    dict(jsonrpc='2.0',id=2,method='tools/call',params={'name':'get','arguments':{'id':'P','rev':1}}),
                    dict(jsonrpc='2.0',id=3,method='tools/call',params={'name':'source','arguments':{'id':'P','rev':1}}),
                ]
                out = StringIO()
                serve(connection, query, StringIO('\n'.join(map(json.dumps,tool_calls))+'\n'), out)
                rows = [json.loads(row)['result'] for row in out.getvalue().splitlines()]
                self.assertEqual(rows[1]['structuredContent']['result']['steps'][0]['id'],'s')
                self.assertEqual(rows[2]['structuredContent']['result']['citation']['locator'],'§1')
                witness, = records(connection,'facts',{'term':'d'},alias='engineering')
                self.assertEqual(witness['origin'],'derived')
                self.assertEqual(witness['inferred_support'][0]['passage_id'],'p')
                self.assertEqual(records(connection,'passage_source',{'id':'p'})['locator'],'§1 a')
            finally:
                connection.row_factory = None
        db.execute('BEGIN')
        apply_batch(db,self.plan,'source','destination',check)
        db.execute('COMMIT')
        verify_common(db)
        check(db)
        first = replay_digest(db)
        self.assertEqual(replay_digest(db),first)
