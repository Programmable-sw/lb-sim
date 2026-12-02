import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from extract_sync_visuals import weighted_mean,quantile,contained_bins,group_balance,hist_quantile_interval,age_group

class Stats(unittest.TestCase):
    def test_zero_time_is_not_dropped(self):
        self.assertEqual(weighted_mean([1024*100,0],200),512)
    def test_quantiles(self):
        self.assertEqual(quantile([0]*95+[100]*5,.95),0)
        self.assertEqual(quantile([0]*95+[100]*5,.99),100)
    def test_rounds_do_not_interpolate_unknown_boundary(self):
        self.assertEqual(list(contained_bins(146,398,100)),[2])
        self.assertEqual(list(contained_bins(100,400,100)),[1,2,3])
    def test_groups_not_pooled(self):
        self.assertEqual(group_balance([1]*8),(0,0))
        spread,cv=group_balance([0,2]);self.assertEqual((spread,cv),(2,1))
        self.assertIsNone(group_balance([0]*8)[1])
    def test_histogram_quantile_is_interval_not_point(self):
        self.assertEqual(hist_quantile_interval([95,5],[0,10,100],.99),(10,100))
    def test_expired_and_mixed_not_fresh_distribution(self):
        self.assertEqual(age_group(dict(count=100,accepted=100)),'fresh')
        self.assertEqual(age_group(dict(count=100,accepted=0)),'expired')
        self.assertEqual(age_group(dict(count=100,accepted=95)),'mixed')

if __name__=='__main__':unittest.main()
