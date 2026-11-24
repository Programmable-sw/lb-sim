"""Frozen OPS seed41 margin-rho scan, with exact legacy-policy regression gates."""
import csv, gzip, json, shlex, shutil, statistics, subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from build import BASE, ROOT, sha
from run_regular import save
from experiment_io import run, write_csv
from run_gamma005 import observe

OUT=BASE/'results/ingress-margin-rho-20261118'
OLD=BASE/'results/immediate-gamma-matrix-20261110'
PARENT=BASE/'results/adaptive-immediate-gate-20261110'
RHOS=(.05,.10,.15,.20,.25)
METRICS=('a2a_a_jct_us','a2a_b_jct_us','victim_long_mean_us','victim_short_mean_us',
         'blocked_long_mean_us','blocked_short_mean_us','blocked_mean_fct_us',
         'fabric_pause_link_us','trimmed_packets','duplicate_trims','retransmit_bytes',
         'rto_events','metadata_rejections')

def read(p):return json.loads(p.read_text())

def validate_result(d):
 r=read(d/'PILOT_RESULT.json')
 assert read(d/'PROCESS_STATUS.json')['exit_code']==0,(d,'exit')
 assert r['status']=='complete_valid' and all(r[k] for k in ('unique_delivery','physical_valid','final_drained')),(d,r)
 assert r['incomplete_flows']==0,d
 return r

def make_task(prior,label,rho=None,reference=None):
 d=OUT/label;d.mkdir(exist_ok=True)
 shutil.copy2(Path(prior['directory'])/'TRAFFIC.csv',d/'TRAFFIC.csv')
 assert sha(d/'TRAFFIC.csv')==prior['traffic_sha256']
 cmd=list(prior['argv']);cmd[0]=str(OUT/'htsim_pretrim')
 cmd[cmd.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
 if rho is not None:
  cmd[cmd.index('--trim-threshold')+1]='100'
  cmd+=['--trim-ingress-rho',str(rho)]
 t=dict(prior,directory=str(d),argv=cmd,command=shlex.join(cmd),binary_sha256=sha(OUT/'htsim_pretrim'),
        rho=rho,reference=reference,variant='real_time_ingress_margin' if rho is not None else 'legacy_regression')
 if rho is not None:t.update(strategy='R'+str(round(rho*100)).zfill(2),gamma=None,trim_threshold_kib=100)
 save(d/'TASK.json',t)
 return t

def prepare():
 if (OUT/'FROZEN.json').exists():return read(OUT/'FROZEN.json')
 assert sha(ROOT/'sim/libhtsim.a')==read(PARENT/'BUILD_IDENTITY.json')['library_sha256']
 build=dict(binary_sha256=sha(OUT/'htsim_pretrim'),parent_binary_sha256=sha(PARENT/'htsim_pretrim'),
            library_sha256=sha(ROOT/'sim/libhtsim.a'),
            source_files={str(p.relative_to(OUT/'source_snapshot')):sha(p) for p in sorted((OUT/'source_snapshot').rglob('*')) if p.is_file()},
            compile_command='g++ -std=c++11 -O2 -I'+str(OUT/'source_snapshot')+' -I'+str(ROOT/'sim')+' -I'+str(ROOT/'sim/datacenter')+' '+str(OUT/'source_snapshot/main.cpp')+' '+str(ROOT/'sim/libhtsim.a')+' -o '+str(OUT/'htsim_pretrim'))
 save(OUT/'BUILD_IDENTITY.json',build)
 diff=subprocess.run(['diff','-ru',str(PARENT/'source_snapshot'),str(OUT/'source_snapshot')],capture_output=True,text=True)
 assert diff.returncode==1
 (OUT/'SOURCE_DIFF.patch').write_text(diff.stdout)
 for name in ('run_ingress_margin_rho.py','run_gamma005.py','run_adaptive_permutation.py','experiment_io.py','run_regular.py','trace_audit.py','build.py'):
  dest=OUT/'analysis_snapshot';dest.mkdir(exist_ok=True);shutil.copy2(BASE/name,dest/name)
 tasks=[];regression=[]
 frozen=read(OLD/'FROZEN.json')['tasks']
 for prior in frozen:
  if prior['strategy']!='B0':continue
  for rho in RHOS:
   tasks.append(make_task(prior,f"{prior['workload']}-c{prior['consume_gbps']}-d{prior['pause_duration_us']}-R{round(rho*100):02d}",rho))
 for strategy in ('B0','A005'):
  ref=OLD/f'victim-c0-d200-{strategy}'
  regression.append(make_task(read(ref/'TASK.json'),'regression-'+strategy,reference=str(ref)))
 prior=next(t for t in read(BASE/'results/adaptive-victim-20261110/FROZEN.json')['tasks'] if t['strategy']=='S100' and t['consume_gbps']==0 and t['pause_duration_us']==200)
 prior=dict(prior,workload='victim')
 regression.append(make_task(prior,'regression-S100',reference=prior['directory']))
 assert len(tasks)==90
 # Fixed representatives first; no outcome-dependent selection or rho tuning.
 def order(t):
  pilot=t['consume_gbps']==0 and t['pause_duration_us']==200 and t['rho']==.15
  return (not pilot,t['workload'],t['consume_gbps'],t['pause_duration_us'],t['rho'])
 tasks.sort(key=order)
 data=dict(tasks=tasks,regression=regression,rhos=RHOS,workers=4,scope='OPS seed41; 90 new policy points, 3 disabled-policy regression replays')
 save(OUT/'FROZEN.json',data)
 (OUT/'REPRODUCE.txt').write_text(build['compile_command']+'\n'+'\n'.join(t['command'] for t in regression+tasks)+'\n')
 return data

def inspect(t,r):
 d=Path(t['directory']);validate_result(d)
 r=observe(t,r);r['rho']=t.get('rho');r['strategy_family']='ingress_margin' if t.get('rho') else 'regression'
 decisions=[];first=[];xoffs=[];pgs=[];controls=[];nacks=0;decreases=0;cwnd={}
 trim_decisions=0;nonpositive=0;existing=0
 paused={};first_nic=None;first_trim=None;first_leaf=None;first_spine=None
 for line in gzip.open(d/'trace.jsonl.gz','rt'):
  e=json.loads(line);kind=e['event']
  if kind=='NIC_PFC_RX':
   paused[e['port']]=e['xoff']
   if e['xoff'] and first_nic is None:first_nic=e['time_us'];first.append(e)
  elif kind=='leaf_pfc_expire':paused[e['port']]=False
  elif kind=='ingress_margin_decision':
   assert paused.get(e['port'],False),(d,e)
   assert e['threshold_bytes']==max(0,e['min_margin_bytes'])*8*e['rho_ppm']//9000000,(d,e)
   assert e['min_margin_bytes']==e['xoff_bytes']-e['danger_pg_bytes'],(d,e)
   assert e['xoff_bytes']==8192+e['shared_free_bytes']//8,(d,e)
   assert e['trim']==(e['queue_bytes']+e['packet_bytes']>e['threshold_bytes']),(d,e)
   assert e['n_eff']==len(e['danger_pg_paused_egresses']),(d,e)
   decisions.append(e)
   if e['trim']:
    trim_decisions+=1;nonpositive+=e['min_margin_bytes']<=0;existing+=e['any_existing_xoff']
    if first_trim is None:first_trim=e['time_us'];first.append(e)
  elif kind=='switch_mmu_xoff':
   xoffs.append(e)
   if e['switch'].startswith('leaf') and first_leaf is None:first_leaf=e['time_us'];first.append(e)
   if e['switch'].startswith('spine') and first_spine is None:first_spine=e['time_us'];first.append(e)
  elif kind in ('artifact_nack_feedback','common_nack_cc') and e.get('accepted'):
   nacks+=1;decreases+=e['new_cwnd_bytes']<e['old_cwnd_bytes']
   name=e.get('flow','');cwnd[name]=min(cwnd.get(name,float('inf')),e['new_cwnd_bytes'])
  elif kind=='light_mmu_ingress_summary':pgs.append(e)
  elif kind=='light_control_link_summary':controls.append(e)
 if t.get('rho'):
  assert trim_decisions==r['trimmed_packets'],(d,trim_decisions,r['trimmed_packets'])
 r.update(first_downstream_pause_us=first_nic,first_trim_us=first_trim,first_leaf_xoff_us=first_leaf,first_spine_xoff_us=first_spine,
          leaf_xoff_count=sum(e['switch'].startswith('leaf') for e in xoffs),spine_xoff_count=sum(e['switch'].startswith('spine') for e in xoffs),
          admission_decisions=len(decisions),nonpositive_margin_trims=nonpositive,existing_xoff_trims=existing,
          valid_nacks=nacks,nack_actual_decrease_events=decreases,
          blocked_long_qps_nack_cwnd_floor=sum(name.startswith('R-long-') and v<=4150 for name,v in cwnd.items()))
 with (d/'FLOWS.csv').open() as f:flows=list(csv.DictReader(f))
 r['last_complete_us']=max(float(f['complete_us']) for f in flows)
 r['makespan_us']=r['last_complete_us']-min(float(f['start_us']) for f in flows)
 r['header_control_queue_peak_bytes']=max((e['waiting_peak_bytes'] for e in controls),default=0)
 r['header_control_queue_max_wait_us']=max((e['max_queue_wait_us'] for e in controls),default=0)
 r['leaf_pg_min_margin_bytes']=min((e['min_margin_bytes'] for e in pgs if e['switch'].startswith('leaf')),default=None)
 if decisions:
  for key in ('threshold_bytes','min_margin_bytes','shared_free_bytes','danger_pg_bytes','queue_bytes','n_eff'):
   values=[e[key] for e in decisions]
   r[key+'_min']=min(values);r[key+'_max']=max(values);r[key+'_mean']=statistics.mean(values)
  r['trim_from_danger_ingress_fraction']=sum(e['trim'] and e['packet_ingress']==e['danger_ingress'] for e in decisions)/max(1,trim_decisions)
  r['trim_with_neff2_fraction']=sum(e['trim'] and e['n_eff']>=2 for e in decisions)/max(1,trim_decisions)
  r['first_trim_threshold_bytes']=next((e['threshold_bytes'] for e in decisions if e['trim']),None)
  r['first_trim_margin_bytes']=next((e['min_margin_bytes'] for e in decisions if e['trim']),None)
 # Full per-decision records remain in compressed trace; retain compact key events.
 write_csv(d/'FIRST_EVENTS.csv',[dict(e,danger_pg_paused_egresses=json.dumps(e.get('danger_pg_paused_egresses',[]))) for e in first])
 write_csv(d/'FABRIC_XOFF.csv',xoffs)
 write_csv(d/'INGRESS_PG_SUMMARY.csv',pgs)
 save(d/'RHO_RESULT.json',r)
 return r

def report(rows):
 rows=sorted(rows,key=lambda r:(r['workload'],r['consume_gbps'],r['pause_duration_us'],r['rho']))
 write_csv(OUT/'RESULTS.csv',rows)
 lines=['# Ingress-margin rho scan','',f'已验证完成 {len(rows)}/90 点。OPS，seed41。实时PAUSE/实时margin，绝对水线不加q。','',
        '固定水线和shared-derived历史对照在全部扫描后核对并合并；未完成不是0。','']
 titles={'a2a_a_jct_us':'A2A-A完整JCT','a2a_b_jct_us':'A2A-B完整JCT','victim_long_mean_us':'受害长流平均FCT','victim_short_mean_us':'受害短流平均FCT','blocked_long_mean_us':'受阻长流平均FCT','blocked_short_mean_us':'受阻短流平均FCT','blocked_mean_fct_us':'受阻两流平均FCT','fabric_pause_link_us':'Fabric PAUSE(link-us)','trimmed_packets':'Trim包数','retransmit_bytes':'重传字节'}
 for w in ('victim','permutation'):
  keys=list(titles) if w=='victim' else ['blocked_mean_fct_us','fabric_pause_link_us','trimmed_packets','retransmit_bytes']
  for metric in keys:
   if w=='victim' and metric=='blocked_mean_fct_us':continue
   lines+=['## '+w+' '+titles[metric],'','|消费Gbps|持续us|B0|ρ.05|ρ.10|ρ.15|ρ.20|ρ.25|','|---|---|---|---|---|---|---|---|']
   for c in ((0,200) if w=='victim' else (300,200,100,0)):
    for duration in ((50,100,200) if w=='victim' else (100,200,400)):
     case={r['rho']:r for r in rows if (r['workload'],r['consume_gbps'],r['pause_duration_us'])==(w,c,duration)}
     olddir=OLD/f'{w}-c{c}-d{duration}-B0';base=observe(read(olddir/'TASK.json'),validate_result(olddir))
     values=[base.get(metric)]+[case.get(rho,{}).get(metric) for rho in RHOS]
     lines.append('|'+ '|'.join([str(c),str(duration)]+['NA' if x is None else f'{x:.2f}' for x in values])+'|')
   lines.append('')
 (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')

def main():
 data=prepare();rows=[];reg=[]
 try:
  save(OUT/'PROGRESS.json',dict(completed=0,total=90,phase='legacy_regression',status='running'))
  for t in data['regression']:
   r=run(t);ref=Path(t['reference']);old=validate_result(ref)
   assert (Path(t['directory'])/'FLOWS.csv').read_bytes()==(ref/'FLOWS.csv').read_bytes(),'per-flow regression mismatch'
   assert all(r[k]==old[k] for k in METRICS if k in r and k in old),'network regression mismatch'
   validate_result(Path(t['directory']));reg.append(dict(strategy=t['strategy'],exact_replay=True,reference=str(ref),directory=t['directory']))
   write_csv(OUT/'REGRESSION.csv',reg);print('EXACT REPLAY',t['strategy'],flush=True)
  def finished(t,result):
   rows.append(inspect(t,result));report(rows)
   save(OUT/'PROGRESS.json',dict(completed=len(rows),total=90,phase='rho_scan',status='complete' if len(rows)==90 else 'running'))
   print('DONE',t['workload'],t['consume_gbps'],t['pause_duration_us'],t['rho'],len(rows),flush=True)
  # Two representative severe pilots must pass before any remaining point starts.
  for t in data['tasks'][:2]:finished(t,run(t))
  with ThreadPoolExecutor(max_workers=data['workers']) as pool:
   jobs={pool.submit(run,t):t for t in data['tasks'][2:]}
   for f in as_completed(jobs):finished(jobs[f],f.result())
 except Exception as e:
  save(OUT/'PROGRESS.json',dict(completed=len(rows),total=90,status='stopped',error=str(e)));raise

if __name__=='__main__':main()
