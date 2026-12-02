#!/usr/bin/env python3
import importlib.util
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "experiments/n-mrc/run_a2a_p4_periodic_incast.py"
spec = importlib.util.spec_from_file_location("a2a_p4_incast", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def option(command, name):
    return command[command.index(name) + 1]


def test_traffic_contract():
    text, metadata = runner.traffic_text(13, nodes=256)
    lines = text.splitlines()
    connection_lines = [line for line in lines if "->" in line]
    a2a_count = 256 * 255
    a2a = connection_lines[:a2a_count]
    incast = connection_lines[a2a_count:]

    assert lines[0] == "Nodes 256"
    assert metadata["a2a_flows"] == a2a_count
    assert metadata["a2a_parallel"] == 4
    assert metadata["a2a_bytes_per_source"] == 16 << 20
    assert metadata["a2a_flow_bytes"] == (16 << 20) // 255
    assert len(a2a) == a2a_count
    assert all(" lb ecmp" not in line for line in a2a)
    assert len(incast) == metadata["incast_waves"] * 8
    assert all(line.endswith("lb ecmp cc dcqcn") for line in incast)
    assert metadata["a2a_ids"] == (1, a2a_count)
    assert metadata["incast_ids"] == (
        a2a_count + 1, a2a_count + len(incast))
    assert metadata["incast_starts_us"] == [100, 200, 300, 400, 500]

    per_source_initial = {source: 0 for source in range(256)}
    for line in a2a:
        source = int(line.split("->", 1)[0])
        if " start 0 " in line:
            per_source_initial[source] += 1
    assert set(per_source_initial.values()) == {4}

    ordered_pairs = {
        tuple(map(int, re.match(r"(\d+)->(\d+)", line).groups()))
        for line in a2a
    }
    assert len(ordered_pairs) == a2a_count
    assert all(source != destination for source, destination in ordered_pairs)


def test_command_contract():
    with tempfile.TemporaryDirectory() as directory:
        cells = runner.plan(Path(directory), seeds=(13,), nodes=256)
    assert [cell["scheme"] for cell in cells] == list(runner.SCHEMES)
    for cell in cells:
        command = cell["command"]
        profile = runner.SCHEMES[cell["scheme"]]
        assert option(command, "-lb") == profile["lb"]
        assert option(command, "-cc") == profile["cc"]
        assert option(command, "-shared_buffer_mb") == "20"
        assert option(command, "-hop_latency") == "0.5"
        assert option(command, "-switch_latency") == "0.5"
        index = command.index("-lossless_ecn_bytes")
        assert command[index + 1:index + 3] == ["102400", "409600"]
        assert option(command, "-pfc") == "on"
        assert option(command, "-paths") == "16"
        assert option(command, "-nodes") == "256"
        if cell["scheme"] == "glb":
            assert option(command, "-glb_topk") == "4"


def test_128_node_8x8x16_contract():
    text, metadata = runner.traffic_text(13, nodes=128)
    connection_lines = [line for line in text.splitlines() if "->" in line]
    assert text.startswith("Nodes 128\n")
    assert metadata["a2a_flows"] == 128 * 127
    assert metadata["a2a_flow_bytes"] == (16 << 20) // 127
    assert len(connection_lines) == 128 * 127 + 40
    with tempfile.TemporaryDirectory() as directory:
        cells = runner.plan(Path(directory), seeds=(13,), nodes=128)
    for cell in cells:
        assert option(cell["command"], "-nodes") == "128"
        assert option(cell["command"], "-paths") == "8"
        assert option(cell["command"], "-shared_buffer_mb") == "20"
        assert option(cell["command"], "-topo").endswith(
            "leaf_spine_128_8x16_8x400g.topo")


def test_result_parser_separates_a2a_and_incast():
    output = """\
startflow Roce_0_1 at 10
Flow Roce_0_1 7 finished at 30 total bytes 1048576 bg traffic 0 flowid 1
startflow Roce_2_0 at 100
Flow Roce_2_0 8 finished at 112 total bytes 65536 bg traffic 0 flowid 4033
QueueDiag lossless_ecn_marks=17 max_queue_bytes=8192
SharedBufferDiag pfc_pause=3 pfc_resume=3 overflows=0 max_used_bytes=16384
ExplicitCcDiag dcqcn_override_flows=40
RoceDiag rtos=2
New: 272 Rtx: 4
"""
    parsed = runner.parse_result(output, {
        "a2a_ids": (1, 4032), "incast_ids": (4033, 4072),
        "a2a_flows": 4032, "incast_flows": 40,
    })
    assert parsed["a2a_completed"] == 1
    assert parsed["a2a_cct_us"] == 30
    assert parsed["a2a_mean_fct_us"] == 20
    assert parsed["incast_completed"] == 1
    assert parsed["incast_p99_fct_us"] == 12
    assert parsed["pfc_pause"] == 3
    assert parsed["ecn_marks"] == 17
    assert parsed["retransmissions"] == 4
    assert parsed["dcqcn_override_flows"] == 40


if __name__ == "__main__":
    test_traffic_contract()
    test_command_contract()
    test_128_node_8x8x16_contract()
    test_result_parser_separates_a2a_and_incast()
