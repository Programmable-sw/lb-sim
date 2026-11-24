import subprocess
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


class RepsWindowProfileTests(unittest.TestCase):
    def test_upstream_ack_arithmetic_and_legacy_compatibility(self):
        with tempfile.TemporaryDirectory(prefix="reps-window-") as directory:
            binary = Path(directory) / "check"
            subprocess.run([
                "g++", "-std=c++11", "-O2", "-I" + str(BASE / "src"),
                str(BASE / "tests/test_reps_window_profile.cpp"), "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True)
