#!/usr/bin/env python3
import importlib.util
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "experiments/n-mrc/run_conga_mrc_sglb_alignment.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("alignment_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AlignmentRunnerContractTest(unittest.TestCase):
    def test_profiles_bind_lbs_to_expected_endpoints(self):
        module = load_runner()
        profiles = module.profiles()
        self.assertEqual(profiles["ecmp"]["cc"], "dcqcn")
        self.assertEqual(profiles["conga"]["cc"], "dcqcn")
        self.assertEqual(profiles["mrc"]["cc"], "dctcp_variant")
        self.assertEqual(profiles["mrc"]["rx"], "sp")
        sglb = profiles["sglb_packet"]
        self.assertEqual({profile["k"] for profile in sglb}, {1, 2, 4})
        self.assertEqual(
            {profile["factor_profile"] for profile in sglb},
            {"queue_only", "all_factors"},
        )
        self.assertTrue(all(profile["cc"] == "dctcp_variant" for profile in sglb))
        self.assertTrue(all(profile["rx"] == "sp" for profile in sglb))

    def test_scenarios_cover_control_and_path_pressure(self):
        module = load_runner()
        scenarios = module.scenarios()
        self.assertEqual(set(scenarios), {"symmetric", "asymmetric"})
        self.assertEqual(scenarios["symmetric"]["hotspot_spines"], 0)
        self.assertGreater(scenarios["asymmetric"]["hotspot_spines"], 0)
        symmetric = module.traffic_text(13, "symmetric")
        asymmetric = module.traffic_text(13, "asymmetric")
        self.assertNotEqual(symmetric, asymmetric)
        self.assertEqual(asymmetric.count("0->64"), 8)

    def test_manifest_schema_is_reproducible(self):
        module = load_runner()
        required = {
            "revision", "binary", "binary_sha256", "topology",
            "topology_sha256", "traffic", "traffic_sha256", "seeds",
            "switch", "profiles", "scenarios", "commands",
        }
        self.assertEqual(set(module.MANIFEST_FIELDS), required)
        switch = module.switch_profile()
        self.assertEqual(switch["linkspeed_mbps"], 400000)
        self.assertEqual(switch["mtu_bytes"], 4096)
        self.assertEqual(switch["shared_buffer_bytes"], 9 * 1024 * 1024)
        self.assertEqual(switch["ecn_kmin_bytes"], 128 * 1024)
        self.assertEqual(switch["ecn_kmax_bytes"], 384 * 1024)
        self.assertEqual(switch["ecn_pmax"], 0.20)
        self.assertEqual(switch["ingress_alpha"], 0.125)
        self.assertTrue(switch["pfc"])
        self.assertFalse(switch["trimming"])

    def test_sglb_runtime_has_real_top_k_candidates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            traffic = temp / "one.cm"
            traffic.write_text(
                "Nodes 16\nConnections 1\n"
                "0->8 id 1 start 0 size 65536\n", encoding="utf-8")
            result = subprocess.run([
                str(ROOT / "sim/datacenter/htsim_roce"),
                "-o", str(temp / "out.dat"), "-tm", str(traffic),
                "-nodes", "16", "-tiers", "2", "-paths", "4",
                "-lb", "glb", "-cc", "dctcp_variant",
                "-roce_rx_mode", "sp", "-queue_type", "shared_buffer_ecn",
                "-shared_buffer_mb", "9", "-shared_ingress_alpha", "0.125",
                "-lossless_ecn_bytes", "131072", "393216",
                "-lossless_ecn_pmax", "0.2", "-pfc", "on",
                "-linkspeed", "400000", "-end", "1000",
                "-glb_topk", "2",
            ], cwd=ROOT, text=True, stdout=subprocess.PIPE,
               stderr=subprocess.STDOUT)
            self.assertEqual(result.returncode, 0, result.stdout)
            match = re.search(r"PaperGlbDiag .*avg_candidates=([0-9.]+)",
                              result.stdout)
            self.assertIsNotNone(match, result.stdout)
            self.assertGreater(float(match.group(1)), 0.0)
            self.assertLessEqual(float(match.group(1)), 2.0)


if __name__ == "__main__":
    unittest.main()
