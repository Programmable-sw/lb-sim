#!/usr/bin/env python3
import re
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
            "0->34 id 1 start 0 size 65536\n",
            encoding="utf-8")
        result = subprocess.run([
            str(BIN), "-o", str(temp / "out.dat"), "-tm", str(traffic),
            "-nodes", "128", "-tiers", "2", "-paths", "4",
            "-topo", str(TOPOLOGY), "-linkspeed", "400000",
            "-mtu", "4096", "-hop_latency", "1", "-switch_latency", "0",
            "-lb", "ecmp", "-cc", "dcqcn", "-roce_rx_mode", "gbn",
            "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "40",
            "-shared_ingress_alpha", "0.125", "-shared_egress_alpha", "1",
            "-shared_xon_gap_bytes", "32768", "-lossless_ecn_bytes",
            "131072", "393216", "-lossless_ecn_pmax", "0.2",
            "-pfc", "on", "-seed", "13", "-end", "1000",
            "-stop_when_flows_complete", "-progress_interval_us", "10",
        ], cwd=ROOT, text=True, stdout=subprocess.PIPE,
           stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            raise AssertionError(result.stdout)
        rows = re.findall(
            r"ProgressDiag sim_time_us=([0-9.]+) processed_events=(\d+) "
            r"completed_foreground=(\d+) total_foreground=(\d+) "
            r"reason=(\w+)", result.stdout)
        if not rows:
            raise AssertionError(result.stdout)
        times = [float(row[0]) for row in rows]
        events = [int(row[1]) for row in rows]
        assert times == sorted(times)
        assert events == sorted(events)
        assert rows[-1][2:] == ("1", "1", "foreground_complete")
        assert times[-1] < 1000.0
        assert "Flow Roce_0_34" in result.stdout
        assert "RoceDiag" in result.stdout


if __name__ == "__main__":
    main()
