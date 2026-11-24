import subprocess,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
class AckCandidateTests(unittest.TestCase):
 def test_matches_full_scan(self):
  with tempfile.TemporaryDirectory() as tmp:
   exe=Path(tmp)/'ack-candidates'
   subprocess.run(['g++','-std=c++11','-O2','-I'+str(BASE/'src'),str(BASE/'tests/test_ack_candidates.cpp'),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)
