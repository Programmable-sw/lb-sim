import json,subprocess,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
class LegacyHpccTimerIntegrationTests(unittest.TestCase):
 def test_parameter_preset_and_timer_recovery(self):
  fixture=BASE/'results/websearch-dcqcn-four-waterlines-20261102/diagnostics/legacy_all_scope_qp-100-400/RUN.json'
  cmd=json.loads(fixture.read_text())['argv']
  cmd[0]=str(BASE/'.build/htsim_pretrim')
  cmd+=['--dcqcn-model','legacy-hpcc-timers']
  p=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
  self.assertEqual(p.returncode,0,p.stderr)
  es=[json.loads(l) for l in p.stdout.splitlines()]
  s=next(e for e in es if e['event']=='dcqcn_model_summary')
  for k,v in dict(ai_gbps=.08,hai_gbps=.8,recovery_timer_us=300,fast_cycles=1,alpha_initial=1,cnp_interval_us=50,alpha_timer_us=1,decrease_timer_us=4,independent_alpha_timer=True,independent_decrease_timer=True).items():self.assertEqual(s[k],v)
  alpha_last={}
  for e in es:
   if e['event']=='dcqcn_alpha_timer':
    f=e['flow'];t=float(e['time_us'])
    if f in alpha_last:self.assertAlmostEqual(t-alpha_last[f],1,places=4)
    alpha_last[f]=t
  self.assertTrue(alpha_last)
  finish={e['flow']:float(e['time_us']) for e in es if e['event']=='flow_complete'}
  first_cut={};deferred=0
  for e in es:
   if e['event'] in ('rate_change','dcqcn_alpha_timer') and e['flow'] in finish:
    self.assertLessEqual(float(e['time_us']),finish[e['flow']])
   if e['event']=='rate_change' and e['reason']=='cnp_cut_rate':
    f=e['flow'];t=float(e['time_us'])
    if f not in first_cut:first_cut[f]=t
    else:
     periods=(t-first_cut[f]-.001)/4
     self.assertAlmostEqual(periods,round(periods),places=4)
     self.assertGreaterEqual(round(periods),1);deferred+=1
  self.assertGreater(deferred,0)
  last={};seen=set()
  for e in es:
   if e['event']!='rate_change':continue
   f=e['flow'];reason=e['reason']
   if reason=='cnp_cut_rate':
    if f not in seen:self.assertAlmostEqual(e['new_gbps'],200);seen.add(f)
    last[f]=float(e['time_us'])
   elif reason.startswith('timer_') and f in last:
    self.assertAlmostEqual(float(e['time_us'])-last[f],300,places=4)
    last[f]=float(e['time_us'])
  self.assertTrue(seen)
  self.assertTrue(any(e.get('reason','').startswith('timer_') for e in es))
  # FAST/AI/HAI numerical progression is tested without feedback in test_legacy_timers.cpp;
  # this congested integration scenario may receive another CNP before reaching AI.
  self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])
