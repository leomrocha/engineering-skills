"""Replay exact discovery and links for every encoded passage using the offline MCP."""
from pathlib import Path
import json,subprocess,sys
def verify(pkg,db,cases):
    rows=[json.loads(s) for s in cases.read_text().splitlines()]
    msg=[dict(id=0,method='initialize',params={'protocolVersion':'2025-06-18'}),dict(method='notifications/initialized')]
    for i,c in enumerate(rows):
        for offset,name,args in [(1,'get',dict(id=c['id'],rev=c['rev'])),(2,'discover',dict(term=c['id'],method='exact'))]:
            msg.append(dict(id=2*i+offset,method='tools/call',params=dict(name=name,arguments=args)))
    data=''.join(json.dumps(dict(jsonrpc='2.0',**m))+'\n' for m in msg)
    res=subprocess.run([sys.executable,'-B',pkg/'kb/resources.py','--db',db,'mcp'],input=data,text=True,capture_output=True,check=True)
    response={r['id']:r['result'] for r in map(json.loads,res.stdout.splitlines())}
    assert len(response)==2*len(rows)+1
    linked=0
    for i,c in enumerate(rows):
        r=response[2*i+1]['structuredContent']['result'];hits=response[2*i+2]['structuredContent']['result']
        assert r['citation']['locator']==c['locator'] and any(h['id']==c['id'] for h in hits)
        if c['linked_resource']:
            assert any(e['target']==c['linked_resource'] and e['relation']=='related_to' for e in r['links'])
            linked+=1
    return dict(passage_records=len(rows),exact_hits=len(rows),pinned_resource_links=linked,method='offline MCP get and discover')
if __name__=='__main__':print(json.dumps(verify(*map(Path,sys.argv[1:]))))
