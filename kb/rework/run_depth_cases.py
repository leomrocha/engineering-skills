"""Replay all source-depth cases through the installed common directory, twice."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import argparse,json,subprocess,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import settings
def evaluate(db,c):
    request=dict(id=c['resource_id'],rev=c['rev'],scope=c['scope'],facts=c['facts'])
    def run():
        r=subprocess.run([sys.executable,'-B',HERE.parent/'resources.py','--db',db,'evaluate'],
                         input=json.dumps(request),text=True,capture_output=True,check=True)
        return json.loads(r.stdout)
    answer=run()
    if answer['outcome']!=c['expected'] or answer!=run() or not answer['source']['locator']:
        raise ValueError('case replay failed: '+c['id'])
    return answer['outcome']
def main(db,workers):
    rows=[]
    for file in sorted((HERE/'depth').glob('*/cases.jsonl')):
        rows.extend(json.loads(s) for s in file.read_text().splitlines() if s)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes=Counter(pool.map(lambda c:evaluate(db,c),rows))
    print(json.dumps(dict(replayed_twice=len(rows),outcomes=outcomes),sort_keys=True))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=settings.path('DATABASE','kb/engineering/engineering.sqlite3'))
    p.add_argument('--workers',type=int,default=4)
    a=p.parse_args()
    if not 1<=a.workers<=32:p.error('workers must be between 1 and 32')
    main(a.db,a.workers)
