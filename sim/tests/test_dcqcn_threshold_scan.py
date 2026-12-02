#!/usr/bin/env python3
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "experiments/n-mrc/run_dcqcn_threshold_scan.py"


def main():
    spec = importlib.util.spec_from_file_location("dcqcn_scan", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = module.build_matrix(
        "htsim_roce", "traffic.cm", Path("out"), nodes=128, paths=4,
        seeds=(13, 29), tier_ports=(12, 16), buffer_preset="9mib")
    assert len(rows) == 12
    feasible = [row for row in rows if row["status"] == "ready"]
    rejected = [row for row in rows if row["status"] == "rejected"]
    assert {(row["scheme"], row["candidate"], row["seed"])
            for row in feasible} == {
        (scheme, candidate, seed)
        for scheme in ("ecmp", "conga")
        for candidate in ("conservative", "balanced")
        for seed in (13, 29)}
    assert all(row["candidate"] == "broad" for row in rejected)
    assert all("Kmax" in row["reason"] for row in rejected)
    balanced = next(row for row in feasible
                    if row["candidate"] == "balanced")
    command = balanced["command"]
    ecn = command.index("-lossless_ecn_bytes")
    assert command[ecn + 1:ecn + 3] == ["262144", "786432"]
    assert command[command.index("-lossless_ecn_pmax") + 1] == "0.2"
    assert module.RESULT_FIELDS[:7] == [
        "scheme", "candidate", "seed", "status", "reason", "kmin",
        "kmax"]
    for field in ("completion_time_us", "p95_finish_us", "p99_finish_us",
                  "lossless_ecn_marks", "pfc_pause", "pfc_paused_time_us",
                  "shared_peak_bytes", "shared_overflows", "retransmissions"):
        assert field in module.RESULT_FIELDS


if __name__ == "__main__":
    main()
