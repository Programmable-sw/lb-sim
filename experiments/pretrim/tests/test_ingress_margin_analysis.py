import sys,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from analyze_ingress_margin_rho import normalized,baseline_tasks
from run_ingress_margin_rho import read,OUT

class ComparisonInputs(unittest.TestCase):
 def test_all_archived_nonpolicy_inputs_identical(self):
  tasks=read(OUT/'FROZEN.json')['tasks']
  refs={(t['workload'],t['consume_gbps'],t['pause_duration_us']):t for t in tasks if t['rho']==.05}
  self.assertEqual(len(tasks),90);self.assertEqual(len(refs),18)
  old=baseline_tasks();self.assertEqual(len(old),108)
  for t in old:
   ref=refs[(t['workload'],t['consume_gbps'],t['pause_duration_us'])]
   self.assertEqual(normalized(t),normalized(ref))
   self.assertEqual(t['traffic_sha256'],ref['traffic_sha256'])
 def test_cc_change_is_not_ignored(self):
  t=read(OUT/'FROZEN.json')['tasks'][0];changed=dict(t,argv=list(t['argv']))
  i=changed['argv'].index('--hybrid-common-cc');changed['argv'][i+1]='dcqcn'
  self.assertNotEqual(normalized(t),normalized(changed))

if __name__=='__main__':unittest.main()
