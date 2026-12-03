"""Resolve immutable rule-backed resource dependencies and replay their original rules."""
from knowledge import infer
from resource_store import require


def contract(db, resource):
    # UNION bounds traversal even if an invalid cyclic dependency was imported.
    nodes=db.execute("""
        WITH RECURSIVE linked(resource_id,revision) AS (
          VALUES(?,?)
          UNION
          SELECT edge.target_id,edge.target_revision FROM linked
          JOIN resource_link edge USING(resource_id,revision)
          JOIN resource_rule child ON child.resource_id=edge.target_id AND child.revision=edge.target_revision
          WHERE edge.relation='depends_on'
        )
        SELECT linked.resource_id,linked.revision,rule.* FROM linked
        JOIN resource_rule pin USING(resource_id,revision)
        JOIN rule_version rule ON rule.rule_id=pin.rule_id AND rule.version=pin.rule_version
        ORDER BY rule.rule_id,rule.version
        """,(resource['id'],resource['rev'])).fetchall()
    rules=[]
    for node in nodes:
        params=(node['rule_id'],node['version'])
        inputs=[r[0] for r in db.execute(
            'SELECT predicate FROM rule_premise WHERE rule_id=? AND version=? ORDER BY position',params)]
        rules.append(dict(resource_id=node['resource_id'],resource_rev=node['revision'],id=node['rule_id'],
                          version=node['version'],scope=node['scope'],output=node['conclusion_predicate'],
                          inputs=inputs,citation=node['cited_statement_id']))
    outputs={rule['output'] for rule in rules}
    require(len(outputs)==len(rules) and len({r['id'] for r in rules})==len(rules),
            'ambiguous dependency rule versions')
    all_derived={r[0] for r in db.execute('SELECT DISTINCT conclusion_predicate FROM rule_version')}
    leaves={name for rule in rules for name in rule['inputs']}-outputs
    require(not leaves.intersection(all_derived),'missing pinned producer for a derived predicate')
    return dict(rules=rules,primitive_inputs=sorted(leaves))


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
    by_id={r['id']:r for r in graph['rules']}
    for step in proof:
        node=by_id[step['rule']['id']]
        step['resource_pin']={'id':node['resource_id'],'rev':node['resource_rev']}
        section=db.execute('SELECT section_id,edition_id,document_id FROM citation_path WHERE statement_id=?',
                           (node['citation'],)).fetchone()
        step['citation'].update(dict(section))
    final=next(p for p in proof if p['rule']['id']==resource['rule']['id'])
    leaves={k:observations.get(k,[]) for k in graph['primitive_inputs']}
    return dict(final,derivation=proof,primitive_observations=leaves)
