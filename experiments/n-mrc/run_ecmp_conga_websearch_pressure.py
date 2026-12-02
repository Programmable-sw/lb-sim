#!/usr/bin/env python3
"""Compact paired ECMP/CONGA WebSearch pressure experiment."""
import argparse
import collections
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
COMMON_PATH = Path(__file__).with_name("feedback_eval_common.py")
DEFAULT_BINARY = ROOT / "sim/datacenter/htsim_roce"
DEFAULT_TOPOLOGY = (
    ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"
)
OFFERED_LOAD = 0.8
WORKLOAD_DURATION_US = 100
GLB_SELECTED_DEFAULT = {
    "k": 1,
    "weights": [0.2, 0.2, 0.2, 0.2, 0.2],
}


def load_common():
    spec = importlib.util.spec_from_file_location("feedback_eval_common", COMMON_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def profiles():
    return {
        "ecmp": {"lb": "ecmp", "cc": "dcqcn", "rx": "gbn"},
        "conga": {"lb": "conga", "cc": "dcqcn", "rx": "gbn"},
    }


def conditions():
    return {
        "healthy": {"spines": 0, "rate_gbps": 0, "on_us": 0},
        "hotspot": {
            "spines": 1, "rate_gbps": 300,
            "on_us": WORKLOAD_DURATION_US,
        },
    }


def validate_experiment_args(offered_load, duration_us):
    if not 0 < offered_load <= 1:
        raise ValueError("offered load must be in (0, 1]")
    if duration_us <= 0:
        raise ValueError("duration must be positive")


def select_conditions(names, duration_us):
    configured = conditions()
    selected_names = names or list(configured)
    selected = {}
    for name in selected_names:
        if name not in configured:
            raise ValueError(f"unknown condition {name}")
        condition = dict(configured[name])
        if condition["spines"]:
            condition["on_us"] = duration_us
        selected[name] = condition
    return selected


def switch_profile():
    return {
        "linkspeed_mbps": 400000,
        "mtu_bytes": 4096,
        "hop_latency_us": 1.0,
        "shared_buffer_mb": 9,
        "ingress_alpha": 0.125,
        "egress_alpha": 1.0,
        "xon_gap_bytes": 32 * 1024,
        "ecn_kmin_bytes": 128 * 1024,
        "ecn_kmax_bytes": 384 * 1024,
        "ecn_pmax": 0.2,
    }


def build_command(binary, traffic, data, connections, seed, profile, condition):
    switch = switch_profile()
    command = [
        str(binary), "-o", str(data), "-tm", str(traffic),
        "-nodes", "128", "-conns", str(connections), "-tiers", "2",
        "-paths", "4", "-topo", str(DEFAULT_TOPOLOGY),
        "-linkspeed", str(switch["linkspeed_mbps"]),
        "-mtu", str(switch["mtu_bytes"]),
        "-hop_latency", str(switch["hop_latency_us"]),
        "-switch_latency", "0", "-lb", profile["lb"],
        "-cc", profile["cc"], "-roce_rx_mode", profile["rx"],
        "-queue_type", "shared_buffer_ecn",
        "-shared_buffer_mb", str(switch["shared_buffer_mb"]),
        "-shared_ingress_alpha", str(switch["ingress_alpha"]),
        "-shared_egress_alpha", str(switch["egress_alpha"]),
        "-shared_xon_gap_bytes", str(switch["xon_gap_bytes"]),
        "-lossless_ecn_bytes", str(switch["ecn_kmin_bytes"]),
        str(switch["ecn_kmax_bytes"]),
        "-lossless_ecn_pmax", str(switch["ecn_pmax"]),
        "-pfc", "on", "-seed", str(seed), "-end", "20000",
    ]
    if condition["spines"]:
        command.extend([
            "-path_hotspot_spines", str(condition["spines"]),
            "-path_hotspot_bg_rate_gbps", str(condition["rate_gbps"]),
            "-path_hotspot_bg_on_us", str(condition["on_us"]),
            "-path_hotspot_bg_off_us", "0",
        ])
    return command


def normalized_pair_command(command):
    result = list(map(str, command))
    for flag, replacement in (("-o", "<output>"), ("-lb", "<lb>")):
        index = result.index(flag)
        result[index + 1] = replacement
    return result


def percentile(values, quantile):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * quantile
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def diag(output, label):
    match = re.search(r"^" + re.escape(label) + r"\s+(.*)$", output,
                      re.MULTILINE)
    if not match:
        return {}
    values = {}
    for key, value in re.findall(r"(\w+)=([^\s]+)", match.group(1)):
        try:
            values[key] = int(value)
        except ValueError:
            try:
                values[key] = float(value)
            except ValueError:
                values[key] = value
    return values


def parse_traffic(path):
    flows = {}
    pattern = re.compile(
        r"^(\d+)->(\d+) id (\d+) start (\d+) size (\d+)$",
        re.MULTILINE)
    for match in pattern.finditer(Path(path).read_text(encoding="utf-8")):
        _, _, flow_id, start_ps, size = map(int, match.groups())
        flows[flow_id] = {"start_us": start_ps / 1_000_000.0, "size": size}
    return flows


def parse_result(output, traffic):
    completion_pattern = re.compile(
        r"^\.*Flow\s+\S+\s+\d+\s+finished at ([0-9.]+).*flowid (\d+)$",
        re.MULTILINE)
    completions = {
        int(flow_id): float(finish)
        for finish, flow_id in completion_pattern.findall(output)
    }
    fcts = {
        flow_id: completions[flow_id] - spec["start_us"]
        for flow_id, spec in traffic.items() if flow_id in completions
    }
    decisions = []
    for line in re.findall(r"^CongaDecision .*$", output, re.MULTILINE):
        match = re.search(
            r"flow=(\d+).*scores=([^\s]+) selected=(\d+) preferred=(\d+)",
            line)
        if match:
            decisions.append((int(match.group(1)), match.group(2),
                              int(match.group(3)), int(match.group(4))))
    queue = diag(output, "QueueDiag")
    shared = diag(output, "SharedBufferDiag")
    paths = diag(output, "PathSelectDiag")
    unique_decision_flows = len({item[0] for item in decisions})
    selected_histogram = collections.Counter(item[2] for item in decisions)
    selected_histogram_text = "/".join(
        f"{path}:{selected_histogram[path]}" for path in sorted(selected_histogram))
    endpoint_path_histogram = paths.get("physical_mod_hist", "none")
    return {
        "offered_flows": len(traffic),
        "completed_flows": len(completions),
        "fct_mean_us": sum(fcts.values()) / len(fcts) if fcts else 0.0,
        "fct_p50_us": percentile(list(fcts.values()), 0.50),
        "fct_p95_us": percentile(list(fcts.values()), 0.95),
        "fct_p99_us": percentile(list(fcts.values()), 0.99),
        "ecn_marks": queue.get("lossless_ecn_marks", 0),
        "pfc_pause": shared.get("pfc_pause", 0),
        "pfc_resume": shared.get("pfc_resume", 0),
        "shared_peak_bytes": shared.get("peak_bytes", 0),
        "shared_overflows": shared.get("overflows", 0),
        "path_histogram": endpoint_path_histogram,
        "endpoint_path_histogram": endpoint_path_histogram,
        "conga_selected_histogram": selected_histogram_text or "none",
        "conga_decisions": len(decisions),
        "conga_nonzero": sum(item[1] != "0/0/0/0" for item in decisions),
        "conga_path_changes": sum(item[2] != item[3] for item in decisions),
        "conga_subsequent_flowlets": len(decisions) - unique_decision_flows,
        "fcts": fcts,
    }


def size_class(size):
    if size <= 100 * 1024:
        return "le_100kib"
    if size <= 1024 * 1024:
        return "100kib_to_1mib"
    return "gt_1mib"


def class_rows(condition, scheme, seed, metrics, traffic):
    rows = []
    for label in ("le_100kib", "100kib_to_1mib", "gt_1mib"):
        values = [metrics["fcts"][flow_id] for flow_id, spec in traffic.items()
                  if flow_id in metrics["fcts"] and size_class(spec["size"]) == label]
        rows.append({
            "condition": condition, "scheme": scheme, "seed": seed,
            "size_class": label, "flow_count": len(values),
            "fct_mean_us": sum(values) / len(values) if values else 0.0,
            "fct_p99_us": percentile(values, 0.99),
        })
    return rows


def write_csv(path, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--offered-load", type=float, default=OFFERED_LOAD)
    parser.add_argument("--duration-us", type=float, default=WORKLOAD_DURATION_US)
    parser.add_argument("--condition", action="append", choices=tuple(conditions()))
    parser.add_argument("--output", type=Path, default=(
        ROOT / "experiments/n-mrc/output/ecmp_conga_websearch_80_seed13"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    validate_experiment_args(args.offered_load, args.duration_us)
    selected_conditions = select_conditions(args.condition, args.duration_us)

    common = load_common()
    flows = common.websearch_flows(
        common.TOPOLOGIES[128], args.seed, args.offered_load,
        args.duration_us)
    load_pct = int(round(args.offered_load * 100))
    duration_label = f"{args.duration_us:g}"
    traffic_path = args.output / "inputs" / (
        f"websearch{load_pct}_{duration_label}us_seed{args.seed}.cm")
    if not args.dry_run:
        traffic_path.parent.mkdir(parents=True, exist_ok=True)
        common.write_traffic_matrix(traffic_path, common.TOPOLOGIES[128], flows)
    connections = len(flows)
    commands, rows, classes = {}, [], []
    traffic = None
    for condition_name, condition in selected_conditions.items():
        pair_commands = {}
        for scheme, profile in profiles().items():
            data = args.output / "raw" / f"{condition_name}_{scheme}_seed{args.seed}.dat"
            command = build_command(args.binary, traffic_path, data, connections,
                                    args.seed, profile, condition)
            pair_commands[scheme] = command
            commands[f"{condition_name}/{scheme}"] = list(map(str, command))
            if args.dry_run:
                print(f"{condition_name}/{scheme}: " + " ".join(map(str, command)))
                continue
            data.parent.mkdir(parents=True, exist_ok=True)
            environment = os.environ.copy()
            if scheme == "conga":
                environment["HTSIM_CONGA_DIAG"] = "1"
            result = subprocess.run(
                command, cwd=ROOT, env=environment, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=300, check=False)
            data.with_suffix(".log").write_text(result.stdout, encoding="utf-8")
            if result.returncode:
                raise RuntimeError(
                    f"{condition_name}/{scheme} failed\n{result.stdout[-8000:]}")
            if traffic is None:
                traffic = parse_traffic(traffic_path)
            metrics = parse_result(result.stdout, traffic)
            if metrics["completed_flows"] != metrics["offered_flows"]:
                raise RuntimeError(
                    f"{condition_name}/{scheme} completed "
                    f"{metrics['completed_flows']}/{metrics['offered_flows']}")
            if metrics["shared_overflows"]:
                raise RuntimeError(f"{condition_name}/{scheme} shared overflow")
            fcts = metrics.pop("fcts")
            metrics["fcts"] = fcts
            classes.extend(class_rows(
                condition_name, scheme, args.seed, metrics, traffic))
            metrics.pop("fcts")
            rows.append({"condition": condition_name, "scheme": scheme,
                         "seed": args.seed, **metrics})
            print(f"completed {condition_name}/{scheme}", flush=True)
        if normalized_pair_command(pair_commands["ecmp"]) != \
                normalized_pair_command(pair_commands["conga"]):
            raise RuntimeError(f"{condition_name} pair is not causal")

    if args.dry_run:
        return
    manifest = {
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "binary": str(args.binary), "binary_sha256": sha256_file(args.binary),
        "topology": str(DEFAULT_TOPOLOGY),
        "topology_sha256": sha256_file(DEFAULT_TOPOLOGY),
        "traffic": str(traffic_path), "traffic_sha256": sha256_file(traffic_path),
        "seed": args.seed, "offered_load": args.offered_load,
        "arrival_window_us": args.duration_us,
        "switch": switch_profile(), "profiles": profiles(),
        "conditions": selected_conditions,
        "sglb_selected_default": GLB_SELECTED_DEFAULT,
        "commands": commands,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_csv(args.output / "summary.csv", rows)
    write_csv(args.output / "size_classes.csv", classes)


if __name__ == "__main__":
    main()
