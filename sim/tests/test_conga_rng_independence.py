#!/usr/bin/env python3
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SIM = ROOT / "sim/datacenter/htsim_roce"
TOPOLOGY = ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"


def diagnostic(output, label):
    match = re.search(r"^" + re.escape(label) + r"\s+(.*)$", output,
                      flags=re.MULTILINE)
    if not match:
        raise AssertionError(f"missing {label} diagnostic\n{output}")
    return dict(re.findall(r"(\w+)=([^\s]+)", match.group(1)))


def workload_text():
    starts = (
        18, 11, 14, 9, 14, 11, 8, 4, 34, 13, 18, 1, 27, 8, 38, 0,
        17, 9, 5, 16, 28, 27, 8, 16, 22, 14, 31, 35, 12, 30, 19, 23,
        6, 37, 3, 25, 21, 10, 29, 15, 2, 36, 7, 33, 20, 24, 32, 26,
        5, 17, 9, 28, 13, 21, 1, 34, 8, 30, 16, 25, 11, 38, 3, 19,
    )
    lines = ["Nodes 128", "Connections 64"]
    for index, start in enumerate(starts):
        lines.append(
            f"{index}->{index + 34} id {index + 1} "
            f"start {start} size 2000000"
        )
    return "\n".join(lines) + "\n"


def run_scheme(binary, scheme, traffic, output):
    command = [
        str(binary), "-o", str(output), "-tm", str(traffic),
        "-nodes", "128", "-tiers", "2", "-paths", "4",
        "-linkspeed", "400000", "-mtu", "4096",
        "-hop_latency", "1", "-switch_latency", "0",
        "-lb", scheme, "-cc", "dcqcn", "-roce_rx_mode", "gbn",
        "-roce_sack_bitmap_bits", "64", "-topo", str(TOPOLOGY),
        "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "9",
        "-shared_ingress_alpha", "0.125", "-shared_egress_alpha", "1",
        "-shared_xon_gap_bytes", "32768", "-lossless_ecn_bytes",
        "131072", "393216", "-lossless_ecn_pmax", "0.2",
        "-pfc", "on", "-seed", "13",
    ]
    environment = os.environ.copy()
    if scheme == "conga":
        environment["HTSIM_CONGA_DIAG"] = "1"
    else:
        environment["HTSIM_ECMP_DIAG"] = "1"
    result = subprocess.run(
        command, cwd=ROOT, env=environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        check=False, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stdout)
    paths = diagnostic(result.stdout, "PathSelectDiag")
    queue = diagnostic(result.stdout, "QueueDiag")
    shared = diagnostic(result.stdout, "SharedBufferDiag")
    route_pairs = [
        (int(flow), int(selected))
        for flow, selected in re.findall(
            (r"^(?:CongaDecision|EcmpDecision) .*flow=(\d+) .*"
             r"selected=(\d+)"),
            result.stdout, flags=re.MULTILINE)
    ]
    first_route_by_flow = {}
    for flow, selected in route_pairs:
        first_route_by_flow.setdefault(flow, selected)
    return {
        "output": result.stdout,
        "first_paths": paths["first128"],
        "path_histogram": paths["physical_mod_hist"],
        "ecn_marks": int(queue["lossless_ecn_marks"]),
        "pfc_events": (int(shared["pfc_pause"]), int(shared["pfc_resume"])),
        "completed_flows": len(re.findall(
            r"^\.*Flow\s+\S+\s+\d+\s+finished at ",
            result.stdout, flags=re.MULTILINE)),
        "decisions": len(re.findall(
            r"^CongaDecision ", result.stdout, flags=re.MULTILINE)),
        "nonzero_decisions": len(re.findall(
            r"^CongaDecision .*scores=(?!0/0/0/0(?:\s|$))",
            result.stdout, flags=re.MULTILINE)),
        "switch_routes": sorted(first_route_by_flow.items()),
    }


class CongaRngIndependenceTest(unittest.TestCase):
    def test_zero_signal_conga_does_not_perturb_queue_randomness(self):
        binary = Path(os.environ.get("HTSIM_ROCE_BINARY", DEFAULT_SIM))
        self.assertTrue(binary.exists(), f"missing simulator binary: {binary}")
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            traffic = temp / "symmetric.cm"
            traffic.write_text(workload_text(), encoding="utf-8")
            ecmp = run_scheme(binary, "ecmp", traffic, temp / "ecmp.dat")
            conga = run_scheme(binary, "conga", traffic, temp / "conga.dat")

        self.assertEqual(conga["completed_flows"], 64)
        self.assertEqual(ecmp["completed_flows"], 64)
        self.assertEqual(conga["decisions"], 64)
        self.assertEqual(conga["nonzero_decisions"], 0)
        self.assertEqual(conga["switch_routes"], ecmp["switch_routes"])
        self.assertEqual(conga["first_paths"], ecmp["first_paths"])
        self.assertEqual(conga["path_histogram"], ecmp["path_histogram"])
        self.assertEqual(conga["ecn_marks"], ecmp["ecn_marks"])
        self.assertEqual(conga["pfc_events"], ecmp["pfc_events"])
        self.assertIn(
            "CongaConfig flowlet_us=100 dre_us=50 alpha=0.2 "
            "aging_us=500 q_bits=3", conga["output"])


if __name__ == "__main__":
    unittest.main()
