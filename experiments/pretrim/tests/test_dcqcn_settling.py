import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from report_dcqcn_min_dec import settling
class SettlingTests(unittest.TestCase):
 def windows(self):return [dict(start_us=100+i*500,mean=100.,std=20.,p95=130.)for i in range(8)]
 def test_stationary_nonzero_oscillation(self):
  self.assertEqual(settling(self.windows())['settle_time_us'],100)
 def test_startup_is_excluded(self):
  w=self.windows();w[0]['mean']=1000;w[1]['std']=500
  self.assertEqual(settling(w)['settle_time_us'],1100)
 def test_no_settling_with_late_drift(self):
  w=self.windows();w[5]['mean']=1000
  self.assertIsNone(settling(w)['settle_time_us'])
