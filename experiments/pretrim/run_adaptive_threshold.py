"""OPS fixed-input adaptive threshold feasibility screen, seed41."""
import csv,json,shlex,shutil,statistics
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from build import BASE,sha
from run_regular import save
from experiment_io import run,write_csv
OUT=BASE/'results/adaptive-threshold-20261110'
OLD=BASE/'results/pure-dual-a2a-1024k-screen-v2-20261110'

def prepare():
 if (OUT/'FROZEN.json').exists():return json.loads((OUT/'FROZEN.json').read_text())['tasks']
 OUT.mkdir(parents=True,exist_ok=True)
 for name in ('htsim_pretrim','BUILD_IDENTITY.json'):shutil.copy2(BASE/'.build'/name,OUT/name)
 shutil.copytree(BASE/'src',OUT/'source_snapshot');shutil.copy2(__file__,OUT/'reproduce.py')
 prior=next(t for t in json.loads((OLD/'FROZEN.json').read_text())['tasks'] if t['lb']=='ops' and t['consume_gbps']==0 and t['pause_duration_us']==200)
 tasks=[]
 for consume in (300,200,100,0):
  for duration in (100,200,400):
   for strategy,gamma in [('B0',None),('S100',None),('A025',.25),('A05',.5),('A1',1),('A2',2)]:
    d=OUT/f'ops-c{consume}-d{duration}-{strategy}';d.mkdir()
    shutil.copy2(Path(prior['directory'])/'TRAFFIC.csv',d/'TRAFFIC.csv')
    cmd=list(prior['argv']);cmd[0]=str(OUT/'htsim_pretrim')
    for flag,value in {'--traffic-csv':str(d/'TRAFFIC.csv'),'--fault-consume-gbps':str(consume),'--pause-us':str(duration),'--trim-threshold':'off' if strategy=='B0' else '100'}.items():cmd[cmd.index(flag)+1]=value
    if gamma is not None:cmd+=['--trim-adaptive-gamma',str(gamma),'--trim-poll-us','2','--trim-writeback-us','1']
    t=dict(prior,strategy=strategy,gamma=gamma,directory=str(d),argv=cmd,command=shlex.join(cmd),
       consume_gbps=consume,pause_duration_us=duration,trim_threshold_kib=None if strategy=='B0' else 100,
       binary_sha256=sha(cmd[0]),traffic_sha256=sha(d/'TRAFFIC.csv'),nack_semantics='ordinary')
    save(d/'TASK.json',t);tasks.append(t)
 save(OUT/'FROZEN.json',dict(tasks=tasks,poll_us=2,writeback_us=1,selection='No per-LB tuning; evaluate healthy isolation and blocked FCT jointly.'))
 return tasks

def observe(t,r):
 d=Path(t['directory']);f=list(csv.DictReader((d/'FLOWS.csv').open()))
 blocked=[float(x['fct_us']) for x in f if int(x['dst']) in (112,113)]
 native=json.loads((d/'NATIVE_SUMMARIES.json').read_text())
 r=dict(r,strategy=t['strategy'],gamma=t['gamma'],consume_gbps=t['consume_gbps'],pause_duration_us=t['pause_duration_us'],blocked_mean_fct_us=statistics.mean(blocked),blocked_max_fct_us=max(blocked))
 return r

def report(results):
 write_csv(OUT/'RESULTS.csv',results);paired=[]
 for r in results:
  if r['strategy'] in ('B0','S100'):continue
  refs={x['strategy']:x for x in results if (x['consume_gbps'],x['pause_duration_us'])==(r['consume_gbps'],r['pause_duration_us'])}
  if not {'B0','S100'}<=refs.keys():continue
  z=dict(strategy=r['strategy'],gamma=r['gamma'],consume_gbps=r['consume_gbps'],duration_us=r['pause_duration_us'])
  for name in ('B0','S100'):
   b=refs[name]
   for metric in ('a2a_a_jct_us','a2a_b_jct_us','blocked_mean_fct_us'):
    z[name+'_'+metric+'_improvement_pct']=100*(b[metric]-r[metric])/b[metric]
  z['fabric_pause_link_us']=r['fabric_pause_link_us'];z['trimmed_packets']=r['trimmed_packets'];z['retransmit_bytes']=r['retransmit_bytes']
  paired.append(z)
 write_csv(OUT/'PAIRED.csv',paired)

def main():
 tasks=prepare();results=[]
 try:
  for i in range(0,len(tasks),3):
   with ThreadPoolExecutor(max_workers=3) as pool:
    for t,r in zip(tasks[i:i+3],pool.map(run,tasks[i:i+3])):
     results.append(observe(t,r));report(results)
     save(OUT/'PROGRESS.json',dict(completed=len(results),total=len(tasks),status='complete' if len(results)==len(tasks) else 'running'))
     print('DONE',t['consume_gbps'],t['pause_duration_us'],t['strategy'],flush=True)
 except Exception as e:
  save(OUT/'PROGRESS.json',dict(completed=len(results),total=len(tasks),status='stopped',error=str(e)));raise

if __name__=='__main__':main()
