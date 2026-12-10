"""Independent project/scheduler comparison; no protocol or workload tuning."""
import argparse,concurrent.futures,csv,json,shutil,subprocess,time
from pathlib import Path
from run_validation import save,sha
from analyze_groups_pfc import write_csv
ROOT=Path(__file__).resolve().parents[3]
OTHER=Path('/home/user/workspace/astra-rdma-htsim-worktree')
OUT=ROOT/'experiments/pretrim/results/direct8-project-comparison-ingress'
AD=ROOT/'experiments/pretrim/astra_rdma'
OLD=OTHER/'experiments/pretrim/results'

def analyze(d,groups,frontend,policy):
 checks={};messages={};rank_done={}
 for line in (d/'stdout.log').open():
  if not line.startswith('{'):continue
  x=json.loads(line);k=x.get('event')
  if k in ('budget_status','summary','pause_summary','resolved_config','astra_result','direct_result'):checks[k]=x
  if k=='astra_rank_complete':rank_done[x['rank']]=x['time_us']
  if k=='astra_submit':messages[x['message']]=dict(x)
  if k in ('astra_send_complete','astra_host_complete'):
   col='ack_complete_us' if k=='astra_send_complete' else 'host_complete_us'
   messages[x['message']][col]=x['time_us']
 expected={(s,t) for s in range(64) for t in range(64) if s!=t and s%groups==t%groups}
 assert len(messages)==len(expected)
 assert {(x['src_nic'],x['dst_nic']) for x in messages.values()}==expected
 assert all('ack_complete_us' in x and 'host_complete_us' in x for x in messages.values())
 assert checks['astra_result' if frontend=='astra' else 'direct_result']['valid']
 assert all(checks['budget_status'][k] for k in ('run_valid','reliable_delivery','receiver_delivery_valid','final_drained'))
 s=checks['summary'];assert s['offered_bytes']==s['delivered_unique_bytes']==len(expected)*1048576
 result=[]
 for g in range(groups):
  rows=[x for x in messages.values() if x['src_nic']%groups==g]
  start=min(x['time_us'] for x in rows);end=max(x['host_complete_us'] for x in rows)
  critical=max(rows,key=lambda x:x['host_complete_us'])
  result.append(dict(groups=groups,frontend=frontend,policy=policy,group=g,role='blocked' if 56%groups==g else 'healthy',
   first_submit_us=start,last_submit_us=max(x['time_us'] for x in rows),last_host_us=end,host_jct_us=end-start,
   rank_complete_us=max((v for r,v in rank_done.items() if r%groups==g),default=None),
   goodput_gbps=len(rows)*1048576*8/(end-start)/1000,
   critical_src=critical['src_nic'],critical_dst=critical['dst_nic'],critical_start_us=critical['time_us'],
   critical_fct_us=end-critical['time_us'],fabric_pause_link_us=checks['pause_summary']['fabric_pause_link_us'],
   trim=s['trimmed_packets'],retransmit_mib=s['retransmit_bytes']/1048576,rto=s['rto_events'],valid=True))
 save(d/'CHECKS.json',checks);write_csv(d/'MESSAGES.csv',list(messages.values()));write_csv(d/'GROUP_RESULTS.csv',result)
 return result

def run(spec):
 groups,frontend,policy=spec;d=OUT/f'g{groups}-{frontend}-{policy}';d.mkdir()
 common=['--lb','ops','--fault-nic','56','--consume-gbps','200','--fault-start-us','50',
  '--fault-duration-us','1000','--trim-policy',policy,'--trim-ingress-margin-kib','192',
  '--trim-execution-model','ideal','--observe-nic','56','--observe-until-us','5000']
 if frontend=='direct':args=[str(OUT/'Direct_Group_Compare'),str(groups),policy]
 else:
  source=OLD/('astra-rdma-adapter-20261128/a2a64-1MiB' if groups==1 else 'astra-disjoint-a2a-20261130/n64-off')
  shutil.copytree(source/'workload',d/'workload')
  for f in ('system.json','memory.json'):shutil.copy2(source/f,d/f)
  args=[str(OUT/'AstraSim_RDMA_HTSim'),'--ranks','64','--workload',str(d/'workload/a2a'),
   '--system',str(d/'system.json'),'--memory',str(d/'memory.json')]+common
  if groups==2:args+=['--comm-groups',str(d/'workload/communicator_groups.json')]
 save(d/'TASK.json',dict(argv=args,binary_sha256=sha(Path(args[0])),groups=groups,frontend=frontend,policy=policy,
  bytes_per_pair=1048576,fault_nic=56,consume_gbps=200,fault_start_us=50,fault_duration_us=1000))
 t=time.monotonic()
 with (d/'stdout.log').open('w') as o,(d/'stderr.log').open('w') as e:
  p=subprocess.run(args,cwd=d,stdout=o,stderr=e)
 save(d/'PROCESS.json',dict(exit_code=p.returncode,wall_seconds=time.monotonic()-t));assert p.returncode==0,d
 result=analyze(d,groups,frontend,policy);print(json.dumps(result),flush=True);return result

def report(results):
 write_csv(OUT/'RESULTS.csv',results)
 delta=[]
 for g in (1,2):
  for p in ('off','ingress'):
   a={};b={}
   for f,dest in (('direct',a),('astra',b)):
    for x in csv.DictReader((OUT/f'g{g}-{f}-{p}/MESSAGES.csv').open()):dest[(x['src_nic'],x['dst_nic'])]=x
   assert a.keys()==b.keys()
   for pair in a:
    delta.append(dict(groups=g,policy=p,src=pair[0],dst=pair[1],
     submit_delta_us=float(b[pair]['time_us'])-float(a[pair]['time_us']),
     host_delta_us=float(b[pair]['host_complete_us'])-float(a[pair]['host_complete_us']),
     ack_delta_us=float(b[pair]['ack_complete_us'])-float(a[pair]['ack_complete_us'])))
 write_csv(OUT/'PAIR_DELTAS.csv',delta)
 lines=['# Direct8跨项目实测','',
  '主项目使用DirectSchedule接收驱动复刻；合并项目使用原生Chakra/ASTRA Direct8。两者不是严格8条ACK未完成并发。',
  '64卡OS1；OPS/mprdma_cc；每消息1MiB；NIC56在50–1050μs消费200G。Ingress余量192KiB、ideal。',
  '双组为偶数NIC与奇数NIC，均匀跨Leaf；组0含NIC56。JCT统一按首消息提交至最后host交付，不混用ASTRA rank回调。',
  '', '|组数|入口|策略|组|JCT μs|有效吞吐 Gbps|Fabric PAUSE link-μs|Trim|重传MiB|',
  '|---|---|---|---|---|---|---|---|---|']
 for r in results:lines.append('|{groups}|{frontend}|{policy}|{group}|{host_jct_us:.3f}|{goodput_gbps:.3f}|{fabric_pause_link_us:.3f}|{trim}|{retransmit_mib:.3f}|'.format(**r))
 lines+=['','网络指标为整次运行统计，双组行重复展示，不可相加。全部运行通过唯一消息对、字节交付、守恒与排空检查。',
  'PAIR_DELTAS.csv按源/目的配对比较真实submit/host/ACK时间，不以不同入口的消息ID配对。']
 lines+=['','## 一致性检查','',
  '|组数|策略|启动时间不同的消息数|最大启动差 μs|最大交付差 μs|',
  '|---|---|---|---|---|']
 config_diffs={}
 for g in (1,2):
  for p in ('off','ingress'):
   rows=[x for x in delta if x['groups']==g and x['policy']==p]
   lines.append(f"|{g}|{p}|{sum(abs(x['submit_delta_us'])>0.000001 for x in rows)}|{max(abs(x['submit_delta_us']) for x in rows):.6f}|{max(abs(x['host_delta_us']) for x in rows):.6f}|")
   configs=[json.loads((OUT/f'g{g}-{f}-{p}/CHECKS.json').read_text())['resolved_config'] for f in ('direct','astra')]
   config_diffs[f'g{g}-{p}']={k:[configs[0].get(k),configs[1].get(k)] for k in set(configs[0])|set(configs[1]) if configs[0].get(k)!=configs[1].get(k)}
 save(OUT/'RESOLVED_CONFIG_DIFFERENCES.json',config_diffs)
 lines+=['','是否一致以实测差值为准；输入消息对相同不等于消息启动轨迹相同。RESOLVED_CONFIG_DIFFERENCES.json记录模型配置差异。',
  '当前主项目DirectSchedule与ASTRA都采用接收驱动补发，但本地事件调度、消息匹配和同刻事件顺序不同；不能仅凭最终JCT接近宣称逐事件等价。']
 (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--astra-binary',type=Path,required=True,
                     help='AstraSim_RDMA_HTSim built from the current ASTRA worktree')
 astra_binary=parser.parse_args().astra_binary.resolve(strict=True)
 OUT.mkdir(exist_ok=False,parents=True);build=OUT/'build';build.mkdir()
 with (OUT/'BUILD.log').open('w') as log:
  subprocess.run(['python3',str(AD/'prepare_model.py'),str(ROOT/'experiments/pretrim/src'),str(build/'model')],check=True,stdout=log,stderr=log)
  subprocess.run(['c++','-O2','-std=c++17','-UNDEBUG','-I'+str(build),'-I'+str(AD),'-I'+str(ROOT/'sim'),
   str(AD/'backend.cpp'),str(AD/'tests/direct_group_compare.cpp'),str(ROOT/'sim/libhtsim.a'),'-o',str(OUT/'Direct_Group_Compare')],check=True,stdout=log,stderr=log)
 shutil.copy2(astra_binary,OUT/'AstraSim_RDMA_HTSim')
 save(OUT/'SOURCES.json',{str(p):sha(p) for p in (AD/'backend.cpp',AD/'direct_schedule.h',AD/'tests/direct_group_compare.cpp',OTHER/'experiments/pretrim/astra_rdma/backend.cpp',OTHER/'experiments/pretrim/astra_rdma/frontend.cpp')})
 specs=[(g,f,p) for g in (1,2) for p in ('off','ingress') for f in ('direct','astra')]
 save(OUT/'MATRIX.json',specs)
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=sum(list(pool.map(run,specs)),[])
 report(results)
