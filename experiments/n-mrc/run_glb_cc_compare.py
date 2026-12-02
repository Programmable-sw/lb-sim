#!/usr/bin/env python3
"""Controlled packet-GLB comparison of DCQCN and dctcp_variant."""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = ROOT / "sim/datacenter/htsim_roce"
DEFAULT_TOPOLOGY = ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"
SEEDS = (13, 29, 47)
CCS = ("dcqcn", "dctcp_variant")
SCENARIOS = ("symmetric", "asymmetric")


def _base():
    path = Path(__file__).with_name("run_conga_mrc_sglb_alignment.py")
    spec = importlib.util.spec_from_file_location("alignment_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _profile(cc):
    return {
        "name": f"glb_packet_{cc}", "lb": "glb", "cc": cc, "rx": "sp",
        "granularity": "packet", "k": 2, "factor_profile": "queue_only",
        "factors": (0.5, 0.0, 0.5, 0.0, 0.0),
    }


def plan(output, binary=DEFAULT_BINARY, topology=DEFAULT_TOPOLOGY):
    base = _base()
    cells = []
    for scenario_name in SCENARIOS:
        scenario = base.scenarios()[scenario_name]
        for seed in SEEDS:
            content = base.traffic_text(seed, scenario_name)
            traffic_hash = hashlib.sha256(content.encode()).hexdigest()
            traffic = Path(output) / "inputs" / f"{scenario_name}_seed{seed}.cm"
            for cc in CCS:
                stem = f"{scenario_name}_{cc}_seed{seed}"
                data = Path(output) / "raw" / f"{stem}.dat"
                command = base.build_command(
                    binary, topology, traffic, data, seed, _profile(cc), scenario)
                cells.append({
                    "scenario": scenario_name, "seed": seed, "cc": cc,
                    "traffic": traffic, "traffic_text": content,
                    "traffic_sha256": traffic_hash, "data": data,
                    "log": Path(output) / "raw" / f"{stem}.log",
                    "command": [str(value) for value in command],
                })
    return cells


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _summary(rows):
    result = []
    for scenario in SCENARIOS:
        for cc in CCS:
            selected = [row for row in rows
                        if row["scenario"] == scenario and row["cc"] == cc]
            result.append({
                "scenario": scenario, "cc": cc, "seeds": len(selected),
                "fct_mean_us": sum(row["fct_mean_us"] for row in selected) / len(selected),
                "fct_p99_us": sum(row["fct_p99_us"] for row in selected) / len(selected),
                "ecn_marks": sum(row["ecn_marks"] for row in selected),
                "pfc_pause": sum(row["pfc_pause"] for row in selected),
                "retransmissions": sum(row["retransmissions"] for row in selected),
                "rtos": sum(row["rtos"] for row in selected),
                "ooo_bitmap_overflows": sum(row["ooo_bitmap_overflows"] for row in selected),
                "glb_avg_candidates": sum(row["glb_avg_candidates"] for row in selected) / len(selected),
            })
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--topology", type=Path, default=DEFAULT_TOPOLOGY)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "experiments/n-mrc/output/glb_cc_compare")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    cells = plan(args.output, args.binary, args.topology)
    if args.dry_run:
        for cell in cells:
            print(f"{cell['scenario']}/{cell['cc']}/seed_{cell['seed']}: " +
                  " ".join(cell["command"]))
        return
    if args.output.exists() and not args.force:
        raise SystemExit(f"output exists: {args.output}; pass --force to replace files")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "inputs").mkdir(exist_ok=True)
    (args.output / "raw").mkdir(exist_ok=True)
    base = _base()
    rows = []
    for cell in cells:
        cell["traffic"].write_text(cell["traffic_text"], encoding="utf-8")
        result = subprocess.run(
            cell["command"], cwd=ROOT, env=os.environ.copy(), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
            check=False)
        cell["log"].write_text(result.stdout, encoding="utf-8")
        if result.returncode:
            raise RuntimeError(f"failed {cell['log']}\n{result.stdout}")
        starts = {
            int(line.split(" id ")[1].split()[0]):
            float(line.split(" start ")[1].split()[0]) / 1_000_000.0
            for line in cell["traffic_text"].splitlines() if " id " in line
        }
        metrics = base.parse_result(result.stdout, starts)
        if metrics["completed_flows"] != 64:
            raise RuntimeError(f"{cell['log']} completed {metrics['completed_flows']}/64")
        if not math.isfinite(metrics["fct_mean_us"]):
            raise RuntimeError(f"non-finite FCT in {cell['log']}")
        roce = base.diag(result.stdout, "RoceDiag")
        glb = base.diag(result.stdout, "PaperGlbDiag")
        rows.append({
            "scenario": cell["scenario"], "cc": cell["cc"], "seed": cell["seed"],
            "traffic_sha256": cell["traffic_sha256"], **metrics,
            "rtos": roce.get("rtos", 0),
            "ooo_bitmap_overflows": roce.get("ooo_bitmap_overflows", 0),
            "glb_avg_candidates": glb.get("avg_candidates", 0),
        })
        print(f"completed {cell['scenario']}/{cell['cc']}/seed_{cell['seed']}", flush=True)
    summaries = _summary(rows)
    _write_csv(args.output / "results.csv", rows)
    _write_csv(args.output / "summary.csv", summaries)
    manifest = {
        "binary": str(args.binary), "binary_sha256": base.sha256_file(args.binary),
        "topology": str(args.topology), "topology_sha256": base.sha256_file(args.topology),
        "seeds": list(SEEDS), "scenarios": list(SCENARIOS), "ccs": list(CCS),
        "commands": {f"{c['scenario']}/{c['cc']}/seed_{c['seed']}": c["command"]
                     for c in cells},
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = ["# Packet GLB congestion-control comparison", "",
             "All cells use packet GLB, SP/bounded-64, shared-buffer ECN, and PFC.", "",
             "| Scenario | CC | Mean FCT (us) | Mean p99 FCT (us) | ECN | PFC | Rtx | RTO |", 
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        lines.append(f"| {row['scenario']} | {row['cc']} | {row['fct_mean_us']:.3f} | "
                     f"{row['fct_p99_us']:.3f} | {row['ecn_marks']} | {row['pfc_pause']} | "
                     f"{row['retransmissions']} | {row['rtos']} |")
    (args.output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
