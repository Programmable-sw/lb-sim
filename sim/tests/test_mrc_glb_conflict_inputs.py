"""Validate the immutable workloads and actual data-plane hash key tool."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_mrc_glb_conflict import prepare,HASH

class Inputs(unittest.TestCase):
    def test_exact_sizes_times_mapping_and_no_foreground_stop(self):
        with tempfile.TemporaryDirectory(prefix='conflict-inputs-') as tmp:
            base,inputs,maps=prepare(Path(tmp))
            self.assertNotIn('-stop_when_flows_complete',base)
            self.assertIn('-stop_when_all_flows_complete',base)
            foreground=None
            for scene in (1,2,3):
                lines=inputs[scene].read_text().splitlines();fore=lines[2:6]
                if foreground is None:foreground=fore
                self.assertEqual(fore,foreground)
                self.assertEqual(len(maps[scene]),{1:8,2:144,3:16}[scene])
                self.assertEqual(len(lines)-2,len(maps[scene])+4)
                for i,line in enumerate(fore):
                    self.assertEqual(line,f'{i}->{64+i} id {i+1} start 0 size {64<<20}')
                for i,m in enumerate(maps[scene]):
                    self.assertEqual(m['payload_bytes'],1<<20 if scene==3 else 128<<10)
                    self.assertEqual(m['submit_us'],100+(i//8)*50 if scene==2 else 100)
                    self.assertEqual(m['destination'],79 if scene==3 else 68+i%8)
                    actual=int(subprocess.check_output([str(HASH),str(m['flowid']),str(m['input_entropy']),str(m['hash_salt']),'8']))
                    self.assertEqual(actual,m['physical_index'])
                self.assertEqual({m['source_leaf'] for m in maps[scene]},{1,2,3,5})
            self.assertEqual(max(m['submit_us'] for m in maps[2]),950)
            self.assertEqual(sum(m['target_spine']==0 for m in maps[3]),8)
            self.assertEqual(sum(m['target_spine']==1 for m in maps[3]),8)

if __name__=='__main__':unittest.main()
