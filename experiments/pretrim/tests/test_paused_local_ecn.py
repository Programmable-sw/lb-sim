"""End-to-end diagnostic of local-only CE suppression with real NIC PFC."""
import json,subprocess,tempfile,sys,os,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from traffic import write,ecmp

class PausedLocalEcnTest(unittest.TestCase):
 def test_local_only_policy_and_delivery(self):
  prior=json.loads((BASE/'results/immediate-gamma-matrix-20261110/victim-c200-d200-A005/TASK.json').read_text())
  with tempfile.TemporaryDirectory() as tmp:
   traffic=Path(tmp)/'input.csv'
   write(traffic,[dict(flow=f'test-{i}',role='healthy',communication_group='A2A-A',src=i,dst=112+i%2,spine=ecmp(41,i,112+i%2),payload_bytes=1048576,start_us=50,qp_wire_pacing_gbps=400) for i in range(16)])
   cmd=list(prior['argv']);cmd[0]=os.environ['TEST_BINARY']
   for flag,value in {'--traffic-csv':str(traffic),'--study-end-us':'5000','--fault-consume-gbps':'0','--trace-level':'full'}.items():cmd[cmd.index(flag)+1]=value
   p=subprocess.run(cmd+['--pause-local-ecn','suppress'],capture_output=True,text=True,timeout=180)
   self.assertEqual(p.returncode,0,p.stderr[-2000:])
   es=[json.loads(s) for s in p.stdout.splitlines()]
   decisions=[e for e in es if e['event']=='ecn_decision']
   suppressed=[e for e in es if e['event']=='paused_local_ecn_skip']
   self.assertTrue(suppressed)
   decision_index={(e['time_us'],e['psn'],e['egress_port']):e for e in decisions}
   paused={}
   for e in es:
    if e['event']=='NIC_PFC_RX':paused[e['port']]=e['xoff']
    if e['event']=='leaf_pfc_expire':paused[e['port']]=False
    if e['event']=='paused_local_ecn_skip':
     self.assertTrue(paused.get(e['port'],False))
   for e in suppressed:
    self.assertTrue(e['port'].startswith('leaf7-nic'))
    self.assertEqual(e['ce_before'],e['ce_after'])
    self.assertFalse(decision_index[(e['time_us'],e['psn'],e['port'])]['marked'])
   self.assertTrue(any(e['event']=='nic_pfc_xoff' for e in es))
   self.assertTrue(any(e['marked'] for e in decisions))
   self.assertTrue(any(e['time_us']>250 and e['egress_port'].startswith('leaf7-nic') for e in decisions))
   self.assertTrue(any(e['ce_before'] for e in suppressed))
   budget=next(e for e in es if e['event']=='budget_status')
   self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
   self.assertEqual(sum(e['event']=='flow_complete' for e in es),16)

if __name__=='__main__':unittest.main()
