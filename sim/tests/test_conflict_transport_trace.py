"""Checks real adapter calls with passive observation enabled and disabled."""
import os
from pathlib import Path
import subprocess
import unittest


class ConflictTraceTest(unittest.TestCase):
    def test_actual_model_arguments_and_unchanged_adapter_results(self):
        binary = Path(os.environ.get("HTSIM_CONFLICT_TEST_BINARY", Path(__file__).with_name("htsim_roce_mrc_nscc")))
        env = dict(os.environ)
        env.pop("HTSIM_CONFLICT_TRACE_FLOWS", None)
        plain = subprocess.check_output([str(binary)], env=env, text=True)
        env["HTSIM_CONFLICT_TRACE_FLOWS"] = "1000000001,1000000002"
        traced = subprocess.check_output([str(binary)], env=env, text=True)
        observed = [line for line in traced.splitlines() if line.startswith("Conflict")]
        self.assertTrue(observed)
        self.assertEqual(plain.splitlines(), [line for line in traced.splitlines() if not line.startswith("Conflict")])
        models = [dict(item.split("=", 1) for item in line.split()[1:])
                  for line in observed if line.startswith("ConflictNscc ")]
        ack = [record for record in models if record["call"] == "ack"]
        self.assertTrue(ack)
        self.assertTrue(all(int(record["raw_rtt_ps"]) > 0 for record in ack))
        self.assertTrue(any(record["ECN"] == "1" for record in ack))
        self.assertTrue(any(record["QA"] == "1" for record in models))
        nacks = [dict(item.split("=", 1) for item in line.split()[1:])
                 for line in observed if " kind=NACK " in line]
        self.assertTrue(nacks)
        self.assertTrue(all("wire_attempt" in record and "attempt" not in record for record in nacks))


if __name__ == "__main__":
    unittest.main()
