import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from analyze_final_sync import prior_share_windows

class Timeline(unittest.TestCase):
    def test_future_window_is_not_prior_avoidance(self):
        # ConsumedSKIP186us; complete postSKIP20us window is190..210us.
        f=dict(skip=dict(time_ps=186000000),send_ps=191000000)
        self.assertIsNone(prior_share_windows(f,20))
        f['send_ps']=210000000
        self.assertEqual(prior_share_windows(f,20),(160,180,190,210))
    def test_aligned_skip(self):
        f=dict(skip=dict(time_ps=180000000),send_ps=200000000)
        self.assertEqual(prior_share_windows(f,20),(160,180,180,200))

if __name__=='__main__':unittest.main()
