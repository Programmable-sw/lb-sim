import argparse,json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_regular import command
from hpcc_dcqcn_profile import flags as hpcc_flags
from traffic import write,ecmp
class LastHopEcnTest(unittest.TestCase):
 def test_disable_only_destination_marks_preserves_upstream_ce(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'TRAFFIC.csv';write(p,[dict(flow='f'+str(i),role='background',communication_group='probe',src=i*16,dst=112,spine=ecmp(41,i*16,112),payload_bytes=131072,start_us=100,qp_wire_pacing_gbps=400) for i in range(4)])
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=10000,trim_threshold_kib='off')
   # This regression checks the historical HPCC ACK-CE feedback path.
   cmd=command(a,p)+hpcc_flags()
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'0','--leaf-ecn-kmax-kib':'1','--spine-ecn-kmin-kib':'0','--spine-ecn-kmax-kib':'1'}.items():cmd[cmd.index(k)+1]=v
   for enabled in ('on','off'):
    r=subprocess.run(cmd+['--last-hop-ecn',enabled],capture_output=True,text=True)
    self.assertEqual(r.returncode,0,r.stderr)
    events=[json.loads(l) for l in r.stdout.splitlines()]
    config=next((e for e in events if e.get('config_extension')=='last_hop_ecn'),None)
    self.assertIsNotNone(config);self.assertEqual(config['enabled'],enabled=='on')
    decisions=[e for e in events if e['event']=='ecn_decision'];last=[e for e in decisions if '-nic' in e['egress_port']]
    self.assertEqual(bool(last),enabled=='on')
    self.assertTrue(any(e['marked'] for e in decisions if '-nic' not in e['egress_port']))
    self.assertTrue(any(e['event']=='dcqcn_ack_ce_feedback' for e in events))
    self.assertTrue(next(e for e in events if e['event']=='budget_status')['run_valid'])
