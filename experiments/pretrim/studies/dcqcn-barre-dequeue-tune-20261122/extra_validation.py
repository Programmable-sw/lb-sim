import json
from run import P,make,batch
selected=json.loads((P/'SELECTION.json').read_text())['chosen']
specs=[make('extra',k,s=s,q=q,seed=42,end=50100)for s,q in [(2,10),(4,5)]for k in [selected,'default']]
(P/'EXTRA_PLAN.json').write_text(json.dumps(dict(reason='Test whether seed41 long-window improvements at20QP survive seed42, after short probes showed seed dependence',specs=specs),indent=2))
batch(specs)
(P/'EXTRA_CASES.json').write_text(json.dumps(specs,indent=2))
print('EXTRA COMPLETE',len(specs),flush=True)
