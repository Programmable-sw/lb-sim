import argparse,json,subprocess,tempfile,unittest,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from run_regular import command
from traffic import write,ecmp
class LegacyFactorIntegrationTests(unittest.TestCase):
 def test_four_single_factor_presets(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'traffic.csv';used=set();rows=[]
   for i in range(8):
    dst=next(n for n in range(16,128) if n not in used and ecmp(41,i,n)==0);used.add(dst)
    rows.append(dict(flow=f'f{i}',role='background',communication_group='probe',src=i,dst=dst,spine=0,payload_bytes=4*1024*1024,start_us=100,qp_wire_pacing_gbps=400))
   write(path,rows)
   a=argparse.Namespace(workload='WebSearch',lb='ecmp',seed=41,transport='unordered',sender_cap=0,rx_window=128,normal=True,lb_implementation='legacy',study_end_us=10000,trim_threshold_kib='off')
   args=command(a,path)
   for k,v in {'--trace-level':'full','--leaf-ecn-kmin-kib':'100','--leaf-ecn-kmax-kib':'400'}.items():args[args.index(k)+1]=v
   for name,ai,hai,rec,fast,timers in [('ai',.08,.8,55,5,False),('recovery',5,50,300,5,False),('fast',5,50,55,1,False),('timers',5,50,55,5,True)]:
    with self.subTest(name=name):
     p=subprocess.run(args+['--dcqcn-model',f'legacy-{name}-only','--ecn-scope','all','--dcqcn-pacing','qp','--pfc-headroom-kib','128'],capture_output=True,text=True,timeout=120)
     self.assertEqual(p.returncode,0,p.stderr);es=[json.loads(l) for l in p.stdout.splitlines()];s=next(e for e in es if e['event']=='dcqcn_model_summary')
     for k,v in dict(ai_gbps=ai,hai_gbps=hai,recovery_timer_us=rec,fast_cycles=fast,independent_alpha_timer=timers,independent_decrease_timer=timers,cnp_interval_us=50,alpha_initial=1).items():self.assertEqual(s[k],v)
     first={};last={};recoveries=0
     for e in es:
      if e['event']!='rate_change':continue
      f=e['flow'];t=float(e['time_us'])
      if e['reason']=='cnp_cut_rate':
       if f not in first:self.assertAlmostEqual(e['new_gbps'],200);first[f]=t
       elif timers:self.assertAlmostEqual((t-first[f]-.001)/4,round((t-first[f]-.001)/4),places=4)
       last[f]=t
      elif e['reason'].startswith('timer_') and f in last:
       self.assertAlmostEqual(t-last[f],rec,places=4);last[f]=t;recoveries+=1
     self.assertEqual(len(first),8);self.assertGreater(recoveries,0)
     self.assertEqual(sum(e['event']=='flow_complete' for e in es),8)
     self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
