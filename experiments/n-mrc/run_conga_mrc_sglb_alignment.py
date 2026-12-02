#!/usr/bin/env python3
"""Run the compact CONGA/MRC/GLB literature-alignment matrix."""
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = ROOT / "sim/datacenter/htsim_roce"
DEFAULT_TOPOLOGY = (
    ROOT / "sim/datacenter/topologies/leaf_spine_128_16x8_4x400g.topo"
)
MANIFEST_FIELDS = (
    "revision", "binary", "binary_sha256", "topology", "topology_sha256",
    "traffic", "traffic_sha256", "seeds", "switch", "profiles",
    "scenarios", "commands",
)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def switch_profile():
    return {
        "linkspeed_mbps": 400000,
        "mtu_bytes": 4096,
        "hop_latency_us": 1.0,
        "shared_buffer_bytes": 9 * 1024 * 1024,
        "ingress_alpha": 0.125,
        "egress_alpha": 1.0,
        "xon_gap_bytes": 32 * 1024,
        "ecn_kmin_bytes": 128 * 1024,
        "ecn_kmax_bytes": 384 * 1024,
        "ecn_pmax": 0.20,
        "pfc": True,
        "trimming": False,
    }


def profiles():
    sglb = []
    factors = {
        "queue_only": (0.5, 0.0, 0.5, 0.0, 0.0),
        "all_factors": (0.2, 0.2, 0.2, 0.2, 0.2),
    }
    for name, weights in factors.items():
        for k in (1, 2, 4):
            sglb.append({
                "name": f"sglb_packet_k{k}_{name}",
                "lb": "glb", "cc": "dctcp_variant", "rx": "sp",
                "granularity": "packet", "k": k,
                "factor_profile": name, "factors": weights,
            })
    return {
        "ecmp": {"name": "ecmp", "lb": "ecmp", "cc": "dcqcn", "rx": "gbn"},
        "conga": {"name": "conga", "lb": "conga", "cc": "dcqcn", "rx": "gbn"},
        "mrc": {"name": "mrc", "lb": "mrc", "cc": "dctcp_variant", "rx": "sp"},
        "sglb_packet": sglb,
    }


def scenarios():
    return {
        "symmetric": {
            "hotspot_spines": 0,
            "hotspot_rate_gbps": 0,
            "hotspot_on_us": 0,
            "hotspot_off_us": 0,
        },
        "asymmetric": {
            "hotspot_spines": 1,
            "hotspot_rate_gbps": 300,
            "hotspot_on_us": 400,
            "hotspot_off_us": 0,
        },
    }


def flattened_profiles():
    configured = profiles()
    return [configured["ecmp"], configured["conga"], configured["mrc"],
            *configured["sglb_packet"]]


def traffic_text(seed, scenario="symmetric"):
    if scenario == "asymmetric":
        # Reuse eight source/destination leaf pairs in separated waves.  This
        # gives feedback-driven schemes later flowlets on which to act while
        # the fixed spine-0 background remains active.
        lines = ["Nodes 128", "Connections 64"]
        for index in range(64):
            pair = index % 8
            wave = index // 8
            source = pair * 8
            destination = (pair + 8) * 8
            # The extended connection-matrix syntax stores start in ps.
            start = (wave * 50 + pair * 2 + seed % 3) * 1_000_000
            lines.append(
                f"{source}->{destination} id {index + 1} "
                f"start {start} size 1000000")
        return "\n".join(lines) + "\n"

    # One long flow per source keeps the control case free of second flowlets;
    # staggered starts create repeatable queue pressure without a large matrix.
    starts = [((index * 17 + seed * 11) % 40) for index in range(64)]
    lines = ["Nodes 128", "Connections 64"]
    for index, start in enumerate(starts):
        lines.append(
            f"{index}->{index + 34} id {index + 1} "
            f"start {start} size 2000000"
        )
    return "\n".join(lines) + "\n"


def build_command(binary, topology, traffic, data_file, seed, profile, scenario):
    switch = switch_profile()
    command = [
        str(binary), "-o", str(data_file), "-tm", str(traffic),
        "-nodes", "128", "-tiers", "2", "-paths", "4",
        "-topo", str(topology),
        "-linkspeed", str(switch["linkspeed_mbps"]),
        "-mtu", str(switch["mtu_bytes"]),
        "-hop_latency", str(switch["hop_latency_us"]),
        "-switch_latency", "0", "-lb", profile["lb"],
        "-cc", profile["cc"], "-roce_rx_mode", profile["rx"],
        "-roce_sack_bitmap_bits", "64",
        "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "9",
        "-shared_ingress_alpha", str(switch["ingress_alpha"]),
        "-shared_egress_alpha", str(switch["egress_alpha"]),
        "-shared_xon_gap_bytes", str(switch["xon_gap_bytes"]),
        "-lossless_ecn_bytes", str(switch["ecn_kmin_bytes"]),
        str(switch["ecn_kmax_bytes"]),
        "-lossless_ecn_pmax", str(switch["ecn_pmax"]),
        "-pfc", "on", "-seed", str(seed),
    ]
    if profile["lb"] == "glb":
        command.extend(["-ar_granularity", profile["granularity"],
                        "-glb_topk", str(profile["k"]),
                        "-glb_factors", *[str(value) for value in profile["factors"]]])
    if scenario["hotspot_spines"]:
        command.extend([
            "-path_hotspot_spines", str(scenario["hotspot_spines"]),
            "-path_hotspot_bg_rate_gbps", str(scenario["hotspot_rate_gbps"]),
            "-path_hotspot_bg_on_us", str(scenario["hotspot_on_us"]),
            "-path_hotspot_bg_off_us", str(scenario["hotspot_off_us"]),
        ])
    return command


def diag(output, label):
    match = re.search(r"^" + re.escape(label) + r"\s+(.*)$", output,
                      flags=re.MULTILINE)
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


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, int(len(ordered) * fraction + 0.999999) - 1)
    return ordered[min(index, len(ordered) - 1)]


def parse_result(output, starts):
    finishes = {
        int(flow_id): float(finish)
        for finish, flow_id in re.findall(
            r"^\.*Flow\s+\S+\s+\d+\s+finished at ([0-9.]+).*flowid (\d+)$",
            output, flags=re.MULTILINE)
    }
    fcts = [finish - starts[flow_id] for flow_id, finish in finishes.items()]
    queue = diag(output, "QueueDiag")
    shared = diag(output, "SharedBufferDiag")
    roce = diag(output, "RoceDiag")
    paths = diag(output, "PathSelectDiag")
    mrc = diag(output, "MrcEvModelDiag")
    sglb = diag(output, "PaperGlbDiag")
    packet_counts = re.search(r"^New:\s+(\d+)\s+Rtx:\s+(\d+)$", output,
                              flags=re.MULTILINE)
    conga_lines = re.findall(r"^CongaDecision .*scores=([^\s]+)", output,
                             flags=re.MULTILINE)
    return {
        "completed_flows": len(finishes),
        "fct_mean_us": sum(fcts) / len(fcts) if fcts else 0.0,
        "fct_p50_us": percentile(fcts, 0.50),
        "fct_p99_us": percentile(fcts, 0.99),
        "new_packets": int(packet_counts.group(1)) if packet_counts else 0,
        "retransmissions": int(packet_counts.group(2)) if packet_counts else 0,
        "path_histogram": paths.get("physical_mod_hist", "none"),
        "ecn_marks": queue.get("lossless_ecn_marks", 0),
        "pfc_pause": shared.get("pfc_pause", 0),
        "pfc_resume": shared.get("pfc_resume", 0),
        "shared_peak_bytes": shared.get("peak_bytes", 0),
        "shared_overflows": shared.get("overflows", 0),
        "ooo_packets": roce.get("ooo_received_packets", 0),
        "nacks": roce.get("nacks", 0),
        "sack_loss_recoveries": diag(
            output, "BoundedRecoveryDiag").get("sack_loss_recoveries", 0),
        "conga_decisions": len(conga_lines),
        "conga_nonzero_decisions": sum(
            scores != "0/0/0/0" for scores in conga_lines),
        "mrc_profile_capacity": mrc.get("mrc_profile_capacity", 0),
        "mrc_active_evs": mrc.get("mrc_active_evs", 0),
        "mrc_alias_ratio": mrc.get("mrc_alias_ratio", 0),
        "sglb_avg_candidates": sglb.get("avg_candidates", 0),
        "sglb_gcn_updates": sglb.get("gcn_updates", 0),
    }


def write_csv(path, rows):
    if not rows:
        return
    fields = list(rows[0])
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def validate_rows(rows, selected_scenarios):
    by_key = {(row["scenario"], row["scheme"], row["seed"]): row
              for row in rows}
    outcome_fields = (
        "completed_flows", "fct_mean_us", "fct_p50_us", "fct_p99_us",
        "new_packets", "retransmissions", "path_histogram", "ecn_marks",
        "pfc_pause", "pfc_resume", "shared_peak_bytes", "shared_overflows",
    )
    seeds = sorted({row["seed"] for row in rows})
    for seed in seeds:
        if "symmetric" in selected_scenarios:
            ecmp = by_key[("symmetric", "ecmp", seed)]
            conga = by_key[("symmetric", "conga", seed)]
            differences = [field for field in outcome_fields
                           if ecmp[field] != conga[field]]
            if differences:
                raise RuntimeError(
                    "symmetric CONGA zero-signal control differs from ECMP: "
                    + ", ".join(differences))
        if "asymmetric" in selected_scenarios:
            conga = by_key[("asymmetric", "conga", seed)]
            if conga["conga_decisions"] <= 0 or \
                    conga["conga_nonzero_decisions"] <= 0:
                raise RuntimeError(
                    "asymmetric CONGA run did not exercise learned feedback")

    for row in rows:
        if row["shared_overflows"]:
            raise RuntimeError(
                f"{row['scenario']}/{row['scheme']}/seed_{row['seed']} "
                "overflowed the shared buffer")
        if row["scheme"] == "mrc" and (
                row["mrc_active_evs"] != 4 or row["mrc_alias_ratio"] != 1):
            raise RuntimeError("MRC EV mapping is not one-to-one for four paths")
        if row["lb"] == "glb":
            if not (0 < row["sglb_avg_candidates"] <= row["sglb_k"]):
                raise RuntimeError(
                    f"{row['scheme']} violated its strict top-K bound")
            if row["sglb_gcn_updates"] <= 0:
                raise RuntimeError(f"{row['scheme']} produced no GCN updates")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--topology", type=Path, default=DEFAULT_TOPOLOGY)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "experiments/n-mrc/output/conga_mrc_sglb_alignment")
    parser.add_argument("--seeds", type=int, nargs="+", default=[13])
    parser.add_argument("--scenario", action="append", choices=tuple(scenarios()))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    selected_scenarios = scenarios()
    if args.scenario:
        selected_scenarios = {
            name: selected_scenarios[name] for name in args.scenario
        }
    commands = {}
    rows = []
    traffic_paths = {}
    traffic_hashes = {}

    for seed in args.seeds:
        for scenario_name, scenario in selected_scenarios.items():
            traffic = args.output / "inputs" / f"{scenario_name}_seed{seed}.cm"
            content = traffic_text(seed, scenario_name)
            traffic_key = f"{scenario_name}/seed_{seed}"
            traffic_paths[traffic_key] = str(traffic)
            traffic_hashes[traffic_key] = hashlib.sha256(
                content.encode()).hexdigest()
            starts = {
                int(flow_id): float(start) / 1_000_000.0
                for flow_id, start in re.findall(
                    r" id (\d+) start ([0-9.]+) ", content)
            }
            if not args.dry_run:
                traffic.parent.mkdir(parents=True, exist_ok=True)
                traffic.write_text(content, encoding="utf-8")
            for profile in flattened_profiles():
                cell = f"{scenario_name}/{profile['name']}/seed_{seed}"
                data = args.output / "raw" / f"{scenario_name}_{profile['name']}_seed{seed}.dat"
                log = data.with_suffix(".log")
                command = build_command(
                    args.binary, args.topology, traffic, data, seed,
                    profile, scenario)
                commands[cell] = [str(item) for item in command]
                if args.dry_run:
                    print(cell + ": " + " ".join(commands[cell]))
                    continue
                data.parent.mkdir(parents=True, exist_ok=True)
                environment = os.environ.copy()
                if profile["lb"] == "conga":
                    environment["HTSIM_CONGA_DIAG"] = "1"
                result = subprocess.run(
                    command, cwd=ROOT, env=environment, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    check=False, timeout=120)
                log.write_text(result.stdout, encoding="utf-8")
                if result.returncode:
                    raise RuntimeError(f"{cell} failed\n{result.stdout}")
                metrics = parse_result(result.stdout, starts)
                if metrics["completed_flows"] != 64:
                    raise RuntimeError(
                        f"{cell} completed {metrics['completed_flows']}/64 flows")
                rows.append({
                    "scenario": scenario_name, "scheme": profile["name"],
                    "lb": profile["lb"], "cc": profile["cc"],
                    "rx": profile["rx"], "seed": seed,
                    "sglb_k": profile.get("k", ""),
                    "factor_profile": profile.get("factor_profile", ""),
                    **metrics,
                })
                print(f"completed {cell}", flush=True)

    if args.dry_run:
        return
    validate_rows(rows, selected_scenarios)
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
        stdout=subprocess.PIPE, check=True).stdout.strip()
    manifest = {
        "revision": revision,
        "binary": str(args.binary),
        "binary_sha256": sha256_file(args.binary),
        "topology": str(args.topology),
        "topology_sha256": sha256_file(args.topology),
        "traffic": traffic_paths,
        "traffic_sha256": traffic_hashes,
        "seeds": args.seeds,
        "switch": switch_profile(),
        "profiles": profiles(),
        "scenarios": selected_scenarios,
        "commands": commands,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_csv(args.output / "summary.csv", rows)
    mechanism_fields = (
        "scenario", "scheme", "seed", "conga_decisions",
        "conga_nonzero_decisions", "mrc_profile_capacity",
        "mrc_active_evs", "mrc_alias_ratio", "sglb_avg_candidates",
        "sglb_gcn_updates", "path_histogram", "ecn_marks", "pfc_pause",
        "pfc_resume", "shared_peak_bytes", "shared_overflows", "ooo_packets",
        "nacks", "sack_loss_recoveries", "retransmissions",
    )
    write_csv(args.output / "mechanism.csv", [
        {field: row[field] for field in mechanism_fields} for row in rows
    ])


if __name__ == "__main__":
    main()
