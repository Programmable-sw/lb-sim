import json,subprocess,sys,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from dcqcn_nvidia_incast import cmd,rows
from traffic import write
class InitialRateTests(unittest.TestCase):
 def test_initial_rate_not_permanent_cap(self):
  source='''#include "dcqcn_mlx.h"
#include <cassert>
int main(){auto c=pretrim::DcqcnMlxConfig::nvidia_barre();c.initial_gbps=100;pretrim::DcqcnMlxState s(400,c);assert(s.rate()==100);s.on_cnp_at(0);for(int i=0;i<10000;i++)s.recover(i%2);assert(s.rate()>100);assert(s.rate()<=400);}
'''
  with tempfile.TemporaryDirectory()as t:
   p=Path(t);(p/'test.cpp').write_text(source)
   subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(p/'test.cpp'),'-o',str(p/'test')],check=True)
   subprocess.run([str(p/'test')],check=True)
 def test_initial_packet_pacing(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(1,size=128*1024))
   r=subprocess.run(cmd(p)+['--dcqcn-initial-rate-gbps','100'],capture_output=True,text=True,timeout=30)
   self.assertEqual(r.returncode,0,r.stderr)
   es=[json.loads(l)for l in r.stdout.splitlines()];tx=[e for e in es if e['event']=='source_packet_tx']
   self.assertEqual(tx[0]['current_rate_gbps'],100)
   self.assertGreaterEqual(tx[1]['time_us']-tx[0]['time_us']+1e-6,.332)
   self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])

class StartupProbeTests(unittest.TestCase):
 def test_uncongested_low_start_increases_before_any_cnp(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'traffic.csv';write(p,rows(1,size=4*1024*1024))
   c=cmd(p)+['--dcqcn-initial-rate-gbps','100','--dcqcn-recovery-us','20','--dcqcn-ai-gbps','0.008','--dcqcn-hai-gbps','0.08']
   run=subprocess.run(c,capture_output=True,text=True,timeout=60);self.assertEqual(run.returncode,0,run.stderr)
   es=[json.loads(l)for l in run.stdout.splitlines()];self.assertFalse(any(e['event']=='cnp_arrive'for e in es))
   inc=[e for e in es if e['event']=='rate_change'];self.assertTrue(inc)
   self.assertAlmostEqual(inc[0]['time_us'],120,places=5);self.assertAlmostEqual(inc[0]['new_gbps'],100.004,places=5)
   self.assertTrue(any(e['reason'].startswith('byte_')for e in inc))
   self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
 def test_first_cnp_after_probe_and_default_line_start(self):
  source='''#include "dcqcn_mlx.h"
#include <cassert>
int main(){auto c=pretrim::DcqcnMlxConfig::nvidia_barre();pretrim::DcqcnMlxState normal(400,c);assert(!normal.start_sending());assert(!normal.started());c.initial_gbps=100;c.min_dec_percent=80;pretrim::DcqcnMlxState low(400,c);assert(low.start_sending());assert(!low.start_sending());assert(low.started());low.recover();double before=low.rate();assert(low.on_cnp_at(100000000));assert(low.rate()==before*.8);assert(low.timer_stage()==0&&low.byte_stage()==0);assert(!low.start_sending());}
'''
  with tempfile.TemporaryDirectory()as t:
   p=Path(t);(p/'test.cpp').write_text(source);subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(p/'test.cpp'),'-o',str(p/'test')],check=True);subprocess.run([str(p/'test')],check=True)

if __name__=='__main__':unittest.main()
