#!/usr/bin/env python3
import subprocess
import tempfile
import os
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "sim/datacenter/htsim_roce"


def main():
    with tempfile.TemporaryDirectory() as temp_dir:
        temp = Path(temp_dir)
        traffic = temp / "empty.cm"
        traffic.write_text("Nodes 256\nConnections 0\n", encoding="utf-8")
        command = [
            str(SIM),
            "-o", str(temp / "logout.dat"),
            "-tm", str(traffic),
            "-nodes", "256",
            "-conns", "0",
            "-tiers", "2",
            "-lb", "ops",
            "-queue_type", "composite_ecn_lb",
            "-host_queue_type", "prio",
            "-cc", "dctcp_variant",
            "-roce_rx_mode", "sp",
            "-roce_sack_bitmap_bits", "64",
            "-linkspeed", "400000",
            "-paths", "128",
            "-end", "2",
            "-path_hotspot_spines", "2",
            "-path_hotspot_bg_rate_gbps", "1",
            "-path_hotspot_bg_on_us", "1",
            "-path_hotspot_bg_off_us", "1",
        ]
        result = subprocess.run(
            command, cwd=temp, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != 0:
            raise AssertionError(result.stdout)
        expected = (
            "Path hotspot background installed 16 fixed-link sources "
            "hot_spines 2 rate 1Gbps on 1us off 1us")
        if expected not in result.stdout:
            raise AssertionError(f"missing {expected!r}\n{result.stdout}")

        shared_command = [
            str(SIM),
            "-o", str(temp / "shared.dat"),
            "-tm", str(traffic),
            "-nodes", "256", "-conns", "0", "-tiers", "2",
            "-lb", "ecmp", "-queue_type", "shared_buffer_ecn",
            "-host_queue_type", "prio", "-cc", "dcqcn",
            "-roce_rx_mode", "gbn", "-linkspeed", "400000",
            "-paths", "128", "-shared_buffer_mb", "9",
            "-shared_ingress_alpha", "0.125",
            "-lossless_ecn_bytes", str(128 * 1024), str(384 * 1024),
            "-lossless_ecn_pmax", "0.2", "-pfc", "on", "-end", "2",
            "-path_hotspot_spines", "1",
            "-path_hotspot_bg_rate_gbps", "300",
            "-path_hotspot_bg_on_us", "1",
            "-path_hotspot_bg_off_us", "1",
        ]
        result = subprocess.run(
            shared_command, cwd=temp, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != 0:
            raise AssertionError(result.stdout)
        if "SharedBufferDiag" not in result.stdout:
            raise AssertionError(result.stdout)

        conga_traffic = temp / "conga.cm"
        conga_traffic.write_text(
            "Nodes 128\nConnections 1\n"
            "0->8 id 1 start 110000000 size 4096\n",
            encoding="utf-8")
        conga_command = [
            str(SIM), "-o", str(temp / "conga.dat"),
            "-tm", str(conga_traffic), "-nodes", "128", "-conns", "1",
            "-tiers", "2", "-paths", "4",
            "-topo", str(ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"),
            "-linkspeed", "400000", "-mtu", "4096", "-hop_latency", "1",
            "-switch_latency", "0", "-lb", "conga", "-cc", "dcqcn",
            "-roce_rx_mode", "gbn", "-queue_type", "shared_buffer_ecn",
            "-shared_buffer_mb", "9", "-shared_ingress_alpha", "0.125",
            "-shared_egress_alpha", "1", "-shared_xon_gap_bytes", "32768",
            "-lossless_ecn_bytes", str(128 * 1024), str(384 * 1024),
            "-lossless_ecn_pmax", "0.2", "-pfc", "on", "-seed", "13",
            "-end", "250", "-path_hotspot_spines", "1",
            "-path_hotspot_bg_rate_gbps", "300",
            "-path_hotspot_bg_on_us", "100",
            "-path_hotspot_bg_off_us", "1000",
        ]
        environment = os.environ.copy()
        environment["HTSIM_CONGA_DIAG"] = "1"
        result = subprocess.run(
            conga_command, cwd=temp, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != 0:
            raise AssertionError(result.stdout)
        decision = re.search(r"CongaDecision .*scores=([^ ]+)", result.stdout)
        if not decision:
            raise AssertionError(result.stdout)
        scores = [int(value) for value in decision.group(1).split("/")]
        if scores[0] == 0 or scores[0] <= min(scores[1:]):
            raise AssertionError(
                "fixed-link background was invisible to CONGA DRE: "
                f"scores={scores}")

        three_tier = list(command)
        three_tier[three_tier.index("-tiers") + 1] = "3"
        three_tier[three_tier.index("-nodes") + 1] = "128"
        result = subprocess.run(
            three_tier, cwd=temp, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode == 0 or "only supports 2-tier" not in result.stdout:
            raise AssertionError(result.stdout)

        zero_rate = list(command)
        zero_rate[zero_rate.index("-path_hotspot_bg_rate_gbps") + 1] = "0"
        result = subprocess.run(
            zero_rate, cwd=temp, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode == 0 or "requires positive rate and ON time" not in result.stdout:
            raise AssertionError(result.stdout)

    print("path-hotspot background CLI test passed")


if __name__ == "__main__":
    main()
