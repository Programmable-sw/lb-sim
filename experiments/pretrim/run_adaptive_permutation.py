"""Same frozen adaptive algorithm, pure permutation negative-boundary screen."""
import csv,json,shlex,shutil,statistics
from pathlib import Path
import run_adaptive_threshold as runner
from build import BASE,sha
from run_regular import save
from experiment_io import write_csv

OUT=BASE/'results/adaptive-permutation-20261110'
BUILD=BASE/'results/adaptive-threshold-20261110'
INPUT=BASE/'results/three-workloads-20261110/permutation-pure'

def prepare():
 if (OUT/'FROZEN.json').exists():return json.loads((OUT/'FROZEN.json').read_text())['tasks']
 OUT.mkdir(parents=True,exist_ok=True)
 for name in ('htsim_pretrim','BUILD_IDENTITY.json'):shutil.copy2(BUILD/name,OUT/name)
 shutil.copytree(BUILD/'source_snapshot',OUT/'source_snapshot')
 shutil.copy2(__file__,OUT/'reproduce.py')
 shutil.copy2(Path(runner.__file__),OUT/'runner_snapshot.py')
 prior=next(t for t in json.loads((INPUT/'FROZEN.json').read_text())['tasks'] if t['lb']=='ops' and t['consume_gbps']==0 and t['pause_duration_us']==200 and t['strategy']=='B0')
 rows=list(csv.DictReader((Path(prior['directory'])/'TRAFFIC.csv').open()))
 assert len(rows)==128 and len({r['dst'] for r in rows})==128
 assert all(int(r['payload_bytes'])==4*1024*1024 for r in rows)
 cases=[(0,200)]+[(c,d) for c in (300,200,100,0) for d in (100,200,400) if (c,d)!=(0,200)]
 tasks=[]
 for consume,duration in cases:
  for strategy,gamma in [('B0',None),('S100',None),('A025',.25),('A05',.5),('A1',1),('A2',2)]:
   d=OUT/f'ops-c{consume}-d{duration}-{strategy}';d.mkdir()
   shutil.copy2(Path(prior['directory'])/'TRAFFIC.csv',d/'TRAFFIC.csv')
   cmd=list(prior['argv']);cmd[0]=str(OUT/'htsim_pretrim')
   for flag,value in {'--traffic-csv':str(d/'TRAFFIC.csv'),'--fault-consume-gbps':str(consume),'--pause-us':str(duration),'--trim-threshold':'off' if strategy=='B0' else '100'}.items():cmd[cmd.index(flag)+1]=value
   if gamma is not None:cmd+=['--trim-adaptive-gamma',str(gamma),'--trim-poll-us','2','--trim-writeback-us','1']
   t=dict(prior,strategy=strategy,gamma=gamma,reused=False,directory=str(d),argv=cmd,command=shlex.join(cmd),consume_gbps=consume,pause_duration_us=duration,trim_threshold_kib=None if strategy=='B0' else 100,binary_sha256=sha(cmd[0]),traffic_sha256=sha(d/'TRAFFIC.csv'),nack_semantics='ordinary')
   save(d/'TASK.json',t);tasks.append(t)
 save(OUT/'FROZEN.json',dict(tasks=tasks,poll_us=2,writeback_us=1,scope='128 bijective cross-Leaf 4MiB flows; unchanged input; first diagnostic 0G/200us; all 12 conditions retained'))
 return tasks

def observe(t,r):
 f=list(csv.DictReader((Path(t['directory'])/'FLOWS.csv').open()))
 b=[float(x['fct_us']) for x in f if int(x['dst']) in (112,113)]
 h=[float(x['fct_us']) for x in f if int(x['dst']) not in (112,113)]
 assert len(b)==2 and len(h)==126
 return dict(r,strategy=t['strategy'],gamma=t['gamma'],consume_gbps=t['consume_gbps'],pause_duration_us=t['pause_duration_us'],blocked_mean_fct_us=statistics.mean(b),blocked_max_fct_us=max(b),healthy_mean_fct_us=statistics.mean(h),healthy_max_fct_us=max(h),communication_time_us=max(float(x['complete_us']) for x in f)-min(float(x['start_us']) for x in f))

def report(results):
 write_csv(OUT/'RESULTS.csv',results);paired=[]
 for r in results:
  if r['strategy'] in ('B0','S100'):continue
  refs={x['strategy']:x for x in results if (x['consume_gbps'],x['pause_duration_us'])==(r['consume_gbps'],r['pause_duration_us'])}
  if not {'B0','S100'}<=refs.keys():continue
  z=dict(strategy=r['strategy'],gamma=r['gamma'],consume_gbps=r['consume_gbps'],duration_us=r['pause_duration_us'])
  for name in ('B0','S100'):
   for m in ('blocked_mean_fct_us','healthy_mean_fct_us','communication_time_us'):
    z[name+'_'+m+'_improvement_pct']=100*(refs[name][m]-r[m])/refs[name][m]
  excess=refs['S100']['blocked_mean_fct_us']-refs['B0']['blocked_mean_fct_us']
  z['s100_blocked_penalty_recovered_pct']=100*(refs['S100']['blocked_mean_fct_us']-r['blocked_mean_fct_us'])/excess if excess>1 else None
  for m in ('fabric_pause_link_us','trimmed_packets','retransmit_bytes','rto_events','metadata_rejections'):z[m]=r[m]
  paired.append(z)
 write_csv(OUT/'PAIRED.csv',paired)

if __name__=='__main__':
 runner.OUT=OUT;runner.prepare=prepare;runner.observe=observe;runner.report=report
 runner.main()
