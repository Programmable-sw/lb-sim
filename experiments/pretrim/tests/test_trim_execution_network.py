"""Standalone trim regression tests with real PFC events.

TEST_BINARY=/path/new BASELINE_BINARY=/path/before python3 -m unittest ...
"""
import json
import os
import subprocess
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
BIN = os.environ.get('TEST_BINARY', str(BASE / '.build/htsim_pretrim'))


class TrimExecutionNetwork(unittest.TestCase):
    def test_corrected_read_latency_config(self):
        es = self.run_point(['--trim-execution-model', 'polled'])
        config = next(e for e in es if e['event'] == 'trim_execution_config')
        self.assertEqual(config['poll_us'], 2)
        self.assertEqual(config['pfc_read_delay_us'], 1)
        self.assertEqual(config['install_delay_us'], 0)

    def args(self, protocol='ops', traffic='reliability.csv'):
        args = json.loads((BASE / f'tests/fixtures/{protocol}.json').read_text())['args']
        args[args.index('--traffic-csv') + 1] = str(BASE / 'tests/fixtures' / traffic)
        args[args.index('--study-end-us') + 1] = '5000'
        return args

    def run_point(self, extra=(), protocol='ops', binary=BIN, traffic='reliability.csv'):
        p = subprocess.run([binary] + self.args(protocol, traffic) + list(extra),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        events = [json.loads(line) for line in p.stdout.splitlines()]
        budget = next(e for e in events if e['event'] == 'budget_status')
        for field in ('run_valid', 'reliable_delivery', 'final_drained', 'receiver_delivery_valid'):
            self.assertTrue(budget[field], budget)
        flow_count = len((BASE / 'tests/fixtures' / traffic).read_text().splitlines()) - 1
        self.assertEqual(sum(e['event'] == 'flow_complete' for e in events), flow_count)
        return events

    def test_invalid_combinations(self):
        for extra in (['--trim-execution-model', 'unknown'],
                      ['--trim-pfc-poll-us', '3'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-poll-us', '0'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-poll-us', 'nan'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-read-delay-us', '-1'],
                      ['--trim-pfc-read-delay-us', '1']):
            p = subprocess.run([BIN] + self.args() + extra, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 2, (extra, p.stderr))

    def test_poll_interval_and_summary_log(self):
        events = self.run_point(['--trim-execution-model', 'polled', '--trim-pfc-poll-us', '5',
                                 '--trim-threshold', '0', '--trace-level', 'summary'])
        samples = [e for e in events if e['event'] == 'trim_execution_sample']
        self.assertTrue(samples)
        self.assertTrue(all(e['sample_us'] % 5 == 0 and e['time_us']-e['sample_us']==1 for e in samples))
        self.assertFalse(any(e['event'] == 'trim_execution_decision' for e in events))
        self.assertTrue(any(e['event'] == 'trim' for e in events))


if __name__ == '__main__':
    unittest.main()
