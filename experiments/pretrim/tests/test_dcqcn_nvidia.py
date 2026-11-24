import argparse,json,subprocess,sys,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from run_regular import command,apply_cc_profile
from traffic import write,ecmp

from dcqcn_nvidia_incast import cmd,rows
class NvidiaTests(unittest.TestCase):
 def test_min_dec_override(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(4))
   c=cmd(p)+['--dcqcn-min-dec-percent','80']
   run=subprocess.run(c,capture_output=True,text=True,timeout=120)
   self.assertEqual(run.returncode,0,run.stderr)
   es=[json.loads(l)for l in run.stdout.splitlines()]
   first=[e for e in es if e['event']=='rate_change'and e['reason']=='first_cnp']
   self.assertEqual(len(first),4)
   for e in first:self.assertAlmostEqual(e['new_gbps'],320)
   config=next(e for e in es if e['event']=='dcqcn_nvidia_summary')
   self.assertEqual(config['min_dec_percent'],80)
  for model,value in [('nvidia-barre','101'),('nvidia-barre','-1'),('nvidia-barre','80.5'),('mlx','80'),('legacy','80')]:
   p=subprocess.run([str(BASE/'.build/htsim_pretrim'),'--dcqcn-model',model,'--dcqcn-min-dec-percent',value],capture_output=True,text=True)
   self.assertEqual(p.returncode,2)
 def test_no_first_cnp_initialization_still_starts_decrease_clock(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(4))
   c=cmd(p)+['--dcqcn-first-cnp-initialize','off']
   run=subprocess.run(c,capture_output=True,text=True,timeout=120)
   self.assertEqual(run.returncode,0,run.stderr)
   es=[json.loads(l)for l in run.stdout.splitlines()]
   self.assertFalse(any(e['event']=='rate_change'and e['reason']=='first_cnp'for e in es))
   cuts=[e for e in es if e['event']=='rate_change'and e['reason']=='cnp_cut_rate']
   self.assertTrue(cuts)
   self.assertLess(cuts[0]['alpha'],.02)
   self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
 def test_independent_exact_initial_alpha(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(4))
   run=subprocess.run(cmd(p)+['--dcqcn-first-cnp-initialize','off','--dcqcn-alpha-initial','1'],capture_output=True,text=True,timeout=120)
   self.assertEqual(run.returncode,0,run.stderr)
   es=[json.loads(l)for l in run.stdout.splitlines()]
   self.assertFalse(any(e['event']=='rate_change'and e['reason']=='first_cnp'for e in es))
   cuts=[e for e in es if e['event']=='rate_change'and e['reason']=='cnp_cut_rate']
   self.assertGreater(cuts[0]['alpha'],.98)
   self.assertEqual(next(e for e in es if e['event']=='dcqcn_nvidia_summary')['initial_alpha_fp'],1024)
 def test_state_machine(self):
  with tempfile.TemporaryDirectory()as t:
   exe=Path(t)/'test';subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(BASE/'tests/test_dcqcn_nvidia.cpp'),'-o',str(exe)],check=True);subprocess.run([str(exe)],check=True)
 def network(self,n,shared=False,fault=False,summary=False):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(n,shared=shared))
   c=cmd(p)
   if fault:c[c.index('--rx-mode')+1]='pause'
   if summary:c[c.index('--trace-level')+1]='summary'
   r=subprocess.run(c,text=True,capture_output=True,timeout=120)
   self.assertEqual(r.returncode,0,r.stderr)
   return [json.loads(l)for l in r.stdout.splitlines()]
 def test_complete_config_visible_in_summary_mode(self):
  es=self.network(1,summary=True)
  resolved=next(e for e in es if e['event']=='resolved_config')
  self.assertAlmostEqual(resolved['dcqcn_g'],4/1024,places=6)
  config=next((e for e in es if e['event']=='dcqcn_nvidia_summary'),None)
  self.assertIsNotNone(config)
  self.assertEqual(config['byte_threshold_bytes'],2097088)
  self.assertEqual(config['dce_tcp_g'],1020)
 def test_uncongested_and_shared_physical_port(self):
  for n,shared in [(1,False),(2,True)]:
   es=self.network(n,shared);self.assertEqual(sum(e['event']=='flow_complete'for e in es),n)
   self.assertFalse(any(e['event']=='rate_change'for e in es))
   b=next(e for e in es if e['event']=='budget_status');self.assertTrue(b['run_valid']);self.assertEqual(b['serializer_overlap_violations'],0)
   tx=[e for e in es if e['event']=='tx_start'and e['port']=='nic0-leaf0']
   for prev,nxt in zip(tx,tx[1:]):self.assertGreaterEqual(nxt['time_us']+1e-6,prev['tx_end_us'])
 def test_existing_pause_pfc_and_reliable_completion(self):
  es=self.network(4,fault=True)
  summary=next(e for e in es if e['event']=='summary')
  self.assertEqual(summary['incomplete_flows'],0)
  self.assertTrue(any(e['event']=='PFC_TX' for e in es))
  b=next(e for e in es if e['event']=='budget_status')
  self.assertTrue(b['reliable_delivery']and b['final_drained']and b['run_valid'])
 def test_cnp_cut_and_live_pacing(self):
  es=self.network(4);done={e['flow']:e['time_us']for e in es if e['event']=='flow_complete'};self.assertEqual(len(done),4)
  cuts=[e for e in es if e['event']=='rate_change'and e['reason']in ('first_cnp','cnp_cut_rate')];self.assertTrue(cuts)
  previous={};rates={};tx_last={};cnp_sent={};psn_flow={}
  for e in es:
   k=e['event']
   if k=='packet_send':psn_flow[e['psn']]=e['flow']
   if k=='cnp_send':
    f=psn_flow[e['psn']]
    if f in cnp_sent:self.assertGreaterEqual(e['time_us']-cnp_sent[f],2-1e-6)
    cnp_sent[f]=e['time_us']
   if k=='rate_change':
    f=e['flow'];self.assertLessEqual(e['time_us'],done[f]);rates[f]=e['new_gbps']
    if e['reason']in ('first_cnp','cnp_cut_rate'):
     self.assertGreaterEqual(e['new_gbps']+1e-6,.95*e['old_gbps'])
     if f in previous:self.assertGreaterEqual(e['time_us']-previous[f],2-1e-6)
     previous[f]=e['time_us']
   if k=='source_packet_tx':
    f=e['flow'];rate=e['current_rate_gbps']
    if f in tx_last:self.assertGreaterEqual(e['time_us']-tx_last[f]+2e-6,4150*8/(rate*1000))
    tx_last[f]=e['time_us']
  self.assertTrue(any(e['current_rate_gbps']<400 for e in es if e['event']=='source_packet_tx'))
  self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
if __name__=='__main__':unittest.main()
