import json,csv,hashlib
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=(Path(__file__).resolve().parents[2] / 'results/dcqcn-extra-stability-20261124')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
specs=json.loads((P/'CASES.json').read_text());profiles=json.loads((P/'PROFILES.json').read_text());rows=[];pairs=[]
for s in specs:
 d=P/s['name'];o=d/'run';r=json.loads((o/'METRICS.json').read_text());run=json.loads((o/'RUN.json').read_text());a=run['argv'];opts=dict(zip(a[1::2],a[2::2]));v=profiles[s['profile']]
 assert json.loads((o/'STATUS.json').read_text())['exit_code']==0
 assert r['physical_pass'] and r['all_sources_active_tail'] and r['pfc']==r['rto_events']==r['retransmit_events']==0
 assert run['binary_sha256']==sha(P/'htsim_pretrim') and run['traffic_sha256']==sha(d/'TRAFFIC.csv')
 for flag,key in [('--dcqcn-min-dec-percent','keep'),('--dcqcn-recovery-us','T'),('--dcqcn-decrease-us','dec'),('--dcqcn-ai-gbps','ai'),('--dcqcn-hai-gbps','hai'),('--dcqcn-cnp-us','cnp')]:assert float(opts[flag])==v[key]
 for f,value in [('--leaf-ecn-kmin-kib',250),('--leaf-ecn-kmax-kib',1500),('--spine-ecn-kmin-kib',250),('--spine-ecn-kmax-kib',1500),('--ecn-pmax',1),('--dcqcn-initial-rate-gbps',20)]:assert float(opts[f])==value
 row=dict(**s,**v,**{k:r[k] for k in ('qstd','qmean','qzero','qmax','out','out_std','jain','pfc','rto_events','retransmit_events')});rows.append(row)
 if s['stage']!='validate':continue
 n,q,seed=s['senders'],s['qps'],s['seed']
 if seed==41:ref=P.parent/'dcqcn-dequeue-retune-20261122'/f's{n}_q{q}_E'/'keep90'
 elif n==2:ref=P.parent/'dcqcn-barre-dequeue-tune-20261122'/f'extra_default_s{n}q{q}_seed{seed}'/'run'
 else:ref=P.parent/'dcqcn-barre-dequeue-tune-20261122'/f'validate_default_s{n}q{q}_seed{seed}'/'run'
 rr=json.loads((ref/'RUN.json').read_text());m=json.loads((ref/'METRICS.json').read_text())
 assert rr['binary_sha256']==run['binary_sha256']
 assert list(csv.DictReader((ref.parent/'TRAFFIC.csv').open()))==list(csv.DictReader((d/'TRAFFIC.csv').open()))
 pairs.append(dict(profile=s['profile'],senders=n,qps=q,seed=seed,qstd=r['qstd'],default_qstd=m['qstd'],out=r['out'],default_out=m['out'],jain=r['jain'],default_jain=m['jain']))
with (P/'RESULTS.csv').open('w')as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
(P/'CURRENT_DEFAULT_COMPARISON.json').write_text(json.dumps(pairs,indent=2))
(P/'VERIFICATION.json').write_text(json.dumps(dict(cases=len(rows),all_physical_checks_pass=True,all_parameters_verified=True,default_traffic_and_binary_match=True,default_changed=False),indent=2))
text=['# 追加 DCQCN 稳定性筛选','', '固定出队ECN 250/1500 KiB、pmax=1、CNP=1us；比较8个新组合，两个候选各验证三种场景、两个种子。长窗口统计最后25ms。项目默认未修改。','', '| 参数组合 | 场景 | seed | 队列std KiB | 默认std KiB | 吞吐 Gbps | 默认吞吐 |','|---|---|---:|---:|---:|---:|---:|']
for r in pairs:text.append(f"| {r['profile']} | {r['senders']}×{r['qps']} | {r['seed']} | {r['qstd']:.2f} | {r['default_qstd']:.2f} | {r['out']:.3f} | {r['default_out']:.3f} |")
text+=['','AI/HAI的参数名A10/H20表示10/20 Mbps；K95表示每次降速至少保留95%，并非每次固定下降5%。','', '所有新组合均通过物理约束检查，PFC/RTO/重传为0。两种子、持续incast的结果不代表所有流量模型。']
(P/'COMPARISON.md').write_text('\n'.join(text)+'\n')
fig,axes=plt.subplots(1,2,figsize=(15,7),layout='constrained');ys=range(len(pairs));labels=[f"{r['profile']} {r['senders']}x{r['qps']} seed{r['seed']}"for r in pairs]
for ax,key,default,title in [(axes[0],'qstd','default_qstd','Tail queue std KiB'),(axes[1],'out','default_out','Tail egress Gbps')]:
 ax.barh([i-.18 for i in ys],[r[default]for r in pairs],height=.35,label='Project default',color='gray');ax.barh([i+.18 for i in ys],[r[key]for r in pairs],height=.35,label='Candidate');ax.set_yticks(list(ys),labels,fontsize=7);ax.invert_yaxis();ax.set_title(title);ax.legend();ax.grid(axis='x',alpha=.2)
axes[1].set_xlim(0,410);fig.savefig(P/'COMPARISON.png',dpi=140)
print(json.dumps(pairs,indent=2));print('VERIFIED',len(rows))
