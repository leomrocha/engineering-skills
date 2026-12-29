"""Local CLI and shared read interface for engineering resources."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from checks import check_warning, record_stop
from project_catalog import current_project
from resource_rules import contract, replay
from resource_model import evaluate, open_items, open_text
from resource_private import run as private_run
from resource_store import DATE_APPLICABILITY, ROOT, Hits, by_goal_words, dbopen, discover, get, import_reviewed, parse_json, public_only, require, superseded_by, verify_common, verify_provenance


def checked_args(args,allowed):
    unknown=sorted(set(args)-set(allowed.split())) if isinstance(args,dict) else []
    require(isinstance(args,dict) and not unknown,
            'unknown query input'+(': '+', '.join(unknown) if unknown else '')+'; accepted arguments: '+', '.join(allowed.split()))


def withdrawn_records(db,resource,proof):
    """The withdrawn rules and source statements behind an evaluation, each with its text."""
    steps=proof['derivation'] if proof else []
    found=[dict(kind='rule',id=step['rule']['id'],version=step['rule']['version'],status='withdrawn',superseded_by=[],
                text=f"Rule {step['rule']['id']} version {step['rule']['version']} is withdrawn.")
           for step in steps if (step['rule_record'] or {}).get('status')=='withdrawn']
    statements={resource['source']:resource['citation']['status'],**{step['citation']['id']:step['citation']['status'] for step in steps}}
    for key in (key for key,status in statements.items() if status=='withdrawn'):
        later=superseded_by(db,key)
        found.append(dict(kind='statement',id=key,version=None,status='withdrawn',superseded_by=later,
                          text=f'Source statement {key} is withdrawn.'+(f" It is superseded by: {', '.join(later)}." if later else '')))
    return found


def decision(db,resource,args):
    """The evaluation of one resource with its three flags (harness/flags.py). A date changes no outcome. A withdrawn rule or source,
    and a cited statement that a withdrawn one supersedes, give no PASS: the outcome is UNKNOWN, and
    result_with_withdrawn_records keeps the computed one."""
    from harness.flags import QUESTION_DATE, flags, missing_text, sentence, unread_date
    proof=None
    rule=resource.get('rule')
    if rule:
        proof=replay(db,resource,args)
    answer=evaluate(resource,args,proof and dict(proof,result=proof.get('result_with_withdrawn_records',proof['result'])))
    answer['rule_proof']=proof
    if proof and args.get('scope')=='conflict':
        answer.update(outcome='CONFLICT',next_action=resource.get('branches',{}).get('CONFLICT','reconcile applicability'))
    if proof:
        if proof['applicability']=='applicable':
            answer['missing_facts']=sorted(set(answer['missing_facts']) |
                {k for k,v in proof['primitive_observations'].items() if not v})
    withdrawn,computed=withdrawn_records(db,resource,proof),answer['outcome']
    doubted={step['citation']['id']:step['reason'] for step in (proof['derivation'] if proof else ()) if 'reason' in step}
    if withdrawn or doubted:
        answer['result_with_withdrawn_records']=computed
        if computed=='PASS':
            answer['outcome']='UNKNOWN'
    asked=args.get('as_of') or None
    sources=[dict(resource['dates'],label=f"resource {resource['id']} revision {resource['rev']}")]
    for step in proof['derivation'] if proof else ():
        sources.append(dict(step['rule_record'] or {},label=f"rule {step['rule']['id']} version {step['rule']['version']}"))
    items=open_items(answer)+[dict(field=f"active record in place of {row['kind']} {row['id']}",affects='the outcome') for row in withdrawn]
    items+=[dict(field='validity of source statement '+key,affects='the outcome') for key in doubted]
    state=flags(answer['outcome'],items,sources,asked)
    notes=[open_text(answer),*(row['text'] for row in withdrawn),*doubted.values()]
    if withdrawn or doubted:
        used=[*(f"{row['kind']} {row['id']}" for row in withdrawn),
              *(f'statement {key}' for key in doubted if key not in {row['id'] for row in withdrawn})]
        notes.append(f"With {' and '.join(used)} the result is {computed}.")
    notes+=['The question names no date.' if asked is None and item['field']==QUESTION_DATE else 'Missing: '+missing_text(item)+'.'
            for item in state['missing'][len(items):]]
    notes=[note for note in notes if note]
    # The sentence of the flags names the state, and the notes name each missing item one time.
    answer.update(as_of=asked,information=state['information'],missing=state['missing'],validity=state['validity'],
                  withdrawn_records=withdrawn,text=' '.join([sentence(dict(state,missing=[])),*notes]))
    if asked and not unread_date(asked):
        # Applicability requires the resource and every pinned rule on its proof path.
        dates={DATE_APPLICABILITY.get(row['validity'],'unknown') if not row.get('unread') else 'unknown'
               for row in state['validity']}
        answer['date_applicability']='outside' if 'outside' in dates else 'inside' if dates=={'inside'} else 'unknown'
    open_dates=any(row['validity'] not in ('VALID','NO_DATE_IN_SOURCE') for row in state['validity'])
    if withdrawn or doubted or computed=='PASS' and (notes or open_dates):
        branch=answer['next_action'] if computed!='PASS' else resource.get('branches',{}).get(answer['outcome'])
        answer['next_action']=' '.join([answer['text'],*([branch] if branch else [])])
    return answer


def search_text(hits):
    """The total, the steps and the way to the other rows of a search, as one line."""
    from harness.flags import missing_text
    search=hits.search
    first=search['offset']+1
    shown=f"Rows {first} to {first+len(hits)-1} of {search['total']}." if hits else f"No row from offset {search['offset']}. Total: {search['total']}."
    steps=' Steps: '+', '.join(f"{step['match']} {step['total']}" for step in search['steps'])+'.' if search['steps'] else ''
    rest=''.join(' Missing: '+missing_text(item)+'.' for item in search.get('missing',()))
    rest+=f" offset {search['next_offset']} gives the next rows, and limit 0 gives every row." if search['next_offset'] is not None else ''
    return shown+steps+rest


def query(db,op,args):
    public_only(db)
    search='term method kind goal scope publisher edition source subject snapshot history as_of limit offset'
    if op=='discover':
        checked_args(args,search)
        return discover(db,args)
    if op=='select':
        checked_args(args,search+' facts')
        require(all(isinstance(args.get(k),str) and args[k].strip() for k in ('kind','scope','goal')),'selection requires kind, scope and goal')
        filters={k:v for k,v in args.items() if k!='facts'}
        hits=discover(db,filters,any_word=False)
        comparisons=Hits()
        comparisons.search=hits.search
        if not hits.search['total']:
            # No resource has this goal and scope. The rows then hold words of both and are candidates without an evaluation.
            found=by_goal_words(db,filters)
            comparisons.search=dict(found.search,steps=hits.search['steps']+found.search['steps'])
            comparisons.extend(dict({k:hit[k] for k in ('id','rev','title','goal','scope','validity') if k in hit},match=hit['match'],rank=place,
                                    outcome='UNDETERMINED') for place,hit in enumerate(found,found.search['offset']+1))
        for hit in hits:
            candidate=get(db,hit['id'],hit['rev'],args.get('snapshot'))
            result=decision(db,candidate,args)
            comparisons.append(dict(result,match=hit['match'],selected_because={k:v for k,v in filters.items() if k not in ('limit','offset')}))
        return comparisons
    checked_args(args,'id rev snapshot'+(' scope facts as_of' if op=='evaluate' else ''))
    r=get(db,args['id'],args.get('rev'),args.get('snapshot'))
    if op=='get':
        if r.get('rule'):
            r['rule_contract']=contract(db,r)
        return r
    if op=='evaluate':return decision(db,r,args)
    if op=='source':
        passage=db.execute('SELECT statement_text FROM source_statement WHERE statement_id=?',(r['source'],)).fetchone()[0]
        return dict(citation=r['citation'],indexed_paraphrase=passage,original_url=r['citation'].get('section_access_url',r['citation']['url']))
    raise ValueError('unknown operation')


def document(r):
    c=r['citation']
    lines=[f"# {r['title']}",'',f"Resource `{r['id']}`, revision {r['rev']}.",'',r['goal'],'',f"Scope: {r['scope']}",'']
    for k in ('stage','prerequisites','exceptions','stop','output','acceptance'):
        if r.get(k):lines.extend([k.capitalize()+': '+r[k],''])
    for i,item in enumerate(r['checklist'],1):
        lines.extend([f"{i}. **{item['id']}** {item['action']}",'',
            '   Applies when: '+(item['condition'] or r['scope']),'','   Input: '+item['input'],'',
            '   Complete when: '+item['criterion'],'','   Linked step or source: '+(item['step'] or r['source']),''])
    for k,v in r['details'].items():lines.extend([f'{k}: {v}',''])
    lines.append(f"Source: {c['issuer']}, {c['title']}, {c['revision']}, {c['locator']}. {c.get('section_access_url',c['url'])}")
    return '\n'.join(lines)+'\n'


def render(db,destination):
    require(not destination.exists(),'output directory exists')
    rows=db.execute("""SELECT resource_id,revision FROM resource_checklist UNION
                       SELECT resource_id,revision FROM resource_revision WHERE kind='tool' ORDER BY 1,2""").fetchall()
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage=Path(tmp)/'docs'
        stage.mkdir()
        for key,rev in rows:
            (stage/f'{key}-v{rev}.md').write_text(document(get(db,key,rev)),encoding='utf-8')
        stage.rename(destination)
    return dict(files=len(rows))


def build(source,dest,input_path,review_path,source_seed=None):
    """Import reviewed resources into the knowledge base file source, in one transaction. dest names the same file: the
    function stops before the first byte of another file. base_sha256 of the review is the digest of source before the import."""
    import one_database
    from settings import require_engineering_path
    require_engineering_path(source, allow_unified=False)
    require_engineering_path(dest, allow_unified=False)
    require(Path(source).is_file(),f'{source}: no such file')
    one_database.require_only(dest,source,f'kb/resources.py --db {source} build {source} {input_path} {review_path}')
    data=input_path.read_bytes()
    review=parse_json(review_path.read_bytes())
    with contextlib.closing(one_database.open_whole(source,foreign_keys=True)) as db:
        db.row_factory=sqlite3.Row
        verify_common(db)
        base_hash=one_database.file_sha256(db,source)
        if source_seed is not None:
            from relational import build as import_statements
            seed_bytes=source_seed.read_bytes()
            require(hashlib.sha256(seed_bytes).hexdigest()==review.get('source_seed_sha256'),
                    'source seed digest differs from review')
            require(review.get('scope')=='COMMON' and all(review.get(k) is True for k in
                    ('content_checked','rights_checked','dependencies_checked')),
                    'source seed requires COMMON content, rights and dependency review')
            seed=parse_json(seed_bytes)
            import_statements(db,seed)
            representations=seed.get('source_representations',[])
            if representations:
                from relational import insert
                db.execute((ROOT/'source_representation.sql').read_text())
                fields=('edition_id','url','sha256','bytes','content_type','retrieved')
                for item in representations:
                    require(set(item)==set(fields),'unrecognized representation fields')
                    require(all(c in '0123456789abcdef' for c in item['sha256']),'invalid SHA-256')
                    insert(db,'source_representation',tuple(item[k] for k in fields))
        elif 'source_seed_sha256' in review:
            raise ValueError('review requires the pinned source seed')
        result=import_reviewed(db,data,review,base_hash)
        require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and not db.execute('PRAGMA foreign_key_check').fetchall(),'snapshot integrity failed')
        db.end_whole()
    return dict(result,database=str(source))


def _method_view(resource):
    from harness.method_publication import method_requirements

    def entries(name):
        keys = ("id", "action", "input", "criterion", "condition")
        if name == "checklist":
            keys += ("step",)
        return [{key: item.get(key) for key in keys} for item in resource.get(name, ())]

    steps = entries("steps")
    for original, step in zip(resource.get("steps", ()), steps):
        step["fields"] = sorted(set(original.get("fields", ())))
    return dict(scope=resource["scope"], goal=resource["goal"], source=resource["source"],
                applicability=method_requirements(resource), steps=steps, checklist=entries("checklist"),
                checks=resource.get("checks", []), branches=resource.get("branches", {}))


def _method_receipt(db, spec):
    from resource_store import canonical, digest

    resource, review = spec["resource"], spec["review"]
    row = db.execute("""SELECT s.input_sha256,s.review_sha256,r.content_sha256,r.statement_id
                       FROM resource_snapshot s JOIN snapshot_member m USING(snapshot_id)
                       JOIN resource_revision r USING(resource_id,revision)
                       JOIN snapshot_export_seal e USING(snapshot_id)
                       WHERE s.snapshot_id=? AND r.resource_id=? AND r.revision=?""",
                     (review["snapshot"], resource["id"], resource["rev"])).fetchone()
    if row is None:
        return None
    content = canonical(resource)
    require(tuple(row[:3]) == (digest(content + b"\n"), digest(canonical(review)), digest(content)),
            "owner method receipt differs from the approved publication")
    edition, locator, source, scope, limits, status = _method_source(db, row[3])
    from harness.state import digest as reference_digest

    require(reference_digest([edition, locator, source, scope, limits]) == spec["source_revision"],
            "published method source revision or scope changed")
    require(status != "withdrawn", "published method source was withdrawn")
    require(db.execute("SELECT max(revision) FROM resource_revision WHERE resource_id=?",
                       (resource["id"],)).fetchone()[0] == resource["rev"], "published method revision is no longer current")
    reopened = get(db, resource["id"], rev=resource["rev"], snapshot=review["snapshot"])
    method = _method_view(reopened)
    require(method == _method_view(resource) and reopened["kind"] == resource["kind"]
            and method["scope"] == scope and method["applicability"]["premise"] in source,
            "reopened method applicability or content differs")
    method.update(source_scope=scope, source_limits=limits)
    dates = {key: reopened["dates"][key] for key in ("applicable_from", "applicable_until")}
    require(all(dates[key] == resource.get("dates", {}).get(key) for key in dates), "reopened method validity differs")
    return dict(publication=spec["identity"], snapshot=review["snapshot"], id=resource["id"], revision=resource["rev"],
                method_digest=row[2], source_revision=spec["source_revision"], edition=edition, locator=locator,
                dates=dates, method=method)


def _method_source(db, statement):
    rows = db.execute("""SELECT DISTINCT edition_id,locator,statement_text,scope,limits,status FROM citation_path
                         WHERE statement_id=?""", (statement,)).fetchall()
    require(len(rows) == 1, "reviewed method source is absent or ambiguous")
    return rows[0]


def method_publication_receipt(path, spec, lock_seconds=10):
    """Read the exact receipt carried by the owning resource snapshot.

    lock_seconds: see lock_wait of kb/collection_store.py. A choice of a procedure continues without this receipt, so the
    default is below the time limit of a hook."""
    from collection_store import lock_wait
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=lock_wait(lock_seconds))) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return _method_receipt(db, spec)


def publish_method(path, spec, candidate, permit):
    """Import one reviewed method in place and seal its stable owner receipt in one transaction."""
    import one_database
    from resource_store import canonical
    from settings import engineering_layout
    from harness.method_publication import require_applicable
    from harness.state import digest as reference_digest

    require_applicable(spec, candidate)
    mode = spec["writer"]
    layout = engineering_layout(path)
    require(layout != "retired" and not path.name.startswith("mini-")
            and ((layout == "unified" and mode == "engineering-in-place")
                 or (layout != "unified" and mode == "reviewed-resource")), "unsupported method writer target")
    require(permit(), "method publication permission changed")
    resource, review = spec["resource"], spec["review"]
    require(resource["kind"] in {"protocol", "checklist"}, "method publication requires a reviewed protocol or checklist")
    with contextlib.closing(one_database.open_whole(path, foreign_keys=True)) as db:
        db.row_factory = sqlite3.Row
        before = _method_receipt(db, spec)
        if before is not None:
            require(permit(), "method publication permission changed")
            return before
        verify_common(db)
        edition, locator, source, scope, limits, status = _method_source(db, resource["source"])
        require(candidate["edition"] == edition and candidate["locator"] == locator and candidate["claim"] in source
                and status != "withdrawn" and reference_digest([edition, locator, source, scope, limits]) == spec["source_revision"],
                "reviewed method source revision or scope does not match the acquired evidence")
        require(permit(), "method publication permission changed")
        import_reviewed(db, canonical(resource) + b"\n", review, one_database.file_sha256(db, path))
        receipt = _method_receipt(db, spec)
        require(receipt is not None, "method publication receipt is missing")
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                and not db.execute("PRAGMA foreign_key_check").fetchall(), "method publication integrity check failed")
        require(permit(), "method publication permission changed")
        db.end_whole()
    return receipt


def command_parser(argv):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,required=argv[:1] not in (['mcp'],['add-source'],['storage']))
    sub=parser.add_subparsers(dest='op',required=True)
    make=sub.add_parser('build',help='import reviewed resources into the file of --db, in one transaction')
    make.add_argument('destination',type=Path,help='the file of --db; another file is an error, because the command writes no second database')
    for name in ('input','review'):make.add_argument(name,type=Path)
    make.add_argument('--source-seed',type=Path,help='append reviewed source records in the same transaction before linking resources')
    sub.add_parser('markdown').add_argument('destination',type=Path)
    sub.add_parser('verify-provenance').add_argument('--snapshot', help='Check resource revision source pins')
    for name in ('private-init','private-add','private-list','private-impact'):
        sub.add_parser(name).add_argument('private_file',type=Path)
    for name in ('discover','get','evaluate','select','source'):sub.add_parser(name)
    impact = sub.add_parser('impact',help='list the records that depend on one record (JSON on stdin), read-only')
    impact.description = ('Read catalog-dependency-expansion. Omit operation_version for the legacy JSON response. '
                          'Use operation_version "1" for reverse direction, coverage and a checked page cursor.')
    add=sub.add_parser('add-source',help='register a project KB file or directory without copying it')
    add.add_argument('path',type=Path)
    storage=sub.add_parser('storage',help='show, check or change the storage choice of the project (.engineering-skills/storage.json)')
    storage.add_argument('action',choices=('show','check','set','unset','accept'),
                         help='show opens no connection; check opens one read-only connection for each server route and tests it at once; set and unset write with '
                              '--save only; accept --kb ALIAS --save takes the present server as the known one after another identity or an earlier revision')
    storage.add_argument('--kb',help='alias; show and check take each alias without it')
    storage.add_argument('--route',choices=('sqlite','postgresql','postgresql-or-offline-copy'))
    storage.add_argument('--profile',help='name of a profile in the user file engineering-skills/postgresql.json')
    storage.add_argument('--collection',help='ID of the collection on the server; the default is the alias')
    storage.add_argument('--offline-copy',help='SQLite file with the receipt FILE.copy.json; for the route postgresql-or-offline-copy')
    storage.add_argument('--permitted-age-hours',type=float,metavar='N',help='age of the offline copy that the reply names as older, for each use; default 168')
    storage.add_argument('--save',action='store_true',help='write the change; without it the command shows the change only')
    storage.add_argument('--config',type=Path,help='JSON object mapping KB aliases to database files, as for mcp')
    storage.add_argument('--data-root',type=Path,help='checkout containing canonical kb/ databases, as for mcp')
    mcp=sub.add_parser('mcp')
    mcp.add_argument('--session', help='explicit Engineering Skills control session')
    mcp.add_argument('--config',type=Path,help='JSON object mapping KB aliases to database files')
    mcp.add_argument('--data-root',type=Path,help='checkout containing canonical kb/ databases')
    return parser


def with_copy(result, unread):
    """The reply of the server on one file, with the store that this file does not hold: the key copy of the catalogue mode.
    A list of rows gets the key beside the list (resource_mcp.tool_result)."""
    if unread is None:
        return result
    if isinstance(result,dict):
        return dict(result,copy=unread)
    result.unread=unread
    return result


def query_command(options, db, raw):
    require(options.op in ('discover','get','evaluate','select','source'), 'expected a read-only resource query')
    return query(db,options.op,parse_json(raw))


def impact_command(db, path, args):
    """Run the impact query on one knowledge base file. The alias defaults to the file name without suffix."""
    from catalog_search import impact
    from mcp_catalog import capabilities, catalog_dispatch, records
    require(isinstance(args,dict),'expected a JSON object')
    from resource_mcp import validate_arguments
    from mcp_catalog import CATALOG_TOOLS
    from knowledge_contract import start, finish

    args, versioned = start('impact', args)
    alias=args.get('kb', path.stem)
    validate_arguments('impact',dict(args,kb=alias),CATALOG_TOOLS)
    _,tools=capabilities(db)
    catalog={alias:dict(kb=alias,tools=tools)}
    result = impact({alias:db},catalog,catalog_dispatch(catalog,query),records,dict(args,kb=alias))
    return finish('impact', result, versioned)


def storage_command(a):
    """Show, test or change the storage choice of the project. The reply names no host, user, database or password."""
    from collection_store import change_settings
    given={'route':a.route,'profile':a.profile,'collection':a.collection,'offline_copy':a.offline_copy,
           'permitted_age_hours':int(a.permitted_age_hours) if a.permitted_age_hours is not None and a.permitted_age_hours%1==0 else a.permitted_age_hours}
    entry={name:value for name,value in given.items() if value is not None}
    if a.action in ('show','check'):
        named=entry.pop('profile',None) if a.action=='check' and not a.kb else None
        require(not entry and not a.save,a.action+' takes --kb, --config and --data-root only'+('' if a.action=='show' else ', or --profile without --kb'))
        from mcp_catalog import storage_report
        return storage_report(a.config,a.data_root,current_project(),kb=a.kb,check=a.action=='check',profile=named)
    require(a.kb,a.action+' requires --kb')
    if a.action=='accept':
        # TODO: the code after this check must handle the missing value
        check_warning(not entry,'accept takes --kb, --save, --config and --data-root only')
        from mcp_catalog import accept_server
        return accept_server(a.config,a.data_root,current_project(),a.kb,save=a.save)
    require(a.route if a.action=='set' else not entry,'set requires --route' if a.action=='set' else 'unset takes --kb and --save only')
    return change_settings(current_project(),a.kb,entry if a.action=='set' else None,save=a.save)


def main():
    parser=command_parser(sys.argv[1:])
    a=parser.parse_args()
    if a.op=='add-source':
        from project_catalog import add_path
        print(json.dumps(add_path(current_project(),a.path),sort_keys=True))
        return
    if a.op=='storage':
        print(json.dumps(storage_command(a),ensure_ascii=False,indent=2))
        return
    if a.op=='mcp' and a.db is None:
        from mcp_catalog import serve_catalog
        serve_catalog(a.config,query,a.data_root,session=a.session)
        return
    if a.op=='mcp' and os.environ.get('ENGINEERING_SKILLS_BINDING'):
        parser.error('bound MCP uses project data.json and catalog aliases')
    if a.op=='mcp' and (a.config is not None or a.data_root is not None):
        parser.error('choose a single --db or an MCP --config')
    from collection_store import name_unread
    unread=None if a.op=='build' else name_unread(a.db)
    if a.op=='mcp':
        from mcp_catalog import serve_knowledge

        @contextlib.contextmanager
        def open_dispatch(_project):
            with contextlib.closing(dbopen(a.db)) as db:
                verify_common(db)
                require(db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='resource_revision'").fetchone(),
                        'single --db mcp requires a resource database; use mcp --config for other KBs')
                yield lambda _, name, args: with_copy(query(db, name, args), unread)

        serve_knowledge(open_dispatch,session=a.session)
        return
    if a.op=='build':
        result=build(a.db,a.destination,a.input,a.review,a.source_seed)
    else:
        with contextlib.closing(dbopen(a.db)) as db:
            verify_common(db)
            if a.op=='markdown':result=render(db,a.destination)
            elif a.op=='verify-provenance':result=verify_provenance(db,a.snapshot)
            elif a.op=='impact':result=impact_command(db,a.db,parse_json(sys.stdin.read()))
            elif a.op.startswith('private-'):
                result=private_run(db,a.private_file,a.op,{} if a.op=='private-init' else parse_json(sys.stdin.read()))
            else:result=query_command(a,db,sys.stdin.read())
    print(json.dumps(result,ensure_ascii=False,sort_keys=True,allow_nan=False))
    if isinstance(result,Hits):
        # The list on stdout keeps its form. This text names the total, the steps and the way to the rest.
        print(search_text(result),file=sys.stderr)


if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError,sqlite3.Error) as e:
        record_stop(e)
        sys.exit(str(e))
