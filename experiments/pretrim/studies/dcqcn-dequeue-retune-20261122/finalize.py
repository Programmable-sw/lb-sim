import csv,gzip,hashlib,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-dequeue-retune-20261122')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
rows=[];summary={};checks=[];profiles=json.loads((P/'PLAN.json').read_text())['profiles']
for s in (2,4):
 for q in (1,5,10):
  ref=None;traffic=None
  for k in 'ABCDE':
   d=P/f's{s}_q{q}_{k}';o=d/'keep90';run=json.loads((o/'RUN.json').read_text());opts=dict(zip(run['argv'][1::2],run['argv'][2::2]));r=json.loads((o/'METRICS.json').read_text())
   assert json.loads((o/'STATUS.json').read_text())['exit_code']==0
   assert run['binary_sha256']==sha(P/'htsim_pretrim')
   assert run['traffic_sha256']==sha(d/'TRAFFIC.csv')
   if traffic is None:traffic=run['traffic_sha256']
   assert traffic==run['traffic_sha256']
   cfg=profiles[k]
   for flag,key,factor in [('--dcqcn-recovery-us','recovery_us',1),('--dcqcn-ai-gbps','ai_mbps',.001),('--dcqcn-hai-gbps','hai_mbps',.001),('--dcqcn-cnp-us','cnp_us',1)]:assert abs(float(opts[flag])-cfg[key]*factor)<1e-10
   opts.setdefault('--dcqcn-clamp-target','off')
   invariant={a:b for a,b in opts.items()if a not in ['--traffic-csv','--group','--dcqcn-recovery-us','--dcqcn-ai-gbps','--dcqcn-hai-gbps','--dcqcn-cnp-us']}
   if ref is None:ref=invariant
   assert ref==invariant
   found=False
   for line in gzip.open(o/'trace.jsonl.gz','rt'):
    if '"event":"resolved_config"'in line:
     e=json.loads(line)
     if 'ecn_queue_sample'in e:
      assert e['ecn_queue_sample']=='post_dequeue_data_memory_bytes';found=True;break
   assert found and r['physical_pass'] and r['all_initial20'] and r['n_qp']==s*q
   rows.append(dict(senders=s,qps_per_sender=q,profile=k,**{n:r[n]for n in ['n_qp','qmean','qstd','qzero','out','jain','pfc','queue_pass','end_us']},**cfg))
   summary[f's{s}_q{q}_{k}']=r
   checks.append(dict(case=d.name,exit_zero=True,same_binary=True,matched_traffic=True,matched_non_tuned_options=True,post_dequeue_confirmed=True,physical_pass=True))
(P/'SUMMARY.json').write_text(json.dumps(summary,indent=2))
with (P/'RESULTS.csv').open('w')as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
(P/'VERIFICATION.json').write_text(json.dumps(dict(cases=len(checks),checks=checks,binary_sha256=sha(P/'htsim_pretrim'),scope='seed41; sustained incast only; current-source comparison; not an isolated ECN-only ablation'),indent=2))
fig,axes=plt.subplots(1,2,figsize=(11,5),layout='constrained')
for ax,metric,title,fmt in [(axes[0],'qstd','Queue std (KiB), last 25ms','.1f'),(axes[1],'out','Egress (Gbps), last 25ms','.2f')]:
 vals=np.array([[next(r[metric]for r in rows if r['senders']==s and r['qps_per_sender']==q and r['profile']==k)for k in 'ABCDE']for s in (2,4)for q in (1,5,10)])
 im=ax.imshow(vals,aspect='auto',cmap='YlOrRd'if metric=='qstd'else 'YlGn',vmin=0 if metric=='qstd'else 390,vmax=None if metric=='qstd'else 400)
 ax.set_xticks(range(5),['A','B','C','D','E default']);ax.set_yticks(range(6),[f'{s} senders x {q} QP'for s in (2,4)for q in (1,5,10)]);ax.set_title(title)
 for i in range(6):
  for j in range(5):ax.text(j,i,format(vals[i,j],fmt),ha='center',va='center',fontsize=9)
 fig.colorbar(im,ax=ax,shrink=.7)
fig.suptitle('Current post-dequeue ECN | seed 41 | K=250/1500 KiB')
fig.savefig(P/'COMPARISON.png',dpi=160)
print('VERIFIED',len(checks),'cases')
for k in 'ABCDE':
 rs=[r for r in rows if r['profile']==k]
 print(k,'worst qstd',round(max(r['qstd']for r in rs),3),'min egress',round(min(r['out']for r in rs),3),'min Jain',round(min(r['jain']for r in rs),6))
