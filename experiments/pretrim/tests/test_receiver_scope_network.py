"""Reproduce cross-NIC metadata exhaustion with asymmetric packet paths."""
import argparse,csv,json,subprocess,tempfile,unittest,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from run_regular import command
from build import ROOT
from traffic import write,ecmp
class ReceiverScopeNetworkTests(unittest.TestCase):
 def test_independent_nics_do_not_create_retransmission_storm(self):
  rows=[dict(flow=f'diagnostic-{i}',role='background',communication_group='RecoveryDiagnostic',src=i,dst=64+(i*17)%64,spine=ecmp(41,i,64+(i*17)%64),payload_bytes=4*1024*1024,start_us=100,qp_wire_pacing_gbps=400) for i in range(64)]
  with tempfile.TemporaryDirectory() as tmp:
   traffic=Path(tmp)/'TRAFFIC.csv';write(traffic,rows)
   for lb in ('reps','ops'):
    with self.subTest(lb=lb):
     a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=5000,trim_threshold_kib='off')
     cmd=command(a,traffic)
     for flag,value in {'--lb':lb,'--scenario':'asymmetric_paths'}.items():cmd[cmd.index(flag)+1]=value
     cmd+=['--pfc-headroom-kib','128']
     p=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True,timeout=120)
     self.assertEqual(p.returncode,0,p.stderr)
     events=[json.loads(line) for line in p.stdout.splitlines()]
     summary=next(e for e in events if e['event']=='summary')
     receiver=next(e for e in events if e['event']=='receiver_audit_summary')
     budget=next(e for e in events if e['event']=='budget_status')
     self.assertEqual(receiver['metadata_scope'],'per_nic')
     self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
     for key in ('incomplete_flows','reorder_overflows','retransmit_bytes','rto_events'):self.assertEqual(summary[key],0,key)
     completed=[e for e in events if e['event']=='flow_complete'];self.assertEqual(len(completed),64)
     self.assertLess(max(e['fct_us'] for e in completed),500)
