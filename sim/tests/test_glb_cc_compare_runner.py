#!/usr/bin/env python3
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "experiments/n-mrc/run_glb_cc_compare.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("glb_cc_compare", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def option(command, name):
    return command[command.index(name) + 1]


def test_matrix_is_a_controlled_cc_comparison(tmp_path):
    runner = load_runner()
    cells = runner.plan(tmp_path, Path("htsim_roce"), Path("topology"))
    assert len(cells) == 12
    assert {cell["scenario"] for cell in cells} == {"symmetric", "asymmetric"}
    assert {cell["cc"] for cell in cells} == {"dcqcn", "dctcp_variant"}
    assert {cell["seed"] for cell in cells} == {13, 29, 47}
    for cell in cells:
        command = cell["command"]
        assert option(command, "-lb") == "glb"
        assert option(command, "-ar_granularity") == "packet"
        assert option(command, "-roce_rx_mode") == "sp"
        assert option(command, "-roce_sack_bitmap_bits") == "64"
        assert option(command, "-queue_type") == "shared_buffer_ecn"
        assert option(command, "-pfc") == "on"
    for scenario in ("symmetric", "asymmetric"):
        for seed in (13, 29, 47):
            pair = [cell for cell in cells
                    if cell["scenario"] == scenario and cell["seed"] == seed]
            assert len(pair) == 2
            assert pair[0]["traffic_sha256"] == pair[1]["traffic_sha256"]
            left = list(pair[0]["command"])
            right = list(pair[1]["command"])
            left[left.index("-cc") + 1] = "CC"
            right[right.index("-cc") + 1] = "CC"
            left[left.index("-o") + 1] = "OUTPUT"
            right[right.index("-o") + 1] = "OUTPUT"
            assert left == right
