"""Replay all source-depth cases through the installed common directory, twice.

The output is one JSON line with the key status. Exit code 0: replayed. Exit code 2: database absent. Exit code 3: no
case, the case files hold no case. An error text names the path or the pattern."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import argparse,json,subprocess,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
def evaluate(db,c):
    request=dict(id=c['resource_id'],rev=c['rev'],scope=c['scope'],facts=c['facts'])
    def run():
        r=subprocess.run([sys.executable,'-B',HERE/'resources.py','--db',db,'evaluate'],
                         input=json.dumps(request),text=True,capture_output=True,check=True)
        return json.loads(r.stdout)
    answer=run()
    if answer['outcome']!=c['expected'] or answer!=run() or not answer['source']['locator']:
        raise ValueError('case replay failed: '+c['id'])
    return answer['outcome']
def main(db,workers):
    if not db.is_file():
        print(json.dumps(dict(status='database absent',database=str(db)),sort_keys=True))
        print(f'no case replayed: the database file {db} is absent',file=sys.stderr)
        return 2
    rows=[]
    for file in sorted((HERE/'engineering'/'depth').glob('*/cases.jsonl')):
        rows.extend(json.loads(s) for s in file.read_text().splitlines() if s)
    if not rows:
        pattern=HERE/'engineering'/'depth'/'*'/'cases.jsonl'
        print(json.dumps(dict(status='no case',pattern=str(pattern),replayed_twice=0),sort_keys=True))
        print(f'no case replayed: the files {pattern} hold no case',file=sys.stderr)
        return 3
    from collection_store import name_unread    # a copy of this file alone gives the two earlier replies
    name_unread(db)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes=Counter(pool.map(lambda c:evaluate(db,c),rows))
    print(json.dumps(dict(status='replayed',replayed_twice=len(rows),outcomes=outcomes),sort_keys=True))
    return 0
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,required=True)
    p.add_argument('--workers',type=int,default=4)
    a=p.parse_args()
    if not 1<=a.workers<=32:p.error('workers must be between 1 and 32')
    sys.exit(main(a.db,a.workers))
