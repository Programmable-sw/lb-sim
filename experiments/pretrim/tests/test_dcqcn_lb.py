import argparse, json, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_regular import command
from traffic import ecmp, write
from build import BIN, ROOT

class DcqcnLbTests(unittest.TestCase):
 def test_lb_and_cc_are_independent(self):
  for lb,fault in (('ecmp','none'),('ops','none'),('reps','none'),('reps','payload-loss'),('reps','ack-blackout'),('reps','reuse')):
   with self.subTest(lb=lb,fault=fault), tempfile.TemporaryDirectory() as td:
    path=Path(td)/'input.csv'
    rows=[dict(flow=f'f{i}',role='background',communication_group='probe',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=262144,start_us=100,qp_wire_pacing_gbps=400) for i in range(8)]
    if fault=='reuse':
     rows=rows[:1];rows[0]['payload_bytes']=1048576
    write(path,rows)
    a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True)
    cmd=command(a,path)
    for key,value in {'--lb':lb,'--lb-implementation':'legacy','--trim-threshold':'off','--leaf-ecn-kmin-kib':'0','--leaf-ecn-kmax-kib':'1','--spine-ecn-kmin-kib':'0','--spine-ecn-kmax-kib':'1','--trace-level':'full'}.items():cmd[cmd.index(key)+1]=value
    cmd+=['--dcqcn-model','legacy']
    cmd+=['--unordered-test-fault','none' if fault=='reuse' else fault]
    p=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=60)
    self.assertEqual(p.returncode,0,p.stderr)
    ev=[json.loads(l) for l in p.stdout.splitlines()]
    qp=[e for e in ev if e['event']=='hybrid_qp_config']
    self.assertEqual({e['cc'] for e in qp},{'dcqcn'})
    paths=[e['source'] for e in ev if e['event']=='protocol_path_select']
    self.assertTrue(any(lb in s for s in paths),set(paths))
    if fault!='reuse':self.assertTrue(any(e['event']=='rate_change' and e['reason']=='cnp_cut_rate' for e in ev))
    b=next(e for e in ev if e['event']=='budget_status')
    self.assertTrue(b['run_valid']); self.assertTrue(b['final_drained'])
    self.assertEqual(sum(e['event']=='flow_complete' for e in ev),len(rows))
    if lb=='reps':
     self.assertTrue(any(e['event']=='dcqcn_reps_feedback' for e in ev))
     stats=next(e for e in ev if e['event']=='dcqcn_lb_summary')
     if fault=='reuse':self.assertGreater(stats['reps_cache_reuse'],0)
     if fault=='ack-blackout':self.assertGreater(stats['reps_freeze_entries'],0)
