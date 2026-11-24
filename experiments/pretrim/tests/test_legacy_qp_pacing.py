import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_regular import command
from traffic import write, ecmp


class LegacyQpPacingTests(unittest.TestCase):
    def test_shared_pacer_preserves_legacy_cnp_control(self):
        self.check_model("legacy", 399.21875)

    def test_corrected_decrease_reaches_qp_sender(self):
        self.check_model("legacy-fixed", 200.0)

    def check_model(self, model, first_rate):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'TRAFFIC.csv'
            write(path, [dict(flow=f'f{i}', role='background', communication_group='probe',
                             src=i*16, dst=127, spine=ecmp(41, i*16, 127),
                             payload_bytes=2*1024*1024, start_us=100,
                             qp_wire_pacing_gbps=400) for i in range(2)])
            args = argparse.Namespace(workload='WebSearch', lb='ecmp', seed=41,
                transport='unordered', sender_cap=0, rx_window=128, normal=True,
                lb_implementation='legacy', study_end_us=5000, trim_threshold_kib='off')
            cmd = command(args, path)
            for key, value in {'--trace-level':'full', '--leaf-ecn-kmin-kib':'1', '--leaf-ecn-kmax-kib':'4'}.items():
                cmd[cmd.index(key)+1] = value
            run = subprocess.run(cmd + ['--pfc-headroom-kib','128','--dcqcn-model',model,
                '--dcqcn-pacing','qp','--ecn-scope','all'], capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr)
            events = [json.loads(line) for line in run.stdout.splitlines()]
            pending, peak, cuts = {}, 0, []
            for e in events:
                if e['event'] == 'packet_send':
                    pending.setdefault(e['flow'], set()).add(e['psn'])
                    peak = max(peak, len(pending[e['flow']]))
                if e['event'] == 'source_packet_tx':
                    pending.setdefault(e['flow'], set()).discard(e['psn'])
                if e['event'] == 'rate_change' and e['reason'] == 'cnp_cut_rate':
                    cuts.append(e)
            self.assertTrue(cuts)
            self.assertAlmostEqual(cuts[0]['new_gbps'], first_rate)
            summary=next(e for e in events if e['event']=='dcqcn_model_summary')
            self.assertEqual(summary['model'],model)
            self.assertEqual(summary['alpha_initial'],1 if model=='legacy-fixed' else 0)
            self.assertLessEqual(peak, 1)
            self.assertEqual(sum(e['event']=='flow_complete' for e in events), 2)
            self.assertTrue(any(e['event']=='cnp_send' for e in events))
            self.assertTrue(next(e for e in events if e['event']=='budget_status')['run_valid'])
