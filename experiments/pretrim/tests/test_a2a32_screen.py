import importlib
import unittest
from collections import Counter


class A2A32(unittest.TestCase):
    def test_frozen_shape(self):
        m = importlib.import_module('run_a2a32_screen')
        rows = m.a2a_rows()
        self.assertEqual(len(rows), 1984)
        groups = []
        for job in ('A2A-A', 'A2A-B'):
            g = [r for r in rows if r['communication_group'] == job]
            ns = {r['src'] for r in g}
            groups.append(ns)
            self.assertEqual(len(ns), 32)
            self.assertEqual(Counter(n // 16 for n in ns), dict.fromkeys(range(8), 4))
            self.assertEqual(len({(r['src'], r['dst']) for r in g}), 32*31)
            for stage, p in enumerate((8, 8, 8, 7)):
                batch = [r for r in g if r['app_stage'] == stage]
                for key in ('src', 'dst'):
                    self.assertEqual(Counter(r[key] for r in batch), dict.fromkeys(ns, p))
            self.assertTrue(all(r['src'] != r['dst'] and r['payload_bytes'] == 1048576
                                and r['qp_wire_pacing_gbps'] == 400 for r in g))
        self.assertFalse(groups[0] & groups[1])
        self.assertTrue({112, 113} <= groups[0])
        self.assertTrue({116, 117} <= groups[1])


if __name__ == '__main__':
    unittest.main()
