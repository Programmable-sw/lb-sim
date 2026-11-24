"""Verify physical latency and actual initial CC/BDP state for every artifact LB."""
import json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE,BIN,ROOT

class NetworkTimingTests(unittest.TestCase):
 def test_header_and_bdp_consumers(self):
  with tempfile.TemporaryDirectory() as tmp:
   exe=Path(tmp)/'check'
   subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(BASE/'tests/test_network_timing.cpp'),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)
 def test_real_path_all_artifact_modes(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'traffic.csv'
   path.write_text('flow,role,communication_group,src,dst,spine,payload_bytes,start_us,qp_wire_pacing_gbps\nprobe,healthy,probe,0,112,1,4086,20,400\n')
   for lb in ('ops','mprdma','reps'):
    for cc in ('dctcp_variant','nscc'):
     with self.subTest(lb=lb,cc=cc):
      args=json.loads((BASE/f'tests/fixtures/{lb}.json').read_text())['args']
      args[args.index('--traffic-csv')+1]=str(path)
      args+=['--lb-implementation','artifact','--a2a-cc',cc,'--rx-mode','normal','--trim-threshold','off','--pretrim-flow-control','on','--trace-level','summary']
      p=subprocess.run([str(BIN)]+args,cwd=ROOT,capture_output=True,text=True,timeout=120)
      self.assertEqual(p.returncode,0,p.stderr)
      events=[json.loads(l) for l in p.stdout.splitlines()]
      c=next(e for e in events if e['event']=='resolved_config')
      self.assertEqual((c['propagation_ns'],c['pipeline_ns']),(1000,0))
      self.assertEqual(c['initial_network_rtt_ps'],8337120)
      self.assertEqual(c['initial_network_bdp_bytes'],416856)
      self.assertEqual(c['initial_srtt_us'],8.33712)
      fc=next(e for e in events if e['event']=='pretrim_fc_config')
      self.assertEqual(fc['fallback_rtt_us'],8.33712)
      self.assertEqual(fc['initial_recovery_bdp_packets'],101)
      initial=next(e for e in events if e['event']=='artifact_qp_initial_config')
      self.assertEqual(initial['base_rtt_ps'],8337120)
      self.assertEqual(initial['reps_bdp_packets'],100)
      self.assertEqual(initial['initial_cwnd_bytes'],204300)
      if cc=='nscc':
       self.assertEqual(initial['bdp_bytes'],416856)
       self.assertEqual(initial['maxwnd_bytes'],625284)
      feedback=next(e for e in events if e['event']=='artifact_ack_feedback')
      self.assertGreaterEqual(feedback['rtt_us'],8)
      self.assertLess(feedback['rtt_us'],9)
      budget=next(e for e in events if e['event']=='budget_status')
      self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
