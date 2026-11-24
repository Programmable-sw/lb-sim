import json,run
run.PROFILES={f'T{t}':dict(run.BASELINE,T=t)for t in (20,30,40,60)}
x=next(x for x in json.loads((run.P/'CASES.json').read_text())if x['name']=='compare_T20_s4q10_seed42')
run.execute(x)
