#!/usr/bin/env python3
import importlib.util
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "experiments/n-mrc/ecn_pfc_calibration.py"


def load():
    spec = importlib.util.spec_from_file_location("ecn_pfc_calibration", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    module = load()
    assert list(module.ECN_CANDIDATES) == [
        "paper-60k", "step-128k", "step-256k", "step-512k",
        "wred-128-384", "wred-128-512", "wred-192-768",
        "wred-256-768", "wred-384-768", "wred-512-1536"]
    assert module.ECN_CANDIDATES["paper-60k"] == (60 * 1024, 60 * 1024, 1.0)
    assert module.ECN_CANDIDATES["wred-256-768"] == (
        256 * 1024, 768 * 1024, 0.2)
    assert module.ECN_CANDIDATES["wred-128-512"] == (
        128 * 1024, 512 * 1024, 0.2)
    assert module.ECN_CANDIDATES["wred-192-768"] == (
        192 * 1024, 768 * 1024, 0.2)
    assert module.ECN_CANDIDATES["wred-512-1536"] == (
        512 * 1024, 1536 * 1024, 0.2)
    assert module.PFC_ALPHAS == (1 / 16, 1 / 8, 1 / 4)
    assert module.PFC_GAPS == (16 * 1024, 32 * 1024, 64 * 1024)

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        hashes = {}
        for kind in module.WORKLOADS:
            first = root / f"{kind}.cm"
            repeat = root / f"{kind}-repeat.cm"
            other = root / f"{kind}-other.cm"
            module.write_workload(kind, 13, first)
            module.write_workload(kind, 13, repeat)
            module.write_workload(kind, 29, other)
            text = first.read_text(encoding="utf-8")
            assert text.startswith("Nodes 128\nConnections ")
            assert first.read_bytes() == repeat.read_bytes()
            assert first.read_bytes() != other.read_bytes()
            count = int(text.splitlines()[1].split()[1])
            assert 1 <= count <= 512
            hashes[kind] = first

        rows = module.build_stage1("htsim_roce", root, hashes, seed=13)
        assert len(rows) == 2 * 10 * 3
        selected = module.build_stage1(
            "htsim_roce", root, hashes, seed=13,
            candidates=("wred-128-384", "wred-128-512", "wred-192-768"))
        assert len(selected) == 2 * 3 * 3
        assert {row["candidate"] for row in selected} == {
            "wred-128-384", "wred-128-512", "wred-192-768"}
        assert {row["scheme"] for row in rows if row["cc"] == "dcqcn"} == {"ecmp"}
        assert {row["scheme"] for row in rows
                if row["cc"] == "dctcp_variant"} == {"mprdma"}
        center = next(row for row in rows
                      if row["cc"] == "dcqcn" and
                      row["candidate"] == "wred-256-768")
        command = center["command"]
        assert command[command.index("-shared_ingress_alpha") + 1] == "0.125"
        assert command[command.index("-shared_xon_gap_bytes") + 1] == "32768"
        assert command[command.index("-end") + 1] == "5000"
        ecn = command.index("-lossless_ecn_bytes")
        assert command[ecn + 1:ecn + 3] == ["262144", "786432"]

        large_hashes = {}
        for kind in module.WORKLOADS:
            path = root / f"large-{kind}.cm"
            module.write_workload(kind, 13, path, nodes=512)
            text = path.read_text(encoding="utf-8")
            assert text.startswith("Nodes 512\nConnections ")
            expected = {"moderate": 64, "transition": 96, "severe": 32}
            assert int(text.splitlines()[1].split()[1]) == expected[kind]
            large_hashes[kind] = path
        large_rows = module.build_stage1(
            "htsim_roce", root, large_hashes, seed=13,
            candidates=("wred-128-384", "wred-256-768", "wred-512-1536"),
            nodes=512, paths=8,
            topology=Path("leaf_spine_512_32x16_8x400g.topo"))
        assert len(large_rows) == 18
        for row in large_rows:
            large_command = row["command"]
            assert large_command[large_command.index("-nodes") + 1] == "512"
            assert large_command[large_command.index("-paths") + 1] == "8"
            assert large_command[large_command.index("-topo") + 1].endswith(
                "leaf_spine_512_32x16_8x400g.topo")
        stage2 = module.build_stage2(
            "htsim_roce", root, hashes,
            {"dcqcn": ["wred-256-768"]}, seed=13)
        assert len(stage2) == 5 * 3
        settings = {(row["ingress_alpha"], row["xon_gap_bytes"])
                    for row in stage2}
        assert settings == {(1 / 16, 32 * 1024), (1 / 8, 32 * 1024),
                            (1 / 4, 32 * 1024), (1 / 8, 16 * 1024),
                            (1 / 8, 64 * 1024)}

    base = {"all_flows_completed": True, "shared_overflows": 0,
            "lossless_overflows": 0, "pfc_pause": 0,
            "first_lossless_ecn_ps": 100, "first_pfc_pause_ps": 0,
            "p99_finish_us": 10.0, "pfc_paused_time_us": 0.0,
            "retransmissions": 0, "rtos": 0}
    moderate = module.classify_run(base, "moderate")
    assert moderate["valid"]
    assert moderate["behavior"] == "ecn_only"
    sensitive = module.classify_run({**base, "pfc_pause": 2,
                                     "first_pfc_pause_ps": 200}, "moderate")
    assert sensitive["valid"]
    assert sensitive["behavior"] == "pfc_on_moderate"
    severe = module.classify_run({**base, "pfc_pause": 2,
                                  "first_pfc_pause_ps": 200}, "severe")
    assert severe["valid"]
    assert severe["behavior"] == "ecn_then_pfc"
    no_pfc = module.classify_run(base, "severe")
    assert not no_pfc["valid"] and "PFC" in no_pfc["reason"]
    wrong_order = module.classify_run(
        {**base, "pfc_pause": 2, "first_lossless_ecn_ps": 300,
         "first_pfc_pause_ps": 200}, "severe")
    assert not wrong_order["valid"] and "before PFC" in wrong_order["reason"]
    overflow = module.classify_run({**base, "shared_overflows": 1}, "moderate")
    assert not overflow["valid"] and "overflow" in overflow["reason"]

    ranked = module.rank_candidates([
        {"candidate": "a", "workload": "moderate", **base},
        {"candidate": "a", "workload": "severe", **base,
         "pfc_pause": 1, "first_pfc_pause_ps": 200,
         "p99_finish_us": 20.0, "pfc_paused_time_us": 2.0},
        {"candidate": "b", "workload": "moderate", **base,
         "p99_finish_us": 12.0},
        {"candidate": "b", "workload": "severe", **base,
         "pfc_pause": 1, "first_pfc_pause_ps": 200,
         "p99_finish_us": 30.0, "pfc_paused_time_us": 3.0},
    ])
    assert [row["candidate"] for row in ranked] == ["a", "b"]

    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        traffic = temp / "traffic.cm"
        traffic.write_text("Nodes 128\nConnections 0\n", encoding="utf-8")
        out = temp / "timeout.dat"
        timed = module.execute_rows([{
            "cc": "dcqcn", "candidate": "timeout", "workload": "severe",
            "command": [sys.executable, "-c", "import time; time.sleep(1)",
                        "-o", str(out), "-tm", str(traffic)]
        }], timeout_s=0.01)[0]
        assert not timed["valid"]
        assert timed["behavior"] == "timeout"
        assert "timeout" in timed["reason"]


if __name__ == "__main__":
    main()
