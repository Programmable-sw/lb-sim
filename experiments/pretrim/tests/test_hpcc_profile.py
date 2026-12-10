import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hpcc_dcqcn_profile import flags
class HpccProfileTests(unittest.TestCase):
 def test_400g_profile_units_and_timers(self):
  a=flags(400);d=dict(zip(a[::2],a[1::2]))
  for k,v in {'--dcqcn-alpha-us':'1','--dcqcn-decrease-us':'4','--dcqcn-recovery-us':'300','--dcqcn-fast-cycles':'1','--dcqcn-ai-gbps':'0.08','--dcqcn-hai-gbps':'0.8','--dcqcn-feedback':'ack-ce','--dcqcn-model':'mlx','--dcqcn-pacing':'qp'}.items():self.assertEqual(d[k],v)

class HpccFeedbackNetworkTests(unittest.TestCase):
 def test_ack_feedback_has_no_extra_cnp_packets(self):
  import argparse,json,subprocess,tempfile
  from run_regular import command
  from traffic import write,ecmp
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'TRAFFIC.csv'
   write(p,[dict(flow=f'f{i}',role='background',communication_group='probe',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=262144,start_us=100,qp_wire_pacing_gbps=400) for i in range(8)])
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=5000,trim_threshold_kib='off')
   cmd=command(a,p)
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'0','--leaf-ecn-kmax-kib':'1'}.items():cmd[cmd.index(k)+1]=v
   cmd+=['--pfc-headroom-kib','128']+flags()
   r=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
   self.assertEqual(r.returncode,0,r.stderr)
   ev=[json.loads(l) for l in r.stdout.splitlines()]
   sig=[e for e in ev if e['event']=='dcqcn_ack_ce_feedback']
   self.assertTrue(sig);self.assertFalse(any(e['event']=='cnp_send' for e in ev))
   self.assertEqual(next(e for e in ev if e['event']=='summary')['cnp_events'],0)
   self.assertTrue(any(e['event']=='rate_change' and e['reason']=='cnp_cut_rate' for e in ev))
   self.assertEqual(sum(e['event']=='flow_complete' for e in ev),8)
   self.assertTrue(next(e for e in ev if e['event']=='budget_status')['run_valid'])
   cfg=next(e for e in ev if e['event']=='dcqcn_model_summary')
   self.assertEqual(cfg['feedback'],'ack-ce');self.assertEqual(cfg['fast_cycles'],1)
   qs=[e for e in ev if e['event']=='ecn_port_summary']
   self.assertEqual(sum(e['decisions'] for e in qs),65*(7*3+1))
   for e in qs:self.assertEqual(e['decisions'],e['below_min']+e['ramp']+e['above_max'])

   # Receiver rejection emits CE-bearing NACKs; ACK feedback mode must retain them.
   retry=subprocess.run(cmd+['--nic-rx-capacity-kib','8'],capture_output=True,text=True,timeout=120)
   self.assertEqual(retry.returncode,0,retry.stderr)
   events=[json.loads(l) for l in retry.stdout.splitlines()]
   ce_nacks=[e for e in events if e['event']=='dcqcn_nack_ce_feedback']
   self.assertTrue(ce_nacks)
   self.assertFalse(any(e['event']=='cnp_send' for e in events))

class HpccPacingNetworkTests(unittest.TestCase):
 def test_ack_callbacks_cannot_reserve_a_train_at_stale_rate(self):
  import argparse,json,subprocess,tempfile
  from run_regular import command
  from traffic import write,ecmp
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'TRAFFIC.csv'
   write(p,[dict(flow=f'f{i}',role='background',communication_group='probe',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=2*1024*1024,start_us=100,qp_wire_pacing_gbps=400) for i in range(2)])
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=20000,trim_threshold_kib='off')
   cmd=command(a,p)
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'1','--leaf-ecn-kmax-kib':'4'}.items():cmd[cmd.index(k)+1]=v
   r=subprocess.run(cmd+flags()+['--pfc-headroom-kib','128'],capture_output=True,text=True,timeout=120)
   self.assertEqual(r.returncode,0,r.stderr)
   pending={};peak=0;done=0
   for l in r.stdout.splitlines():
    e=json.loads(l)
    if e['event']=='packet_send':pending.setdefault(e['flow'],set()).add(e['psn']);peak=max(peak,len(pending[e['flow']]))
    if e['event']=='source_packet_tx':pending.setdefault(e['flow'],set()).discard(e['psn'])
    done+=e['event']=='flow_complete'
   self.assertEqual(done,2)
   self.assertLessEqual(peak,1,'ACK-triggered scheduling must not pre-reserve multiple unsent packets per QP')

 def test_qp_pacer_drains_after_loss_and_ack_blackout(self):
  import argparse,json,subprocess,tempfile
  from run_regular import command
  from traffic import write,ecmp
  for lb,fault in [('ecmp','payload-loss'),('ops','ack-blackout'),('reps','ack-blackout')]:
   with self.subTest(lb=lb,fault=fault),tempfile.TemporaryDirectory() as t:
    p=Path(t)/'TRAFFIC.csv'
    write(p,[dict(flow=f'f{i}',role='background',communication_group='probe',src=i*16,dst=127,spine=ecmp(41,i*16,127),payload_bytes=262144,start_us=100,qp_wire_pacing_gbps=400) for i in range(2)])
    a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=20000,trim_threshold_kib='off')
    cmd=command(a,p);cmd[cmd.index('--lb')+1]=lb
    r=subprocess.run(cmd+flags()+['--pfc-headroom-kib','128','--unordered-test-fault',fault],capture_output=True,text=True,timeout=120)
    self.assertEqual(r.returncode,0,r.stderr)
    ev=[json.loads(l) for l in r.stdout.splitlines()]
    self.assertEqual(sum(e['event']=='flow_complete' for e in ev),2)
    budget=next(e for e in ev if e['event']=='budget_status')
    self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
    self.assertGreater(next(e for e in ev if e['event']=='summary')['rto_events'],0)
