import subprocess, tempfile, unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
class LegacyDecreaseTests(unittest.TestCase):
    def test_paper_decrease_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'test'
            subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(BASE/'tests/test_legacy_decrease.cpp'),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True)
