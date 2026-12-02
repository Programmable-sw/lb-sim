#!/usr/bin/env python3
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "sim/datacenter/htsim_roce"
TOPOLOGY = ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"


def main():
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        traffic = temp / "one.cm"
        traffic.write_text(
            "Nodes 128\nConnections 1\n"
            "0->34 id 1 start 0 size 2000000\n",
            encoding="utf-8")
        result = subprocess.run(
            [str(BIN), "-o", str(temp / "out.dat"), "-tm", str(traffic),
             "-nodes", "128", "-tiers", "2", "-paths", "4",
             "-linkspeed", "400000", "-mtu", "4096",
             "-hop_latency", "1", "-switch_latency", "0",
             "-lb", "glb", "-cc", "dctcp_variant",
             "-roce_rx_mode", "sp", "-topo", str(TOPOLOGY),
             "-ar_granularity", "packet",
             "-queue_type", "shared_buffer_ecn",
             "-shared_buffer_mb", "9", "-shared_ingress_alpha", "0.125",
             "-shared_egress_alpha", "1", "-shared_xon_gap_bytes", "32768",
             "-lossless_ecn_bytes", "131072", "393216",
             "-lossless_ecn_pmax", "0.2", "-pfc", "on", "-seed", "13"],
            cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            raise AssertionError(result.stdout)
        if "Flow Roce_0_34" not in result.stdout or "finished at" not in result.stdout:
            raise AssertionError("GLB flow did not complete")


if __name__ == "__main__":
    main()
