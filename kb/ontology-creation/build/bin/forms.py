import json,sqlite3,sys
con=sqlite3.connect(sys.argv[1])
rows=con.execute("""select lf.normalized, mf.meaning_id, m.domain_id, mf.form_type, m.entity_id from lexical_form lf join meaning_form mf using(form_id)
 join current_meaning m using(meaning_id)""").fetchall()
F={}
for n,mid,dom,ft,eid in rows: F.setdefault(n,[]).append([mid,dom,ft,eid])
titles=[t for (t,) in con.execute("select title from source_document")]
json.dump({'forms':F,'titles':titles},open(sys.argv[2],'w'))
print(len(F))
