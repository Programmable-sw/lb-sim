#!/usr/bin/env python3
"""Paired MRC/REPS versus endpoint+GLB collective/PFC smoke matrix."""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = ROOT / "sim/datacenter/htsim_roce"
DEFAULT_TOPOLOGY = ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"
SEEDS = (13, 29, 47)
TEMPERATURES = ("cold", "warmed")
LOADS = ("no_pfc", "near_threshold", "recurrent_pfc")
MODES = {
    "mrc": ("mrc", "nscc"),
    "mrc-glb": ("mrc-glb", "nscc"),
    "reps": ("reps", "dctcp_variant"),
    "reps-glb": ("reps-glb", "dctcp_variant"),
}


def _base():
    path = Path(__file__).with_name("run_conga_mrc_sglb_alignment.py")
    spec = importlib.util.spec_from_file_location("alignment_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def traffic_text(seed, temperature, load):
    # The three fixed fan-ins are a declared load ladder, not a calibrated
    # result-dependent search.  Warm-up flows finish before measured wave 0.
    fanin = {"no_pfc": 4, "near_threshold": 12, "recurrent_pfc": 24}[load]
    warm = 8 if temperature == "warmed" else 0
    measured = fanin * (3 if load == "recurrent_pfc" else 1)
    lines = ["Nodes 128", f"Connections {warm + measured}"]
    flow_id = 1
    for index in range(warm):
        source = index * 8
        destination = 64 + index * 8
        lines.append(f"{source}->{destination} id {flow_id} start {index * 2000000} size 65536")
        flow_id += 1
    measured_start = 100 * 1_000_000 + (seed % 3) * 1_000_000
    waves = 3 if load == "recurrent_pfc" else 1
    for wave in range(waves):
        for index in range(fanin):
            source = (index * 5 + seed) % 64
            destination = 64 + (index % 2) * 8
            start = measured_start + wave * 8 * 1_000_000
            lines.append(f"{source}->{destination} id {flow_id} start {start} size 524288")
            flow_id += 1
    return "\n".join(lines) + "\n", warm, measured


def build_command(binary, topology, traffic, data, seed, mode,
                  shared_buffer_mb=20, ecn_kmin_bytes=96 * 1024,
                  ecn_kmax_bytes=384 * 1024):
    lb, cc = MODES[mode]
    return [
        str(binary), "-o", str(data), "-tm", str(traffic), "-nodes", "128",
        "-tiers", "2", "-paths", "4", "-topo", str(topology),
        "-linkspeed", "400000", "-mtu", "4096", "-hop_latency", "1",
        "-switch_latency", "0", "-lb", lb, "-cc", cc,
        "-roce_rx_mode", "sp", "-roce_sack_bitmap_bits", "64",
        "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb",
        str(shared_buffer_mb),
        "-shared_ingress_alpha", "0.125", "-shared_egress_alpha", "1",
        "-shared_xon_gap_bytes", "32768", "-lossless_ecn_bytes",
        str(ecn_kmin_bytes), str(ecn_kmax_bytes),
        "-lossless_ecn_pmax", "0.2", "-pfc", "on",
        "-ar_granularity", "packet", "-glb_topk", "2",
        "-glb_factors", "0.5", "0", "0.5", "0", "0",
        "-glb_update_us", "1", "-glb_gcn_update_us", "15",
        "-seed", str(seed),
    ]


def plan(output, binary=DEFAULT_BINARY, topology=DEFAULT_TOPOLOGY,
         seeds=SEEDS, shared_buffer_mb=20, ecn_kmin_bytes=96 * 1024,
         ecn_kmax_bytes=384 * 1024):
    cells = []
    for temperature in TEMPERATURES:
        for load in LOADS:
            for seed in seeds:
                content, warm, measured = traffic_text(seed, temperature, load)
                digest = hashlib.sha256(content.encode()).hexdigest()
                traffic = Path(output) / "inputs" / f"{temperature}_{load}_seed{seed}.cm"
                for mode in MODES:
                    stem = f"{temperature}_{load}_{mode}_seed{seed}"
                    data = Path(output) / "raw" / f"{stem}.dat"
                    cells.append({
                        "temperature": temperature, "load": load,
                        "seed": seed, "mode": mode, "traffic": traffic,
                        "traffic_text": content, "traffic_sha256": digest,
                        "warm_flows": warm, "measured_flows": measured,
                        "data": data, "log": data.with_suffix(".log"),
                        "command": build_command(
                            binary, topology, traffic, data, seed, mode,
                            shared_buffer_mb, ecn_kmin_bytes,
                            ecn_kmax_bytes),
                    })
    return cells


def measured_starts(cell):
    starts = {}
    for flow_id, start in re.findall(r" id (\d+) start (\d+) ", cell["traffic_text"]):
        if int(flow_id) > cell["warm_flows"]:
            starts[int(flow_id)] = float(start) / 1_000_000.0
    return starts


def parse_measured_result(output, cell, base):
    starts = measured_starts(cell)
    finishes = {
        int(flow_id): float(finish)
        for finish, flow_id in re.findall(
            r"^\.*Flow\s+\S+\s+\d+\s+finished at ([0-9.]+).*flowid (\d+)$",
            output, flags=re.MULTILINE)
        if int(flow_id) in starts
    }
    fcts = [finishes[flow_id] - start for flow_id, start in starts.items()
            if flow_id in finishes]
    shared = base.diag(output, "SharedBufferDiag")
    queue = base.diag(output, "QueueDiag")
    packet_counts = re.search(r"^New:\s+(\d+)\s+Rtx:\s+(\d+)$", output,
                              flags=re.MULTILINE)
    return {
        "completed_flows": len(finishes),
        "fct_mean_us": sum(fcts) / len(fcts) if fcts else 0.0,
        "fct_p99_us": base.percentile(fcts, 0.99),
        "pfc_pause": shared.get("pfc_pause", 0),
        "pfc_resume": shared.get("pfc_resume", 0),
        "shared_overflows": shared.get("overflows", 0),
        "ecn_marks": queue.get("lossless_ecn_marks", 0),
        "retransmissions": int(packet_counts.group(2)) if packet_counts else 0,
    }


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_summary(output, rows):
    by_key = {(r["temperature"], r["load"], int(r["seed"]), r["mode"]): r
              for r in rows}
    pairs = (("mrc", "mrc-glb"), ("reps", "reps-glb"))
    summary = []
    for temperature in TEMPERATURES:
        for load in LOADS:
            for baseline, combined in pairs:
                ratios = []
                for seed in sorted({int(r["seed"]) for r in rows}):
                    left = float(by_key[(temperature, load, seed, baseline)]["cct_p99_us"])
                    right = float(by_key[(temperature, load, seed, combined)]["cct_p99_us"])
                    ratios.append(right / left)
                summary.append({
                    "temperature": temperature, "load": load,
                    "pair": f"{combined}/{baseline}", "seeds": len(ratios),
                    "mean_cct_ratio": sum(ratios) / len(ratios),
                    "min_cct_ratio": min(ratios), "max_cct_ratio": max(ratios),
                    "all_combined_worse": all(value > 1.0 for value in ratios),
                })
    _write_csv(Path(output) / "summary.csv", summary)
    cold = {r["pair"]: r for r in summary
            if r["temperature"] == "cold" and r["load"] == "recurrent_pfc"}
    warmed = {r["pair"]: r for r in summary
              if r["temperature"] == "warmed" and r["load"] == "recurrent_pfc"}
    supported = all(cold[p]["all_combined_worse"] and
                    abs(warmed[p]["mean_cct_ratio"] - 1.0) <
                    abs(cold[p]["mean_cct_ratio"] - 1.0) for p in cold)
    lines = [
        "# GLB remote-reaction collective/PFC smoke result", "",
        "All cells use PFC, shared-buffer ECN, bounded-64, packet GLB local 1us "
        "sampling and 15us GCN export cadence.", "",
        f"Hypothesis supported: **{'yes' if supported else 'no'}**.", "",
        "The strict criterion requires both endpoint families to show a consistent "
        "cold recurrent-PFC penalty across seeds and that penalty to shrink after warm-up. "
        "This smoke matrix does not establish pre-GCN causality because current aggregate "
        "diagnostics do not timestamp the first useful post-congestion GCN profile.", "",
        "| Temperature | Load | Ratio | Mean | Min | Max | All seeds worse |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for row in summary:
        lines.append(
            f"| {row['temperature']} | {row['load']} | {row['pair']} | "
            f"{row['mean_cct_ratio']:.4f} | {row['min_cct_ratio']:.4f} | "
            f"{row['max_cct_ratio']:.4f} | {row['all_combined_worse']} |")
    (Path(output) / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--topology", type=Path, default=DEFAULT_TOPOLOGY)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "experiments/n-mrc/output/glb_pfc_collective")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--shared-buffer-mb", type=int, default=20)
    parser.add_argument("--ecn-kmin-kib", type=int, default=96)
    parser.add_argument("--ecn-kmax-kib", type=int, default=384)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.shared_buffer_mb <= 0:
        parser.error("--shared-buffer-mb must be positive")
    if args.ecn_kmin_kib < 0 or args.ecn_kmax_kib < args.ecn_kmin_kib:
        parser.error("ECN thresholds require 0 <= Kmin <= Kmax")
    cells = plan(args.output, args.binary, args.topology, args.seeds,
                 args.shared_buffer_mb, args.ecn_kmin_kib * 1024,
                 args.ecn_kmax_kib * 1024)
    if args.dry_run:
        for cell in cells:
            print(f"{cell['temperature']}/{cell['load']}/{cell['mode']}/seed_{cell['seed']}: " +
                  " ".join(str(value) for value in cell["command"]))
        return 0
    if args.output.exists() and not args.force:
        raise SystemExit(f"output exists: {args.output}; pass --force")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "inputs").mkdir(exist_ok=True)
    (args.output / "raw").mkdir(exist_ok=True)
    base = _base()
    rows = []
    for cell in cells:
        cell["traffic"].write_text(cell["traffic_text"], encoding="utf-8")
        result = subprocess.run(cell["command"], cwd=ROOT, env=os.environ.copy(),
                                text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=180, check=False)
        cell["log"].write_text(result.stdout, encoding="utf-8")
        if result.returncode:
            raise RuntimeError(f"failed {cell['log']}\n{result.stdout}")
        metrics = parse_measured_result(result.stdout, cell, base)
        if metrics["completed_flows"] != cell["measured_flows"]:
            raise RuntimeError(f"{cell['log']} incomplete measured flows")
        if not math.isfinite(metrics["fct_p99_us"]):
            raise RuntimeError(f"{cell['log']} non-finite CCT")
        if metrics["shared_overflows"] or metrics["pfc_pause"] != metrics["pfc_resume"]:
            raise RuntimeError(f"{cell['log']} invalid shared-buffer/PFC final state")
        roce = base.diag(result.stdout, "RoceDiag")
        glb = base.diag(result.stdout, "PaperGlbDiag")
        rows.append({
            "temperature": cell["temperature"], "load": cell["load"],
            "mode": cell["mode"], "seed": cell["seed"],
            "traffic_sha256": cell["traffic_sha256"],
            "cct_p99_us": metrics["fct_p99_us"],
            "cct_mean_us": metrics["fct_mean_us"],
            "pfc_pause": metrics["pfc_pause"], "pfc_resume": metrics["pfc_resume"],
            "ecn_marks": metrics["ecn_marks"],
            "retransmissions": metrics["retransmissions"],
            "rtos": roce.get("rtos", 0),
            "glb_gcn_updates": glb.get("gcn_updates", 0),
            "glb_route_calls": glb.get("route_calls", 0),
        })
        print("completed", cell["log"].stem, flush=True)
    _write_csv(args.output / "results.csv", rows)
    write_summary(args.output, rows)
    manifest = {
        "seeds": args.seeds, "temperatures": list(TEMPERATURES),
        "shared_buffer_mb": args.shared_buffer_mb,
        "ecn_kmin_kib": args.ecn_kmin_kib,
        "ecn_kmax_kib": args.ecn_kmax_kib,
        "loads": list(LOADS), "modes": MODES, "cells": len(cells),
        "traffic_sha256": {f"{c['temperature']}/{c['load']}/seed_{c['seed']}":
                           c["traffic_sha256"] for c in cells},
        "commands": {c["log"].stem: [str(v) for v in c["command"]] for c in cells},
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
