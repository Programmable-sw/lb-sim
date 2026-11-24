import csv,hashlib,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-recovery-20-40-20261122')
specs=json.loads((P/'CASES.json').read_text());rows=[];checks=[];reference={}
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def first5(a):
 for i in range(len(a)-4):
  if all(a[i:i+5]):return i
 return None
for x in specs:
 d=P/x['name'];o=d/'run';r=json.loads((o/'METRICS.json').read_text());run=json.loads((o/'RUN.json').read_text());args=run['argv'];opts=dict(zip(args[1::2],args[2::2]));T=int(x['profile'][1:]);n=x['senders']*x['qps']
 assert json.loads((o/'STATUS.json').read_text())['exit_code']==0
 assert run['binary_sha256']==sha(P/'htsim_pretrim') and run['traffic_sha256']==sha(d/'TRAFFIC.csv')
 assert float(opts['--dcqcn-recovery-us'])==T
 for k,v in [('--dcqcn-ai-gbps',.01),('--dcqcn-hai-gbps',.05),('--dcqcn-cnp-us',1),('--dcqcn-decrease-us',2),('--dcqcn-min-dec-percent',98)]:assert float(opts[k])==v
 key=(x['senders'],x['qps'],x['seed'])
 invariant={k:v for k,v in opts.items()if k not in ['--dcqcn-recovery-us','--traffic-csv','--group']}
 ref=reference.setdefault(key,(invariant,run['traffic_sha256']));assert ref==(invariant,run['traffic_sha256'])
 assert r['physical_pass'] and r['all_sources_active_tail'] and r['pfc']==r['rto_events']==r['retransmit_events']==0
 a=np.load(o/'CURVES.npz');queue=a['queue'];egress=a['egress'];qms=queue.reshape(-1,1000);outms=egress.reshape(-1,10).mean(axis=1)
 assert len(qms)==len(outms);fast=first5(outms>=396);stable=first5((outms>=396)&(qms.std(axis=1)<=15))
 above=np.flatnonzero(queue>250);start=int(above[0])if len(above)else None;seg=queue[start:start+10000]if start is not None else np.array([])
 row=dict(senders=x['senders'],qps_per_sender=x['qps'],n_qp=n,seed=x['seed'],recovery_us=T,queue_mean_kib=r['qmean'],queue_std_kib=r['qstd'],egress_gbps=r['out'],jain=r['jain'],fair_last5ms=r['fair_last5ms'],first_5ms_egress396_start_ms=fast,first_5ms_egress396_queue_std15_start_ms=stable,first_above_kmin_ms=None if start is None else start/1000,post_cross_10ms_peak_kib=None if not len(seg)else float(seg.max()),post_cross_10ms_overshoot_above_kmin_kib=None if not len(seg)else float(seg.max()-250),post_cross_10ms_complete=len(seg)==10000,queue_pass=r['queue_pass'],reused=T==60,directory=str(d))
 rows.append(row);checks.append(dict(case=x['name'],matched_traffic=True,only_recovery_differs=True,physical_pass=True,exit_zero=True,same_binary=True))
with (P/'RESULTS.csv').open('w')as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
(P/'VERIFICATION.json').write_text(json.dumps(dict(cases=len(rows),new_cases=18,reused=6,binary_sha256=sha(P/'htsim_pretrim'),checks=checks,definitions=dict(first5='First5 consecutive1ms windows; a transient duration criterion, not permanent convergence',queue='1us sampled post-dequeue waiting data memory',overshoot='maximum sampled queue minus Kmin in first10ms after first sampled crossing; omitted if no crossing')),indent=2))
fig,axes=plt.subplots(3,4,figsize=(17,10),layout='constrained')
for i,(s,q)in enumerate([(4,1),(2,10),(4,10)]):
 for j,(metric,title)in enumerate([('queue_std_kib','Tail queue std KiB'),('egress_gbps','Tail egress Gbps'),('first_5ms_egress396_start_ms','First5ms >=396Gbps start (ms)'),('post_cross_10ms_peak_kib','First10ms after Kmin: peak KiB')]):
  ax=axes[i,j]
  for seed in (41,42):
   rs=sorted([r for r in rows if (r['senders'],r['qps_per_sender'],r['seed'])==(s,q,seed)],key=lambda r:r['recovery_us'])
   ax.plot([r['recovery_us']for r in rs],[np.nan if r[metric]is None else r[metric]for r in rs],marker='o',label=f'seed{seed}')
  ax.set_title(f'{s} senders x{q} QP\n'+title,fontsize=10);ax.set_xticks([20,30,40,60]);ax.set_xlabel('Recovery us');ax.grid(alpha=.3);ax.legend()
fig.savefig(P/'COMPARISON.png',dpi=150)
print('VERIFIED',len(rows),'cases:18new+6reused; only recovery timer varies; all physical checks passed')
for r in rows:print(json.dumps({k:v for k,v in r.items()if k not in ['directory']}))
