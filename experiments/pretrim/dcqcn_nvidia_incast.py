"""Fixed four-to-one comparison; no parameter search or network retuning."""
import argparse,csv,gzip,json,subprocess,sys,time,shlex,shutil
from pathlib import Path
from build import BASE,ROOT,BIN,sha
from run_regular import command,apply_cc_profile
from traffic import write,ecmp

def rows(n=4,size=2*1024*1024,shared=False,seed=41):
 return [dict(flow=f'f{i}',role='background',communication_group='incast',src=0 if shared else [0,1,8,9][i],dst=24,spine=ecmp(seed,0 if shared else [0,1,8,9][i],24),payload_bytes=size,start_us=100,qp_wire_pacing_gbps=400)for i in range(n)]
def cmd(path,model='nvidia-barre'):
 a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=20000,trim_threshold_kib='off')
 c=command(a,path)
 # Apply current network waterlines without inheriting another CC's parameters.
 reference=apply_cc_profile(c.copy(),'dcqcn')
 for flag in ['--leaf-ecn-kmin-kib','--leaf-ecn-kmax-kib','--spine-ecn-kmin-kib','--spine-ecn-kmax-kib','--ecn-pmax']:
  c[c.index(flag)+1]=reference[reference.index(flag)+1]
 c[c.index('--topology-profile')+1]='legacy32'
 c[c.index('--trace-level')+1]='full'
 c[c.index('--pause-nics')+1]='24'
 if model=='mlx':
  from hpcc_dcqcn_profile import flags
  f=flags();f[f.index('--dcqcn-recovery-us')+1]='20';c+=f
 else:c+=['--dcqcn-model',model,'--dcqcn-pacing','qp','--ecn-scope','all']
 return c

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--seed',type=int,default=41);p.add_argument('--min-dec-values',type=int,nargs='+',choices=range(101));p.add_argument('--recovery-us',type=float);p.add_argument('--kmin-kib',type=float);p.add_argument('--kmax-kib',type=float);p.add_argument('--initial-gbps',type=float);p.add_argument('--initial-rates',type=float,nargs=4);p.add_argument('--ai-gbps',type=float);p.add_argument('--hai-gbps',type=float);p.add_argument('--flow-mib',type=int,default=64);p.add_argument('--end-us',type=int,default=20000);a=p.parse_args();assert a.recovery_us is None or 0<a.recovery_us<float('inf');d=a.output.resolve();d.mkdir(parents=True,exist_ok=False)
 shutil.copy2(BIN,d/'htsim_pretrim');shutil.copytree(BASE/'src',d/'source_snapshot');shutil.copy2(BASE/'.build/BUILD_IDENTITY.json',d/'BUILD_IDENTITY.json')
 assert a.flow_mib>0 and 5000<=a.end_us<=100000
 traffic=rows(4,a.flow_mib*1024*1024,seed=a.seed)
 if a.initial_rates is not None:
  assert a.initial_gbps is None and all(0<v<=400 for v in a.initial_rates)
  for r,v in zip(traffic,a.initial_rates):r['qp_initial_gbps']=v
  with (d/'TRAFFIC.csv').open('w')as f:
   w=csv.DictWriter(f,fieldnames=list(traffic[0]));w.writeheader();w.writerows(traffic)
 else:write(d/'TRAFFIC.csv',traffic)
 cases=[(f'keep{v}', 'nvidia-barre',v)for v in a.min_dec_values]if a.min_dec_values else [(m,m,None)for m in ['mlx','nvidia-barre']]
 for label,model,value in cases:
  out=d/label;out.mkdir();c=cmd(d/'TRAFFIC.csv',model);c[0]=str(d/'htsim_pretrim');c[c.index('--seed')+1]=str(a.seed);c[c.index('--study-end-us')+1]=str(a.end_us)
  if value is not None:c+=['--dcqcn-min-dec-percent',str(value),'--dcqcn-g',str(1/256)]
  if a.recovery_us is not None:c+=['--dcqcn-recovery-us',str(a.recovery_us)]
  for name in ('initial','ai','hai'):
   value=getattr(a,name+'_gbps')
   if value is not None:c+=['--dcqcn-'+('initial-rate'if name=='initial'else name)+'-gbps',str(value)]
  if a.kmax_kib is not None:
   for flag in ('--leaf-ecn-kmax-kib','--spine-ecn-kmax-kib'):c[c.index(flag)+1]=str(a.kmax_kib)
  if a.kmin_kib is not None:
   assert 0 <= a.kmin_kib < float(c[c.index('--leaf-ecn-kmax-kib')+1])
   for flag in ('--leaf-ecn-kmin-kib','--spine-ecn-kmin-kib'):c[c.index(flag)+1]=str(a.kmin_kib)
  (out/'RUN.json').write_text(json.dumps(dict(argv=c,command=shlex.join(c),binary_sha256=sha(d/'htsim_pretrim'),traffic_sha256=sha(d/'TRAFFIC.csv')),indent=2))
  start=time.monotonic();keep={'config','resolved_config','budget_status','summary','flow_complete','rate_change','source_packet_tx','ecn_decision','cnp_send','cnp_arrive','dcqcn_model_summary','dcqcn_nvidia_summary','dcqcn_flow_summary','receiver_audit_summary','pause_summary','switch_budget','PFC_TX','PFC_RX','tx_start','port_enqueue','rto','retransmit'}
  proc=subprocess.Popen(c,cwd=ROOT,stdout=subprocess.PIPE,stderr=(out/'stderr.txt').open('w'),text=True)
  with gzip.open(out/'trace.jsonl.gz','wt',compresslevel=1)as f:
   for line in proc.stdout:
    # Filter before JSON parsing: full packet traces are deliberately not archived.
    k=line.split('"event":"',1)[-1].split('"',1)[0]
    if k not in keep:continue
    if k in ('tx_start','port_enqueue')and '"port":"leaf3-nic24"'not in line:continue
    if k=='ecn_decision'and '"egress_port":"leaf3-nic24"'not in line:continue
    f.write(line)
  code=proc.wait();(out/'STATUS.json').write_text(json.dumps(dict(exit_code=code,wall_seconds=time.monotonic()-start)))
  if code:raise RuntimeError(model)
  print(label,'done',round(time.monotonic()-start,2),flush=True)
if __name__=='__main__':main()
