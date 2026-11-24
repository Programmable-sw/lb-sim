import argparse,json,subprocess,sys,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from run_regular import command
from traffic import write,ecmp
class SourceEcnTest(unittest.TestCase):
 def test_source_leaf_marks_congested_uplink(self):
  with tempfile.TemporaryDirectory() as tmp:
   used=set();rows=[]
   for i in range(16):
    d=next(d for d in range(16,128) if d not in used and ecmp(41,i,d)==0);used.add(d)
    rows.append(dict(flow=f'f{i}',role='background',communication_group='source-bottleneck',src=i,dst=d,spine=0,payload_bytes=262144,start_us=100,qp_wire_pacing_gbps=400))
   path=Path(tmp)/'TRAFFIC.csv';write(path,rows)
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=5000,trim_threshold_kib='off')
   cmd=command(a,path)
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'12','--leaf-ecn-kmax-kib':'50','--spine-ecn-kmin-kib':'12','--spine-ecn-kmax-kib':'50'}.items():cmd[cmd.index(k)+1]=v
   cmd+=['--pfc-headroom-kib','128']
   for scope in ['all','legacy-downstream']:
    p=subprocess.run(cmd+['--ecn-scope',scope],capture_output=True,text=True,check=True)
    events=[json.loads(l) for l in p.stdout.splitlines()]
    source=[e for e in events if e['event']=='ecn_decision' and e['egress_port']=='leaf0-spine0']
    if scope=='all':
     self.assertEqual(len(source),16*65)
     self.assertTrue(any(e['marked'] for e in source))
    else:self.assertFalse(source)
    self.assertTrue(next(e for e in events if e['event']=='budget_status')['run_valid'])
