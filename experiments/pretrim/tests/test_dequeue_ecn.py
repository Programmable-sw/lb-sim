"""Real queue/PAUSE regression for the frozen dequeue ECN default."""
import json
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
BIN = BASE / '.build/htsim_pretrim'
sys.path.insert(0,str(BASE))
from traffic import ecmp


class DequeueEcnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = json.loads((BASE/'tests/fixtures/ops.json').read_text())
        cls.args = list(fixture['args'])
        options = {'--traffic-csv': str(BASE/'tests/fixtures/reliability.csv'),
                   '--ecn-scope': 'all',
                   '--trace-level': 'full', '--trim-threshold': '100',
                   '--leaf-ecn-kmin-kib': '1', '--leaf-ecn-kmax-kib': '400',
                   '--spine-ecn-kmin-kib': '1', '--spine-ecn-kmax-kib': '400'}
        for flag, value in options.items():
            if flag in cls.args: cls.args[cls.args.index(flag)+1] = value
            else: cls.args += [flag, value]
        p = subprocess.run([str(BIN)] + cls.args, capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        cls.events = [json.loads(line) for line in p.stdout.splitlines()]

    def test_default_is_post_dequeue(self):
        config = next(e for e in self.events if e['event'] == 'resolved_config')
        self.assertEqual(config['ecn_queue_sample'], 'post_dequeue_data_memory_bytes')

    def test_decisions_match_actual_service_and_remaining_queue(self):
        queue = {}; last_service = {}; paused = {}; count = 0; saw_pause = False
        for e in self.events:
            kind = e['event']
            if kind == 'NIC_PFC_RX':
                paused[e['port']] = e['xoff']; saw_pause |= e['xoff']
            elif kind == 'leaf_pfc_expire': paused[e['port']] = False
            elif kind == 'port_enqueue' and e['priority'] == 'data':
                queue[e['port']] = queue.get(e['port'], 0) + e['memory_bytes']
            elif kind == 'tx_start' and e['priority'] == 'data':
                queue[e['port']] -= e['wire_bytes']
                last_service[e['port']] = e['time_us']
            elif kind == 'ecn_decision':
                port = e['egress_port']; count += 1
                self.assertEqual(e['time_us'], last_service.get(port), e)
                self.assertEqual(e['queue_bytes'], queue[port], e)
                self.assertFalse(paused.get(port, False), e)
                self.assertEqual(e.get('phase'), 'post_dequeue')
        self.assertTrue(saw_pause)
        self.assertGreater(count, 0)

    def test_fresh_samples_and_sticky_ce(self):
        seen = {}; repeat = False
        for e in self.events:
            if e['event'] != 'ecn_decision': continue
            self.assertIn('draw_index', e)
            key = (e['psn'], e['egress_port'])
            if key in seen:
                repeat = True
                self.assertNotEqual(seen[key], e['sample'])
            seen[key] = e['sample']
            if e['ce_before']:
                self.assertTrue(e['ce_after'])
            q=e['queue_bytes']; lo=e['kmin_bytes']; hi=e['kmax_bytes']
            prob=0 if q<=lo else (1 if q>hi else e['pmax']*(q-lo)/(hi-lo))
            self.assertAlmostEqual(prob,e['mark_probability'],places=5)
        self.assertTrue(repeat, 'Need an actually retransmitted payload in this regression')

    def test_upstream_ce_survives_later_dequeues(self):
        # The PAUSE fixture has no upstream hotspot. Add one explicitly so this
        # assertion tests a real pre-marked packet, not a vacuous sticky flag.
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'incast.csv'
            with path.open('w') as f:
                w=csv.writer(f)
                w.writerow(['flow','role','communication_group','src','dst','spine',
                            'payload_bytes','start_us','qp_wire_pacing_gbps'])
                seed=int(self.args[self.args.index('--seed')+1])
                for i in range(16):w.writerow([f'ce-{i}','background','micro',i,112,ecmp(seed,i,112),65536,20,400])
            args=list(self.args)
            options={'--traffic-csv':str(path),'--rx-mode':'normal',
                     '--leaf-ecn-kmin-kib':'0','--leaf-ecn-kmax-kib':'1',
                     '--spine-ecn-kmin-kib':'0','--spine-ecn-kmax-kib':'1'}
            for flag,value in options.items():args[args.index(flag)+1]=value
            p=subprocess.run([str(BIN)]+args,capture_output=True,text=True,timeout=120)
            self.assertEqual(p.returncode,0,p.stderr)
            es=[json.loads(l) for l in p.stdout.splitlines()]
            marked=[e for e in es if e['event']=='ecn_decision' and e['ce_before']]
            self.assertTrue(marked)
            self.assertTrue(all(e['ce_after'] for e in marked))
            self.assertTrue(next(e for e in es if e['event']=='budget_status')['run_valid'])

    def test_reliability_and_reproducibility(self):
        budget = next(e for e in self.events if e['event']=='budget_status')
        self.assertTrue(budget['run_valid']); self.assertTrue(budget['final_drained'])
        self.assertTrue(any(e['event']=='trim' for e in self.events))
        p=subprocess.run([str(BIN)]+self.args,capture_output=True,text=True,timeout=120)
        self.assertEqual(p.returncode,0,p.stderr)
        marks=[e for e in self.events if e['event']=='ecn_decision']
        again=[json.loads(l) for l in p.stdout.splitlines() if '"event":"ecn_decision"' in l]
        self.assertEqual(marks,again)


if __name__ == '__main__': unittest.main()
