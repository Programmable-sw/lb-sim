import collections
import unittest
import run_sustained_rho as runner


class ParallelA2A(unittest.TestCase):
    def test_eight_peers_per_source_and_destination(self):
        rows = runner.workload_rows('a2a', parallelism=8)
        original = runner.workload_rows('a2a')
        self.assertEqual(len(rows), 546)
        def without_stage(r):
            return {k: v for k, v in r.items() if k != 'app_stage'}
        self.assertEqual([without_stage(r) for r in rows],
                         [without_stage(r) for r in original])
        for job, n in [('A2A-A', 18), ('A2A-B', 16)]:
            selected = [r for r in rows if r['communication_group'] == job]
            self.assertEqual({r['app_stage'] for r in selected}, set(range((n + 6) // 8)))
            for stage in sorted({r['app_stage'] for r in selected}):
                batch = [r for r in selected if r['app_stage'] == stage]
                expected = min(8, n - 1 - stage * 8)
                for field in ('src', 'dst'):
                    counts = collections.Counter(r[field] for r in batch)
                    self.assertEqual(len(counts), n)
                    self.assertEqual(set(counts.values()), {expected})
                self.assertTrue(all(r['qp_wire_pacing_gbps'] == 100 for r in batch))


if __name__ == '__main__':
    unittest.main()
