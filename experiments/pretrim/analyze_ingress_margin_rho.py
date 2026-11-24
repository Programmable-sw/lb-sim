"""Read-only comparison of frozen rho results with compatible archived controls."""
import argparse, csv, json, statistics, subprocess, time
from pathlib import Path
from build import BASE,sha
from experiment_io import write_csv
from run_gamma005 import observe
from run_ingress_margin_rho import OUT,OLD,PARENT,RHOS,read,validate_result

def normalized(t):
 args=t['argv'][1:];assert len(args)%2==0
 flags=dict(zip(args[::2],args[1::2]))
 for flag in ('--traffic-csv','--group','--trim-threshold','--trim-adaptive-gamma',
              '--trim-poll-us','--trim-writeback-us','--trim-ingress-rho'):
  flags.pop(flag,None)
 return flags

def read_live(p):
 try:return read(p)
 except (json.JSONDecodeError,FileNotFoundError):return None

def baseline_tasks():
 tasks=[]
 for t in read(OLD/'FROZEN.json')['tasks']:
  tasks.append(dict(t,family='no_trim' if t['strategy']=='B0' else 'shared_buffer',display=t['strategy']))
 for w,folder in [('victim','adaptive-victim-20261110'),('permutation','adaptive-permutation-20261110')]:
  for t in read(BASE/'results'/folder/'FROZEN.json')['tasks']:
   if t['strategy']=='S100':tasks.append(dict(t,workload=w,family='fixed',display='S100'))
 for t in read(BASE/'results/immediate-gamma-zero-20261110/FROZEN.json')['tasks']:
  tasks.append(dict(t,family='fixed_zero',display='A0'))
 return tasks

def get_old(t):
 d=Path(t['directory']);r=observe(t,validate_result(d))
 assert sha(d/'TRAFFIC.csv')==t['traffic_sha256']
 return dict(r,strategy_family=t['family'],strategy=t['display'],rho=None,
             comparison_origin='archived',comparison_directory=str(d))

def main():
 frozen=read(OUT/'FROZEN.json');new=[];compat=[]
 assert sha(OUT/'htsim_pretrim')==read(OUT/'BUILD_IDENTITY.json')['binary_sha256']
 for t in frozen['tasks']:
  d=Path(t['directory'])
  if not (d/'RHO_RESULT.json').exists():continue
  validate_result(d);r=read(d/'RHO_RESULT.json')
  assert r['binary_sha256']==t['binary_sha256'] and sha(d/'TRAFFIC.csv')==t['traffic_sha256']
  new.append(dict(r,comparison_origin='new',comparison_directory=str(d)))
 controls=[]
 references={(t['workload'],t['consume_gbps'],t['pause_duration_us']):t for t in frozen['tasks'] if t['rho']==.05}
 for t in baseline_tasks():
  key=(t['workload'],t['consume_gbps'],t['pause_duration_us']);ref=references[key]
  equal=normalized(t)==normalized(ref) and t['traffic_sha256']==ref['traffic_sha256']
  assert equal,(key,t['strategy'],normalized(t),normalized(ref))
  controls.append(get_old(t));compat.append(dict(workload=key[0],consume_gbps=key[1],duration_us=key[2],strategy=t['display'],same_input_and_nonpolicy_flags=equal,reference=t['directory']))
 rows=controls+new
 write_csv(OUT/'ALL_STRATEGIES.csv',rows);write_csv(OUT/'BASELINE_COMPATIBILITY.csv',compat)
 bykey={(r['workload'],r['consume_gbps'],r['pause_duration_us'],r['strategy']):r for r in rows}
 metrics=['a2a_a_jct_us','a2a_b_jct_us','victim_long_mean_us','victim_short_mean_us','blocked_long_mean_us','blocked_short_mean_us','blocked_mean_fct_us','fabric_pause_link_us','trimmed_packets','duplicate_trims','retransmit_bytes']
 paired=[]
 for r in new:
  for name in ('B0','S100','A0','A005','A015','A025'):
   base=bykey[(r['workload'],r['consume_gbps'],r['pause_duration_us'],name)]
   p={k:r[k] for k in ('workload','consume_gbps','pause_duration_us','rho','strategy')};p['reference']=name
   for m in metrics:
    if r.get(m) is not None and base.get(m) is not None:
     p[m+'_saved']=base[m]-r[m]
     p[m+'_improvement_pct']=100*(base[m]-r[m])/base[m] if base[m] else None
   paired.append(p)
 write_csv(OUT/'PAIRED.csv',paired)
 labels=[('a2a_a_jct_us','A2A-A完整JCT'),('a2a_b_jct_us','A2A-B完整JCT'),('victim_long_mean_us','受害长流平均FCT'),('victim_short_mean_us','受害短流平均FCT'),('blocked_long_mean_us','受阻长流平均FCT'),('blocked_short_mean_us','受阻短流平均FCT'),('fabric_pause_link_us','Fabric PAUSE(link-us)'),('trimmed_packets','Trim次数'),('duplicate_trims','重复Trim'),('retransmit_bytes','重传字节')]
 strategies=['B0','S100','A0','A005','A015','A025','R05','R10','R15','R20','R25']
 headings=['B0','固定100KiB','固定0','shared γ.05','shared γ.15','shared γ.25','ρ.05','ρ.10','ρ.15','ρ.20','ρ.25']
 lines=['# Ingress-margin绝对水线：三类策略完整对照','',f'新策略完成{len(new)}/90。OPS、seed41，未扩大LB/seed；时间为μs，正的配对改善率表示更快。','',
 '新策略：K=floor(ρ×max(0,min(XOFF−PG占用))/(1+1/8))；不加q，逐包准入读取实时计数器。',
 '固定及shared-derived策略保留原语义；shared-derived每2us更新、无写回延迟、实时PAUSE门控。两种自适应的观测时序并不相同，本轮比较的是完整方案，不能将全部差异只归因于公式。',
 'B0/S100/shared .05已有独立构建逐流精确复现检查；所有归档对照均核对输入hash及非策略参数。NA是不适用或未完成，不是0。','']
 for w in ('victim','permutation'):
  ms=labels if w=='victim' else [('blocked_mean_fct_us','受阻两流平均FCT')]+labels[6:]
  for key,title in ms:
   lines+=['## '+w+' '+title,'','|消费Gbps|持续us|'+'|'.join(headings)+'|','|---|---|'+'---|'*len(headings)]
   for c in ((0,200) if w=='victim' else (300,200,100,0)):
    for dur in ((50,100,200) if w=='victim' else (100,200,400)):
     vals=[bykey.get((w,c,dur,s),{}).get(key) for s in strategies]
     lines.append('|'+ '|'.join([str(c),str(dur)]+['NA' if v is None else f'{v:.2f}' for v in vals])+'|')
   lines.append('')
 (OUT/'ALL_COMPARISON.md').write_text('\n'.join(lines)+'\n')
 mech=['# 实时margin与多出口关联证据','',
 '范围为实际PAUSE期间到达完整包的决策采样，非全仿真时间范围；N_eff按当前最危险PG在真实暂停出口队列中的驻留字节数统计，不按NIC数量猜测。',
 '时间NA表示事件未发生；正margin但any_existing_xoff可能是XON滞回，不代表首次XOFF被预防。',
 '', '|负载|消费|持续|ρ|K最小/最大KiB|首次NIC PFC|首次Trim|首次Leaf XOFF|最小决策margin KiB|N_eff最大|已有XOFF时Trim|',
 '|---|---|---|---|---|---|---|---|---|---|---|']
 for r in sorted(new,key=lambda r:(r['workload'],r['consume_gbps'],r['pause_duration_us'],r['rho'])):
  rng='NA' if not r['admission_decisions'] else f"{r['threshold_bytes_min']/1024:.2f}/{r['threshold_bytes_max']/1024:.2f}"
  vals=[r['workload'],r['consume_gbps'],r['pause_duration_us'],r['rho'],rng]
  vals += ['NA' if r.get(k) is None else f'{r[k]:.3f}' for k in ('first_downstream_pause_us','first_trim_us','first_leaf_xoff_us')]
  vals += ['NA' if not r['admission_decisions'] else f"{r['min_margin_bytes_min']/1024:.2f}",r.get('n_eff_max','NA'),r['existing_xoff_trims']]
  mech.append('|'+ '|'.join(map(str,vals))+'|')
 (OUT/'MECHANISM.md').write_text('\n'.join(mech)+'\n')
 summary=[]
 for w in ('victim','permutation'):
  for rho in RHOS:
   subset=[r for r in new if r['workload']==w and r['rho']==rho]
   for metric in (['a2a_a_jct_us','a2a_b_jct_us','victim_short_mean_us','blocked_long_mean_us','blocked_short_mean_us'] if w=='victim' else ['blocked_mean_fct_us']):
    for ref in ('B0','S100'):
     ds=[bykey[(w,r['consume_gbps'],r['pause_duration_us'],ref)][metric]-r[metric] for r in subset]
     if ds:summary.append(dict(workload=w,rho=rho,metric=metric,reference=ref,cases=len(ds),faster_over_1us=sum(x>1 for x in ds),slower_over_1us=sum(x< -1 for x in ds),within_1us=sum(abs(x)<=1 for x in ds),best_saving_us=max(ds),worst_saving_us=min(ds)))
 write_csv(OUT/'DIRECTION_SUMMARY.csv',summary)
 print('Verified',len(new),'new points;',len(controls),'archived comparisons;',len(paired),'paired rows')

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--wait',action='store_true');args=parser.parse_args()
 if args.wait:
  while True:
   progress=read_live(OUT/'PROGRESS.json')
   if progress is None:time.sleep(1);continue
   if progress['status']=='complete':break
   if progress['status']=='stopped':raise RuntimeError(progress)
   # Stop this scan on a simulator correctness/process failure; retain artifacts.
   bad=[]
   for p in OUT.glob('*/PROCESS_STATUS.json'):
    state=read_live(p)
    if state and state['exit_code']!=0:bad.append(str(p))
   for p in OUT.glob('*/PILOT_RESULT.json'):
    r=read_live(p)
    if not r:continue
    if r['status']!='complete_valid' or not all(r[k] for k in ('unique_delivery','physical_valid','final_drained')):bad.append(str(p))
   if bad:
    subprocess.run(['systemctl','--user','stop','ingress-margin-rho-20261118.service'],check=True)
    raise RuntimeError('Stopped scan on invalid artifacts: '+str(bad))
   active=subprocess.run(['systemctl','--user','is-active','--quiet','ingress-margin-rho-20261118.service']).returncode==0
   if not active:raise RuntimeError('Simulation service stopped before all 90 results were verified')
   time.sleep(5)
 main()
