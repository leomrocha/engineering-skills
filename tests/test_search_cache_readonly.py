"""Read-only access and concurrent refresh for the local SQLite v6 cache."""
import hashlib
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kb'))
sys.path.insert(0,str(ROOT/'tests'))
from search_index import _cache_path, build_index, search
from test_search_index import make_source


class SearchCacheReadonlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.source=self.root/'source.sqlite3'
        make_source(self.source)
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("ALTER TABLE kb_fact ADD COLUMN annotations TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE kb_fact SET annotations=? WHERE fact_id='F-1'",(
                json.dumps({'quantities':[{'name':'span','value':33,'unit':'mm'}]}),))
            db.commit()
        self.cache_root=self.root/'cache'
        self.env=patch.dict(os.environ,XDG_CACHE_HOME=str(self.cache_root),PYTHONDONTWRITEBYTECODE='1')
        self.env.start()
        self.cache=_cache_path(self.source)
        self.assertEqual(build_index(self.source)['status'],'ready')

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def connect_source(self):
        db=sqlite3.connect(self.source.as_uri()+'?mode=ro',uri=True,timeout=2)
        db.execute('PRAGMA query_only=ON')
        return db

    def add_statement(self,ident,text):
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES(?,'section','definition',?,'test','','active','fixture')",(ident,text))
            db.commit()

    def test_completed_v6_cache_reads_from_readonly_directory(self):
        source_hash=hashlib.sha256(self.source.read_bytes()).hexdigest()
        cache_hash=hashlib.sha256(self.cache.read_bytes()).hexdigest()
        self.assertEqual([path.name for path in self.cache.parent.iterdir()],[self.cache.name])
        self.assertFalse(Path(str(self.cache)+'-wal').exists())
        self.assertFalse(Path(str(self.cache)+'-shm').exists())
        with closing(self.connect_source()) as source:
            host_lexical,host_state=search(source,'fixture',{'term':'bearing','page_size':10})
            host_structured,structured_state=search(source,'fixture',{
                'term':'','page_size':10,'annotation_filters':{'unit':'mm','minimum':33,'maximum':33}})
        self.assertEqual(host_state['index'],'ready',host_state)
        self.assertEqual(structured_state['index'],'ready',structured_state)
        modes={self.cache.parent:self.cache.parent.stat().st_mode & 0o777,
               self.cache:self.cache.stat().st_mode & 0o777}
        try:
            self.cache.chmod(0o444)
            self.cache.parent.chmod(0o555)
            self.assertEqual(host_state['index'],'ready',host_state)
            self.assertEqual(structured_state['index'],'ready',structured_state)
            with closing(self.connect_source()) as source:
                readonly_lexical,readonly_state=search(source,'fixture',{'term':'bearing','page_size':10})
                readonly_structured,readonly_structured_state=search(source,'fixture',{
                    'term':'','page_size':10,'annotation_filters':{'unit':'mm','minimum':33,'maximum':33}})
            self.assertEqual(readonly_state['index'],'ready',readonly_state)
            self.assertEqual(readonly_structured_state['index'],'ready',readonly_structured_state)
            self.assertEqual([r['id'] for r in readonly_lexical],[r['id'] for r in host_lexical])
            self.assertEqual([r['id'] for r in readonly_structured],[r['id'] for r in host_structured])
            self.assertEqual([r['id'] for r in readonly_structured],['F-1'])
            self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),source_hash)
            self.assertEqual(hashlib.sha256(self.cache.read_bytes()).hexdigest(),cache_hash)
            self.assertFalse(Path(str(self.cache)+'-wal').exists())
            self.assertFalse(Path(str(self.cache)+'-shm').exists())
        finally:
            self.cache.parent.chmod(modes[self.cache.parent])
            self.cache.chmod(modes[self.cache])

    def test_stale_cache_fails_closed_then_refreshes_without_source_changes(self):
        self.add_statement('S-NEW','New indexed refresh sentinel')
        source_hash=hashlib.sha256(self.source.read_bytes()).hexdigest()
        with closing(self.connect_source()) as source:
            rows,state=search(source,'fixture',{'term':'sentinel','page_size':10})
        self.assertEqual(rows,[])
        self.assertEqual(state['index'],'stale',state)
        self.assertEqual(build_index(self.source)['status'],'ready')
        with closing(self.connect_source()) as source:
            rows,state=search(source,'fixture',{'term':'sentinel','page_size':10})
        self.assertEqual(state['index'],'ready',state)
        self.assertIn('S-NEW',[row['id'] for row in rows])
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),source_hash)

    def test_build_retry_keeps_cache_and_source_digests_stable(self):
        source_hash=hashlib.sha256(self.source.read_bytes()).hexdigest()
        cache_hash=hashlib.sha256(self.cache.read_bytes()).hexdigest()
        result=build_index(self.source)
        self.assertEqual(result['status'],'current',result)
        self.assertEqual(result['changed_documents'],0,result)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),source_hash)
        self.assertEqual(hashlib.sha256(self.cache.read_bytes()).hexdigest(),cache_hash)

    def test_v6_wal_cache_is_rejected_and_offline_writer_migrates_it(self):
        self.add_statement('S-NEW','New indexed refresh sentinel')
        writer=sqlite3.connect(self.cache,timeout=2)
        try:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0].casefold(),'wal')
            with closing(self.connect_source()) as source:
                rows,state=search(source,'fixture',{'term':'bearing','page_size':10})
            self.assertEqual(rows,[])
            self.assertEqual(state['index'],'unavailable',state)
        finally:
            writer.close()
        result=build_index(self.source)
        self.assertEqual(result['status'],'ready',result)
        self.assertFalse(Path(str(self.cache)+'-wal').exists())
        self.assertFalse(Path(str(self.cache)+'-shm').exists())
        with closing(self.connect_source()) as source:
            rows,state=search(source,'fixture',{'term':'sentinel','page_size':10})
        self.assertEqual(state['index'],'ready',state)
        self.assertIn('S-NEW',[row['id'] for row in rows])

    def test_concurrent_reader_sees_committed_generation_during_refresh(self):
        self.add_statement('S-NEW','New indexed refresh sentinel')
        indexed=threading.Event()
        release=threading.Event()
        errors=[]
        from search_index import _index_rows as original_index_rows

        def pause_before_commit(index,rows):
            changed=original_index_rows(index,rows)
            indexed.set()
            if not release.wait(5):
                raise TimeoutError('test did not release paused cache writer')
            return changed

        def writer():
            try:
                build_index(self.source)
            except BaseException as exc:
                errors.append(exc)

        with patch('search_index._index_rows',side_effect=pause_before_commit):
            thread=threading.Thread(target=writer)
            thread.start()
            self.assertTrue(indexed.wait(5),'writer did not reach its uncommitted refresh')
            with closing(self.connect_source()) as source:
                rows,state=search(source,'fixture',{'term':'sentinel','page_size':10})
            self.assertEqual(rows,[])
            self.assertEqual(state['index'],'stale',state)
            # A second read-only SQLite connection must still see one complete
            # committed generation, never rows written by the paused transaction.
            raw=sqlite3.connect(self.cache.as_uri()+'?mode=ro',uri=True,timeout=2)
            try:
                raw.execute('PRAGMA query_only=ON')
                self.assertEqual(raw.execute("SELECT value FROM search_state WHERE key='version'").fetchone()[0],'6')
                self.assertEqual(raw.execute("SELECT count(*) FROM search_meta WHERE ident='S-NEW'").fetchone()[0],0)
            finally:
                raw.close()
            release.set()
            thread.join(5)
            self.assertFalse(thread.is_alive(),'cache writer did not finish')
        self.assertEqual(errors,[])
        self.assertFalse(Path(str(self.cache)+'-wal').exists())
        self.assertFalse(Path(str(self.cache)+'-shm').exists())
        with closing(self.connect_source()) as source:
            rows,state=search(source,'fixture',{'term':'sentinel','page_size':10})
        self.assertEqual(state['index'],'ready',state)
        self.assertIn('S-NEW',[row['id'] for row in rows])


if __name__=='__main__':
    unittest.main()
