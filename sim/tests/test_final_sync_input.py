import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
import run_final_sync as m

class Inputs(unittest.TestCase):
    def test_frozen_inputs(self):
        nics={(l,n):16*l+n for l in range(8) for n in range(16)}
        for dests,size in ((4,8<<20),(8,4<<20)):
            fs=m.make_input(nics,{i:i for i in range(8)},{(l,s):s for l in range(8) for s in range(8)},lambda f,e,s:e,dests)
            fg=[f for f in fs if not f['background']];bg=[f for f in fs if f['background']]
            self.assertEqual(len(fg),4*dests);self.assertEqual(sum(f['size'] for f in fg),128<<20)
            self.assertTrue(all(f['size']==size and f['start']==160000000 for f in fg))
            self.assertEqual(len(bg),384)
            self.assertTrue(all(f['size']==150<<10 and f['rate_mbps']==25000 and f['dst']>=72 for f in bg))
            for p in range(16):
                batch=[f for f in bg if f['phase']==p];self.assertEqual(len(batch),24)
                self.assertEqual({f['spine'] for f in batch},set((0,1) if p<2 or p%2 else (2,3)))
                self.assertTrue(all(f['start']==p*80000000 for f in batch))
    def test_partial_packet(self):
        self.assertEqual(m.packet_wire_bytes(150<<10,1),4160)
        self.assertEqual(m.packet_wire_bytes(150<<10,37*4096+1),2112)
        self.assertEqual(sum(m.packet_wire_bytes(150<<10,p) for p in range(1,(150<<10)+1,4096)),156032)

if __name__=='__main__':unittest.main()
