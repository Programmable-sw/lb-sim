import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_alternating_groups import phase_paths,make_input,application_cct

class TestGroups(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual([phase_paths(i) for i in range(6)],[(0,1),(0,1),(2,3),(0,1),(2,3),(0,1)])
    def test_input_fixed_volume_and_disjoint_receivers(self):
        nics={(l,n):l*16+n for l in range(8) for n in range(16)}
        fs=make_input(nics,{l:0 for l in range(8)},{(l,s):s for l in range(8) for s in range(8)},lambda fid,e,s:e%8)
        fg=[f for f in fs if not f['background']];bg=[f for f in fs if f['background']]
        self.assertEqual(len(fg),16);self.assertEqual(len(bg),320)
        self.assertEqual(sum(f['size'] for f in bg),75<<20)
        self.assertTrue(all(f['start']==160000000 and f['size']==8<<20 for f in fg))
        self.assertFalse({f['dst'] for f in fg}&{f['dst'] for f in bg})
        for phase in range(16):
            wave=[f for f in bg if f['phase']==phase];self.assertEqual(len(wave),20)
            for s in phase_paths(phase):
                xs=[f for f in wave if f['spine']==s];self.assertEqual(len(xs),10)
                self.assertTrue(all(f['rate_mbps']==25000 and f['size']==240<<10 and f['start']==phase*80000000 for f in xs))
    def test_cct_excludes_start_offset(self):
        self.assertEqual(application_cct([dict(start_ps=160000000,finish_ps=860000000)]),700)

if __name__=='__main__':unittest.main()
