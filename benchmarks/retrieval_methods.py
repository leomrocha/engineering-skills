"""Compare the retrieval methods of the knowledge search on the same requests, with invented records in a new folder.

    uv run --offline --no-sync python -B benchmarks/retrieval_methods.py [--vectors] [--source DIRECTORY]

The program starts the knowledge server and asks search_kbs. exact is mode="exact" and lexical is mode="auto". linked adds
the records that the stored links of the lexical matches reach. parser runs one lexical search for each clause of the
request and joins the ranks. These four methods need no model, and each one runs two times and must give the same order.
--vectors adds vector (mode="semantic") and combined (mode="hybrid") with the local model of the user. It builds the
vectors in the new folder and stops its own model process. --source selects another source tree for a comparison.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
from catalog_ranking import joined_points  # noqa: E402

# (fact ID, passage ID, text). A passage holds a condition that only a link reaches.
FACTS = (
    ('pump-seal', 'sheet-1', 'The shaft seal of pump P7 needs a replacement after 8000 h.'),
    ('pump-dry', 'sheet-1', 'Do not start pump P7 with a closed suction valve.'),
    ('pump-oil', 'sheet-0', 'The bearing of pump P7 takes 2 mL of oil.'),
    ('relay-mega', 'sheet-0', 'The insulation of relay K3 has 7 MΩ after the last test of the whole cabinet.'),
    ('relay-milli', 'sheet-0', 'The contact of relay K3 has 7 mΩ.'),
    ('invoice-tax', 'sheet-0', 'An invoice with a wrong tax number goes back to the supplier.'),
    ('invoice-receipt', 'sheet-0', 'Do not pay an invoice without a goods receipt.'),
    ('backup-night', 'sheet-0', 'The database backup runs at night.'),
    ('backup-restore', 'sheet-0', 'Test the restore of a database backup each month.'),
    ('oven-bread', 'sheet-0', 'The bread oven holds 230 °C for 20 min.'),
    ('cylinder', 'sheet-0', '油圧シリンダ取付手順'),
)
PASSAGES = (('sheet-1', 'Lock the motor switch before work on rotating parts.'), ('sheet-0', 'Collection of notes.'))
# (kind of the request, text, relevant records, restrictions that the caller must see)
REQUESTS = (
    ('identifier', 'relay-mega', {'relay-mega'}, set()),
    ('direct command', 'Replace the shaft seal of pump P7', {'pump-seal'}, {'sheet-1'}),
    ('prohibition with a scope', 'Do not start pump P7 with a closed suction valve', {'pump-dry'}, {'pump-dry'}),
    ('negation', 'invoice without goods receipt', {'invoice-receipt'}, {'invoice-receipt'}),
    ('quotation', '"restore of a database backup"', {'backup-restore'}, set()),
    ('two intents', 'Replace the shaft seal of pump P7. Test the restore of the database backup.',
     {'pump-seal', 'backup-restore'}, {'sheet-1'}),
    ('exact unit', '7 MΩ', {'relay-mega'}, set()),
    ('word inside a run', 'シリンダ', {'cylinder'}, set()),
    ('other language', "Quand faut-il remplacer le joint d'arbre de la pompe ?", {'pump-seal'}, {'sheet-1'}),
    ('irrelevant subject', 'migration of arctic birds', set(), set()),
)
WITHOUT_MODEL, WITH_MODEL = ('exact', 'lexical', 'linked', 'parser'), ('vector', 'combined')


def create(path, source):
    with closing(sqlite3.connect(path)) as db:
        for name in ('schema.sql', 'ontology.sql'):
            db.executescript((source / 'kb' / name).read_text(encoding='utf-8'))
        db.executescript("""
            INSERT INTO source_document(document_id,issuer,title) VALUES('notes','Invented','Invented notes');
            INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','notes','1','fixture','urn:x');
            INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','all');""")
        db.executemany("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) VALUES(?,'s',?,?,?)",
                       [(ident, number, f'note {number}', text) for number, (ident, text) in enumerate(PASSAGES)])
        db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                       "VALUES(?,'note','hasText',?,'literal','en','asserted',?)", [(ident, text, passage) for ident, passage, text in FACTS])
        db.commit()


class Server:
    """One knowledge server over the standard input."""

    def __init__(self, source, folder, env):
        (folder / 'empty').mkdir(exist_ok=True)
        (folder / 'catalog.json').write_text(json.dumps(dict(notes='notes.sqlite3')))
        self.start = time.perf_counter()
        self.process = subprocess.Popen(
            [sys.executable, '-B', str(source / 'kb/resources.py'), 'mcp', '--config', str(folder / 'catalog.json'), '--data-root',
             str(folder / 'empty')], cwd=folder / 'empty', env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.count = 0
        self.send('initialize', dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='benchmark', version='1')))
        print(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized', params={})), file=self.process.stdin, flush=True)

    def send(self, method, params):
        self.count += 1
        print(json.dumps(dict(jsonrpc='2.0', id=self.count, method=method, params=params)), file=self.process.stdin, flush=True)
        return json.loads(self.process.stdout.readline())

    def search(self, term, mode):
        reply = self.send('tools/call', dict(name='search_kbs', arguments=dict(term=term, mode=mode, sources=['notes'], page_size=200)))
        if 'error' in reply or reply['result'].get('isError'):
            raise ValueError(json.dumps(reply, ensure_ascii=False)[:400])
        return reply['result']['structuredContent']['result']

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=30)
        self.process.stdout.close()


def ids(rows):
    return list(dict.fromkeys(row['id'] for row in rows))


def retrieve(server, method, text, clauses):
    if method == 'exact':
        return ids(server.search(text, 'exact')['matches'])
    if method in WITH_MODEL:
        mode, end = dict(vector='semantic', combined='hybrid')[method], time.monotonic() + 120
        while True:
            reply = server.search(text, mode)
            state = reply['sources'][0].get('semantic') or {}
            if state.get('index') != 'semantic-loading' or time.monotonic() > end:
                break
            time.sleep(.2)
        if state.get('index') != 'ready':
            raise ValueError(f'the vectors are not ready: {state}')
        return ids(reply['matches'])
    if method == 'parser':
        lists = [(1, ids(server.search(clause, 'auto')['matches'])) for clause in clauses(text)]
        points = joined_points(lists, 61)
        return sorted(points, key=lambda key: (-points[key], key))
    reply = server.search(text, 'auto')
    return ids([*reply['matches'], *(reply['linked'] if method == 'linked' else ())])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--vectors', action='store_true')
    parser.add_argument('--source', type=Path, default=ROOT)
    options = parser.parse_args()
    source = options.source.resolve()
    sys.path.insert(0, str(source))
    from harness import local_models
    from harness.operations import active_clauses

    def clauses(text):
        wanted, constraints, _ = active_clauses(text)
        return [*wanted, *constraints] or [text]

    models = local_models.cache_folder() / 'models'
    failed = 0
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        for part in ('CONFIG', 'CACHE', 'STATE'):
            os.environ[f'XDG_{part}_HOME'] = str(folder / part.lower())
        env = {key: value for key, value in os.environ.items() if not key.startswith(('ENGINEERING_SKILLS', 'MCP_'))}
        database = folder / 'notes.sqlite3'
        create(database, source)

        def run(*command):
            start = time.perf_counter()
            subprocess.run([sys.executable, '-B', *map(str, command)], env=env, check=True, capture_output=True, text=True)
            return time.perf_counter() - start

        seconds = run(source / 'kb/search_index.py', 'build', '--db', database)
        size = sum(path.stat().st_size for path in (folder / 'cache/engineering-skills/kb-search').iterdir())
        print(f'word index: {seconds:.2f} s, {size:,} bytes')
        methods = WITHOUT_MODEL
        if options.vectors:
            (folder / 'cache/engineering-skills/models').symlink_to(models)
            local_models.change(vectors=True)
            seconds = run(source / 'kb/vector_index.py', 'build', '--db', database)
            size = sum(path.stat().st_size for path in (folder / 'cache/engineering-skills/kb-vectors').iterdir())
            print(f'vector index: {seconds:.2f} s, {size:,} bytes')
            methods += WITH_MODEL
        try:
            server = Server(source, folder, env)
            server.search('pump', 'auto')
            print(f'server start and first search: {time.perf_counter() - server.start:.2f} s')
            for method in methods:
                start, rows, orders = time.perf_counter(), [], []
                for kind, text, relevant, required in REQUESTS:
                    found = retrieve(server, method, text, clauses)
                    orders.append(found)
                    rows.append(dict(rank=min((found.index(ident) + 1 for ident in relevant if ident in found), default=None),
                                     hit=len(relevant & set(found)), wanted=len(relevant), rows=len(found),
                                     missed=len(required - set(found))))
                seconds = time.perf_counter() - start
                if method in WITHOUT_MODEL:
                    same = orders == [retrieve(server, method, text, clauses) for _, text, _, _ in REQUESTS]
                    failed += not same
                shown = ', '.join(f"{row[0]}: {'none' if result['rank'] is None else result['rank']}/{result['rows']}"
                                  for row, result in zip(REQUESTS, rows))
                hit, wanted, count = (sum(row[key] for row in rows) for key in ('hit', 'wanted', 'rows'))
                print(f"\n{method}: first {sum(row['rank'] == 1 for row in rows)} of {sum(bool(row['wanted']) for row in rows)}, "
                      f"recall {hit} of {wanted}, relevant rows {hit} of {count}, missed restrictions {sum(row['missed'] for row in rows)} "
                      f"of {sum(len(row[3]) for row in REQUESTS)}, {seconds:.2f} s"
                      + (f", same order in a second run: {'yes' if same else 'NO'}" if method in WITHOUT_MODEL else '')
                      + f'\n  rank of the first relevant record / rows: {shown}')
            server.close()
        finally:
            if options.vectors:
                local_models.stop()
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / (2 ** 20 if sys.platform == 'darwin' else 2 ** 10)
        print(f'\nlargest program: {peak:.0f} MiB (the resident model process is not in this value)')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
