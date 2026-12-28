"""Resolve immutable rule-backed resource dependencies and replay their original rules.

With the ontology layer (ontology.sql), each replayed step also carries the source passage of its cited
statement and the kb_inference_rule record of the case rule. An earlier builder used the table name inference_rule. A withdrawn case rule
is replayed too: its step carries the status, and resources.decision gives no PASS with it.
"""
from knowledge import infer
from resource_store import require


def case_rule_record(db, rule_id, version):
    """Rule record of the ontology layer for one case rule version, or None without a record."""
    names = ('kind', 'status', 'valid_from', 'valid_until', 'passage_id')
    for table in ('kb_inference_rule', 'inference_rule'):
        if db.execute('SELECT 1 FROM sqlite_schema WHERE name=?', (table,)).fetchone():
            row = db.execute(f"SELECT {','.join(names)} FROM {table} WHERE rule_id=? AND version=?", (rule_id, version)).fetchone()
            if row is not None:
                return dict(zip(names, row))
    return None


def contract(db, resource):
    # CROSS JOIN keeps the search on the keys: from each resource to its rule. UNION bounds traversal even if an invalid cyclic dependency was imported.
    nodes=db.execute("""
        WITH RECURSIVE linked(resource_id,revision) AS (
          VALUES(?,?)
          UNION
          SELECT edge.target_id,edge.target_revision FROM linked
          CROSS JOIN resource_link edge USING(resource_id,revision)
          CROSS JOIN resource_rule child ON child.resource_id=edge.target_id AND child.revision=edge.target_revision
          WHERE edge.relation='depends_on'
        )
        SELECT linked.resource_id,linked.revision,rule.* FROM linked
        CROSS JOIN resource_rule pin USING(resource_id,revision)
        CROSS JOIN rule_version rule ON rule.rule_id=pin.rule_id AND rule.version=pin.rule_version
        ORDER BY rule.rule_id,rule.version
        """,(resource['id'],resource['rev'])).fetchall()
    rules=[]
    for node in nodes:
        record=case_rule_record(db,node['rule_id'],node['version'])
        params=(node['rule_id'],node['version'])
        inputs=[r[0] for r in db.execute(
            'SELECT predicate FROM rule_premise WHERE rule_id=? AND version=? ORDER BY position',params)]
        rules.append(dict(resource_id=node['resource_id'],resource_rev=node['revision'],id=node['rule_id'],
                          version=node['version'],scope=node['scope'],output=node['conclusion_predicate'],
                          inputs=inputs,citation=node['cited_statement_id'],
                          **{k:record and record[k] for k in ('status','valid_from','valid_until')}))
    outputs={rule['output'] for rule in rules}
    require(len(outputs)==len(rules) and len({r['id'] for r in rules})==len(rules),
            'ambiguous dependency rule versions')
    all_derived={r[0] for r in db.execute('SELECT DISTINCT conclusion_predicate FROM rule_version')}
    leaves={name for rule in rules for name in rule['inputs']}-outputs
    require(not leaves.intersection(all_derived),'missing pinned producer for a derived predicate')
    return dict(rules=rules,primitive_inputs=sorted(leaves))


def keep_results(proof):
    """Name in each step the result of its premises when a withdrawn statement took it away.

    infer gives UNKNOWN for a step with a withdrawn citation, or with a citation that a withdrawn statement supersedes. It
    does not read the premises of this step."""
    computed={}
    for step in proof:
        found=step['result']
        # Another status of the citation, for example informative, keeps the UNKNOWN of infer.
        if step['applicability']=='applicable' and step['citation']['status'] in ('active','withdrawn'):
            premises={computed.get(name,value) for name,value in step['premises'].items()}
            found=next((word for word in ('CONFLICT','FAIL') if word in premises),'PASS' if premises<={'PASS'} else 'UNKNOWN')
        if found!=step['result']:
            step['result_with_withdrawn_records']=computed[step['rule']['output']]=found


def replay(db,resource,args):
    graph=contract(db,resource)
    facts=args.get('facts',{})
    require(isinstance(facts,dict),'facts must be an object')
    outputs={r[0] for r in db.execute('SELECT DISTINCT conclusion_predicate FROM rule_version')}
    require(not outputs.intersection(facts),'supplied derived fact')
    observations={k:(v if isinstance(v,list) else [v]) for k,v in facts.items() if k in graph['primitive_inputs']}
    scope=args.get('scope')
    if scope==resource['scope']:
        state='applicable'
    elif scope in (None,'','unknown'):
        state='unknown'
    elif scope=='conflict':
        state='conflict'
    else:
        state='not_applicable'
    scopes={r['scope']:state if r['scope']==resource['scope'] else 'unknown' for r in graph['rules']}
    pins={r['id']:r['version'] for r in graph['rules']}
    proof=infer(db,dict(facts=observations,scopes=scopes,rule_versions=pins),pinned_only=True)['proof']
    keep_results(proof)
    by_id={r['id']:r for r in graph['rules']}
    for step in proof:
        node=by_id[step['rule']['id']]
        step['resource_pin']={'id':node['resource_id'],'rev':node['resource_rev']}
        section=db.execute('SELECT section_id,edition_id,document_id FROM citation_path WHERE statement_id=?',
                           (node['citation'],)).fetchone()
        step['citation'].update(dict(section))
        record=case_rule_record(db,node['id'],node['version'])
        step['rule_record']=record
        if record is not None:
            step['citation']['passage_id']=record['passage_id']
    final=next(p for p in proof if p['rule']['id']==resource['rule']['id'])
    leaves={k:observations.get(k,[]) for k in graph['primitive_inputs']}
    return dict(final,derivation=proof,primitive_observations=leaves)
