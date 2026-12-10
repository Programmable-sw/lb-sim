import argparse, json, subprocess, sys, tempfile, unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from run_regular import command
from traffic import write, ecmp

class HybridCommonCcTest(unittest.TestCase):
 def test_common_window_preserves_routes_and_delivery(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'traffic.csv'
   rows=[dict(flow=f'f{i}',role='healthy' if i<3 else 'background',communication_group='probe',src=i*16,dst=112,spine=ecmp(41,i*16,112),payload_bytes=262144,start_us=60,qp_wire_pacing_gbps=25) for i in range(6)]
   write(p,rows)
   for lb in ('ops','reps','mprdma'):
    a=argparse.Namespace(workload='B3',lb=lb,seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=False,study_end_us=10000,trim_threshold_kib='100')
    cmd=command(a,p)+['--hybrid-common-cc','mprdma_cc','--window-cc-profile','reps-mprdma','--window-initial-cwnd','bdp','--ecn-bdp-profile','uet','--ecn-scope','all','--dcqcn-pacing','qp']
    cmd[cmd.index('--trace-level')+1]='full'
    r=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
    self.assertEqual(r.returncode,0,r.stderr)
    events=[json.loads(l) for l in r.stdout.splitlines()]
    cfg=[e for e in events if e['event']=='hybrid_qp_config']
    self.assertEqual(len(cfg),6)
    for e in cfg:self.assertEqual(e['cc'],'dcqcn' if e['role']=='background' else 'mprdma_cc')
    for e in cfg:self.assertEqual(e['lb'],'ecmp' if e['role']=='background' else lb)
    windows=[e for e in events if e['event']=='window_cc_profile']
    self.assertEqual({e['flow'] for e in windows},{r['flow'] for r in rows[:3]})
    self.assertEqual({e['initial_cwnd_bytes'] for e in windows},{416856})
    self.assertTrue(any(e['event']=='qp_pacing_release' for e in events))
    for row in rows[3:]:
     paths=[e for e in events if e['event']=='protocol_path_select' and e['flow']==row['flow']]
     self.assertTrue(paths)
     self.assertEqual({e['source'] for e in paths},{'ecmp'})
     self.assertEqual({e['path'] for e in paths},{row['spine']})
    for e in events:
     if e['event']=='artifact_nack_feedback' and e['pretrim'] and e['accepted']:
      self.assertGreaterEqual(e['new_cwnd_bytes'],max(4150,e['old_cwnd_bytes']-4150))
      self.assertLessEqual(e['new_cwnd_bytes'],e['old_cwnd_bytes'])
      if e['old_cwnd_bytes']>4150:self.assertLess(e['new_cwnd_bytes'],e['old_cwnd_bytes'])
    self.assertTrue(next(e for e in events if e['event']=='budget_status')['run_valid'])
    self.assertEqual(sum(e['event']=='flow_complete' for e in events),6)
