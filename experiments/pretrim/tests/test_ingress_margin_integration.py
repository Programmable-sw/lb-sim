"""Real NIC PFC and per-admission threshold assertions, no fake PAUSE."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from traffic import write,ecmp

class IngressMarginIntegration(unittest.TestCase):
 def test_formula_pause_and_delivery(self):
  prior=json.loads((BASE/'results/immediate-gamma-matrix-20261110/victim-c0-d200-B0/TASK.json').read_text())
  with tempfile.TemporaryDirectory() as tmp:
   traffic=Path(tmp)/'input.csv'
   write(traffic,[dict(flow=f'test-{i}',role='healthy',communication_group='A2A-A',src=i,dst=112+i%2,spine=ecmp(41,i,112+i%2),payload_bytes=1048576,start_us=50,qp_wire_pacing_gbps=400) for i in range(16)])
   cmd=list(prior['argv']);cmd[0]=os.environ['TEST_BINARY']
   for flag,value in {'--traffic-csv':str(traffic),'--trim-threshold':'100','--study-end-us':'5000'}.items():cmd[cmd.index(flag)+1]=value
   p=subprocess.run(cmd+['--trim-ingress-rho','0.15'],capture_output=True,text=True,timeout=180)
   self.assertEqual(p.returncode,0,p.stderr[-2000:])
   events=[json.loads(x) for x in p.stdout.splitlines()]
   ds=[e for e in events if e['event']=='ingress_margin_decision']
   self.assertTrue(ds,'no ingress_margin_decision events')
   self.assertTrue(any(e['trim'] for e in ds),f'no trim among {len(ds)} decisions')
   # This 400G incast already queues ~1.48MB before the first PAUSE;
   # all paused arrivals may legitimately exceed K. Admission/non-admission
   # boundary coverage is provided by the arithmetic test and frozen pilots.
   paused={};decisions={}
   for e in events:
    if e['event']=='NIC_PFC_RX':paused[e['port']]=e['xoff']
    if e['event']=='leaf_pfc_expire':paused[e['port']]=False
    if e['event']=='ingress_margin_decision':
     self.assertTrue(paused.get(e['port'],False))
     self.assertEqual(e['xoff_bytes'],8192+e['shared_free_bytes']//8)
     self.assertEqual(e['min_margin_bytes'],e['xoff_bytes']-e['danger_pg_bytes'])
     self.assertEqual(e['threshold_bytes'],max(0,e['min_margin_bytes'])*8*150000//9000000)
     self.assertEqual(e['trim'],e['queue_bytes']+e['packet_bytes']>e['threshold_bytes'])
     self.assertEqual(e['priority'],3)
     self.assertEqual(e['n_eff'],len(e['danger_pg_paused_egresses']))
     decisions[(e['time_us'],e['psn'],e['attempt'])]=e
    if e['event']=='trim' and e.get('reason')!='buffer_overflow':
     self.assertTrue(decisions[(e['time_us'],e['psn'],e['attempt'])]['trim'])
   b=next(e for e in events if e['event']=='budget_status')
   self.assertTrue(b['run_valid']);self.assertTrue(b['final_drained'])
   self.assertEqual(sum(e['event']=='flow_complete' for e in events),16)
   for value in ('0','1','nan','-0.1','0.0000001'):
    bad=subprocess.run(cmd+['--trim-ingress-rho',value],capture_output=True,text=True,timeout=10)
    self.assertNotEqual(bad.returncode,0)
   conflict=subprocess.run(cmd+['--trim-ingress-rho','.1','--trim-adaptive-gamma','.1'],capture_output=True,text=True,timeout=10)
   self.assertNotEqual(conflict.returncode,0)

if __name__=='__main__':unittest.main()
