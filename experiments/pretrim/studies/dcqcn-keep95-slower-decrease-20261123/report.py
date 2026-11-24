import csv,hashlib,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-keep95-slower-decrease-20261123');OLD=P.parent/'dcqcn-recovery-20-40-20261122';sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
specs=json.loads((P/'CASES.json').read_text())+json.loads((P/'EXTRA_AI_CASES.json').read_text())+json.loads((P/'EXTRA_CONTROL_CASES.json').read_text());profiles=json.loads((P/'PROFILES.json').read_text());profiles.update(json.loads((P/'EXTRA_AI_PROFILES.json').read_text()));sel=json.loads((P/'SELECTION.json').read_text());chosen=sel['chosen'];cfg=profiles[chosen];rows=[];checks=[];matched={}
def first5(a):
 return next((i for i in range(len(a)-4)if all(a[i:i+5])),None)
for x in specs:
 d=P/x['name'];o=d/'run';r=json.loads((o/'METRICS.json').read_text());run=json.loads((o/'RUN.json').read_text());c=run['argv'];opts=dict(zip(c[1::2],c[2::2]));v=profiles[x['profile']]
 assert json.loads((o/'STATUS.json').read_text())['exit_code']==0 and r['physical_pass'] and r['all_sources_active_tail']
 assert run['binary_sha256']==sha(P/'htsim_pretrim') and run['traffic_sha256']==sha(d/'TRAFFIC.csv')
 for flag,key in [('--dcqcn-min-dec-percent','keep'),('--dcqcn-recovery-us','T'),('--dcqcn-decrease-us','dec'),('--dcqcn-cnp-us','cnp'),('--dcqcn-ai-gbps','ai'),('--dcqcn-hai-gbps','hai')]:assert float(opts[flag])==v[key]
 for flag,value in [('--ecn-pmax',1),('--leaf-ecn-kmin-kib',250),('--leaf-ecn-kmax-kib',1500),('--spine-ecn-kmin-kib',250),('--spine-ecn-kmax-kib',1500),('--dcqcn-g',1/256),('--dcqcn-alpha-us',1),('--dcqcn-initial-rate-gbps',20),('--dcqcn-alpha-initial',1)]:assert float(opts[flag])==value
 assert opts['--dcqcn-first-cnp-initialize']=='off' and opts['--dcqcn-clamp-target']=='off'
 key=(x['senders'],x['qps'],x['seed']);matched.setdefault(key,run['traffic_sha256']);assert matched[key]==run['traffic_sha256']
 a=np.load(o/'CURVES.npz');out=a['egress'].reshape(-1,10).mean(axis=1)
 rows.append(dict(**x,**v,**{k:r[k]for k in ['qmean','qstd','qmin','qmax','qzero','out','jain','fair_last5ms','queue_pass','pfc','rto_events','retransmit_events']},actual_cut_mean_percent=r.get('actual_cut_mean_percent'),actual_cut_max_percent=r.get('actual_cut_max_percent'),cuts_at_5pct_cap_fraction=r.get('cuts_at_5pct_cap_fraction'),first5ms_full_start_ms=first5(out>=396),directory=str(d),reused=o.is_symlink()))
 checks.append(dict(case=x['name'],physical_pass=True,all_sources_active=True,traffic_matches=True,parameters_match=True,binary_matches=True))
with (P/'RESULTS.csv').open('w')as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
assert sha(P/'htsim_pretrim')==sha(OLD/'htsim_pretrim')
pairs=[]
for s,q in [(4,1),(2,10),(4,10)]:
 for seed in (41,42):
  new=next(r for r in rows if (r['stage'],r['senders'],r['qps'],r['seed'])==('validate',s,q,seed));d=OLD/f"compare_T{cfg['T']}_s{s}q{q}_seed{seed}";old=json.loads((d/'run/METRICS.json').read_text());assert sha(d/'TRAFFIC.csv')==matched[(s,q,seed)]
  pairs.append(dict(senders=s,qps=q,seed=seed,reference='retain98_D2_AI10_same_T',new_qstd=new['qstd'],old_qstd=old['qstd'],new_out=new['out'],old_out=old['out'],new_qmean=new['qmean'],old_qmean=old['qmean'],new_jain=new['jain'],old_jain=old['jain']))
for r in [r for r in rows if r['stage'] in ('control','extra_control')]:
 new=next(x for x in rows if (x['stage'],x['senders'],x['qps'],x['seed'])==('validate',r['senders'],r['qps'],r['seed']))
 pairs.append(dict(senders=r['senders'],qps=r['qps'],seed=r['seed'],reference=r['profile'],new_qstd=new['qstd'],old_qstd=r['qstd'],new_out=new['out'],old_out=r['out'],new_qmean=new['qmean'],old_qmean=r['qmean'],new_jain=new['jain'],old_jain=r['jain']))
(P/'PAIRED_COMPARISON.json').write_text(json.dumps(pairs,indent=2))

default_pairs=[]
for new in [r for r in rows if r['stage']=='validate']:
 s,q,seed=new['senders'],new['qps'],new['seed']
 if seed==41:o=P.parent/'dcqcn-dequeue-retune-20261122'/f's{s}_q{q}_E'/'keep90'
 elif s==2:o=P.parent/'dcqcn-barre-dequeue-tune-20261122'/f'extra_default_s{s}q{q}_seed{seed}'/'run'
 else:o=P.parent/'dcqcn-barre-dequeue-tune-20261122'/f'validate_default_s{s}q{q}_seed{seed}'/'run'
 old=json.loads((o/'METRICS.json').read_text());rr=json.loads((o/'RUN.json').read_text());assert old['physical_pass']and rr['binary_sha256']==sha(P/'htsim_pretrim')
 assert list(csv.DictReader((o.parent/'TRAFFIC.csv').open()))==list(csv.DictReader((Path(new['directory'])/'TRAFFIC.csv').open()))
 default_pairs.append(dict(senders=s,qps=q,seed=seed,new_qstd=new['qstd'],default_qstd=old['qstd'],new_out=new['out'],default_out=old['out'],new_jain=new['jain'],default_jain=old['jain']))
(P/'CURRENT_DEFAULT_COMPARISON.json').write_text(json.dumps(default_pairs,indent=2))

(P/'VERIFICATION.json').write_text(json.dumps(dict(cases=len(rows),new_cases=sum(not r['reused']for r in rows),reused=sum(r['reused']for r in rows),checks=checks,binary_sha256=sha(P/'htsim_pretrim'),notes=['Paired98 reference hasD2/AI10: full candidate comparison, not isolated retention effect','same_T_AI_D2 control isolates decrease interval atkeep95','same_T_D_AI10 control isolatesAI atkeep95 when available','No global default changes','first5ms full criterion is transient duration, not permanent convergence']),indent=2))
labels=[f"{r['senders']}x{r['qps']} seed{r['seed']} / {r['reference']}"for r in pairs];ix=np.arange(len(pairs));fig,axes=plt.subplots(1,3,figsize=(17,7),layout='constrained')
for ax,key,title in [(axes[0],'qstd','Tail queue std KiB'),(axes[1],'out','Tail egress Gbps'),(axes[2],'qmean','Tail queue mean KiB')]:
 for off,who,color in [(-.18,'old','gray'),(.18,'new','tab:blue')]:ax.barh(ix+off,[r[f'{who}_{key}']for r in pairs],height=.35,label='reference'if who=='old'else chosen,color=color)
 ax.set_yticks(ix,labels,fontsize=8);ax.invert_yaxis();ax.set_title(title);ax.grid(axis='x',alpha=.2);ax.legend()
 if key=='out':ax.set_xlim(380,401)
fig.savefig(P/'COMPARISON.png',dpi=140)
print('VERIFIED',len(rows),'cases; selected',chosen,cfg)
for r in pairs:print(json.dumps(r))
