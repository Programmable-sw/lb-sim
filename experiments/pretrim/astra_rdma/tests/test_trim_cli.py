"""Both public frontends reject retired gate policies and selectors before a run."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class TrimInputsTest(unittest.TestCase):
    binaries = ()

    def test_retired_inputs(self):
        if not self.binaries:
            self.skipTest("CTest supplies the two frontend binaries")
        with tempfile.TemporaryDirectory() as directory:
            for binary in self.binaries:
                rank_args = [] if binary == self.binaries[0] else ["--ranks", "2"]
                for policy in ("ingress0", "ingress1"):
                    with self.subTest(binary=binary.name, policy=policy):
                        result = subprocess.run([str(binary), *rank_args, "--trim-policy", policy],
                                                cwd=directory, capture_output=True, text=True)
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn(policy, result.stderr)
                for scheme in ("0", "1", "B"):
                    with self.subTest(binary=binary.name, scheme=scheme):
                        result = subprocess.run([str(binary), "--ranks", "2", "--trim-policy", "ingress",
                                                 "--trim-ingress-scheme", scheme],
                                                cwd=directory, capture_output=True, text=True)
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn("--trim-ingress-scheme", result.stderr)


if __name__ == "__main__":
    TrimInputsTest.binaries = [Path(arg).resolve() for arg in sys.argv[1:]]
    unittest.main(argv=[sys.argv[0]])
