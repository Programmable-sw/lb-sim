"""One explicit regular point; prepare-only by default, never a hidden matrix."""
import argparse,collections,csv,gzip,json,shlex,subprocess,time
from pathlib import Path
from build import BASE,BIN,ROOT,sha
from traffic import inputs,write
from metrics import six_metrics
from workload_generator import CDF, CDF_DIR, generate
from dcqcn_default_profile import flags as default_dcqcn_flags

def apply_cc_profile(cmd, profile):
 """User-facing defaults; historical matrix builders retain explicit profiles."""
 if profile=='historical':
  return cmd if '--dcqcn-model' in cmd else cmd+['--dcqcn-model','mlx']
 if profile not in ('dcqcn','legacy-fixed'):raise ValueError('unknown CC profile: '+profile)
 kmin,kmax=('250','1500') if profile=='dcqcn' else ('800','3200')
 # Pure artifact window-CC traffic; mixed B3 shares queues with DCQCN background.
 options={cmd[i]:cmd[i+1] for i in range(len(cmd)-1) if cmd[i].startswith('--')}
 pure_dctcp=(options.get('--protocol') in ('reps','mprdma','ops')
             and options.get('--lb-implementation')=='artifact'
             and options.get('--a2a-cc')=='dctcp_variant'
             and options.get('--hybrid-qp')=='off')
 # The simulator derives packet-rounded thresholds from its network BDP.

 for flag,value in {'--leaf-ecn-kmin-kib':kmin,'--leaf-ecn-kmax-kib':kmax,
                    '--spine-ecn-kmin-kib':kmin,'--spine-ecn-kmax-kib':kmax}.items():
  cmd[cmd.index(flag)+1]=value
 if profile=='dcqcn':
  cmd[cmd.index('--ecn-pmax')+1]='1'
  cc_flags=default_dcqcn_flags()
  if pure_dctcp:
   cmd=[v for i,v in enumerate(cmd) if not (v.startswith('--') and 'ecn-k' in v) and not (i and cmd[i-1].startswith('--') and 'ecn-k' in cmd[i-1])]
   if '--ecn-bdp-profile' not in cmd:cc_flags+=['--ecn-bdp-profile','uet']
 else:cc_flags=['--dcqcn-model','legacy-fixed','--ecn-scope','all','--dcqcn-pacing','qp']
 return cmd+cc_flags
def waterline(value):
 if value=='off':return value
 if not str(value).isdigit():raise argparse.ArgumentTypeError('waterline must be a nonnegative integer KiB or off')
 return str(int(value))
def command(a,path):
 assert a.workload=='B3'or a.lb!='ops','OPS is Hybrid-only; use ECMP/MP-RDMA/REPS in pure W workloads'
 assert a.workload!='B3'or a.lb!='ecmp','B3 A2A uses OPS/MP-RDMA/REPS; its background remains ECMP'
 q=waterline(str(getattr(a,'trim_threshold_kib','100')));proto='dcqcn'if a.lb=='ecmp'else a.lb
 implementation=getattr(a,'lb_implementation','artifact')
 assert implementation!='artifact' or a.transport=='unordered','Artifact alignment requires Unordered Transport; use --lb-implementation legacy for Limited OOO'
 pauses='112,113'if a.workload in('B3','W3-2')else'112,113,114,115'if a.workload=='W3-4'else'112'
 return [str(BIN),'--topology-profile','leaf8x16','--scenario','v5_a2a_probe',
  '--seed',str(a.seed),'--protocol',proto,'--cc','dcqcn','--lb','ecmp',
  '--lb-implementation',implementation,'--a2a-cc',getattr(a,'a2a_cc','dctcp_variant'),
  '--reps-freeze-us',str(getattr(a,'reps_freeze_us',10000)),
  '--hybrid-qp','on'if a.workload=='B3'else'off','--hybrid-observation','on'if a.workload=='B3'else'off',
  '--transport-profile',a.transport,'--sender-window-psn',str(a.sender_cap),'--rx-window-psn',str(a.rx_window),
  '--reliable-transport','mprdma_native_recovery1'if a.workload!='B3'and proto=='mprdma'and implementation=='legacy'else'finite_rx_selective_v1','--trim-feedback','missing_ce_path_v1','--trim-ce','preserve','--trim-induced-ce','off',
  '--leaf-buffer-mib','20','--spine-buffer-mib','20','--leaf-ecn-kmin-kib','100','--leaf-ecn-kmax-kib','400',
  '--spine-ecn-kmin-kib','100','--spine-ecn-kmax-kib','400','--ecn-pmax','0.2','--pfc-hysteresis-bytes','32768',
  '--rx-metadata-scope','nic','--rx-shared-entries','4096','--nic-rx-capacity-kib','512','--nic-control-queue-packets','4096',
  '--nic-control-servers','1','--nic-control-service-ns','7.8125','--fault-start-us','50','--pause-us','200',
  '--fault-consume-gbps','0','--pause-nics',pauses,'--rx-mode','normal'if a.normal else'pause',
  '--trim-threshold',q,'--pretrim-flow-control',getattr(a,'pretrim_flow_control','off'),
  '--traffic-csv',str(path),'--group',f'{a.workload}-{a.lb}-waterline{q}-s{a.seed}-normal{int(a.normal)}',
  '--study-end-us',str(getattr(a,'study_end_us',20000)),'--trace-level','summary']
def save(path,z):path.write_text(json.dumps(z,indent=2)+'\n')
def analyze(d,rows):
 native={};done={};reliable={};configs=[]
 for line in gzip.open(d/'trace.jsonl.gz','rt'):
  e=json.loads(line);kind=e['event']
  if kind in('summary','budget_status','receiver_audit_summary','unordered_summary'):native[kind]=e
  if kind in('resolved_config','config','common_cc_config'):configs.append(e)
  if kind=='flow_complete':done[e['flow']]=e['time_us']
  if kind=='light_qp_reliable_summary':reliable[e['flow']]=e
 flows=[dict(r,complete_us=done.get(r['flow']),fct_us=done[r['flow']]-float(r['start_us'])if r['flow']in done else None)for r in rows]
 with (d/'FLOWS.csv').open('w',newline='')as f:
  w=csv.DictWriter(f,fieldnames=list(flows[0]));w.writeheader();w.writerows(flows)
 save(d/'NATIVE_SUMMARIES.json',native);save(d/'RESOLVED_CONFIG.json',configs)
 b=native['budget_status'];physical=all(b[k]==0 for k in('mmu_budget_violations','headroom_violations','serializer_overlap_violations','paused_tx_start_violations'))and native['receiver_audit_summary']['rx_accounting_violations']==0
 groupstats={}
 for g in dict.fromkeys(r['communication_group']for r in rows):
  fs=[f for f in flows if f['communication_group']==g];complete=all(f['fct_us']is not None for f in fs)
  groupstats[g]=dict(qps=len(fs),incomplete=sum(f['fct_us']is None for f in fs),mean_fct_us=sum(f['fct_us']for f in fs)/len(fs)if complete else None,
   communication_us=max(f['complete_us']for f in fs)-min(float(f['start_us'])for f in fs)if complete else None)
  for label,q in(('p50',.5),('p95',.95),('p99',.99)):
   vs=sorted(f['fct_us']for f in fs)if complete else[];pos=q*(len(vs)-1)if vs else 0;i=int(pos)
   groupstats[g]['fct_'+label+'_us']=vs[i]+(vs[min(i+1,len(vs)-1)]-vs[i])*(pos-i)if vs else None
 status='complete_valid'if b['run_valid']and b['final_drained']and physical else'incomplete'if physical and any(f['fct_us']is None for f in flows)else'invalid'
 result=dict(status=status,physical_valid=physical,final_drained=b['final_drained'],incomplete_flows=sum(f['fct_us']is None for f in flows),six_metrics=six_metrics(flows),groups=groupstats,native=native)
 save(d/'RESULT.json',result);return result
def main():
 p=argparse.ArgumentParser();p.add_argument('--workload',choices=['B3','W1','W2','W3-2','W3-4','WebSearch','AliStorage2019'],default='B3')
 p.add_argument('--dcqcn-profile',choices=['dcqcn','legacy-fixed','historical'],default='dcqcn',help='DCQCN (default): selected NVIDIA-style CC: 30 us, AI/HAI20/50 Mbps, CNP1/decrease4 us, 250/1500 KiB ECN, pmax=1; legacy-fixed: corrected comparison CC at historical 800/3200 KiB; historical: old runner configuration')
 p.add_argument('--lb',choices=['ops','ecmp','mprdma','reps'],default=None);p.add_argument('--trim-threshold',dest='trim_threshold_kib',type=waterline,default='100',help='PAUSE-gated Leaf egress waterline in KiB (default: 100); off disables trimming, 0 trims every eligible full packet');p.add_argument('--seed',type=int,default=41)
 p.add_argument('--lb-implementation',choices=['legacy','artifact'],default='artifact');p.add_argument('--a2a-cc',choices=['dctcp_variant','nscc'],default='dctcp_variant');p.add_argument('--reps-freeze-us',type=float,default=10000)
 p.add_argument('--pretrim-flow-control',choices=['off','on'],default='off',help='Temporary per-source/destination PRETRIM backpressure gate')
 p.add_argument('--normal',action='store_true');p.add_argument('--transport',choices=['unordered','limited-ooo'],default='unordered');p.add_argument('--sender-cap',type=int,default=0);p.add_argument('--rx-window',type=int,default=128)
 p.add_argument('--load',type=float,default=.3);p.add_argument('--hosts',type=int,default=128);p.add_argument('--duration-us',type=float,default=1000);p.add_argument('--start-us',type=float,default=100);p.add_argument('--study-end-us',type=float,default=20000)
 p.add_argument('--output',type=Path,required=True);p.add_argument('--execute',action='store_true');a=p.parse_args()
 synthetic=a.workload in ('WebSearch','AliStorage2019')
 if a.lb is None:a.lb='ecmp' if synthetic else 'ops'
 if synthetic:a.normal=True
 assert a.sender_cap>=0 and a.rx_window>0
 assert a.study_end_us>0
 if synthetic:assert a.study_end_us>a.start_us+a.duration_us,'study end must follow arrival window; allow time to drain'
 d=a.output.resolve();d.mkdir(parents=True,exist_ok=True);assert not(d/'RUN.json').exists(),'Existing execution preserved'
 cdf_path=CDF_DIR/(a.workload+'.txt') if synthetic else None
 rows=generate(CDF.read(cdf_path),seed=a.seed,hosts=a.hosts,load=a.load,duration_us=a.duration_us,start_us=a.start_us,name=a.workload) if synthetic else inputs(a.workload,a.seed)
 assert rows,'No flows sampled; increase duration, load, or host count'
 path=d/'TRAFFIC.csv';write(path,rows);cmd=apply_cc_profile(command(a,path),a.dcqcn_profile)
 if synthetic:save(d/'GENERATOR.json',dict(workload=a.workload,seed=a.seed,hosts=a.hosts,load=a.load,duration_us=a.duration_us,start_us=a.start_us,bandwidth_gbps=400,cdf_sha256=sha(cdf_path),generator_sha256=sha(BASE/'workload_generator.py'),flows=len(rows),payload_bytes=sum(r['payload_bytes'] for r in rows)))
 save(d/'PLANNED_RUN.json',dict(dcqcn_profile=a.dcqcn_profile,dcqcn_label='DCQCN' if a.dcqcn_profile=='dcqcn' else a.dcqcn_profile,argv=cmd,command=shlex.join(cmd),workload=a.workload,lb=a.lb,seed=a.seed,trim_threshold_kib=a.trim_threshold_kib,normal=a.normal,traffic_sha256=sha(path),execute=a.execute))
 if not a.execute:print(shlex.join(cmd));return
 assert BIN.exists(),'Run build.py first'
 save(d/'RUN.json',dict(dcqcn_profile=a.dcqcn_profile,dcqcn_label='DCQCN' if a.dcqcn_profile=='dcqcn' else a.dcqcn_profile,argv=cmd,command=shlex.join(cmd),binary_sha256=sha(BIN),traffic_sha256=sha(path)))
 start=time.monotonic()
 with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1)as out,(d/'stderr.txt').open('w')as err:
  proc=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=err,text=True)
  for line in proc.stdout:out.write(line)
  code=proc.wait()
 save(d/'PROCESS_STATUS.json',dict(exit_code=code,wall_seconds=time.monotonic()-start));assert code==0
 result=analyze(d,rows);print(json.dumps(result['groups'] if synthetic else result['six_metrics']));assert result['status']=='complete_valid',result['status']
if __name__=='__main__':main()
