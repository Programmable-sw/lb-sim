import csv,gzip,hashlib,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-barre-dequeue-tune-20261122');PREV=P.parent/'dcqcn-dequeue-retune-20261122'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
specs=json.loads((P/'CASES.json').read_text())+json.loads((P/'EXTRA_CASES.json').read_text());profiles=json.loads((P/'PROFILES.json').read_text());selected=json.loads((P/'SELECTION.json').read_text())['chosen']
rows=[];checks=[];traffic={}
for x in specs:
 d=P/x['name'];o=d/'run';run=json.loads((o/'RUN.json').read_text());r=json.loads((o/'METRICS.json').read_text());cfg=profiles[x['profile']];args=run['argv'];opts=dict(zip(args[1::2],args[2::2]))
 assert json.loads((o/'STATUS.json').read_text())['exit_code']==0
 assert run['binary_sha256']==sha(P/'htsim_pretrim') and run['traffic_sha256']==sha(d/'TRAFFIC.csv')
 key=(x['senders'],x['qps'],x['seed'])
 traffic.setdefault(key,run['traffic_sha256']);assert traffic[key]==run['traffic_sha256']
 for f,k in [('--dcqcn-cnp-us','cnp'),('--dcqcn-decrease-us','dec'),('--dcqcn-recovery-us','T'),('--dcqcn-ai-gbps','ai'),('--dcqcn-hai-gbps','hai'),('--dcqcn-min-dec-percent','keep')]:assert float(opts[f])==cfg[k]
 for f,v in [('--leaf-ecn-kmin-kib',250),('--leaf-ecn-kmax-kib',1500),('--spine-ecn-kmin-kib',250),('--spine-ecn-kmax-kib',1500),('--ecn-pmax',1),('--dcqcn-alpha-initial',1),('--dcqcn-alpha-us',1),('--dcqcn-g',1/256),('--dcqcn-initial-rate-gbps',20),('--dcqcn-fast-cycles',1)]:assert float(opts[f])==v
 assert opts['--dcqcn-first-cnp-initialize']=='off' and opts['--dcqcn-clamp-target']=='off'
 found=False
 for line in gzip.open(o/'trace.jsonl.gz','rt'):
  if '"event":"resolved_config"'in line:
   e=json.loads(line)
   if 'ecn_queue_sample'in e:
    assert e['ecn_queue_sample']=='post_dequeue_data_memory_bytes';found=True;break
 assert found and r['physical_pass'] and r['all_sources_active_tail'] and r['all_initial20']
 assert r['n_qp']==x['senders']*x['qps']
 rows.append(dict(**x,**cfg,**{k:r[k]for k in ['qmean','qstd','qzero','out','jain','pfc','rto_events','retransmit_events','queue_pass','fair_last5ms']},directory=str(d),reused=False))
 checks.append(dict(case=x['name'],exit_zero=True,binary_matches=True,traffic_matches=True,effective_parameters_match=True,post_dequeue=True,physical_pass=True,all_sources_active_tail=True))
# The seed41 baseline comes from identical-source runs with identical traffic and horizon.
assert sha(P/'htsim_pretrim')==sha(PREV/'htsim_pretrim')
for s in (2,4):
 for q in (1,5,10):
  d=PREV/f's{s}_q{q}_E';r=json.loads((d/'keep90/METRICS.json').read_text());run=json.loads((d/'keep90/RUN.json').read_text());candidate=P/f'validate_{selected}_s{s}q{q}_seed41'/'TRAFFIC.csv';assert (d/'TRAFFIC.csv').read_bytes()==candidate.read_bytes().replace(b'\r\n',b'\n');assert list(csv.DictReader((d/'TRAFFIC.csv').open()))==list(csv.DictReader(candidate.open()))
  curves=np.load(d/'keep90/CURVES.npz');tx=curves['tx'];n=s*q;last=tx[-50:].reshape(5,10,n).mean(axis=1)
  assert r['physical_pass'] and np.all(tx[-10:].sum(axis=0)>0)
  x=dict(name=f'reused_default_s{s}q{q}_seed41',stage='validate',profile='default',senders=s,qps=q,seed=41,end_us=r['end_us'])
  rows.append(dict(**x,**profiles['default'],**{k:r[k]for k in ['qmean','qstd','qzero','out','jain','pfc','queue_pass']},rto_events=None,retransmit_events=None,fair_last5ms=bool(np.all((last>=.95*400/n)&(last<=1.05*400/n))),directory=str(d),reused=True))
with (P/'RESULTS.csv').open('w')as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
(P/'VERIFICATION.json').write_text(json.dumps(dict(new_cases=len(specs),matched_reused_defaults=6,binary_sha256=sha(P/'htsim_pretrim'),checks=checks,notes=['No global defaults changed','Reused baseline traffic matches every CSV field and normalized bytes; historical LF and new CRLF differ, so raw traffic hashes are not falsely claimed identical across those files','Full within-horizon delivery is not required for sustained flows','Reused default RTO/retransmit counters omitted rather than invented']),indent=2))
val=[r for r in rows if r['stage'] in ('validate','extra')];pairs=[]
for s,q,seed in [(s,q,41)for s in (2,4)for q in (1,5,10)]+[(4,q,42)for q in (1,10)]+[(2,10,42),(4,5,42)]:
 a=next(r for r in val if (r['senders'],r['qps'],r['seed'],r['profile'])==(s,q,seed,selected));b=next(r for r in val if (r['senders'],r['qps'],r['seed'],r['profile'])==(s,q,seed,'default'))
 pairs.append(dict(senders=s,qps_per_sender=q,seed=seed,candidate=selected,candidate_qstd=a['qstd'],default_qstd=b['qstd'],candidate_egress=a['out'],default_egress=b['out'],candidate_jain=a['jain'],default_jain=b['jain'],candidate_fair_last5ms=a['fair_last5ms'],default_fair_last5ms=b['fair_last5ms']))
(P/'PAIRED_COMPARISON.json').write_text(json.dumps(pairs,indent=2))
labels=[f"{r['senders']}x{r['qps_per_sender']} QP / seed{r['seed']}"for r in pairs];ix=np.arange(len(pairs));fig,axes=plt.subplots(1,3,figsize=(16,5),layout='constrained')
for ax,metric,title in [(axes[0],'qstd','Queue std (KiB)'),(axes[1],'egress','Egress (Gbps)'),(axes[2],'jain','Jain of mean actual QP rates')]:
 for off,who,color in [(-.18,'default','gray'),(.18,'candidate','tab:blue')]:ax.barh(ix+off,[r[f'{who}_{metric}']for r in pairs],height=.35,label='default'if who=='default'else selected,color=color)
 ax.set_yticks(ix,labels);ax.invert_yaxis();ax.set_title(title);ax.legend();ax.grid(axis='x',alpha=.2)
 if metric=='egress':ax.set_xlim(380,401)
 if metric=='jain':ax.set_xlim(.98,1)
fig.suptitle('BARRE-range parameter tuning | post-dequeue ECN 250/1500 KiB | last25ms')
fig.savefig(P/'VALIDATION.png',dpi=160)
print('VERIFIED',len(specs),'new cases + 6 matched baseline cases; selected',selected,profiles[selected])
for r in pairs:print(json.dumps(r))
