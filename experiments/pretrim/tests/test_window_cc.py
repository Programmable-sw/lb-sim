import argparse,json,subprocess,sys,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from run_regular import command
from traffic import write,ecmp
class WindowCcTests(unittest.TestCase):
 def test_cc_lb_and_ecn_profile(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'traffic.csv';rows=[dict(flow=f'f{i}',role='background',communication_group='probe',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=1048576,start_us=100,qp_wire_pacing_gbps=400) for i in range(8)];write(p,rows)
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=10000,trim_threshold_kib='off')
   for cc in ('dctcp_variant','nscc'):
    for lb in ('ecmp','reps','ops'):
     with self.subTest(cc=cc,lb=lb):
      cmd=command(a,p);cmd[cmd.index('--lb')+1]=lb;cmd[cmd.index('--trace-level')+1]='full';cmd+=['--window-cc',cc,'--ecn-bdp-profile','uet','--ecn-scope','all','--dcqcn-pacing','qp','--pfc-headroom-kib','128']
      r=subprocess.run(cmd,capture_output=True,text=True,timeout=120);self.assertEqual(r.returncode,0,r.stderr);es=[json.loads(l) for l in r.stdout.splitlines()]
      self.assertEqual({e['cc'] for e in es if e['event']=='hybrid_qp_config'},{cc})
      cfg=next(e for e in es if e['event']=='resolved_config');self.assertEqual(cfg['leaf_ecn_kmin_bytes'],87150);self.assertEqual(cfg['spine_ecn_kmax_bytes'],336150);self.assertEqual(cfg['ecn_pmax'],1)
      self.assertFalse(any(e['event']=='cnp_send' for e in es));self.assertTrue(any(e['event']=='artifact_ack_feedback' and e['old_cwnd_bytes']!=e['new_cwnd_bytes'] for e in es))
      self.assertTrue(any(e['event']=='qp_pacing_release' for e in es));self.assertEqual(sum(e['event']=='flow_complete' for e in es),8)
      self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
      seen=set()
      for e in es:
       if e['event']=='artifact_ack_feedback':
        self.assertEqual(e['native_echo'],e['psn'] not in seen);seen.add(e['psn'])
      paths={e['source'] for e in es if e['event']=='protocol_path_select'};self.assertTrue(any(lb in v for v in paths),paths)
      if lb=='reps':self.assertTrue(any(e['event']=='dcqcn_reps_feedback' for e in es))
if __name__=='__main__':unittest.main()
