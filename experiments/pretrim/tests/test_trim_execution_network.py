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
    def test_ingress_latches_until_observed_resume(self):
        observations = [('ideal', []), ('polled', []),
                        ('polled', ['--trim-pfc-poll-us', '.25', '--trim-pfc-read-delay-us', '0'])]
        for model, flags in observations:
            with self.subTest(model=model, flags=flags):
                events = self.run_point(['--trim-execution-model', model,
                                         '--trim-ingress-margin-kib', '1900'] + flags)
                config = next(e for e in events if e['event'] == 'trim_execution_config')
                self.assertEqual(config['policy'], 'ingress')
                self.assertNotIn('ingress_scheme', config)
                self.assertNotIn('ingress_hysteresis_bytes', config)
                active = {}
                observed = {}
                opened = closed = trimmed_below_limit = 0
                for e in events:
                    if e['event'] == 'trim_execution_sample':
                        observed[e['port']] = e
                    elif e['event'] == 'trim_execution_ingress_gate':
                        port = e['port']
                        self.assertNotIn('d_bytes', e)
                        self.assertNotIn('ingress_scheme', e)
                        self.assertNotEqual(active.get(port, False), e['active'])
                        self.assertEqual(observed[port]['observed_paused'], e['observed_paused'])
                        self.assertEqual(e['limit_bytes'], max(0, e['xoff_bytes'] - 1900*1024))
                        if e['active']:
                            self.assertTrue(e['observed_paused'])
                            self.assertGreater(e['max_contributing_pg_bytes'], 0)
                            self.assertGreaterEqual(e['max_contributing_pg_bytes'], e['limit_bytes'])
                            opened += 1
                        else:
                            self.assertFalse(e['observed_paused'])
                            self.assertEqual(e['time_us'], observed[port]['time_us'])
                            closed += 1
                        active[port] = e['active']
                    elif e['event'] == 'trim_execution_decision':
                        self.assertNotIn('trim_xon_bytes', e)
                        self.assertNotIn('ingress_scheme', e)
                        self.assertEqual(e['trim'], active.get(e['port'], False))
                        if e['trim']:
                            self.assertTrue(e['observed_paused'])
                            self.assertEqual(e['port'], 'leaf7-nic112')
                            if e['max_contributing_pg_bytes'] < e['limit_bytes']:
                                trimmed_below_limit += 1
                    elif e['event'] == 'pretrim_mark':
                        self.assertTrue(e['pretrim'])
                self.assertGreater(opened, 0)
                self.assertEqual(opened, closed)
                if model == 'polled' and not flags:
                    self.assertGreater(trimmed_below_limit, 0, 'fixture must drain while PAUSE is still observed')

    def test_only_contributing_pgs_can_open_each_egress(self):
        # NICs 112 and 113 pause on the same leaf. Their data arrives on distinct PGs.
        events = self.run_point(['--trim-execution-model', 'ideal', '--trim-ingress-margin-kib', '1900'],
                                traffic='ingress_isolation.csv')
        opened = set()
        isolated_decisions = 0
        for e in events:
            if e['event'] == 'trim_execution_ingress_gate' and e['active']:
                self.assertGreaterEqual(e['max_contributing_pg_bytes'], e['limit_bytes'])
                opened.add(e['port'])
            if (e['event'] == 'trim_execution_decision' and e['port'] == 'leaf7-nic113'
                    and e['port'] not in opened and e['observed_paused']
                    and e['max_contributing_pg_bytes'] < e['limit_bytes'] <= e['max_pg_bytes']):
                self.assertFalse(e['trim'])
                isolated_decisions += 1
        self.assertGreater(isolated_decisions, 0, 'the other egress must have a PG above the live limit')
        self.assertEqual(opened, {'leaf7-nic112', 'leaf7-nic113'})

    def test_corrected_read_latency_config(self):
        es = self.run_point(['--trim-execution-model', 'polled'])
        config = next(e for e in es if e['event'] == 'trim_execution_config')
        self.assertEqual(config['poll_us'], 2)
        self.assertEqual(config['pfc_read_delay_us'], 1)
        self.assertEqual(config['install_delay_us'], 0)

    def test_ingress_packet_events_match_baseline(self):
        baseline = os.environ.get('BASELINE_BINARY')
        if not baseline:
            self.skipTest('set BASELINE_BINARY for captured before/after comparison')
        def physics(events):
            return [e for e in events if not e['event'].startswith('trim_execution_')]
        for model in ('ideal', 'polled'):
            for threshold in ([], ['--trim-threshold', 'off']):
                with self.subTest(model=model, threshold=threshold):
                    flags = ['--trim-execution-model', model, '--trim-ingress-margin-kib', '1900'] + threshold
                    self.assertEqual(physics(self.run_point(flags, binary=baseline)), physics(self.run_point(flags)))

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

    def test_orthogonal_policy_execution(self):
        policies = [([], 'fixed'), (['--trim-ingress-rho', '.25'], 'ingress-rho'),
                    (['--trim-ingress-margin-kib', '256'], 'ingress'),
                    (['--trim-tx-margin-kib', '256'], 'tx-margin')]
        for flags, policy in policies:
            for model in ('ideal', 'polled'):
                with self.subTest(policy=policy, model=model):
                    events = self.run_point(flags + ['--trim-execution-model', model])
                    config = next(e for e in events if e['event'] == 'trim_execution_config')
                    self.assertEqual((config['model'], config['policy']), (model, policy))
                    samples = {}
                    decisions = 0
                    actual = {}
                    history = {}
                    ingress_states = {}
                    stale_decisions = 0
                    live_limits = {}
                    for e in events:
                        if e['event'] == 'NIC_PFC_RX':
                            actual[e['port']] = e['xoff']
                            history.setdefault(e['port'], []).append((e['time_us'], e['xoff']))
                        if e['event'] == 'leaf_pfc_expire':
                            actual[e['port']] = False
                            history.setdefault(e['port'], []).append((e['time_us'], False))
                        if e['event'] == 'trim_execution_ingress_gate':
                            self.assertEqual(e['limit_bytes'], max(0, e['xoff_bytes']-256*1024))
                            if e['active']:
                                self.assertTrue(e['observed_paused'])
                                self.assertGreaterEqual(e['max_contributing_pg_bytes'], e['limit_bytes'])
                            else:
                                self.assertFalse(e['observed_paused'])
                            ingress_states[e['port']] = e['active']
                        if e['event'] == 'trim_execution_sample':
                            self.assertEqual(e['actual_paused'], actual.get(e['port'], False))
                            if model == 'polled':
                                self.assertAlmostEqual(e['sample_us'] % 2, 0)
                                self.assertAlmostEqual(e['time_us']-e['sample_us'], 1)
                                captured = [v for t, v in history.get(e['port'], []) if t <= e['sample_us']]
                                self.assertEqual(e['observed_paused'], captured[-1] if captured else False)
                            else:
                                self.assertEqual(e['sample_us'], e['time_us'])
                                self.assertEqual(e['observed_paused'], e['actual_paused'])
                            if policy == 'ingress':
                                self.assertIsNone(e['limit_bytes'])  # The PG limit follows live XOFF.
                            if e['observed_paused'] and policy == 'ingress-rho':
                                self.assertEqual(e['limit_bytes'], max(0, e['xoff_bytes']-e['max_pg_bytes'])*8*250000//9000000)
                            if e['observed_paused'] and policy == 'tx-margin':
                                self.assertEqual(e['limit_bytes'], max(0, e['xoff_bytes'] - e['max_pg_bytes'] - 256*1024))
                            previous = samples.get(e['port'])
                            if previous:
                                self.assertNotEqual(previous['observed_paused'], e['observed_paused'])
                            samples[e['port']] = e
                        if e['event'] != 'trim_execution_decision':
                            continue
                        decisions += 1
                        stale_decisions += e['actual_paused'] != e['observed_paused']
                        self.assertEqual(e['actual_paused'], actual.get(e['port'], False))
                        if model == 'ideal':
                            self.assertEqual(e['observed_paused'], e['actual_paused'])
                        s = samples.get(e['port'])
                        self.assertEqual(e['observed_paused'], bool(s and s['observed_paused']))
                        if e['observed_paused']:
                            if policy != 'ingress':
                                self.assertEqual(e['limit_bytes'], s['limit_bytes'])
                            self.assertEqual(e['sample_us'], s['sample_us'])
                        if policy == 'ingress':
                            self.assertEqual(e['limit_bytes'], max(0, e['xoff_bytes']-256*1024))
                            self.assertEqual(e['ingress_gate_active'], ingress_states.get(e['port'], False))
                            if e['observed_paused']:
                                live_limits.setdefault((e['port'], e['observed_episode']), set()).add(e['limit_bytes'])
                        if not e['observed_paused']:
                            self.assertFalse(e['trim'])
                            continue
                        expected = (e['ingress_gate_active'] if policy == 'ingress'
                                    else e['queue_bytes']+e['packet_bytes'] > e['limit_bytes'])
                        self.assertEqual(e['trim'], expected)
                    self.assertGreater(decisions, 0)
                    self.assertTrue(samples)
                    if model == 'ideal':
                        self.assertEqual(stale_decisions, 0)
                    elif policy == 'fixed':
                        self.assertGreater(stale_decisions, 0, 'fixture must exercise delayed PFC visibility')
                    if policy == 'ingress':
                        self.assertTrue(any(len(values)>1 for values in live_limits.values()),
                                        'live limit must change within a continuous observed PAUSE')

    def test_ingress_gate_trigger_and_protocol_delivery(self):
        # A large margin arms the gate during PAUSE and exercises header/NACK recovery.
        for protocol in ('ops', 'mprdma', 'reps'):
            for model in ('ideal', 'polled'):
                with self.subTest(protocol=protocol, model=model):
                    events = self.run_point(['--trim-execution-model', model,
                                             '--trim-ingress-margin-kib', '4096'], protocol)
                    self.assertTrue(any(e['event'] == 'trim_execution_decision' and e['trim'] for e in events))
                    self.assertTrue(all(e['pretrim'] for e in events if e['event'] == 'pretrim_mark'))

    def test_default_ideal_and_off_baseline_parity(self):
        baseline = os.environ.get('BASELINE_BINARY')
        if not baseline:
            self.skipTest('set BASELINE_BINARY for captured before/after comparison')
        def physics(es):
            return [e for e in es if not e['event'].startswith('trim_execution_')]
        def same_events(a, b):
            self.assertEqual(len(a), len(b))
            for i, (x, y) in enumerate(zip(a, b)):
                self.assertEqual(x, y, f'first differing event {i}')
        for proto in ('ops', 'mprdma', 'reps'):
            before = self.run_point(protocol=proto, binary=baseline)
            default = self.run_point(protocol=proto)
            ideal = self.run_point(['--trim-execution-model', 'ideal'], proto)
            same_events(physics(before), physics(default))
            same_events(physics(before), physics(ideal))
        before = self.run_point(['--trim-threshold', 'off'], binary=baseline)
        after = self.run_point(['--trim-threshold', 'off', '--trim-execution-model', 'polled',
                                '--trim-ingress-rho', '.25'])
        same_events([e for e in physics(before) if e['event'] != 'hybrid_trim_decision'],
                    [e for e in physics(after) if e['event'] != 'hybrid_trim_decision'])
        legacy_flags = ['--trim-adaptive-gamma', '.1']
        same_events(physics(self.run_point(legacy_flags, binary=baseline)),
                    physics(self.run_point(legacy_flags)))

    def test_invalid_combinations(self):
        for extra in (['--trim-execution-model', 'unknown'],
                      ['--trim-pfc-poll-us', '3'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-poll-us', '0'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-poll-us', 'nan'],
                      ['--trim-execution-model', 'polled', '--trim-pfc-read-delay-us', '-1'],
                      ['--trim-pfc-read-delay-us', '1'],
                      ['--trim-ingress-rho', '1'], ['--trim-ingress-rho', 'nan'],
                      ['--trim-ingress-rho', '.25', '--trim-ingress-margin-kib', '256'],
                      ['--trim-execution-model', 'polled', '--trim-writeback-us', '1'],
                      ['--trim-adaptive-gamma', '.1', '--trim-execution-model', 'ideal']):
            p = subprocess.run([BIN] + self.args() + extra, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 2, (extra, p.stderr))

    def test_removed_ingress_selector_is_rejected(self):
        for value in ('0', '1', 'B', '2'):
            with self.subTest(value=value):
                flags = ['--trim-ingress-margin-kib', '256', '--trim-ingress-scheme', value]
                p = subprocess.run([BIN] + self.args() + flags, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, text=True, timeout=10)
                self.assertEqual(p.returncode, 2)
                self.assertIn('unknown or incomplete option: --trim-ingress-scheme', p.stderr)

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
