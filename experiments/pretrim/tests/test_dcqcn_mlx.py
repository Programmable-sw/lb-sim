import subprocess,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
class DcqcnMlxTests(unittest.TestCase):
 def test_feedback_coalescing_and_independent_state_transitions(self):
  with tempfile.TemporaryDirectory() as tmp:
   exe=Path(tmp)/'probe'
   subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(BASE/'tests/test_dcqcn_mlx.cpp'),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)

class MlxNetworkTests(unittest.TestCase):
 def test_independent_timers_and_completion(self):
  import argparse,json,sys
  sys.path.insert(0,str(BASE))
  from run_regular import command
  from traffic import write,ecmp
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'TRAFFIC.csv'
   rows=[dict(flow=f'f{i}',role='background',communication_group='incast',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=2*1024*1024,start_us=100,qp_wire_pacing_gbps=400) for i in range(8)]
   write(path,rows)
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=5000,trim_threshold_kib='off')
   cmd=command(a,path)
   for flag,value in {'--trace-level':'full','--leaf-ecn-kmin-kib':'12','--leaf-ecn-kmax-kib':'50','--spine-ecn-kmin-kib':'12','--spine-ecn-kmax-kib':'50'}.items():cmd[cmd.index(flag)+1]=value
   cmd+=['--pfc-headroom-kib','128','--dcqcn-model','mlx']
   p=subprocess.run(cmd,capture_output=True,text=True,check=True,timeout=120)
   ev=[json.loads(l) for l in p.stdout.splitlines()]
   first={};cuts={};alpha={};done={}
   for e in ev:
    if e['event']=='rate_change' and e['reason']=='first_cnp':
     first[e['flow']]=e;self.assertEqual(e['alpha'],1);self.assertEqual(e['new_gbps'],400)
    if e['event']=='rate_change' and e['reason']=='cnp_cut_rate':cuts.setdefault(e['flow'],e)
    if e['event']=='dcqcn_alpha_timer':alpha.setdefault(e['flow'],e)
    if e['event']=='flow_complete':done[e['flow']]=e['time_us']
   self.assertTrue(cuts)
   for flow,e in cuts.items():
    self.assertAlmostEqual(e['time_us']-first[flow]['time_us'],50.001,places=5)
    self.assertEqual(e['new_gbps'],200)
   for flow,e in alpha.items():self.assertAlmostEqual(e['time_us']-first[flow]['time_us'],55,places=5)
   for e in ev:
    if e['event'] in ['rate_change','dcqcn_alpha_timer']:self.assertLessEqual(e['time_us'],done[e['flow']])
   self.assertTrue(next(e for e in ev if e['event']=='budget_status')['run_valid'])

class MlxEqualTimerTests(unittest.TestCase):
 def test_decrease_precedes_recovery_when_deadlines_equal(self):
  import argparse,json,sys
  sys.path.insert(0,str(BASE))
  from run_regular import command
  from traffic import write,ecmp
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'TRAFFIC.csv'
   write(path,[dict(flow=f'f{i}',role='background',communication_group='incast',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=2*1024*1024,start_us=100,qp_wire_pacing_gbps=400) for i in range(8)])
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=5000,trim_threshold_kib='off')
   cmd=command(a,path)
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'0','--leaf-ecn-kmax-kib':'1','--spine-ecn-kmin-kib':'0','--spine-ecn-kmax-kib':'1'}.items():cmd[cmd.index(k)+1]=v
   cmd+=['--pfc-headroom-kib','128','--dcqcn-model','mlx','--dcqcn-decrease-us','10','--dcqcn-recovery-us','10','--dcqcn-cnp-us','1']
   p=subprocess.run(cmd,capture_output=True,text=True,check=True,timeout=120)
   cuts={}
   for l in p.stdout.splitlines():
    e=json.loads(l)
    if e['event']=='rate_change' and e['reason']=='cnp_cut_rate':cuts.setdefault(e['flow'],[]).append(e)
   paired=[v for v in cuts.values() if len(v)>1 and abs(v[1]['time_us']-v[0]['time_us']-10)<1e-5]
   self.assertTrue(paired)
   for v in paired:
    self.assertEqual(v[1]['new_gbps'],100)
    self.assertEqual(v[1]['target_gbps'],400)

class LegacyConfigTests(unittest.TestCase):
 def test_legacy_cannot_silently_ignore_parameter_override(self):
  p=subprocess.run([str(BASE/'.build/htsim_pretrim'),'--dcqcn-model','legacy','--dcqcn-g','.1'],capture_output=True,text=True)
  self.assertNotEqual(p.returncode,0)
  self.assertIn('overrides require mlx',p.stderr)
