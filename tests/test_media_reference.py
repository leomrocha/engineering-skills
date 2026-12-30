"""Check explicit metadata-only media registration and read-only search."""
import io
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kb'))

from catalog_search import graph_neighbors,media_record,search_media
from catalog_ranking import browse
from media_access import byte_range,open_scoped_media
from mcp_catalog import capabilities,catalog_dispatch
from media_reference import add_reference,main,normalize,safe_relative_path,safe_url
from row_write import content_columns,write
import acquire
import checks
import load_sources


class MediaReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.media_root=self.root/'media'
        self.media_root.mkdir()
        (self.media_root/'scan.png').write_bytes(b'local-fixture-image')
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript((ROOT/'kb/schema.sql').read_text())
        self.db.executescript((ROOT/'kb/ontology.sql').read_text())
        self.db.executescript('''
          INSERT INTO source_document VALUES('D1','Fixture','Media fixture',NULL,NULL);
          INSERT INTO document_edition VALUES('E1','D1','1','fixture','https://example.org/doc',NULL,NULL);
          INSERT INTO document_section VALUES('SEC1','E1','Page 1',NULL,NULL);
          INSERT INTO source_statement VALUES('S1','SEC1','definition','Source record metadata observed','fixture','','active','fixture',NULL,NULL,NULL);
          INSERT INTO src_source_passage VALUES('P1','SEC1','S1',1,'PDF p. 1','Media source page',NULL,NULL,NULL);
        ''')
        self.reference={
          'provider':'commons','record_id':'File:Bridge_scan.png','revision':'987654',
          'canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ABridge_scan.png&oldid=987654',
          'media_uri':'https://upload.wikimedia.org/wikipedia/commons/0/00/Bridge_scan.png',
          'source_page_uri':'https://commons.wikimedia.org/wiki/File:Bridge_scan.png',
          'media_type':'image','mime_type':'image/png','title':'Bridge drawing scan','language':'en',
          'creator':'A. Example','license_name':'CC BY-SA 4.0','license_uri':'https://creativecommons.org/licenses/by-sa/4.0/',
          'attribution':'A. Example, Wikimedia Commons','observed_at':'2026-12-16T10:00:00Z',
          'source_statement_id':'S1','passage_id':'P1','local_path':'scan.png',
          'locator':{'page_number':2},'metadata':{'page_id':'12345'},
          'segments':[{'segment_type':'figure','language':'en','page_number':2,
                       'region':{'x':10,'y':20,'width':50,'height':40,'frame_width':100,'frame_height':100},
                       'text':'Bridge elevation drawing','source_locator':'PDF p. 2'}]
        }

    def test_edition_review_combines_both_media_links_by_identity(self):
        from ontology import compare_editions
        self.db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) "
                        "VALUES('P2','SEC1',2,'PDF p. 1')")
        missing = compare_editions(self.db,'E1','E2')
        self.assertIn('media_reference',missing['unavailable'])
        self.assertEqual(missing['old_passages']['PDF p. 1 #2']['passage_id'],'P2')
        self.db.execute("INSERT INTO source_statement VALUES('S2','SEC1','definition','Other','fixture','','active',"
                        "'fixture',NULL,NULL,NULL)")
        self.db.executescript((ROOT/'kb/media_reference.sql').read_text())
        self.db.executemany("INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,"
                            "media_type,mime_type,title,observed_at,passage_id,source_statement_id) "
                            "VALUES(?,'fixture',?,?,'image','image/png','photo','2026-12-20',?,?)",
                            [(key,key,'urn:'+key,p,s) for key,p,s in [('both','P1','S1'),('p','P1',None),
                                                                     ('s',None,'S1'),('other',None,'S2')]])
        result = compare_editions(self.db,'E1','E2')
        self.assertEqual(result['affected']['media_reference'],['both','p','s'])
        self.assertEqual(result['old_passages']['PDF p. 1']['statement_id'],'S1')

    def test_explicit_writer_is_idempotent_and_searches_transcript_and_metadata(self):
        first=add_reference(self.db,self.reference,self.media_root)
        second=add_reference(self.db,self.reference,self.media_root)
        self.assertFalse(first['idempotent'])
        self.assertTrue(second['idempotent'])
        self.assertEqual(len(search_media(self.db,'bridge elevation')),1)
        self.assertEqual(len(search_media(self.db,'drawing',['image'])),1)
        self.assertEqual(len(search_media(self.db,'page_id')),1)
        full=media_record(self.db,first['media_reference_id'])
        self.assertEqual(full['segments'][0]['page_number'],2)
        self.assertEqual(full['revision'],'987654')
        self.assertEqual((self.media_root/'scan.png').read_bytes(),b'local-fixture-image')
        with self.assertRaisesRegex(ValueError,'different metadata'):
            add_reference(self.db,{**self.reference,'title':'Changed title'},self.media_root)

    def test_existing_media_schema_migrates_without_losing_rows_or_indexes(self):
        legacy_sql=(ROOT/'kb/media_reference.sql').read_text()
        legacy_sql=legacy_sql.replace('source_statement_id TEXT REFERENCES source_statement,',
                                      'source_statement_id TEXT NOT NULL REFERENCES source_statement,')
        legacy_sql=legacy_sql.replace(' UNIQUE(provider,record_id,revision),\n CHECK(source_statement_id IS NOT NULL OR passage_id IS NOT NULL)',
                                      ' UNIQUE(provider,record_id,revision)')
        self.db.executescript(legacy_sql)
        self.db.execute('CREATE INDEX legacy_media_provider ON media_reference(provider)')
        old=normalize(self.reference,self.media_root)
        columns=tuple(key for key in old if key!='segments')
        self.db.execute('INSERT INTO media_reference('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',
                        tuple(old[key] for key in columns))
        for segment in old['segments']:
            row={**segment,'media_reference_id':old['media_reference_id']}
            columns=tuple(row)
            self.db.execute('INSERT INTO media_segment('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',
                            tuple(row.values()))
        self.db.commit()
        previous_reference=self.db.execute('SELECT * FROM media_reference WHERE media_reference_id=?',
                                           (old['media_reference_id'],)).fetchone()
        previous_segment=self.db.execute('SELECT * FROM media_segment WHERE media_reference_id=?',
                                         (old['media_reference_id'],)).fetchall()
        direct={**self.reference,'record_id':'File:Passage_only.png',
                'canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3APassage_only.png&oldid=987654',
                'source_statement_id':None,'passage_id':'P1','local_path':None,'segments':[]}
        result=add_reference(self.db,direct)
        self.assertFalse(result['idempotent'])
        self.assertEqual(self.db.execute('SELECT * FROM media_reference WHERE media_reference_id=?',
                                         (old['media_reference_id'],)).fetchone(),previous_reference)
        self.assertEqual(self.db.execute('SELECT * FROM media_segment WHERE media_reference_id=?',
                                         (old['media_reference_id'],)).fetchall(),previous_segment)
        migrated=self.db.execute('SELECT source_statement_id,passage_id FROM media_reference WHERE media_reference_id=?',
                                 (result['media_reference_id'],)).fetchone()
        self.assertEqual(tuple(migrated),(None,'P1'))
        self.assertEqual(self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='legacy_media_provider'").fetchone()[0],1)
        self.assertEqual(self.db.execute('PRAGMA foreign_keys').fetchone()[0],1)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(self.db.execute('PRAGMA table_info(media_reference)').fetchall()[17][3],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM media_reference').fetchone()[0],2)

    def test_a_write_works_on_a_file_with_and_without_the_column_of_the_broken_rules(self):
        media=(ROOT/'kb/media_reference.sql').read_text()
        rule='CHECK(source_statement_id IS NOT NULL OR passage_id IS NOT NULL)'
        self.assertIn(rule,media)
        document=('D2','Fixture','Second document')
        write(self.db,'source_document',document)
        self.assertTrue(add_reference(self.db,self.reference,self.media_root)['segments'])
        self.db.executescript('DELETE FROM source_document WHERE document_id=\'D2\';DROP TABLE media_segment;DROP TABLE media_reference;')
        self.db.execute('ALTER TABLE source_document ADD COLUMN check_errors TEXT')
        self.db.executescript(media.replace(rule,'CHECK(check_errors IS NOT NULL OR ('+rule[6:-1]+'))')
                              .replace(' _last_updated_at TEXT,',' _last_updated_at TEXT, check_errors TEXT,'))
        write(self.db,'source_document',document)
        self.assertEqual(tuple(self.db.execute("SELECT title,check_errors FROM source_document WHERE document_id='D2'").fetchone()),
                         ('Second document',None))
        reason='[{"column":"title","rule":"NOT NULL","value":null,"reason":"no title in the source"}]'
        write(self.db,'source_document',('D3','Fixture','Third document',reason),columns=content_columns(self.db,'source_document'))
        self.db.execute('CREATE TABLE copied AS SELECT * FROM source_document WHERE 0')
        names=content_columns(self.db,'source_document')
        write(self.db,'copied',select=f"SELECT {','.join(names)} FROM source_document WHERE document_id='D3'")
        for row in self.db.execute(f"SELECT {','.join(names)} FROM source_document WHERE document_id='D3'").fetchall():
            write(self.db,'copied',tuple(row),columns=names)
        self.assertEqual([tuple(row) for row in self.db.execute('SELECT document_id,check_errors FROM copied')],[('D3',reason)]*2)
        for repeated in (False,True):
            self.assertEqual(add_reference(self.db,self.reference,self.media_root)['idempotent'],repeated)
        self.assertEqual([row[0] for row in self.db.execute('SELECT check_errors FROM media_reference UNION ALL '
                                                            'SELECT check_errors FROM media_segment')],[None,None])
        shown=media_record(self.db,search_media(self.db,'bridge elevation')[0]['media_reference_id'])
        for row in (*search_media(self.db,'bridge elevation'),shown,*shown['segments']):
            self.assertNotIn('check_errors',row)
        self.db.execute("UPDATE media_segment SET check_errors='[]'")
        self.assertEqual(media_record(self.db,shown['media_reference_id'])['segments'][0]['check_errors'],[])

    def test_normal_builder_passage_is_media_search_and_citation_source(self):
        base=self.root/'normal-builder'
        sources=base/'sources';out=base/'out';db_path=base/'kb'/'ontology.sqlite3'
        sources.mkdir(parents=True);db_path.parent.mkdir()
        (db_path.parent/'kb.json').write_text((ROOT/'kb/ontology-engineering/kb.json').read_text())
        (sources/'source.html').write_text('<html><head><title>Figure source</title></head><body>'
                                           '<h1>Bridge inspection figure</h1><p>Figure caption: bearing seat wear.</p>'
                                           '</body></html>')
        source_list=base/'sources.jsonl'
        acquire.write_source_list(source_list,[dict(id='FIGURE-SOURCE',path='sources/source.html',
                                                    publisher='Test publisher',edition='1',url='https://example.org/source')])
        out.mkdir();(out/'docling').mkdir();(out/'spans'/'maps').mkdir(parents=True)
        docling_path=out/'docling'/'FIGURE-SOURCE.json'
        docling_path.write_text('{"fixture":"Docling extraction provenance is represented by its builder span map"}')
        manifest_path=out/'manifest.json'
        manifest={'files':[{'id':'FIGURE-SOURCE','file':'source.html','docling':'docling/FIGURE-SOURCE.json',
                            'docling_sha256':hashlib.sha256(docling_path.read_bytes()).hexdigest()}]}
        manifest_path.write_text(json.dumps(manifest))
        span={'ordinal':0,'passage_id':'psg:FIGURE-SOURCE:0001','locator':'#/texts/0 p.6',
              'span_sha256':hashlib.sha256(b'Bearing seat wear').hexdigest()}
        (out/'spans'/'FIGURE-SOURCE.json.spans.json').write_text(json.dumps(
            {'text_sha256':manifest['files'][0]['docling_sha256'],'spans':[span]}))
        (out/'spans'/'maps'/'_index.json').write_text('{}')
        load_sources.run(out,source_list,db_path,['seed','load'],mode='init')
        with sqlite3.connect(db_path) as writer:
            writer.row_factory=sqlite3.Row
            passage=writer.execute('SELECT passage_id,section_id,statement_id,locator FROM src_source_passage').fetchone()
            self.assertIsNone(passage['statement_id'])
            self.assertTrue(passage['locator'].endswith('p.6'))
            before={table:writer.execute('SELECT count(*) FROM '+table).fetchone()[0]
                    for table in ('source_document','document_edition','document_section','src_source_passage','source_statement')}
            direct={**self.reference,'source_statement_id':None,'passage_id':passage['passage_id'],
                    'local_path':None,'segments':[{'segment_type':'figure','language':'en','page_number':6,
                    'text':'Bearing seat wear caption','source_locator':passage['locator']}]}
            first=add_reference(writer,direct)
            second=add_reference(writer,direct)
            self.assertFalse(first['idempotent']);self.assertTrue(second['idempotent'])
            after={table:writer.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in before}
            self.assertEqual(after,before)
            writer.commit()
        db=sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON')
        alias='builder-fixture'
        layers,tools=capabilities(db)
        catalog={alias:{'kb':alias,'layers':layers,'tools':tools}}
        dispatch=catalog_dispatch(catalog,None)
        search=dispatch({alias:db},'search_kbs',{'sources':[alias],'term':'bearing seat wear',
                                                  'mode':'auto','page_size':10,'kinds':['media']})
        self.assertIn(first['media_reference_id'],[row['id'] for row in search['matches']])
        record=dispatch({alias:db},'media_record',{'kb':alias,'id':first['media_reference_id']})['result']
        self.assertEqual(record['passage_id'],passage['passage_id'])
        self.assertEqual(record['segments'][0]['text'],'Bearing seat wear caption')
        from catalog_search import graph_neighbors
        def graph_dispatch(databases,name,args):
            if name=='passage_source':
                from mcp_catalog import records
                return {'result':records(databases[alias],name,args,alias=alias)}
            return dispatch(databases,name,args)
        graph=graph_neighbors({alias:db},catalog,graph_dispatch,None,
                              {'kb':alias,'kind':'media','id':first['media_reference_id'],'direction':'outgoing'})
        self.assertEqual(graph['links'][0]['relation'],'media-source-passage')
        self.assertEqual(graph['neighbors'][0]['id'],passage['passage_id'])
        self.assertTrue(db.execute('PRAGMA query_only').fetchone()[0])
        db.close()

    def test_path_and_url_validation_rejects_escape_symlink_and_unsafe_hosts(self):
        for path in ('../secret','/tmp/secret','a\\b','folder//file'):
            with self.subTest(path=path),self.assertRaises(ValueError):
                safe_relative_path(path,self.media_root)
        (self.media_root/'link').symlink_to(self.root/'outside')
        with self.assertRaisesRegex(ValueError,'symbolic links'):
            safe_relative_path('link/file',self.media_root)
        for uri in ('javascript:alert(1)','https://user:pass@example.org/file','https://127.0.0.1/x',
                    'https://localhost/x','http://example.org/file'):
            with self.subTest(uri=uri),self.assertRaises(ValueError):
                safe_url(uri)

    def test_scoped_file_open_rejects_symlink_and_serves_only_named_bytes(self):
        fd,size=open_scoped_media(self.media_root,'scan.png')
        try:
            self.assertEqual(os.read(fd,size),b'local-fixture-image')
        finally:
            os.close(fd)
        with self.assertRaises(OSError):
            open_scoped_media(self.media_root,'link/file')
        for unsafe in ('/etc/passwd','//etc/passwd','C:\\Windows\\win.ini','C:/Windows/win.ini'):
            with self.subTest(path=unsafe),self.assertRaises(ValueError):
                open_scoped_media(self.media_root,unsafe)
        self.assertEqual(byte_range(10), (200,0,9,None))
        self.assertEqual(byte_range(10,'bytes=2-5'),(206,2,5,'bytes 2-5/10'))
        self.assertEqual(byte_range(10,'bytes=-3'),(206,7,9,'bytes 7-9/10'))
        # The end of a range after the file is the last byte. A start after the file has no byte.
        self.assertEqual(byte_range(1024,'bytes=0-5000'),(206,0,1023,'bytes 0-1023/1024'))
        self.assertEqual(byte_range(1024,'bytes=0-'),(206,0,1023,'bytes 0-1023/1024'))
        with self.assertRaises(ValueError):byte_range(1024,'bytes=2000-3000')
        for value in ('bytes=10-11','bytes=8-2','bytes=0-1,4-5'):
            with self.subTest(value=value),self.assertRaises(ValueError):byte_range(10,value)

    def test_catalog_advertises_read_only_media_api_and_graph_edges(self):
        result=add_reference(self.db,self.reference,self.media_root)
        passage_only=add_reference(self.db,{**self.reference,'record_id':'File:Passage_only.png',
            'canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3APassage_only.png&oldid=987654',
            'source_statement_id':None,'passage_id':'P1','local_path':None,'segments':[]})
        self.db.commit()
        catalog={'fixture':{'kb':'fixture','tools':['statements','statement_source','passages','passage_source','media_record']}}
        self.db.execute('PRAGMA query_only=ON')
        layers,tools=capabilities(self.db)
        self.assertIn('media',layers);self.assertIn('media_record',tools)
        match=search_media(self.db,'bridge',['image'])
        found=catalog_dispatch(catalog,None)({'fixture':self.db},'search_kbs',{'term':'bridge','sources':['fixture']})
        self.assertIn('media',[row['kind'] for row in found['matches']])
        self.assertFalse(self.db.in_transaction)
        dispatch=catalog_dispatch(catalog,None)
        graph=graph_neighbors({'fixture':self.db},catalog,dispatch,None,
          {'kb':'fixture','kind':'media','id':result['media_reference_id'],'direction':'outgoing'})
        self.assertEqual(graph['links'][0]['relation'],'media-source-statement')
        self.assertEqual(graph['neighbors'][0]['id'],'S1')
        passage_graph=graph_neighbors({'fixture':self.db},catalog,dispatch,None,
          {'kb':'fixture','kind':'media','id':passage_only['media_reference_id'],'direction':'both'})
        self.assertEqual(passage_graph['outcome'],'complete')
        self.assertEqual({edge['relation'] for edge in passage_graph['links']}, {'media-source-passage'})
        self.assertTrue(all(edge['outcome']=='resolved' for edge in passage_graph['links']))
        self.assertFalse(any(edge.get(endpoint,(None,None,None,None))[1:3]==('statement',None)
                             for edge in passage_graph['links'] for endpoint in ('source','target')))
        statement_graph=graph_neighbors({'fixture':self.db},catalog,dispatch,None,
          {'kb':'fixture','kind':'statement','id':'S1','direction':'incoming'})
        self.assertIn(result['media_reference_id'],[row['id'] for row in statement_graph['neighbors']])
        listing=browse(self.db,'fixture',['media'],{'kind':'media','offset':0})
        self.assertEqual(listing['counts']['media'],2)
        self.assertEqual(len(listing['rows']),2)
        self.assertEqual({row['id'] for row in listing['rows']},
                         {result['media_reference_id'],passage_only['media_reference_id']})
        self.assertNotIn('local_path',listing['rows'][0]['record'])
        readonly=catalog_dispatch(catalog,None)
        response=readonly({'fixture':self.db},'media_record',{'kb':'fixture','id':result['media_reference_id']})
        self.assertEqual(response['result']['provider'],'commons')
        self.assertFalse(self.db.in_transaction)

    def test_named_source_identity_requires_source_revision_evidence(self):
        bad={**self.reference,'provider':'wikipedia','record_id':'123','revision':'123',
             'canonical_uri':'https://en.wikipedia.org/wiki/Bridge'}
        with self.assertRaisesRegex(ValueError,'revision permalink'):
            add_reference(self.db,bad,self.media_root)
        good={**bad,'metadata':{'page_id':'123'},
              'canonical_uri':'https://en.wikipedia.org/w/index.php?title=Bridge&oldid=123'}
        result=add_reference(self.db,good,self.media_root)
        self.assertTrue(result['media_reference_id'])
        later={**good,'revision':'124','canonical_uri':'https://en.wikipedia.org/w/index.php?title=Bridge&oldid=124',
               'observed_at':'2026-12-17T10:00:00Z'}
        revised=add_reference(self.db,later,self.media_root)
        self.assertNotEqual(result['media_reference_id'],revised['media_reference_id'])
        wikidata={**self.reference,'provider':'wikidata','record_id':'Q42','revision':'987',
          'canonical_uri':'https://www.wikidata.org/entity/Q42','media_type':'other','mime_type':'application/ld+json',
          'local_path':None,'passage_id':None,'segments':[]}
        self.assertTrue(add_reference(self.db,wikidata,self.media_root)['media_reference_id'])
        dbpedia={**wikidata,'provider':'dbpedia','record_id':'Example_record','revision':'release-2026-03',
          'canonical_uri':'https://dbpedia.org/resource/Example_record'}
        self.assertTrue(add_reference(self.db,dbpedia,self.media_root)['media_reference_id'])

    def test_another_mime_type_or_time_form_keeps_the_reference_with_a_warning(self):
        for fields,message in ((dict(mime_type='text/html'),'mime_type does not match media_type'),
                               (dict(observed_at='2026-02-30T10:00:00Z'),'observed_at must be an ISO 8601 timestamp')):
            self.db.execute('DROP TABLE IF EXISTS media_reference')
            with self.subTest(message=message),checks.collected_warnings() as warnings:
                result=add_reference(self.db,{**self.reference,**fields},self.media_root)
                self.assertIn(message,warnings[0])
                self.assertEqual({name:media_record(self.db,result['media_reference_id'])[name] for name in fields},fields)

    def test_invalid_time_page_and_region_values_fail_before_writes(self):
        invalid=[
          ({**self.reference,'duration_ms':-1},'duration_ms'),
          ({**self.reference,'segments':[{'segment_type':'chapter','text':'bad','start_ms':900,'end_ms':100}]},'segment times'),
          ({**self.reference,'segments':[{'segment_type':'page','text':'bad','page_number':0}]},'page_number'),
          ({**self.reference,'segments':[{'segment_type':'figure','text':'bad','region':{'x':90,'y':0,'width':20,'height':5,'frame_width':100,'frame_height':100}}]},'fit inside'),
        ]
        for value,message in invalid:
            with self.subTest(message=message),self.assertRaisesRegex(ValueError,message):
                add_reference(self.db,value,self.media_root)
        self.assertFalse(self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='media_reference'").fetchone())

    def test_missing_local_file_keeps_reference_and_resolves_after_recovery(self):
        recovered={**self.reference,'local_path':'recovery/future.wav','segments':[]}
        result=add_reference(self.db,recovered,self.media_root)
        self.assertEqual(media_record(self.db,result['media_reference_id'])['local_path'],'recovery/future.wav')
        target=self.media_root/'recovery'/'future.wav';target.parent.mkdir();target.write_bytes(b'fixture')
        self.assertEqual(safe_relative_path('recovery/future.wav',self.media_root),'recovery/future.wav')

    def test_cli_writes_existing_database_without_copying_media(self):
        path=self.root/'kb.sqlite3'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE source_statement(statement_id TEXT PRIMARY KEY, statement_text TEXT)')
            db.execute("INSERT INTO source_statement VALUES('S1','Source record metadata observed')")
        payload=json.dumps({**self.reference,'passage_id':None,'segments':[]})
        output=io.StringIO()
        with patch('sys.stdin',io.StringIO(payload)),patch('sys.stdout',output):
            main(['--db',str(path),'--media-root',str(self.media_root),'add'])
        self.assertIn('media_reference_id',json.loads(output.getvalue()))
        self.assertEqual((self.media_root/'scan.png').read_bytes(),b'local-fixture-image')


if __name__=='__main__':
    unittest.main()
