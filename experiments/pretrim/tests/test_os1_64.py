import importlib
import unittest
from collections import Counter
from pathlib import Path


class OS1(unittest.TestCase):
    def test_topology_entry(self):
        root = Path(__file__).resolve().parents[1]
        text = (root/'results/os1-64-baseline-20261119/source_snapshot/main.cpp').read_text()
        self.assertIn('value=="leaf8x8"', text)
        self.assertIn('nics_per_leaf=8;nic_count=64;leaf_physical_ports=16;spine_physical_ports=8;', text)
        self.assertIn('topology_profile!="leaf8x8"', text)

    def test_inputs(self):
        m = importlib.import_module('run_os1_64_baselines')
        a = m.inputs('a2a')
        self.assertEqual(len(a),1984)
        for job, offsets in [('A2A-A',range(4)),('A2A-B',range(4,8))]:
            ns = {8*l+o for l in range(8) for o in offsets}
            g = [r for r in a if r['communication_group']==job]
            self.assertEqual({r['src'] for r in g},ns)
            for stage, count in enumerate((8,8,8,7)):
                batch = [r for r in g if r['app_stage']==stage]
                for key in ('src','dst'):
                    self.assertEqual(Counter(r[key] for r in batch),dict.fromkeys(ns,count))
        p = m.inputs('permutation')
        self.assertEqual(len(p),64)
        self.assertEqual({r['dst'] for r in p},set(range(64)))
        self.assertTrue(all(r['src']//8!=r['dst']//8 for r in p))
        self.assertTrue(all(r['payload_bytes']==1048576 and r['qp_wire_pacing_gbps']==400 for r in a+p))
        for kind in ('web30','web50'):
            w=m.inputs(kind)
            self.assertEqual(w,m.inputs(kind))
            self.assertGreater(max(float(r['start_us']) for r in w),1050)
            self.assertTrue(all(0<=r['src']<64 and 0<=r['dst']<64 for r in w))


if __name__=='__main__':unittest.main()
