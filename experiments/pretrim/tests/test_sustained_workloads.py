import importlib.util
import unittest
from pathlib import Path

class Workloads(unittest.TestCase):
    def test_frozen_inputs(self):
        p=Path(__file__).resolve().parents[1]/'run_sustained_rho.py'
        self.assertTrue(p.exists(), 'sustained workload generator is not implemented')
        spec=importlib.util.spec_from_file_location('runner',p)
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        a=m.workload_rows('a2a')
        self.assertEqual(len(a),546)
        self.assertEqual(len({(r['src'],r['dst']) for r in a}),546)
        for group in ('A2A-A','A2A-B'):
            g=[r for r in a if r['communication_group']==group]
            n=18 if group=='A2A-A' else 16
            self.assertEqual({r['app_stage'] for r in g},set(range(n-1)))
            for stage in range(n-1):
                s=[r for r in g if r['app_stage']==stage]
                self.assertEqual(len(s),n)
                self.assertEqual(len({r['src'] for r in s}),n)
                self.assertEqual(len({r['dst'] for r in s}),n)
                self.assertTrue(all(r['src']!=r['dst'] and r['payload_bytes']==4*1024**2 for r in s))
        p=m.workload_rows('permutation')
        self.assertEqual(len(p),128)
        self.assertTrue(all(r['payload_bytes']==64*1024**2 for r in p))
        w=m.workload_rows('websearch')
        self.assertGreater(max(float(r['start_us']) for r in w),1500)
        self.assertTrue(all(50<=float(r['start_us'])<1550 for r in w))
        self.assertEqual(w,m.workload_rows('websearch'))

if __name__=='__main__':unittest.main()
