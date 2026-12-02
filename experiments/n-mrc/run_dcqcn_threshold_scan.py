#!/usr/bin/env python3
"""Scan topology-safe DCQCN ECN thresholds for ECMP and CONGA."""
import argparse
import csv
import importlib.util
import json
import subprocess
from pathlib import Path


HERE = Path(__file__).resolve().parent
COMMON_PATH = HERE / "run_common_baseline.py"
SPEC = importlib.util.spec_from_file_location("common_baseline", COMMON_PATH)
COMMON = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMMON)

RESULT_FIELDS = [
    "scheme", "candidate", "seed", "status", "reason", "kmin", "kmax",
    "pmax", "completed_flows", "completion_time_us", "mean_finish_us",
    "p95_finish_us", "p99_finish_us", "lossless_ecn_marks", "ecn_echo_acks",
    "pfc_pause", "pfc_resume", "pfc_paused_time_us", "pfc_peak_active",
    "shared_peak_bytes", "shared_overflows", "lossless_overflows",
    "retransmissions", "rtos", "command",
]


def build_matrix(binary, traffic, output, nodes=128, paths=4,
                 seeds=(13, 29, 47), tier_ports=(12, 16),
                 buffer_preset="9mib", topology=None):
    rows = []
    buffer = COMMON.buffer_profile(buffer_preset)
    limits = COMMON.estimate_tier_limits(
        buffer, tier_ports, 400000, 1.0, 4096)
    profiles = COMMON.lb_profiles()
    for candidate in COMMON.DCQCN_ECN_CANDIDATES:
        ecn = COMMON.ecn_profile("dcqcn", candidate)
        reason = ""
        try:
            COMMON.validate_ecn_profile(ecn, limits, 4096)
            status = "ready"
        except ValueError as error:
            status = "rejected"
            reason = str(error)
        common = COMMON.common_profile(
            nodes=nodes, paths=paths, topology=topology,
            buffer_preset=buffer_preset, dcqcn_candidate=candidate)
        for scheme in ("ecmp", "conga"):
            for seed in seeds:
                stem = f"{scheme}_{candidate}_seed{seed}"
                command = COMMON.command(
                    binary, traffic, Path(output) / f"{stem}.dat",
                    common, profiles[scheme], seed)
                rows.append({
                    "scheme": scheme, "candidate": candidate, "seed": seed,
                    "status": status, "reason": reason,
                    "kmin": ecn["kmin"], "kmax": ecn["kmax"],
                    "pmax": ecn["pmax"], "command": command,
                    "stem": stem,
                })
    return rows


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: (" ".join(row[key]) if key == "command" and
                                    isinstance(row.get(key), list)
                                    else row.get(key, ""))
                             for key in RESULT_FIELDS})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--traffic", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--binary", type=Path,
                        default=HERE.parents[1] / "sim/datacenter/htsim_roce")
    parser.add_argument("--topology", type=Path)
    parser.add_argument("--nodes", type=int, default=128)
    parser.add_argument("--paths", type=int, default=4)
    parser.add_argument("--tier-ports", type=int, nargs="+", default=(12, 16))
    parser.add_argument("--buffer-preset", choices=tuple(COMMON.BUFFER_PROFILES),
                        default="9mib")
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    seeds = tuple(args.seed or (13, 29, 47))
    rows = build_matrix(args.binary, args.traffic, args.out, args.nodes,
                        args.paths, seeds, tuple(args.tier_ports),
                        args.buffer_preset, args.topology)
    for row in rows:
        if not args.run or row["status"] != "ready":
            continue
        result = subprocess.run(row["command"], text=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, check=False)
        log_path = args.out / f"{row['stem']}.log"
        log_path.write_text(result.stdout, encoding="utf-8")
        if result.returncode:
            row["status"] = "failed"
            row["reason"] = f"exit {result.returncode}"
            continue
        row.update(COMMON.run_metrics(result.stdout))
        row["status"] = "complete"
    write_csv(args.out / "dcqcn_threshold_scan.csv", rows)
    manifest_rows = []
    for row in rows:
        saved = dict(row)
        saved.pop("stem", None)
        manifest_rows.append(saved)
    (args.out / "dcqcn_threshold_scan.json").write_text(
        json.dumps(manifest_rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
