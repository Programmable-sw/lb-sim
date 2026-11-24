import csv,json,subprocess,tempfile,unittest,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from dcqcn_nvidia_incast import rows,cmd
class PerQpInitialTest(unittest.TestCase):
 def test_independent_initial_rates(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'flows.csv';r=rows(size=128*1024);rates=[61,83,117,139]
   for x,v in zip(r,rates):x['qp_initial_gbps']=v
   with p.open('w')as f:
    w=csv.DictWriter(f,fieldnames=list(r[0]));w.writeheader();w.writerows(r)
   run=subprocess.run(cmd(p),capture_output=True,text=True,timeout=30);self.assertEqual(run.returncode,0,run.stderr)
   es=[json.loads(x)for x in run.stdout.splitlines()];first={}
   for e in es:
    if e['event']=='source_packet_tx':first.setdefault(e['flow'],e['current_rate_gbps'])
   self.assertEqual(first,{f'f{i}':v for i,v in enumerate(rates)})
   self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
if __name__=='__main__':unittest.main()
