"""Frozen binary, targeted message785 instrumentation; verify unchanged timings."""
import concurrent.futures,csv,json,subprocess,time
from pathlib import Path
from run_validation import save,sha
from analyze_groups_pfc import write_csv
from run_project_direct8_compare import OUT as BASE
OUT=BASE/'incoming-785-trace'
def run(policy):
 old=BASE/f'g1-astra-{policy}';d=OUT/policy;d.mkdir()
 task=json.loads((old/'TASK.json').read_text());args=task['argv']+['--trace-message','785']
 assert sha(Path(args[0]))==task['binary_sha256']
 save(d/'TASK.json',dict(argv=args,baseline=str(old),binary_sha256=task['binary_sha256']))
 t=time.monotonic()
 with (d/'stdout.log').open('w') as o,(d/'stderr.log').open('w') as e:
  p=subprocess.run(args,cwd=d,stdout=o,stderr=e)
 save(d/'PROCESS.json',dict(exit_code=p.returncode,wall_seconds=time.monotonic()-t));assert p.returncode==0
 windows=[];tx=[];messages={};checks={}
 for l in (d/'stdout.log').open():
  if not l.startswith('{'):continue
  x=json.loads(l);k=x.get('event')
  if k=='straggler_window':windows.append(x)
  if k=='straggler_tx':tx.append(x)
  if k=='astra_submit':messages[x['message']]=x
  if k in ('astra_send_complete','astra_host_complete'):
   messages[x['message']]['ack_complete_us' if k=='astra_send_complete' else 'host_complete_us']=x['time_us']
  if k in ('budget_status','summary','astra_result'):checks[k]=x
 for r in csv.DictReader((old/'MESSAGES.csv').open()):
  x=messages[int(r['message'])]
  for k in ('time_us','host_complete_us','ack_complete_us'):assert abs(x[k]-float(r[k]))<1e-6,(policy,k)
 assert checks['astra_result']['valid'] and all(checks['budget_status'][k] for k in ('run_valid','reliable_delivery','receiver_delivery_valid','final_drained'))
 write_csv(d/'WINDOW.csv',windows);write_csv(d/'TX.csv',tx);save(d/'CHECKS.json',checks)
 row=messages[785];end=row['host_complete_us'];durations={}
 for packets in (2,8,16,32):
  durations[str(packets)]=sum(max(0,min(end,b['time_us'])-a['time_us']) for a,b in zip(windows,windows[1:]) if a['cwnd_bytes']<packets*4150 and a['time_us']<end)
 result=dict(policy=policy,start_us=row['time_us'],host_complete_us=end,
  min_cwnd_bytes=min(x['cwnd_bytes'] for x in windows),max_cwnd_bytes=max(x['cwnd_bytes'] for x in windows),
  first_tx_us=tx[0]['time_us'],last_new_tx_us=max(x['time_us'] for x in tx if not x['retransmit']),
  last_retx_us=max((x['time_us'] for x in tx if x['retransmit']),default=None),
  retransmissions=sum(x['retransmit'] for x in tx),time_below_cwnd_packets_us=durations,timings_identical=True)
 save(d/'RESULT.json',result);print(json.dumps(result),flush=True);return result
if __name__=='__main__':
 OUT.mkdir(exist_ok=False)
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(run,('off','ingress')))
 save(OUT/'RESULTS.json',r)
