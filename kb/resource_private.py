"""Local-only append-only decisions. The common server never opens this file."""
import json
import os
from pathlib import Path

from resource_store import require, safe_id, get, dbopen
from row_write import write
from database import open_database

SCHEMA = '''
CREATE TABLE private_record(
 record_id TEXT,revision INTEGER,access_scope TEXT CHECK(access_scope IN ('PRIVATE','PROJECT')),
 kind TEXT CHECK(kind IN ('note','observation','decision','rule','improvement')),
 content TEXT NOT NULL,_created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(record_id,revision)
);
CREATE TABLE private_reference(
 record_id TEXT,revision INTEGER,resource_id TEXT,resource_revision INTEGER,snapshot TEXT,
 _created_at TEXT,_last_updated_at TEXT,PRIMARY KEY(record_id,revision,resource_id,resource_revision),
 FOREIGN KEY(record_id,revision) REFERENCES private_record
);
'''


def run(db,path,op,args):
    require(path is not None,'private file path required')
    if op=='private-init':
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with open_database(path) as project:
            project.executescript(SCHEMA)
        return dict(created=True)
    with dbopen(path,'rw' if op=='private-add' else 'ro') as project:
        names={r[0] for r in project.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        require(names=={'private_record','private_reference'},'expected a separate private database')
        scope=args.get('access_scope')
        require(scope in ('PRIVATE','PROJECT'),'explicit PRIVATE or PROJECT scope required')
        if op=='private-add':
            require(set(args)<=set('id rev kind access_scope content references'.split()),'unexpected private input')
            key=safe_id(args['id'])
            last=project.execute('SELECT revision,access_scope FROM private_record WHERE record_id=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
            rev=args['rev']
            require(type(rev) is int and rev==(last[0]+1 if last else 1) and (not last or last[1]==scope),'invalid private revision or scope change')
            write(project,'private_record',(key,rev,scope,args['kind'],args['content']))
            for pin in args.get('references',[]):
                require(set(pin)=={'id','rev','snapshot'} and bool(pin['snapshot']),'explicit pin required')
                get(db,pin['id'],pin['rev'],pin['snapshot'])
                write(project,'private_reference',(key,rev,pin['id'],pin['rev'],pin['snapshot']))
            return dict(id=key,rev=rev,access_scope=scope)
        rows=project.execute("""SELECT p.record_id,p.revision,p.access_scope,p.kind,p.content FROM private_record p JOIN (
            SELECT record_id,MAX(revision) rev FROM private_record GROUP BY record_id) last
            ON p.record_id=last.record_id AND p.revision=last.rev WHERE access_scope=? ORDER BY p.record_id""",(scope,))
        if op=='private-list':return list(map(dict,rows))
        require(op=='private-impact','unknown private operation')
        snapshot=args['snapshot']
        require(db.execute('SELECT 1 FROM resource_snapshot WHERE snapshot_id=?',(snapshot,)).fetchone(),'unknown comparison snapshot')
        impact=[]
        for r in rows:
            if r['kind']!='decision':continue
            changed=[]
            for key,v,prior in project.execute('SELECT resource_id,resource_revision,snapshot FROM private_reference WHERE record_id=? AND revision=? ORDER BY resource_id',(r['record_id'],r['revision'])):
                pins=db.execute('''WITH RECURSIVE pins(id,rev) AS (SELECT ?,? UNION
                    SELECT target_id,target_revision FROM resource_link l JOIN pins p ON
                    l.resource_id=p.id AND l.revision=p.rev WHERE l.relation IN
                    ('depends_on','uses','verifies','applies_to'))
                    SELECT id,rev FROM pins ORDER BY id,rev''',(key,v))
                for dep,ver in pins:
                    target=db.execute('SELECT revision FROM snapshot_member WHERE snapshot_id=? AND resource_id=?',(snapshot,dep)).fetchone()
                    if not target or target[0]!=ver:
                        changed.append(dict(id=dep,old_revision=ver,new_revision=target[0] if target else None,
                                            original_snapshot=prior,via=key))
            impact.append(dict(id=r['record_id'],rev=r['revision'],disposition='reopen' if changed else 'carry',changed=changed))
        return impact
