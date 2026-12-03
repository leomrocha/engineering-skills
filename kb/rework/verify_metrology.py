"""Exercise unit-bearing material, component and tolerance choices through the installed CLI."""
import json
import sys
import subprocess
from pathlib import Path

def run(package, db):
    def api(op, **args):
        result=subprocess.run([sys.executable,'-B',package/'kb/resources.py','--db',db,op],
                              input=json.dumps(args),text=True,capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return json.loads(result.stdout)
    def value(number,unit):
        return dict(value=number,unit=unit)
    results=[]
    def probe(role,goal,scope,data,expected):
        candidates=api('select',kind=role,goal=goal,scope=scope,facts=data)
        actual={row['id']:row['outcome'] for row in candidates}
        assert actual==expected, (actual,expected)
        assert all(row['provider_execution'] is False and row['source']['issuer']=='NIST' for row in candidates)
        results.append(dict(operation='select',goal=goal,facts=data,outcomes=actual))
    mat=['nist-gb-material-tungsten','nist-gb-material-zirconia']
    def material(cte,t,states):
        probe('material','screen typical expansion','material-screen-20C',dict(reference_temperature=t,maximum_typical_cte=cte),dict(zip(mat,states)))
    material(value(6,'10^-6/°C'),value(20,'°C'),['PASS','FAIL'])
    material(value(9.2,'10^-6/°C'),value(20,'°C'),['PASS','PASS'])
    material(value(6,'1/K'),value(20,'°C'),['UNKNOWN','UNKNOWN'])
    material(value(12,'10^-6/°C'),[value(20,'°C'),value(25,'°C')],['CONFLICT','CONFLICT'])
    for grade,goal,outcome in [(1,'review master-block deviation','FAIL'),(2,'review working-block deviation','PASS')]:
        probe('tolerance',goal,'historic-2in-block',dict(nominal_length=value(2,'in'),deviation=value(6,'µin')),
              {f'nist-gb-grade-{grade}':outcome})
    probe('component','choose comparator contact geometry','gage-point-layout',
          dict(interface_cross_section='square',center_hole=True),
          {'nist-gb-component-rectangular':'FAIL','nist-gb-component-square':'PASS'})
    probe('component','choose comparator contact geometry','gage-point-layout',
          dict(interface_cross_section='square',center_hole=True,load_rating=value(30,'N')),
          {'nist-gb-component-rectangular':'FAIL','nist-gb-component-square':'UNKNOWN'})
    equation='nist-gb-thermal-calculation'
    facts=dict(constant_coefficient_justified=True,alpha=value(11.5,'10^-6/°C'),length=value(100,'mm'),delta_t=value(1,'°C'))
    for outcome,scope,change in [('PASS','small-change',{}),('UNKNOWN','small-change',{'length':value(100,'m')}),
                                 ('CONFLICT','small-change',{'delta_t':[value(1,'°C'),value(2,'°C')]}),
                                 ('FAIL','small-change',{'constant_coefficient_justified':False}),
                                 ('NOT_APPLICABLE','unassessed-large-temperature-change',{})]:
        row=api('evaluate',id=equation,scope=scope,facts=dict(facts,**change))
        assert row['outcome']==outcome,row
        calculated=row.get('calculation') or {}
        if outcome=='PASS':
            assert abs(calculated['value']-1.15)<1e-12 and calculated['unit']=='µm'
        else:
            assert calculated.get('value') is None,(outcome,calculated)
        results.append(dict(operation='evaluate',resource=equation,outcome=outcome,calculation=calculated))
    return results

if __name__=='__main__':
    results=run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
    print(json.dumps(results,ensure_ascii=False,indent=2))
