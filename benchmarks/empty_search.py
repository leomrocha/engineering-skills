"""Show what a search without a match gives: the causes, and the records behind other forms, links, filters and passages.

    uv run --offline --no-sync python -B benchmarks/empty_search.py [--source DIRECTORY] [--json]

The records are invented and stand in a disposable folder. Each case calls the knowledge server `kb/resources.py mcp` in a
fresh process. `--source` selects another source tree for a comparison, and `--json` prints each reply.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ('schema.sql', 'ontology.sql', 'discovery.sql')


def ngram_text(value):
    """The stored part text of a page record, as kb/discovery.py writes it."""
    sys.path[:0] = [str(ROOT / 'kb')] * (str(ROOT / 'kb') not in sys.path)
    from discovery import _ngram_text
    return _ngram_text(value)


def build(path, *, entities=(), facts=(), statements=(), documents=(), pages=(), aliases=(), occurrences=(), rules=(), passages=(),
          source=ROOT, schemas=SCHEMAS):
    """Write one invented source.

    entities: (entity ID, [(form, language)]). facts: (ID, subject, predicate, object, valid_from, valid_until).
    statements: (ID, text), each with the passage P-ID. passages: (ID, text or None). aliases: (label, statement ID).
    documents: (source ID, title, SHA-256 or None, discovery status, text status, text recognition status).
    pages: (source ID, page, text, text status). occurrences: (passage ID, form). rules: (ID, pattern)."""
    with closing(sqlite3.connect(path)) as db:
        for name in schemas:
            db.executescript((source / 'kb' / name).read_text(encoding='utf-8'))
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D','Invented','Invented manual')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('E','D','1','fixture','urn:x')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S','E','1')")
        for ident, text in statements:
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES(?,'S','recommendation',?,'fixture','','active','invented')", (ident, text))
        for label, ident in aliases:
            db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES(?,'en',?,'S')", (label, ident))
        if 'ontology.sql' in schemas:
            rows = [('P0', None, 'Invented terms.'), *(('P-' + ident, ident, text) for ident, text in statements), *((ident, None, text) for ident, text in passages)]
            db.executemany("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator,summary) VALUES(?,'S',?,?,?,?)",
                           [(ident, statement, place, str(place), text) for place, (ident, statement, text) in enumerate(rows)])
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('g','General')")
            for entity, forms in entities:
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", (entity,))
                db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES(?,?,'g','Invented.','domain_passage','P0')",
                           ('m:' + entity, entity))
                for place, (form, language) in enumerate(forms):
                    db.execute('INSERT OR IGNORE INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,?,?)',
                               (language + ':' + form, form, language, form.casefold()))
                    db.execute('INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,?)',
                               ('m:' + entity, language + ':' + form, 'synonym' if place else 'canonical'))
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,valid_from,valid_until,object_kind,origin,passage_id) "
                           "VALUES(?,?,?,?,?,?,'entity','asserted','P0')", [(*row, *(None,) * (6 - len(row))) for row in facts])
            for place, (passage, form) in enumerate(occurrences):
                db.execute("INSERT INTO src_entity_occurrence(occurrence_id,passage_id,form_id,method) "
                           "SELECT ?,?,form_id,'manual' FROM kb_lexical_form WHERE written_form=?", (f'o{place}', passage, form))
            for ident, pattern in rules:
                from reasoning import compile_pattern
                db.execute("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,head_predicate,body_pattern,body_sql) "
                           "VALUES(?,1,'kb','Invented condition.','Invented action.','P0',?,?,?)",
                           (ident, pattern['head'][1], json.dumps(pattern), compile_pattern(**pattern)))
        states = {}
        for ident, title, digest, discovery, text, recognition in documents:
            states[ident] = title, digest, discovery, recognition
            db.execute("INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,discovery_status,text_status,ocr_status,updated_at) "
                       "VALUES(?,'E',?,'pdf',?,?,?,?,'t')", (ident, digest, title, discovery, text, recognition))
        for ident, page, text, status in pages:
            title, digest, discovery, recognition = states[ident]
            db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,locator,page_number,language,source_title,"
                       "content,ngram_text,discovery_status,text_status,ocr_status,created_at) VALUES(?,?,'E',?,'pdf',?,?,'en',?,?,?,?,?,?,'t')",
                       (f'{ident}-{page}', ident, digest, f'page {page}', page, title, text, ngram_text(text), discovery, status, recognition))
        db.commit()


def environment(folder):
    """The variables of a process that reads no setting, no cache and no knowledge base of the user."""
    env = {name: value for name, value in os.environ.items() if not name.startswith(('ENGINEERING_SKILLS', 'MCP_'))}
    return dict(env, HOME=str(folder), **{f'XDG_{name}_HOME': str(folder / name.lower()) for name in ('CONFIG', 'CACHE', 'STATE')})


class Server:
    """The knowledge server for the sources of one folder, in its own process."""

    def __init__(self, folder, sources, *, source=ROOT, index=True):
        self.folder, self.number = Path(folder), 0
        (self.folder / 'catalog.json').write_text(json.dumps(sources), encoding='utf-8')
        (self.folder / 'empty').mkdir(exist_ok=True)
        for name in sources.values() if index else ():
            if (self.folder / name).exists():
                subprocess.run([sys.executable, '-B', str(source / 'kb/search_index.py'), 'build', '--db', str(self.folder / name)],
                               env=environment(self.folder), check=True, capture_output=True)
        self.process = subprocess.Popen(
            [sys.executable, '-B', str(source / 'kb/resources.py'), 'mcp', '--config', str(self.folder / 'catalog.json'),
             '--data-root', str(self.folder / 'empty')], cwd=self.folder / 'empty', env=environment(self.folder),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')

    def __enter__(self):
        self.send('initialize', dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='recovery', version='1')))
        print(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized', params={})), file=self.process.stdin, flush=True)
        return self

    def __exit__(self, *_):
        self.process.stdin.close()
        self.process.wait(timeout=20)
        self.process.stdout.close()

    def send(self, method, params):
        self.number += 1
        print(json.dumps(dict(jsonrpc='2.0', id=self.number, method=method, params=params)), file=self.process.stdin, flush=True)
        return json.loads(self.process.stdout.readline())

    def call(self, tool, **arguments):
        reply = self.send('tools/call', dict(name=tool, arguments=arguments))
        if 'error' in reply or reply['result'].get('isError'):
            raise ValueError((reply.get('error') or {}).get('message') or reply['result']['content'][0]['text'])
        return reply['result']['structuredContent']['result']


DIGEST = 'c' * 64
WORKSHOP = dict(
    entities=[('ex:Coupling', [('coupling', 'en'), ('継手', 'ja')]), ('ex:JawCoupling', [('Klauenkupplung', 'de')]),
              ('ex:Relay', [('protective relay', 'en'), ('Schutzrelais', 'de')])],
    facts=[('jaw', 'ex:JawCoupling', 'skos:broader', 'ex:Coupling')],
    statements=[('align', 'Check the coupling alignment before the start.'), ('trip', 'Test the protective relay each year.')],
    documents=[('manual', 'Drive manual', DIGEST, 'ready', 'extracted_text', 'not_applicable'),
               ('scan', 'Gearbox scan', DIGEST, 'ready', 'no_native_text', 'pending'),
               ('lost', 'Brake catalogue', None, 'failed', 'metadata_only', 'pending')],
    pages=[('manual', 1, 'The coupling needs an alignment of 0.05 mm.', 'extracted_text')])
CASES = [
    ('A term in another language finds the statement', dict(term='継手', kinds=['statement']), 'ranking-miss', ('align', 'written forms')),
    ('A concept without a record finds the linked concept', dict(term='Klauenkupplung', kinds=['statement']), 'ranking-miss', ('align', 'linked concepts')),
    ('A filter hides the record', dict(term='protective relay', language='fr'), 'ranking-miss', ('trip', 'other filters')),
    ('A scan has no text', dict(term='planet carrier'), 'extraction-failed', None),
    ('A document has no original', dict(term='brake lining'), 'original-absent', None),
    ('The source holds no media', dict(term='coupling', kinds=['media']), 'unsupported-argument', ('align', 'other filters')),
    ('The source does not open', dict(term='coupling', sources=['gone']), 'catalogue-unavailable', None),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    correct = 0
    with tempfile.TemporaryDirectory(prefix='search-recovery-') as name:
        folder = Path(name).resolve()
        build(folder / 'workshop.sqlite3', **WORKSHOP)
        with Server(folder, dict(workshop='workshop.sqlite3', gone='gone.sqlite3'), source=args.source.resolve()) as server:
            for title, request, cause, record in CASES:
                reply = server.call('search_kbs', **{'sources': ['workshop'], 'page_size': 50, **request})
                recovery = reply.get('recovery') or dict(causes=[], records=[])
                causes = [row['cause'] for row in recovery['causes']]
                found = [(row['id'], row['step']) for row in recovery['records']]
                good = not reply['matches'] and cause in causes and (record is None or record in found)
                correct += good
                print(f"{'ok ' if good else 'BAD'} {title}: {request['term']}\n      causes: {', '.join(causes) or 'none named'}\n"
                      f"      records: {', '.join(f'{ident} ({step})' for ident, step in found) or 'none'}")
                if args.json:
                    print(json.dumps(reply, ensure_ascii=False, indent=1))
    print(f'{correct} of {len(CASES)} cases correct')
    return correct != len(CASES)


if __name__ == '__main__':
    raise SystemExit(main())
