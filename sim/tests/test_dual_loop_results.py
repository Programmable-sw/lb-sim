import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'experiments/n-mrc'))
from analyze_dual_loop import summarize_service, after_skip_feedback


class ResultsTest(unittest.TestCase):
    def test_physical_window_and_data_only_spare(self):
        rows = [dict(port='US0->LS_4(0)', bin=150, background=0, bytes=10000, busy_ps=200000),
                dict(port='US0->LS_4(0)', bin=150, background=1, bytes=20000, busy_ps=400000),
                dict(port='US0->LS_4(0)', bin=151, background=0, bytes=50000, busy_ps=1000000)]
        a = summarize_service(rows, 150, 151)
        self.assertEqual(a['S0_fg_bytes'], 10000)
        self.assertEqual(a['S0_bg_bytes'], 20000)
        self.assertAlmostEqual(a['S0_data_only_spare_upper_Gbps'], 160)
        self.assertAlmostEqual(a['healthy_data_only_spare_upper_Gbps'], 2800)

    def test_skip_must_precede_original_send(self):
        rows = [dict(last_bad_skip_ps=None, send_ps=30),
                dict(last_bad_skip_ps=20, send_ps=10),
                dict(last_bad_skip_ps=20, send_ps=30)]
        self.assertEqual(after_skip_feedback(rows), [rows[2]])


if __name__ == '__main__':
    unittest.main()
