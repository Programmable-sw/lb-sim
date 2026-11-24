import subprocess,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
ROOT=BASE.parents[1]
class EventPoolTests(unittest.TestCase):
 def test_registry_is_bounded_and_order_preserved(self):
  with tempfile.TemporaryDirectory() as tmp:
   exe=Path(tmp)/'event-pool'
   subprocess.run(['g++','-std=c++11','-O2','-I'+str(BASE/'src'),'-I'+str(ROOT/'sim'),str(BASE/'tests/test_event_pool.cpp'),str(ROOT/'sim/libhtsim.a'),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)
