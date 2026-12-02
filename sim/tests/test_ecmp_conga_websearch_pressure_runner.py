#!/usr/bin/env python3
import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "experiments/n-mrc/run_ecmp_conga_websearch_pressure.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("websearch_pressure", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WebsearchPressureRunnerTest(unittest.TestCase):
    def test_matrix_is_exactly_four_paired_cells(self):
        module = load_runner()
        self.assertEqual(set(module.profiles()), {"ecmp", "conga"})
        self.assertEqual(set(module.conditions()), {"healthy", "hotspot"})
        self.assertTrue(all(
            profile["cc"] == "dcqcn" and profile["rx"] == "gbn"
            for profile in module.profiles().values()))
        self.assertEqual(module.conditions()["hotspot"]["spines"], 1)
        self.assertEqual(module.conditions()["hotspot"]["rate_gbps"], 300)

    def test_common_switch_profile_is_fixed(self):
        module = load_runner()
        switch = module.switch_profile()
        self.assertEqual(switch["linkspeed_mbps"], 400000)
        self.assertEqual(switch["mtu_bytes"], 4096)
        self.assertEqual(switch["shared_buffer_mb"], 9)
        self.assertEqual(switch["ingress_alpha"], 0.125)
        self.assertEqual(switch["ecn_kmin_bytes"], 128 * 1024)
        self.assertEqual(switch["ecn_kmax_bytes"], 384 * 1024)
        self.assertEqual(switch["ecn_pmax"], 0.2)

    def test_paired_commands_only_change_lb_and_outputs(self):
        module = load_runner()
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            traffic = temp / "traffic.cm"
            traffic.write_text("Nodes 128\nConnections 0\n", encoding="utf-8")
            condition = module.conditions()["hotspot"]
            commands = {}
            for name, profile in module.profiles().items():
                commands[name] = module.build_command(
                    Path("htsim_roce"), traffic, temp / f"{name}.dat",
                    0, 13, profile, condition)
            left = module.normalized_pair_command(commands["ecmp"])
            right = module.normalized_pair_command(commands["conga"])
            self.assertEqual(left, right)

    def test_selected_sglb_default_is_recorded(self):
        module = load_runner()
        self.assertEqual(module.GLB_SELECTED_DEFAULT, {
            "k": 1,
            "weights": [0.2, 0.2, 0.2, 0.2, 0.2],
        })

    def test_smoke_window_keeps_eighty_percent_instantaneous_load(self):
        module = load_runner()
        self.assertEqual(module.OFFERED_LOAD, 0.8)
        self.assertEqual(module.WORKLOAD_DURATION_US, 100)

    def test_conga_final_uplink_histogram_is_separate_from_endpoint_pathid(self):
        module = load_runner()
        output = "\n".join([
            "Flow Roce_0_8 1 finished at 5 total bytes 4096 bg traffic 0 flowid 1",
            "PathSelectDiag physical_mod_hist=0:9/1:1",
            "CongaDecision flow=1 scores=1/0/0/0 selected=2 preferred=0",
            "CongaDecision flow=2 scores=0/0/0/0 selected=3 preferred=3",
        ])
        metrics = module.parse_result(
            output, {1: {"start_us": 0.0, "size": 4096}})
        self.assertEqual(metrics["endpoint_path_histogram"], "0:9/1:1")
        self.assertEqual(metrics["conga_selected_histogram"], "2:1/3:1")

    def test_heavy_followup_selects_only_hotspot_pair(self):
        module = load_runner()
        module.validate_experiment_args(1.0, 200)
        selected = module.select_conditions(["hotspot"], 200)
        self.assertEqual(set(selected), {"hotspot"})
        self.assertEqual(selected["hotspot"]["on_us"], 200)
        self.assertEqual(
            [(condition, scheme) for condition in selected
             for scheme in module.profiles()],
            [("hotspot", "ecmp"), ("hotspot", "conga")],
        )

    def test_invalid_load_and_duration_are_rejected(self):
        module = load_runner()
        for load, duration in ((0, 200), (1.01, 200), (1.0, 0)):
            with self.assertRaises(ValueError):
                module.validate_experiment_args(load, duration)


if __name__ == "__main__":
    unittest.main()
