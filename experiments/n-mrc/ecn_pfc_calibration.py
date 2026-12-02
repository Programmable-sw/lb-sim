#!/usr/bin/env python3
"""Compact staged ECN/PFC calibration for the fixed 400G fabric."""
import importlib.util
import argparse
import csv
import json
import random
import subprocess
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COMMON_SPEC = importlib.util.spec_from_file_location(
    "common_baseline", HERE / "run_common_baseline.py")
COMMON = importlib.util.module_from_spec(COMMON_SPEC)
COMMON_SPEC.loader.exec_module(COMMON)

TOPOLOGY = (ROOT / "sim/datacenter/topologies/"
            "leaf_spine_128_16x8_4x400g.topo")
ECN_CANDIDATES = {
    "paper-60k": (60 * 1024, 60 * 1024, 1.0),
    "step-128k": (128 * 1024, 128 * 1024, 1.0),
    "step-256k": (256 * 1024, 256 * 1024, 1.0),
    "step-512k": (512 * 1024, 512 * 1024, 1.0),
    "wred-128-384": (128 * 1024, 384 * 1024, 0.2),
    "wred-128-512": (128 * 1024, 512 * 1024, 0.2),
    "wred-192-768": (192 * 1024, 768 * 1024, 0.2),
    "wred-256-768": (256 * 1024, 768 * 1024, 0.2),
    "wred-384-768": (384 * 1024, 768 * 1024, 0.2),
    "wred-512-1536": (512 * 1024, 1536 * 1024, 0.2),
}
PFC_ALPHAS = (1 / 16, 1 / 8, 1 / 4)
PFC_GAPS = (16 * 1024, 32 * 1024, 64 * 1024)
WORKLOADS = ("moderate", "transition", "severe")
CC_SCHEMES = {"dcqcn": "ecmp", "dctcp_variant": "mprdma"}


def _lines(kind, seed, nodes=128):
    rng = random.Random(seed)
    if kind == "moderate":
        offset = rng.randrange(1, nodes)
        return [(src, (src + offset) % nodes, rng.randrange(0, 41), 2_000_000)
                for src in range(64)]
    if kind == "transition":
        receivers = rng.sample(range(nodes * 3 // 4, nodes), 8)
        return [(src, receivers[src % len(receivers)], rng.randrange(0, 9),
                 1_000_000) for src in range(96)]
    if kind == "severe":
        receiver = rng.randrange(nodes * 3 // 4, nodes)
        sources = rng.sample([node for node in range(nodes)
                              if node != receiver], 32)
        return [(src, receiver, 0, 2_000_000) for src in sources]
    raise ValueError("unknown workload: " + kind)


def write_workload(kind, seed, path, nodes=128):
    flows = _lines(kind, seed, nodes)
    text = [f"Nodes {nodes}", f"Connections {len(flows)}"]
    for flow_id, (src, dst, start, size) in enumerate(flows, 1):
        text.append(f"{src}->{dst} id {flow_id} start {start} size {size}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(text) + "\n", encoding="utf-8")


def build_stage1(binary, output, traffic_by_workload, seed=13,
                 candidates=None, nodes=128, paths=4, topology=TOPOLOGY):
    profiles = COMMON.lb_profiles()
    rows = []
    selected = tuple(candidates or ECN_CANDIDATES)
    for cc, scheme in CC_SCHEMES.items():
        for candidate in selected:
            kmin, kmax, pmax = ECN_CANDIDATES[candidate]
            common = COMMON.common_profile(
                nodes=nodes, paths=paths, topology=topology,
                lossless_ecn_thresholds=(kmin, kmax),
                lossless_ecn_pmax=pmax, buffer_preset="9mib",
                ingress_alpha=1 / 8, xon_gap_bytes=32 * 1024,
                end_time_us=5000)
            for workload, traffic in traffic_by_workload.items():
                stem = f"{cc}_{candidate}_{workload}_seed{seed}"
                rows.append({
                    "cc": cc, "scheme": scheme, "candidate": candidate,
                    "workload": workload, "seed": seed, "kmin": kmin,
                    "kmax": kmax, "pmax": pmax,
                    "command": COMMON.command(
                        binary, traffic, Path(output) / f"{stem}.dat",
                        common, profiles[scheme], seed),
                    "stem": stem,
                })
    return rows


def classify_run(metrics, workload):
    reasons = []
    if not metrics.get("all_flows_completed", False):
        reasons.append("incomplete flows")
    if metrics.get("shared_overflows", 0) or metrics.get("lossless_overflows", 0):
        reasons.append("buffer overflow")
    if metrics.get("retransmissions", 0) or metrics.get("rtos", 0):
        reasons.append("retransmission or RTO")
    pauses = metrics.get("pfc_pause", 0)
    first_ecn = metrics.get("first_lossless_ecn_ps", 0)
    first_pfc = metrics.get("first_pfc_pause_ps", 0)
    if pauses and (not first_ecn or not first_pfc or first_ecn >= first_pfc):
        reasons.append("ECN did not appear before PFC")
    if workload == "severe" and not pauses:
        reasons.append("PFC did not activate under severe load")
    if pauses:
        behavior = "pfc_on_moderate" if workload == "moderate" else "ecn_then_pfc"
    else:
        behavior = "ecn_only"
    return {"valid": not reasons, "reason": "; ".join(reasons),
            "behavior": behavior}


def rank_candidates(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["candidate"], []).append(row)
    ranking = []
    for candidate, samples in grouped.items():
        classified = [classify_run(sample, sample["workload"])
                      for sample in samples]
        valid = all(item["valid"] for item in classified)
        score = (max((sample.get("p99_finish_us", float("inf"))
                      for sample in samples), default=float("inf")) +
                 sum(sample.get("pfc_paused_time_us", 0.0)
                     for sample in samples))
        ranking.append({"candidate": candidate, "valid": valid,
                        "score": score,
                        "reasons": "; ".join(item["reason"] for item in classified
                                              if item["reason"])})
    return sorted(ranking, key=lambda item: (not item["valid"], item["score"],
                                             item["candidate"]))


def _rows_for_settings(binary, output, traffic_by_workload, cc, candidate,
                       kmin, kmax, pmax, alpha, gap, seed):
    scheme = CC_SCHEMES[cc]
    profile = COMMON.lb_profiles()[scheme]
    common = COMMON.common_profile(
        nodes=128, paths=4, topology=TOPOLOGY,
        lossless_ecn_thresholds=(kmin, kmax), lossless_ecn_pmax=pmax,
        buffer_preset="9mib", ingress_alpha=alpha, xon_gap_bytes=gap)
    common["end_time_us"] = 5000
    rows = []
    for workload, traffic in traffic_by_workload.items():
        alpha_name = str(alpha).replace(".", "p")
        stem = (f"{cc}_{candidate}_{workload}_a{alpha_name}_g{gap}_seed{seed}")
        rows.append({"cc": cc, "scheme": scheme, "candidate": candidate,
                     "workload": workload, "seed": seed, "kmin": kmin,
                     "kmax": kmax, "pmax": pmax, "ingress_alpha": alpha,
                     "xon_gap_bytes": gap, "stem": stem,
                     "command": COMMON.command(binary, traffic,
                         Path(output) / f"{stem}.dat", common, profile, seed)})
    return rows


def build_stage2(binary, output, traffic_by_workload, retained, seed=13):
    rows = []
    for cc, candidates in retained.items():
        for candidate in candidates:
            kmin, kmax, pmax = ECN_CANDIDATES[candidate]
            settings = [(alpha, 32 * 1024) for alpha in PFC_ALPHAS]
            settings += [(1 / 8, gap) for gap in PFC_GAPS
                         if gap != 32 * 1024]
            for alpha, gap in settings:
                rows.extend(_rows_for_settings(
                    binary, output, traffic_by_workload, cc, candidate,
                    kmin, kmax, pmax, alpha, gap, seed))
    return rows


def execute_rows(rows, timeout_s=10.0):
    completed = []
    for row in rows:
        log = Path(row["command"][row["command"].index("-o") + 1]).with_suffix(".log")
        try:
            result = subprocess.run(row["command"], text=True,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, check=False,
                                    timeout=timeout_s)
        except subprocess.TimeoutExpired as error:
            output = error.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            log.write_text(output, encoding="utf-8")
            row.update({"exit_code": "timeout", "valid": False,
                        "reason": f"timeout after {timeout_s:g}s",
                        "behavior": "timeout"})
            completed.append(row)
            continue
        log.write_text(result.stdout, encoding="utf-8")
        row["exit_code"] = result.returncode
        if result.returncode:
            row.update({"valid": False, "reason": f"exit {result.returncode}",
                        "behavior": "failed"})
        else:
            metrics = COMMON.run_metrics(result.stdout)
            traffic = Path(row["command"][row["command"].index("-tm") + 1])
            expected = COMMON.traffic_connection_count(
                traffic.read_text(encoding="utf-8"))
            metrics["all_flows_completed"] = COMMON.completion_ok(metrics, expected)
            row.update(metrics)
            row.update(classify_run(row, row["workload"]))
        completed.append(row)
    return completed


def _serializable(row):
    result = dict(row)
    result.pop("stem", None)
    if isinstance(result.get("command"), list):
        result["command"] = " ".join(result["command"])
    return result


def write_results(output, stage, rows):
    serial = [_serializable(row) for row in rows]
    fields = sorted({key for row in serial for key in row})
    with (output / f"stage{stage}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(serial)
    (output / f"stage{stage}.json").write_text(
        json.dumps(serial, indent=2), encoding="utf-8")
    lines = [f"# ECN/PFC calibration stage {stage}", ""]
    for cc in CC_SCHEMES:
        ranked = rank_candidates([row for row in rows if row["cc"] == cc])
        lines += [f"## {cc}", "", "| candidate | valid | score | reasons |",
                  "|---|---:|---:|---|"]
        for item in ranked:
            lines.append(f"| {item['candidate']} | {item['valid']} | "
                         f"{item['score']:.3f} | {item['reasons']} |")
        lines.append("")
    (output / f"stage{stage}.md").write_text("\n".join(lines), encoding="utf-8")


def _parse_retained(values):
    retained = {}
    for value in values or ():
        cc, candidate = value.split(":", 1)
        if cc not in CC_SCHEMES or candidate not in ECN_CANDIDATES:
            raise ValueError("invalid retained candidate: " + value)
        retained.setdefault(cc, []).append(candidate)
    return retained


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "sim/datacenter/htsim_roce")
    parser.add_argument("--stage", choices=("1", "2"), default="1")
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--topology", type=Path, default=TOPOLOGY)
    parser.add_argument("--nodes", type=int, default=128)
    parser.add_argument("--paths", type=int, default=4)
    parser.add_argument("--candidate", action="append",
                        choices=tuple(ECN_CANDIDATES),
                        help="stage 1 ECN candidate; repeat to select several")
    parser.add_argument("--retained", action="append",
                        help="stage 2 value CC:CANDIDATE")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--timeout", type=float, default=10.0,
                        help="maximum wall-clock seconds per simulation")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    traffic = {}
    for kind in WORKLOADS:
        path = args.out / "inputs" / f"{kind}_seed{args.seed}.cm"
        write_workload(kind, args.seed, path, args.nodes)
        traffic[kind] = path
    if args.stage == "1":
        rows = build_stage1(args.binary, args.out, traffic, args.seed,
                            args.candidate, args.nodes, args.paths,
                            args.topology)
    else:
        retained = _parse_retained(args.retained)
        if not retained:
            parser.error("--stage 2 requires at least one --retained")
        rows = build_stage2(args.binary, args.out, traffic, retained, args.seed)
    if args.run:
        rows = execute_rows(rows, args.timeout)
    write_results(args.out, args.stage, rows)


if __name__ == "__main__":
    main()
