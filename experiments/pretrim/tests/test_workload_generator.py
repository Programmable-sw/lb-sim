import sys, unittest, subprocess, tempfile, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workload_generator import CDF, CDF_DIR, generate
from traffic import ecmp

class WorkloadTests(unittest.TestCase):
    def test_interpolation(self):
        c = CDF([(0, 0), (10, 50), (30, 100)])
        self.assertEqual(c.mean, 12.5)
        self.assertEqual(c.quantile(75), 20)
        for points in ([(0, 1), (10, 100)], [(0, 0), (0, 100)]):
            with self.assertRaises(ValueError): CDF(points)

    def test_reproducible_valid_arrivals(self):
        c = CDF([(1000, 0), (2000, 100)])
        a = generate(c, seed=41, hosts=4, load=.3, duration_us=10)
        self.assertEqual(a, generate(c, seed=41, hosts=4, load=.3, duration_us=10))
        self.assertNotEqual(a, generate(c, seed=42, hosts=4, load=.3, duration_us=10))
        self.assertEqual(sorted(float(r['start_us']) for r in a), [float(r['start_us']) for r in a])
        for r in a:
            self.assertNotEqual(r['src'], r['dst'])
            self.assertTrue(100 <= float(r['start_us']) < 110)
            self.assertEqual(r['spine'], ecmp(41, r['src'], r['dst']))
            self.assertTrue(1000 <= r['payload_bytes'] <= 2000)
        # Expected 400 arrivals; broad statistical bound, fixed seed.
        self.assertTrue(320 < len(a) < 480)

    def test_upstream_cdf_and_runner(self):
        self.assertAlmostEqual(CDF.read(CDF_DIR / 'WebSearch.txt').mean, 1711250)
        self.assertAlmostEqual(CDF.read(CDF_DIR / 'AliStorage2019.txt').mean, 40869.8)
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, str(CDF_DIR.parent / 'run_regular.py'),
                            '--workload', 'WebSearch', '--hosts', '8',
                            '--duration-us', '100', '--output', d],
                           check=True, stdout=subprocess.DEVNULL)
            plan = json.loads((Path(d) / 'PLANNED_RUN.json').read_text())
            args = plan['argv']
            self.assertEqual(args[args.index('--rx-mode') + 1], 'normal')
            self.assertEqual(args[args.index('--protocol') + 1], 'dcqcn')
            meta = json.loads((Path(d) / 'GENERATOR.json').read_text())
            self.assertEqual(meta['flows'], 8)
            self.assertEqual(meta['bandwidth_gbps'], 400)

    def test_invalid_and_empty(self):
        c = CDF([(0, 0), (10000, 100)])
        for kwargs in ({'hosts':1}, {'load':0}, {'load':float('nan')}, {'duration_us':-1}):
            with self.assertRaises(ValueError): generate(c, **kwargs)
        self.assertEqual(generate(c, duration_us=.000001), [])

if __name__ == '__main__': unittest.main()
