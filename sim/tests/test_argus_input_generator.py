import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "experiments/n-mrc/generate_argus_inputs.py"


def load_module():
    spec = importlib.util.spec_from_file_location("argus_inputs", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_paper_axes_and_provenance():
    module = load_module()
    spec = module.experiment_spec()
    assert spec["websearch_load_pct"] == [40, 50, 60, 70, 80]
    assert spec["short_load_pct"] == [0, 5, 10, 15]
    assert spec["topologies"]["128"] == {
        "rnics": 128, "leaves": 16, "rnics_per_leaf": 8, "spines": 4,
        "fabric_to_host_ratio": 0.5,
    }
    assert spec["network"]["link_gbps"] == 400
    assert spec["network"]["mtu_bytes"] == 4096
    assert spec["network"]["hop_latency_us"] == 1
    assert spec["network"]["pfc_xoff_xon_gap_bytes"] == 32768
    assert spec["receiver"]["ooo_bitmap_bits"] == 64
    assert spec["traffic"]["offered_load_basis"] == "fabric_bisection"
    assert spec["traffic"]["alltoall_parallel_per_source"] == 4
    assert spec["traffic"]["alltoall_supported_parallelism"] == [4, 8, 16]
    assert spec["topologies"]["128"]["fabric_to_host_ratio"] == 0.5
    assert spec["provenance"]["topologies.128"] == "paper-specified"
    assert spec["provenance"]["switch.shared_buffer_bytes"] == "assumed"


def test_generated_hybrid_short_flows_are_ecmp_and_reproducible(tmp_path):
    module = load_module()
    first = tmp_path / "first"
    second = tmp_path / "second"
    module.generate_suite(first, seeds=(13,), scales=(128,), compact=True)
    module.generate_suite(second, seeds=(13,), scales=(128,), compact=True)

    manifest_a = json.loads((first / "manifest.json").read_text())
    manifest_b = json.loads((second / "manifest.json").read_text())
    assert manifest_a["artifacts"] == manifest_b["artifacts"]
    mixed = next(first.glob("traffic/*alltoall*short15*seed13.cm"))
    lines = mixed.read_text().splitlines()[2:]
    assert any(" lb ecmp" not in line for line in lines)
    assert any(" lb ecmp" in line for line in lines)


def test_websearch_load_is_normalized_to_fabric_capacity():
    module = load_module()
    assert module._host_offered_load(0.8, 4, 8) == 0.4
    assert module._host_offered_load(0.8, 8, 16) == 0.4


def test_alltoall_collective_size_is_per_source_not_per_pair():
    module = load_module()
    flows = module._collective(128, 13, "alltoall", compact=False)
    source_zero = [flow[2] for flow in flows if flow[0] == 0]
    assert len(source_zero) == 127
    assert 16 * 1024 * 1024 - 4096 * 127 <= sum(source_zero) \
        <= 16 * 1024 * 1024


def test_batched_alltoall_starts_at_most_p_flows_per_source(tmp_path):
    module = load_module()
    out = tmp_path / "suite"
    module.generate_suite(out, seeds=(13,), scales=(128,), compact=True,
                          alltoall_parallel=4)
    matrix = next(out.glob("traffic/*alltoall_p4_short0*.cm"))
    lines = matrix.read_text().splitlines()
    assert any(line.startswith("Triggers ") for line in lines[:3])
    starts = {}
    triggered = {}
    for line in lines:
        if "->" not in line:
            continue
        src = int(line.split("->", 1)[0])
        if " start " in line:
            starts[src] = starts.get(src, 0) + 1
        if " trigger " in line:
            triggered[src] = triggered.get(src, 0) + 1
    assert starts and set(starts.values()) == {4}
    assert set(triggered.values()) == {3}
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["generated"]["alltoall_parallel_per_source"] == 4
