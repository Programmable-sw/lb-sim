"""Two-QP CLI smoke only; never runs the full A2A matrix."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "sim/datacenter/htsim_roce"
TOPOLOGY = """Nodes 16
Tiers 2
Podsize 16
Tier 0
Downlink_speed_Gbps 400
Radix_Down 8
Radix_Up 8
Downlink_Latency_ns 500
Switch_Latency_ns 500
Oversubscribed 1
Tier 1
Downlink_speed_Gbps 400
Radix_Down 2
Downlink_Latency_ns 500
Switch_Latency_ns 500
"""

def main():
    schemes = {"ecmp": "dcqcn", "conga": "dcqcn",
               "mprdma": "dctcp_variant", "reps": "dctcp_variant",
               "glb": "dctcp_variant", "mrc": "nscc",
               "mrc-glb": "nscc", "reps-glb": "dctcp_variant"}
    with tempfile.TemporaryDirectory(prefix="htsim-scoped-smoke-") as directory:
        directory = Path(directory)
        topo = directory / "tiny.topo"
        topo.write_text(TOPOLOGY)
        traffic = directory / "two_qp.cm"
        traffic.write_text("Nodes 16\nConnections 2\n"
                           "0->8 id 1 start 0 size 532480\n"
                           "1->8 id 2 start 0 size 65536 lb ecmp cc dcqcn\n")
        for lb, cc in schemes.items():
            command = [str(BINARY), "-o", str(directory / f"{lb}.dat"),
                       "-tm", str(traffic), "-topo", str(topo),
                       "-nodes", "16", "-tiers", "2", "-paths", "8",
                       "-linkspeed", "400000", "-mtu", "4096",
                       "-hop_latency", "0.5", "-switch_latency", "0.5",
                       "-lb", lb, "-cc", cc, "-roce_rx_mode", "sp",
                       "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "20",
                       "-lossless_ecn_bytes", "102400", "409600",
                       "-lossless_ecn_pmax", "0.2", "-pfc", "on",
                       "-end", "1000", "-seed", "13"]
            if "glb" in lb:
                command += ["-ar_granularity", "packet", "-glb_topk", "4",
                            "-glb_factors", "0.5", "0", "0.5", "0", "0",
                            "-glb_update_us", "1", "-glb_gcn_update_us", "15"]
            result = subprocess.run(command, cwd=directory, capture_output=True,
                                    text=True, timeout=30)
            assert result.returncode == 0, (lb, result.stdout, result.stderr)
            completed = re.findall(r"finished at .* flowid (\d+)", result.stdout)
            assert sorted(completed) == ["1", "2"], (lb, completed, result.stdout)
            assert "SP policy bounded-64" in result.stdout
            if "glb" in lb:
                assert "top-K 4" in result.stdout and "GCN 15us" in result.stdout
            if cc == "nscc":
                maximum = re.search(r"max_cwnd_bytes=([0-9.e+]+)", result.stdout)
                assert maximum and float(maximum[1]) <= 525001, result.stdout
            print(f"PASS smoke {lb}/{cc} completed_qps=2/2")
    print("RESULT scoped_cli_smoke schemes=8 completed_qps=16/16 pass=1")

if __name__ == "__main__":
    main()
