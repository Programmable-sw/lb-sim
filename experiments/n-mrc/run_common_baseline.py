#!/usr/bin/env python3
"""Run paper-common configurations with LB-specific CC profiles."""
import argparse
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path


BUFFER_PROFILES = {
    "9mib": {"shared_buffer_mb": 9, "shared_ingress_alpha": 0.125,
               "shared_egress_alpha": 1.0},
    "20mib": {"shared_buffer_mb": 20, "shared_ingress_alpha": 0.125,
                "shared_egress_alpha": 1.0},
    "40mib": {"shared_buffer_mb": 40, "shared_ingress_alpha": 0.125,
                "shared_egress_alpha": 1.0},
}

DCQCN_ECN_CANDIDATES = {
    "conservative": (100 * 1024, 400 * 1024, 0.20),
    "balanced": (256 * 1024, 768 * 1024, 0.20),
    "broad": (512 * 1024, 1536 * 1024, 0.20),
}


def buffer_profile(name="20mib"):
    if name not in BUFFER_PROFILES:
        raise ValueError("unknown buffer preset: " + name)
    return {"name": name, **BUFFER_PROFILES[name]}


def ecn_profile(cc, candidate="conservative", mtu=4096):
    if cc == "dcqcn":
        if candidate not in DCQCN_ECN_CANDIDATES:
            raise ValueError("unknown DCQCN ECN candidate: " + candidate)
        kmin, kmax, pmax = DCQCN_ECN_CANDIDATES[candidate]
        return {"name": candidate, "kmin": kmin, "kmax": kmax,
                "pmax": pmax}
    if cc in ("dctcp_variant", "nscc"):
        return {"name": "calibrated_400g", "kmin": 100 * 1024,
                "kmax": 400 * 1024, "pmax": 0.2}
    raise ValueError("no ECN profile for CC: " + cc)


def estimate_tier_limits(buffer, port_counts, linkspeed_mbps,
                         hop_latency_us, mtu):
    total = buffer["shared_buffer_mb"] * 1024 * 1024
    cell = 1048
    headroom = int(2 * linkspeed_mbps * 1000000 *
                   hop_latency_us / 1000000 / 8) + 2 * (mtu + 48)
    limits = []
    for ports in port_counts:
        reserved = ports * 8 * cell
        ingress_pool = max(0, total - reserved - ports * headroom)
        xoff = 2 * cell + int(buffer["shared_ingress_alpha"] * ingress_pool)
        limits.append({"ports": ports, "ingress_pool": ingress_pool,
                       "empty_xoff": xoff, "headroom_per_port": headroom})
    return limits


def validate_ecn_profile(ecn, tier_limits, mtu):
    safe_gap = 8 * mtu
    for tier in tier_limits:
        if ecn["kmax"] > max(0, tier["empty_xoff"] - safe_gap):
            raise ValueError(
                f"ECN Kmax {ecn['kmax']} exceeds safe XOFF for "
                f"{tier['ports']}-port tier ({tier['empty_xoff']})")


def common_profile(nodes=128, tiers=2, paths=8, queue_model="shared",
                   topology=None,
                   lossless_ecn_thresholds=None,
                   lossless_ecn_pmax=None, buffer_preset="20mib",
                   dcqcn_candidate="conservative", ingress_alpha=None,
                   xon_gap_bytes=None, end_time_us=None, pfc="on",
                   trim_threshold_bytes=0):
    if queue_model not in ("shared", "trim"):
        raise ValueError("queue_model must be 'shared' or 'trim'")
    if pfc not in ("on", "off"):
        raise ValueError("pfc must be 'on' or 'off'")
    if (lossless_ecn_thresholds is not None and
            lossless_ecn_thresholds[1] < lossless_ecn_thresholds[0]):
        raise ValueError("lossless ECN Kmax must be at least Kmin")
    if (lossless_ecn_pmax is not None and
            not 0.0 <= lossless_ecn_pmax <= 1.0):
        raise ValueError("lossless ECN Pmax must be in [0,1]")
    buffer = buffer_profile(buffer_preset)
    if topology is None and nodes == 128 and tiers == 2 and paths == 8:
        topology = (Path(__file__).resolve().parents[2] /
                    "sim/datacenter/topologies/leaf_spine_128_8x16_8x400g.topo")
    result = {
        "nodes": nodes,
        "tiers": tiers,
        "paths": paths,
        "queue_model": queue_model,
        "topology": str(topology) if topology else None,
        "linkspeed": 400000,
        "mtu": 4096,
        "hop_latency": 0.5,
        "switch_latency": 0.5,
        "pfc": pfc,
        "trim_threshold_bytes": int(trim_threshold_bytes),
        "pfc_xon_gap_packets": 8,
        "shared_xon_gap_bytes": (8 * 4096 if xon_gap_bytes is None else
                                  int(xon_gap_bytes)),
        "buffer_preset": buffer_preset,
        "dcqcn_candidate": dcqcn_candidate,
        "lossless_ecn_thresholds": lossless_ecn_thresholds,
        "lossless_ecn_pmax": lossless_ecn_pmax,
        "sack_bitmap_bits": 64,
        "end_time_us": end_time_us,
        "shared_buffer_mb": buffer["shared_buffer_mb"],
        "shared_ingress_alpha": (buffer["shared_ingress_alpha"]
                                 if ingress_alpha is None else ingress_alpha),
        "shared_egress_alpha": buffer["shared_egress_alpha"],
        "seeds": (13, 29, 47),
    }
    return result


def lb_profiles(sglb_granularity="packet"):
    if sglb_granularity not in ("packet", "flowlet"):
        raise ValueError("sglb_granularity must be 'packet' or 'flowlet'")
    return {
        "ecmp": {"lb": "ecmp", "cc": "dcqcn", "rx": "gbn"},
        "conga": {"lb": "conga", "cc": "dcqcn", "rx": "gbn"},
        "mprdma": {"lb": "mprdma", "cc": "dctcp_variant", "rx": "sp"},
        "reps": {"lb": "reps", "cc": "dctcp_variant", "rx": "sp"},
        # MRC uses NSCC with bounded selective recovery; its original 64
        # virtual paths are scheme-specific, not a fabric change.
        "mrc": {"lb": "mrc", "cc": "nscc", "rx": "sp"},
        # Packet GLB can reorder and therefore uses the window/ACK-clock CC;
        # its flowlet form retains DCQCN.
        "glb": {"lb": "glb",
                 "cc": ("dctcp_variant" if sglb_granularity == "packet"
                        else "dcqcn"),
                 "rx": "sp" if sglb_granularity == "packet" else "gbn",
                 "granularity": sglb_granularity,
                 "topk": 4,
                 "factors": (0.5, 0.0, 0.5, 0.0, 0.0)},
        "avail": {"lb": "avail", "cc": "dctcp_variant", "rx": "sp"},
        "grade": {"lb": "grade", "cc": "dctcp_variant", "rx": "sp"},
        "netaware": {"lb": "netaware", "cc": "dctcp_variant", "rx": "sp"},
        "conweave": {"lb": "conweave", "cc": "dcqcn", "rx": "sp"},
        # Packet spraying requires the OOO-capable DCTCP-variant endpoint.
        "ops": {"lb": "ops", "cc": "dctcp_variant", "rx": "sp"},
        "rr": {"lb": "rr", "cc": "dctcp_variant", "rx": "sp"},
    }


def command(binary, traffic, output, common, profile, seed):
    ecn = ecn_profile(profile["cc"], common["dcqcn_candidate"],
                      common["mtu"])
    if common["lossless_ecn_thresholds"] is not None:
        ecn["kmin"], ecn["kmax"] = common["lossless_ecn_thresholds"]
    if common["lossless_ecn_pmax"] is not None:
        ecn["pmax"] = common["lossless_ecn_pmax"]
    paths = profile.get("paths", common["paths"])
    cmd = [str(binary), "-o", str(output), "-tm", str(traffic),
           "-nodes", str(common["nodes"]), "-tiers", str(common["tiers"]),
           "-paths", str(paths), "-linkspeed", str(common["linkspeed"]),
           "-mtu", str(common["mtu"]), "-hop_latency", str(common["hop_latency"]),
           "-switch_latency", str(common["switch_latency"]),
           "-lb", profile["lb"], "-cc", profile["cc"],
           "-roce_rx_mode", profile["rx"],
           "-roce_sack_bitmap_bits", str(common["sack_bitmap_bits"]),
           "-roce_rto_us", "200" if common["queue_model"] == "shared"
           and common["pfc"] == "on" else "70",
           "-stop_when_flows_complete",
           "-progress_interval_us", "100"]
    if common["topology"]:
        cmd.extend(["-topo", common["topology"]])
    if common.get("end_time_us") is not None:
        cmd.extend(["-end", str(common["end_time_us"])])
    if "granularity" in profile:
        cmd.extend(["-ar_granularity", profile["granularity"]])
    if "topk" in profile:
        cmd.extend(["-glb_topk", str(profile["topk"])])
    if "factors" in profile:
        cmd.extend(["-glb_factors",
                    *[str(value) for value in profile["factors"]]])
    if common["queue_model"] == "shared":
        cmd.extend(["-queue_type", "shared_buffer_ecn",
                    "-shared_buffer_mb", str(common["shared_buffer_mb"]),
                    "-shared_ingress_alpha", str(common["shared_ingress_alpha"]),
                    "-shared_egress_alpha", str(common["shared_egress_alpha"]),
                    "-shared_xon_gap_bytes", str(common["shared_xon_gap_bytes"]),
                    "-lossless_ecn_bytes", str(ecn["kmin"]), str(ecn["kmax"]),
                    "-lossless_ecn_pmax", str(ecn["pmax"]),
                    "-pfc", common["pfc"]])
        if common["trim_threshold_bytes"]:
            cmd.extend(["-shared_trim_bytes",
                        str(common["trim_threshold_bytes"])])
    else:
        cmd.extend(["-queue_type", "composite_ecn_lb", "-pfc", "off"])
    cmd.extend(["-seed", str(seed)])
    return cmd


def queue_capabilities(common):
    shared = common["queue_model"] == "shared"
    return {"pfc": common["pfc"] == "on" if shared else False,
            "shared_buffer": shared,
            "trimming": (common["trim_threshold_bytes"] > 0
                         if shared else True)}


def sha256_bytes(payload):
    return hashlib.sha256(payload).hexdigest()


def parse_diag(text, label):
    match = re.search(r"^" + re.escape(label) + r"\s+(.*)$", text,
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


def run_metrics(text, starts_us=None):
    roce = parse_diag(text, "RoceDiag")
    recovery = parse_diag(text, "BoundedRecoveryDiag")
    paths = parse_diag(text, "PathSelectDiag")
    queue = parse_diag(text, "QueueDiag")
    shared = parse_diag(text, "SharedBufferDiag")
    ooo = roce.get("ooo_received_packets", 0)
    acks = roce.get("acks", 0)
    finish_rows = re.findall(
        r"^\.*Flow\s+\S+\s+\d+\s+finished at ([0-9.]+)\s+total bytes"
        r".*\sflowid\s+(\d+)$", text, flags=re.MULTILINE)
    finishes = [float(value) for value, _ in finish_rows]
    starts_us = starts_us or {}
    fcts = [float(finish) - starts_us.get(int(flow_id), 0.0)
            for finish, flow_id in finish_rows]
    packet_summary = re.search(r"^New:\s+(\d+)\s+Rtx:\s+(\d+)$", text,
                               flags=re.MULTILINE)
    ordered_finishes = sorted(finishes)
    ordered_fcts = sorted(fcts)

    def percentile(fraction):
        if not ordered_finishes:
            return 0.0
        index = max(0, int((len(ordered_finishes) * fraction) + 0.999999) - 1)
        return ordered_finishes[min(index, len(ordered_finishes) - 1)]

    def fct_percentile(fraction):
        if not ordered_fcts:
            return 0.0
        index = max(0, int((len(ordered_fcts) * fraction) + 0.999999) - 1)
        return ordered_fcts[min(index, len(ordered_fcts) - 1)]

    return {
        "completed_flows": len(finishes),
        "completion_time_us": max(finishes) if finishes else 0.0,
        "mean_finish_us": sum(finishes) / len(finishes) if finishes else 0.0,
        "p95_finish_us": percentile(0.95),
        "p99_finish_us": percentile(0.99),
        "mean_fct_us": sum(fcts) / len(fcts) if fcts else 0.0,
        "p95_fct_us": fct_percentile(0.95),
        "p99_fct_us": fct_percentile(0.99),
        "new_packets": int(packet_summary.group(1)) if packet_summary else 0,
        "retransmissions": int(packet_summary.group(2)) if packet_summary else 0,
        "acks": acks,
        "nacks": roce.get("nacks", 0),
        "nacks_ooo": roce.get("nacks_ooo", 0),
        "nacks_loss": roce.get("nacks_loss", 0),
        "nacks_trim": roce.get("nacks_trim", 0),
        "rtos": roce.get("rtos", 0),
        "ooo_received_packets": ooo,
        "ooo_duplicate_packets": roce.get("ooo_duplicate_packets", 0),
        "ooo_bitmap_overflows": roce.get("ooo_bitmap_overflows", 0),
        "ooo_per_ack": ooo / acks if acks else 0.0,
        "ecn_echo_acks": roce.get("ecn_echo_acks", 0),
        "lossless_overflows": queue.get("lossless_overflows", 0),
        "lossless_ecn_marks": queue.get("lossless_ecn_marks", 0),
        "first_lossless_ecn_ps": queue.get("first_lossless_ecn_ps", 0),
        "composite_trims": queue.get("composite_trims", 0),
        "composite_drops": queue.get("composite_drops", 0),
        "composite_ecn_marks": queue.get("composite_ecn_marks", 0),
        "shared_overflows": shared.get("overflows", 0),
        "pfc_pause": shared.get("pfc_pause", 0),
        "first_pfc_pause_ps": shared.get("first_pfc_pause_ps", 0),
        "pfc_resume": shared.get("pfc_resume", 0),
        "pfc_active": shared.get("pfc_active", 0),
        "pfc_peak_active": shared.get("pfc_peak_active", 0),
        "pfc_paused_time_us": shared.get("pfc_paused_time_ps", 0) / 1000000.0,
        "shared_peak_bytes": shared.get("peak_bytes", 0),
        "shared_headroom_bytes": shared.get("headroom_bytes", 0),
        "min_pause_threshold_bytes": shared.get("min_pause_threshold_bytes", 0),
        "exact_trim_recoveries": recovery.get("exact_trim_recoveries", 0),
        "sack_loss_recoveries": recovery.get("sack_loss_recoveries", 0),
        "topology_path_combo": paths.get("topology_path_combo", 0),
    }


def traffic_connection_count(text):
    match = re.search(r"^Connections\s+(\d+)\s*$", text, flags=re.MULTILINE)
    if not match:
        raise ValueError("traffic matrix is missing its Connections header")
    return int(match.group(1))


def traffic_node_count(text):
    match = re.search(r"^Nodes\s+(\d+)\s*$", text, flags=re.MULTILINE)
    if not match:
        raise ValueError("input is missing its Nodes header")
    return int(match.group(1))


def traffic_start_times(text):
    return {
        int(flow_id): float(start_ps) / 1_000_000.0
        for flow_id, start_ps in re.findall(
            r"\bid\s+(\d+)\s+start\s+([0-9.]+)\s+size\b", text)
    }


def completion_ok(metrics, expected_flows):
    return metrics.get("completed_flows", 0) == expected_flows


def run_streamed(cmd, log_path):
    """Run *cmd* with durable incremental stdout/stderr in *log_path*."""
    with Path(log_path).open("w", encoding="utf-8") as log:
        process = subprocess.Popen(cmd, text=True, stdout=log,
                                   stderr=subprocess.STDOUT)
        try:
            return process.wait()
        except BaseException:
            process.terminate()
            process.wait()
            raise


def write_summary(path, metrics):
    if not metrics:
        return
    fields = ["scheme"] + sorted(next(iter(metrics.values())).keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for scheme, values in metrics.items():
            writer.writerow({"scheme": scheme, **values})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--traffic", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", action="append", type=int,
                        help="repeat to override the default 13/29/47 seed set")
    parser.add_argument("--scheme", action="append",
                        help="repeat to run only selected LB schemes")
    parser.add_argument("--nodes", type=int, default=128)
    parser.add_argument("--tiers", type=int, default=2)
    parser.add_argument("--paths", type=int, default=8)
    parser.add_argument("--topology", type=Path,
                        help="load an explicit topology file instead of generating one")
    parser.add_argument("--queue-model", choices=("shared", "trim"),
                        default="shared",
                        help="shared uses the shared MMU; trim selects the legacy composite queue")
    parser.add_argument("--pfc", choices=("on", "off"), default="on")
    parser.add_argument("--trim-threshold-bytes", type=int, default=0,
                        help="optional shared-buffer egress trim threshold; zero disables")
    parser.add_argument("--lossless-ecn-bytes", type=int, nargs=2,
                        metavar=("KMIN", "KMAX"))
    parser.add_argument("--lossless-ecn-pmax", type=float)
    parser.add_argument("--buffer-preset", choices=tuple(BUFFER_PROFILES),
                        default="20mib")
    parser.add_argument("--dcqcn-candidate",
                        choices=tuple(DCQCN_ECN_CANDIDATES),
                        default="conservative")
    parser.add_argument("--end-time-us", type=float,
                        help="explicit simulation end time in microseconds")
    parser.add_argument("--sglb-granularity", choices=("packet", "flowlet"),
                        default="packet")
    parser.add_argument("--binary", type=Path,
                        default=Path(__file__).resolve().parents[2] / "sim/datacenter/htsim_roce")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    traffic_bytes = args.traffic.read_bytes()
    traffic_text = traffic_bytes.decode("utf-8")
    expected_flows = traffic_connection_count(traffic_text)
    traffic_nodes = traffic_node_count(traffic_text)
    if traffic_nodes != args.nodes:
        parser.error(f"traffic has {traffic_nodes} nodes but --nodes is {args.nodes}")
    topology_sha256 = None
    if args.topology:
        topology_bytes = args.topology.read_bytes()
        topology_text = topology_bytes.decode("utf-8")
        topology_nodes = traffic_node_count(topology_text)
        if topology_nodes != args.nodes:
            parser.error(f"topology has {topology_nodes} nodes but --nodes is {args.nodes}")
        topology_sha256 = sha256_bytes(topology_bytes)
    common = common_profile(
        args.nodes, args.tiers, args.paths, args.queue_model, args.topology,
        tuple(args.lossless_ecn_bytes) if args.lossless_ecn_bytes else None,
        args.lossless_ecn_pmax, args.buffer_preset, args.dcqcn_candidate,
        end_time_us=args.end_time_us, pfc=args.pfc,
        trim_threshold_bytes=args.trim_threshold_bytes)
    profiles = lb_profiles(args.sglb_granularity)
    if args.scheme:
        unknown = sorted(set(args.scheme) - set(profiles))
        if unknown:
            parser.error("unknown scheme(s): " + ", ".join(unknown))
        profiles = {name: profiles[name] for name in args.scheme}
    seeds = args.seed if args.seed else list(common["seeds"])
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=args.binary.parents[2],
                              text=True, stdout=subprocess.PIPE, check=True).stdout.strip()
    manifest = {"revision": revision, "common": common,
                "queue_capabilities": queue_capabilities(common),
                "profiles": profiles,
                "seeds": seeds, "traffic": str(args.traffic),
                "traffic_sha256": sha256_bytes(traffic_bytes),
                "topology_sha256": topology_sha256,
                "expected_flows": expected_flows, "commands": {},
                "runs": {}, "metrics": {}}
    for seed in seeds:
        for name, profile in profiles.items():
            cell = f"{name}/seed_{seed}"
            stem = f"{name}_seed{seed}"
            cmd = command(args.binary, args.traffic, args.out / f"{stem}.dat",
                          common, profile, seed)
            manifest["commands"][cell] = cmd
            if args.run:
                log_path = args.out / f"{stem}.log"
                returncode = run_streamed(cmd, log_path)
                manifest["runs"][cell] = {
                    "returncode": returncode,
                    "completed": returncode == 0,
                    "log": str(log_path),
                }
                (args.out / "manifest.json").write_text(
                    json.dumps(manifest, indent=2), encoding="utf-8")
                if returncode != 0:
                    raise SystemExit(
                        f"{cell} exited with status {returncode}; "
                        f"partial log retained at {log_path}")
                output_text = log_path.read_text(encoding="utf-8")
                metrics = run_metrics(output_text,
                                      traffic_start_times(traffic_text))
                metrics["seed"] = seed
                metrics["all_flows_completed"] = completion_ok(metrics, expected_flows)
                manifest["metrics"][cell] = metrics
                manifest["runs"][cell]["all_flows_completed"] = \
                    metrics["all_flows_completed"]
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if args.run:
        write_summary(args.out / "summary.csv", manifest["metrics"])
        incomplete = [name for name, values in manifest["metrics"].items()
                      if not values["all_flows_completed"]]
        if incomplete:
            raise SystemExit("incomplete schemes: " + ", ".join(incomplete))


if __name__ == "__main__":
    main()
