"""Four strict-eight controls; merge with the eight existing Direct8 cases."""
import concurrent.futures,csv,json,subprocess,time
from pathlib import Path
import run_project_direct8_compare as prior
from run_validation import save,sha
from analyze_groups_pfc import write_csv
ROOT=prior.ROOT;AD=prior.AD;PREVIOUS=prior.OUT
OUT=ROOT/'experiments/pretrim/results/strict8-project-comparison-ingress'

def run(spec):
 groups,policy=spec;d=OUT/f'g{groups}-strict8-{policy}';d.mkdir()
 args=[str(OUT/'Strict8_Group_Compare'),str(groups),policy,'strict8']
 save(d/'TASK.json',dict(argv=args,binary_sha256=sha(Path(args[0])),scheduling='strict8 ACK-driven',
  groups=groups,bytes_per_pair=1048576,lb='ops',cc='dctcp_variant',fault_nic=56,
  fault_start_us=50,fault_duration_us=1000,consume_gbps=200,margin_kib=192,execution='ideal'))
 t=time.monotonic()
 with (d/'stdout.log').open('w') as o,(d/'stderr.log').open('w') as e:
  p=subprocess.run(args,cwd=d,stdout=o,stderr=e)
 save(d/'PROCESS.json',dict(exit_code=p.returncode,wall_seconds=time.monotonic()-t));assert p.returncode==0
 active={};peak={}
 for line in (d/'stdout.log').open():
  if not line.startswith('{'):continue
  x=json.loads(line);k=x.get('event')
  if k not in ('astra_submit','astra_send_complete'):continue
  s=x['src_nic'];active[s]=active.get(s,0)+(1 if k=='astra_submit' else -1)
  assert 0<=active[s]<=8,(s,active[s]);peak[s]=max(peak.get(s,0),active[s])
 assert not any(active.values())
 save(d/'STRICT8_CHECK.json',dict(valid=True,peak_unacked_by_source=peak))
 rows=prior.analyze(d,groups,'strict8',policy)
 print(json.dumps(rows),flush=True);return rows

def combined_report(rows):
 allrows=[]
 for g in (1,2):
  for p in ('off','ingress'):
   for f in ('direct','astra'):
    allrows.extend(prior.analyze(PREVIOUS/f'g{g}-{f}-{p}',g,f,p))
 prior.report(allrows)
 allrows+=rows;write_csv(OUT/'ALL_SCHEDULERS.csv',allrows)
 lines=['# Strict8、主项目Direct8与原生ASTRA对照','',
  '固定64卡OS1、OPS/DCTCP-v、1MiB/消息、NIC56在50–1050us消费200G；No Trim或Ingress-192KiB ideal。',
  'strict8由本源消息ACK完成补位，实际检查每源未ACK完成数≤8；direct/astra由接收完成推进。',
  '两组32卡按偶数/奇数NIC均匀分布，组0含NIC56。JCT统一为首条提交至最后host交付。','',
  '|组数|调度/入口|策略|组|JCT(us)|有效吞吐(Gbps)|Fabric PAUSE(link-us)|重传MiB|',
  '|---|---|---|---|---|---|---|---|']
 for r in allrows:lines.append('|{groups}|{frontend}|{policy}|{group}|{host_jct_us:.3f}|{goodput_gbps:.3f}|{fabric_pause_link_us:.3f}|{retransmit_mib:.3f}|'.format(**r))
 lines+=['','Fabric PAUSE与重传为整个运行的统计，双组不能把两行相加。各组JCT及goodput分别统计。']
 (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
 if not (PREVIOUS/'RESULTS.csv').is_file():
  raise SystemExit(f'Run run_project_direct8_compare.py first to create {PREVIOUS}')
 OUT.mkdir(exist_ok=False,parents=True)
 # Reuse the previous frozen network model snapshot, not a newly edited model.
 with (OUT/'BUILD.log').open('w') as log:
  subprocess.run(['c++','-O2','-std=c++17','-UNDEBUG','-I'+str(PREVIOUS/'build'),'-I'+str(AD),'-I'+str(ROOT/'sim'),
   str(AD/'backend.cpp'),str(AD/'tests/direct_group_compare.cpp'),str(ROOT/'sim/libhtsim.a'),'-o',str(OUT/'Strict8_Group_Compare')],check=True,stdout=log,stderr=log)
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
  rows=sum(list(pool.map(run,[(g,p) for g in (1,2) for p in ('off','ingress')])),[])
 write_csv(OUT/'RESULTS.csv',rows);combined_report(rows)
