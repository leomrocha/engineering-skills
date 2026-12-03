import json,subprocess,sys,math
from pathlib import Path
here=Path(__file__).resolve().parent
def run(data):
 return subprocess.run([sys.executable,'-B',here/'eda_demo.py'],input=json.dumps(data),text=True,capture_output=True)
a=json.loads((here/'input.json').read_text())
run1=run(a); assert run1.returncode==0 and run1.stdout==(here/'coordinates.json').read_text()
r=json.loads(run1.stdout);assert len(r['run_sequence'])==8 and len(r['lag_one'])==7 and r['lag_one'][0]==[10,12] and r['lag_one'][-1]==[7,15]
assert [h['count'] for h in r['histogram']]==[2,2,1,3]
assert sum(h['density']*r['bin_width'] for h in r['histogram'])==1
assert [v for _,v in r['normal_probability']]==[7,8,9,10,12,13,14,15]
assert math.isclose(r['normal_probability'][0][0],-r['normal_probability'][-1][0],abs_tol=1e-12)
for invalid in [dict(a,measurements=[1]),dict(a,bin_width=0),dict(a,measurements=[1,None])]:assert run(invalid).returncode==2
print("PASS: deterministic output, adjacent pairs, four bin counts, unit-area density, ordered responses, symmetric theoretical endpoints, and three invalid-input cases.")
