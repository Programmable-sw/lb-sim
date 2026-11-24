from pathlib import Path
import unittest

SRC = Path(__file__).resolve().parents[1] / 'results/adaptive-immediate-gate-20261110/source_snapshot/main.cpp'

class ImmediateGate(unittest.TestCase):
    def test_periodic_finite_install(self):
        s = SRC.read_text()
        body = s.split('void poll_trim_threshold(){', 1)[1].split('void at_leaf(', 1)[0]
        self.assertNotIn('UINT64_MAX', body)
        self.assertIn('adaptive_installed[port]=k;', body)
        self.assertNotIn('schedule(sampled+', body)
    def test_actual_pause_still_required(self):
        self.assertIn('pretrim&&actual_gate&&q+p->memory>active_threshold', SRC.read_text())

if __name__ == '__main__':
    unittest.main()
