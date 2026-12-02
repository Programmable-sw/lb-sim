#!/usr/bin/env python3
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "sim/datacenter/htsim_roce"
TOPOLOGY = (ROOT / "sim/datacenter/topologies/"
            "leaf_spine_128_16x8_4x400g.topo")
LARGE_TOPOLOGY = (ROOT / "sim/datacenter/topologies/"
                  "leaf_spine_512_32x16_8x400g.topo")


def main():
    assert TOPOLOGY.exists()
    assert LARGE_TOPOLOGY.exists()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        traffic = temp / "empty.cm"
        traffic.write_text("Nodes 128\nConnections 0\n", encoding="utf-8")
        command = [
            str(BINARY), "-o", str(temp / "out.dat"), "-tm", str(traffic),
            "-nodes", "128", "-topo", str(TOPOLOGY), "-conns", "0",
            "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "9",
            "-lb", "ecmp", "-cc", "dcqcn",
            "-paths", "4",
            "-shared_ingress_alpha", "0.125", "-shared_xon_gap_bytes",
            "16384", "-lossless_ecn_bytes", "262144", "786432",
            "-lossless_ecn_pmax", "0.2", "-pfc", "on", "-end", "1",
        ]
        result = subprocess.run(command, cwd=ROOT, text=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, check=False)
        assert result.returncode == 0, result.stdout
        assert "tier=leaf total_bytes=9437184 ingress_ports=12" in result.stdout
        assert "tier=spine total_bytes=9437184 ingress_ports=16" in result.stdout
        assert "xon_gap_bytes=16384" in result.stdout
        assert "first_lossless_ecn_ps=" in result.stdout
        assert "first_pfc_pause_ps=" in result.stdout

        large_traffic = temp / "large-empty.cm"
        large_traffic.write_text("Nodes 512\nConnections 0\n", encoding="utf-8")
        large_command = list(command)
        large_command[large_command.index("-tm") + 1] = str(large_traffic)
        large_command[large_command.index("-nodes") + 1] = "512"
        large_command[large_command.index("-topo") + 1] = str(LARGE_TOPOLOGY)
        large_command[large_command.index("-paths") + 1] = "8"
        result = subprocess.run(
            large_command, cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        assert result.returncode == 0, result.stdout
        assert "tier=leaf total_bytes=9437184 ingress_ports=24" in result.stdout
        assert "tier=spine total_bytes=9437184 ingress_ports=32" in result.stdout

        ops_command = list(large_command)
        ops_command[ops_command.index("-lb") + 1] = "ops"
        ops_command[ops_command.index("-cc") + 1] = "dctcp_variant"
        ops_command[ops_command.index("-paths") + 1] = "64"
        result = subprocess.run(
            ops_command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        assert result.returncode == 0, result.stdout
        assert "source-controlled tier path count adjusted from 64 to 8" \
            in result.stdout
        assert "topology_path_combo=8" in result.stdout


if __name__ == "__main__":
    main()
