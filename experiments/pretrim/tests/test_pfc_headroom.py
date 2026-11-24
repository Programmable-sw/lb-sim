"""400 Gbps/1 us PFC reaction needs more than the historical 96 KiB reserve."""
import argparse,json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_regular import command
from traffic import write
from workload_generator import CDF,CDF_DIR,generate
from build import ROOT

class HeadroomTests(unittest.TestCase):
 def test_websearch_headroom_and_conservation(self):
  with tempfile.TemporaryDirectory() as td:
   path=Path(td)/'input.csv'
   rows=generate(CDF.read(CDF_DIR/'WebSearch.txt'),duration_us=100)
   write(path,rows)
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',trim_threshold_kib='off')
   cmd=command(a,path)
   p=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=180)
   self.assertEqual(p.returncode,0,p.stderr)
   events=[json.loads(l) for l in p.stdout.splitlines()]
   config=next(e for e in events if e.get('config_extension')=='pfc_headroom')
   self.assertEqual(config['per_port_bytes'],128*1024)
   b=next(e for e in events if e['event']=='budget_status')
   self.assertEqual(b['headroom_violations'],0)
   self.assertTrue(b['run_valid']);self.assertTrue(b['final_drained'])
   self.assertGreater(b['headroom_allocations'],0)
   self.assertEqual(sum(e['event']=='flow_complete' for e in events),len(rows))
   for e in events:
    if e['event']=='switch_budget':
     ports=24 if e['switch'].startswith('leaf') else 8
     self.assertEqual(e['headroom'],ports*128*1024)
     self.assertEqual(e['total'],20*1024*1024)
     self.assertEqual(sum(e[k] for k in ('ingress_reserve','headroom','control_reserved','data_shared','unassigned')),e['total'])
