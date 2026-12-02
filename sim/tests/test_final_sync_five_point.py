import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
import run_final_sync_a2a as runner

class FivePoint(unittest.TestCase):
    def test_explicit_pairs(self):
        self.assertTrue(hasattr(runner,'feedback_pair'), 'explicit five-cell configuration missing')
        self.assertEqual(runner.feedback_pair('HG30'),(30,45))
        self.assertEqual(runner.feedback_pair('HG50'),(50,70))
        self.assertEqual(runner.feedback_pair('HG15'),(15,30))
        self.assertEqual(runner.feedback_pair('HG100'),(100,120))
        with self.assertRaises(ValueError):runner.feedback_pair('HG60')

    def test_common_window_is_bounded_and_complete(self):
        import compare_sync_five_point as five
        self.assertEqual(five.common_end([11146,11250,16580,12000,13000]),11100)
        self.assertEqual(five.common_end([11146,10980,16580,12000,13000]),10900)

    def test_same_qp_successor_is_real_chain(self):
        import compare_sync_five_point as five
        fs={'1685':dict(flow_id=1685,src=53,start_ps=10,finish_ps=20,md=2,qa=1,masks=[0,5],background=0),
            '1693':dict(flow_id=1693,src=53,start_ps=20,finish_ps=30,background=0)}
        r=five.key_qp(fs,1685,40)
        self.assertEqual(r['successor_id'],1693)
        self.assertEqual(r['successor_start_us'],20/1e6)
        self.assertEqual(r['barrier_us'],40/1e6)
        self.assertEqual(r['lane_root_id'],1653)

    def test_commands_only_change_authorized_fields(self):
        import json
        root=Path(__file__).resolve().parents[2]
        ref=json.loads((root/'experiments/n-mrc/output/final_sync_seed13_20261019/W3/HG15/manifest.json').read_text())
        base=runner.inherited()
        def normalized(c):
            c=c[:]
            for flag in ('-o','-glb_gcn_update_us','-glb_remote_lease_us'):c[c.index(flag)+1]='AUTHORIZED'
            return c
        for label in ('HG30','HG50'):
            interval,lease=runner.feedback_pair(label)
            c=runner.command(base,Path(ref['input_path']),Path('/tmp/five-point-test.dat'),'HG')+['-progress_interval_us','1000','-glb_remote_lease_us',str(lease)]
            c[c.index('-glb_gcn_update_us')+1]=str(interval)
            self.assertEqual(normalized(c),normalized(ref['command']))

    def test_legacy_float_roundoff_not_a_data_change(self):
        import verify_sync_five_point as check
        self.assertTrue(hasattr(check,'same_legacy_cv'))
        self.assertTrue(check.same_legacy_cv(.0848214285714286,.08482142857142858))
        self.assertFalse(check.same_legacy_cv(.0849,.08482142857142858))

if __name__=='__main__':unittest.main()
