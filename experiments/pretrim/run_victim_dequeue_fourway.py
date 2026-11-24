"""Matched 200G/200us victim comparison with frozen dequeue ECN and four trim policies."""
import concurrent.futures
import gzip
import json
import shlex
import shutil
from pathlib import Path
from build import BASE,sha
from experiment_io import run,write_csv
from run_regular import save
from run_ingress_margin_rho import inspect

PARENT=BASE/'results/victim-rho-dequeue-ecn-20261119'
OUT=BASE/'results/victim-dequeue-fourway-c200-d200-20261119'
STRATEGIES=['B0','A0','R25','R05']
LABELS={'B0':'No trim','A0':'Direct trim (K=0, PAUSE gated)','R25':'rho=0.25','R05':'rho=0.05'}


def read(p):return json.loads(p.read_text())


def prepare():
 if (OUT/'FROZEN.json').exists():return read(OUT/'FROZEN.json')['tasks']
 OUT.mkdir();shutil.copy2(PARENT/'htsim_pretrim',OUT/'htsim_pretrim');shutil.copy2(PARENT/'BUILD_IDENTITY.json',OUT/'BUILD_IDENTITY.json')
 parent=read(PARENT/'FROZEN.json')['tasks'];tasks=[]
 for s in STRATEGIES:
  ref=next(t for t in parent if t['consume_gbps']==200 and t['pause_duration_us']==200 and t['strategy']==('B0'if s=='A0'else s))
  d=OUT/s;d.mkdir();shutil.copy2(Path(ref['directory'])/'TRAFFIC.csv',d/'TRAFFIC.csv')
  cmd=ref['argv'].copy();cmd[0]=str(OUT/'htsim_pretrim');cmd[cmd.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
  if s=='A0':cmd[cmd.index('--trim-threshold')+1]='0'
  t=dict(ref,strategy=s,directory=str(d),argv=cmd,command=shlex.join(cmd),label=LABELS[s],rho=.25 if s=='R25'else .05 if s=='R05'else None,
         trim_threshold_kib='off'if s=='B0'else 0 if s=='A0'else 100,binary_sha256=sha(OUT/'htsim_pretrim'),nack_semantics='ordinary')
  assert sha(d/'TRAFFIC.csv')==ref['traffic_sha256'];save(d/'TASK.json',t);tasks.append(t)
 def invariants(t):
  a=t['argv'][1:];return {k:v for k,v in zip(a[::2],a[1::2])if k not in ['--traffic-csv','--trim-threshold','--trim-ingress-rho']}
 assert all(invariants(t)==invariants(tasks[0])for t in tasks)
 assert len({t['traffic_sha256']for t in tasks})==1
 save(OUT/'FROZEN.json',dict(tasks=tasks,hosts=128,lb='ops',seed=41,consume_gbps=200,pause_duration_us=200,
                            source_snapshot=str(PARENT/'source_snapshot'),meaning_of_direct_trim='new full packets trimmed whenever actual downstream PFC PAUSE is active; K=0; already queued packets unchanged'))
 shutil.copy2(__file__,OUT/'reproduce.py');return tasks


def execute(t):
 d=Path(t['directory'])
 if (d/'RHO_RESULT.json').exists():return read(d/'RHO_RESULT.json')
 r=inspect(t,run(t));n=read(d/'NATIVE_SUMMARIES.json');b=n['budget_status'];s=n['summary']
 assert b['run_valid'] and b['final_drained'] and b['headroom_violations']==b['admission_drops']==0
 assert s['control_drops']==s['control_process_dropped']==0
 c=next(e for e in read(d/'RESOLVED_CONFIG.json')if e['event']=='resolved_config');assert c['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
 if t['strategy']=='A0':
  first=None
  for l in gzip.open(d/'trace.jsonl.gz','rt'):
   if '"event":"trim"'in l:first=json.loads(l)['time_us'];break
  r['first_trim_us']=first
 # The other three exact experiments were also run in the parent matrix.
 if t['strategy']!='A0':
  old=read(PARENT/f"victim-c200-d200-{t['strategy']}"/'RHO_RESULT.json')
  for k in ['blocked_long_mean_us','blocked_short_mean_us','victim_long_mean_us','victim_short_mean_us','fabric_pause_link_us','trimmed_packets','retransmit_bytes']:
   assert r[k]==old[k],(t['strategy'],k,r[k],old[k])
  r['matches_parent_matrix']=True
 save(d/'RHO_RESULT.json',r);return r


def report(rows):
 rows=sorted(rows,key=lambda r:STRATEGIES.index(r['strategy']));write_csv(OUT/'RESULTS.csv',rows)
 metrics=[('a2a_a_jct_us','A2A-A JCT (us)'),('a2a_b_jct_us','A2A-B JCT (us)'),('victim_long_mean_us','受害长流平均FCT (us)'),('victim_short_mean_us','受害短流平均FCT (us)'),('blocked_long_mean_us','受阻长流平均FCT (us)'),('blocked_short_mean_us','受阻短流平均FCT (us)'),('fabric_pause_link_us','Fabric暂停 (link-us)'),('trimmed_packets','Trim次数'),('duplicate_trims','重复Trim次数'),('retransmit_bytes','重传字节'),('valid_nacks','有效NACK'),('blocked_long_qps_nack_cwnd_floor','NACK减窗降至1包的受阻长流QP数')]
 by={r['strategy']:r for r in rows};lines=['# 新版出队ECN：200Gbps消费、持续200us，四方案对照','',f'完成并验证{len(rows)}/4点；128主机，OPS，seed41，同流量、同二进制。',
  '', '直接裁剪=A0：收到NIC PFC且出口实际暂停时，对每个新到完整包裁剪，固定K=0；不会撤销既有排队包。ρ策略保持实时PAUSE门控、实时margin及K=ρx/(1+1/8)。',
  '四个点均重新运行，B0/R25/R05与此前新版ECN矩阵对应点的关键指标精确一致。','',
  '|指标|No trim|直接裁剪 K=0|ρ=0.25|ρ=0.05|','|---|---|---|---|---|']
 for k,title in metrics:
  vals=[by.get(s,{}).get(k)for s in STRATEGIES];lines.append('|'+ '|'.join([title]+['待完成'if v is None else f'{v:.2f}'if isinstance(v,float)else str(v)for v in vals])+'|')
 (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')


def main():
 tasks=prepare();rows=[];save(OUT/'PROGRESS.json',dict(completed=0,total=4,status='running'))
 with concurrent.futures.ThreadPoolExecutor(max_workers=4)as pool:
  fs={pool.submit(execute,t):t for t in tasks}
  for f in concurrent.futures.as_completed(fs):
   r=f.result();rows.append(r);report(rows);save(OUT/'PROGRESS.json',dict(completed=len(rows),total=4,status='complete'if len(rows)==4 else'running'));print('DONE',r['strategy'],flush=True)
 assert len(rows)==4
 print('COMPLETE_VALID 4',flush=True)

if __name__=='__main__':main()
