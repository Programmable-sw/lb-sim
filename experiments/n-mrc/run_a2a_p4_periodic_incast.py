#!/usr/bin/env python3
"""Run full A2A P=4 together with periodic ECMP incast RoCE flows."""
import argparse
import csv
import hashlib
import importlib.util
import json
import re
import subprocess
from collections import OrderedDict
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMON_PATH = Path(__file__).with_name("feedback_eval_common.py")
spec = importlib.util.spec_from_file_location("feedback_eval_common", COMMON_PATH)
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)

DEFAULT_BINARY = ROOT / "sim/datacenter/htsim_roce"
TOPOLOGIES = {
    128: {
        "spines": 8, "leaves": 8, "nics_per_leaf": 16,
        "path": ROOT / "sim/datacenter/topologies/leaf_spine_128_8x16_8x400g.topo",
    },
    256: {
        "spines": 16, "leaves": 8, "nics_per_leaf": 32,
        "path": ROOT / "sim/datacenter/topologies/leaf_spine_256_8x32_16x400g.topo",
    },
}
A2A_BYTES_PER_SOURCE = 16 << 20

SCHEMES = OrderedDict((
    ("ecmp", {"lb": "ecmp", "cc": "dcqcn"}),
    ("conga", {"lb": "conga", "cc": "dcqcn"}),
    ("mprdma", {"lb": "mprdma", "cc": "dctcp_variant"}),
    ("glb", {"lb": "glb", "cc": "dctcp_variant"}),
    ("reps", {"lb": "reps", "cc": "dctcp_variant"}),
    ("mrc", {"lb": "mrc", "cc": "nscc"}),
))


def traffic_text(seed, nodes=128, parallel=4):
    topology = TOPOLOGIES[nodes]
    flow_bytes = A2A_BYTES_PER_SOURCE // (nodes - 1)
    plan = common.alltoall_plan(nodes, nodes, parallel, flow_bytes, 0, seed)
    records = list(common.iter_alltoall_connections(plan))
    connection_lines = [
        common._alltoall_connection_line(record).rstrip()
        for record in records
    ]

    incast_starts_us = [100, 200, 300, 400, 500]
    next_flow_id = len(records) + 1
    for wave, start_us in enumerate(incast_starts_us):
        destination = ((wave % topology["leaves"])
                       * topology["nics_per_leaf"])
        destination_leaf = destination // topology["nics_per_leaf"]
        remote_leaves = [
            leaf for leaf in range(topology["leaves"])
            if leaf != destination_leaf
        ]
        senders = [
            remote_leaves[index % len(remote_leaves)]
            * topology["nics_per_leaf"]
            + index // len(remote_leaves)
            for index in range(8)
        ]
        for source in senders:
            connection_lines.append(
                f"{source}->{destination} id {next_flow_id} "
                f"start {start_us * 1_000_000} size {64 << 10} "
                "lb ecmp cc dcqcn")
            next_flow_id += 1

    trigger_lines = [
        f"trigger id {trigger_id} multishot"
        for trigger_id in range(1, plan.trigger_count + 1)
    ]
    total = len(connection_lines)
    text = "\n".join([
        f"Nodes {nodes}", f"Connections {total}",
        f"Triggers {plan.trigger_count}",
        *connection_lines, *trigger_lines, "",
    ])
    metadata = {
        "a2a_flows": len(records), "a2a_parallel": plan.parallel,
        "a2a_bytes_per_source": A2A_BYTES_PER_SOURCE,
        "a2a_flow_bytes": flow_bytes,
        "a2a_ids": (1, len(records)),
        "incast_flows": total - len(records),
        "incast_waves": len(incast_starts_us),
        "incast_ids": (len(records) + 1, total),
        "incast_starts_us": incast_starts_us,
        "triggers": plan.trigger_count,
    }
    return text, metadata


def build_command(binary, topology_path, traffic, data, seed, scheme, nodes):
    profile = SCHEMES[scheme]
    topology = TOPOLOGIES[nodes]
    command = [
        str(binary), "-o", str(data), "-tm", str(traffic),
        "-nodes", str(nodes), "-tiers", "2",
        "-paths", str(topology["spines"]),
        "-topo", str(topology_path), "-linkspeed", "400000",
        "-mtu", "4096", "-hop_latency", "0.5", "-switch_latency", "0.5",
        "-lb", profile["lb"], "-cc", profile["cc"],
        "-roce_rx_mode", "sp", "-roce_sack_bitmap_bits", "64",
        "-queue_type", "shared_buffer_ecn", "-shared_buffer_mb", "20",
        "-shared_ingress_alpha", "0.125", "-shared_egress_alpha", "1",
        "-shared_xon_gap_bytes", "32768", "-lossless_ecn_bytes",
        "102400", "409600", "-lossless_ecn_pmax", "0.2",
        "-pfc", "on", "-end", "10000", "-seed", str(seed),
    ]
    if scheme == "glb":
        command.extend([
            "-ar_granularity", "packet", "-glb_topk", "4",
            "-glb_factors", "0.5", "0", "0.5", "0", "0",
            "-glb_update_us", "1", "-glb_gcn_update_us", "15",
        ])
    return command


def plan(output, binary=DEFAULT_BINARY, topology=None, seeds=(13,),
         nodes=128, parallel=4):
    output = Path(output)
    topology = Path(topology) if topology else TOPOLOGIES[nodes]["path"]
    cells = []
    for seed in seeds:
        content, metadata = traffic_text(seed, nodes, parallel)
        digest = hashlib.sha256(content.encode()).hexdigest()
        traffic = output / "inputs" / f"a2a_p4_periodic_incast_seed{seed}.cm"
        for scheme in SCHEMES:
            data = output / "raw" / scheme / f"seed_{seed}" / "logout.dat"
            cells.append({
                "seed": seed, "scheme": scheme, "traffic": traffic,
                "traffic_text": content, "traffic_sha256": digest,
                "metadata": metadata, "data": data,
                "log": data.with_suffix(".log"),
                "command": build_command(
                    binary, topology, traffic, data, seed, scheme, nodes),
            })
    return cells


def _diag(output, label):
    match = re.search(r"^" + re.escape(label) + r"\s+(.*)$", output,
                      flags=re.MULTILINE)
    if not match:
        return {}
    values = {}
    for key, raw in re.findall(r"(\w+)=([^\s]+)", match.group(1)):
        try:
            values[key] = int(raw)
        except ValueError:
            try:
                values[key] = float(raw)
            except ValueError:
                values[key] = raw
    return values


def _percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, int(len(ordered) * fraction + 0.999999) - 1)
    return ordered[min(index, len(ordered) - 1)]


def parse_result(output, metadata):
    starts = defaultdict(deque)
    completions = []
    event_pattern = re.compile(
        r"^startflow\s+(Roce_\d+_\d+)\s+at\s+([0-9.]+)$|"
        r"^\.*Flow\s+(Roce_\d+_\d+)\s+\d+\s+finished at\s+([0-9.]+)"
        r".*flowid\s+(\d+)$", re.MULTILINE)
    for match in event_pattern.finditer(output):
        if match.group(1):
            starts[match.group(1)].append(float(match.group(2)))
            continue
        name = match.group(3)
        finish = float(match.group(4))
        flow_id = int(match.group(5))
        start = starts[name].popleft() if starts[name] else 0.0
        completions.append((flow_id, finish, finish - start))

    a2a_first, a2a_last = metadata["a2a_ids"]
    incast_first, incast_last = metadata["incast_ids"]
    a2a = [(finish, fct) for flow_id, finish, fct in completions
           if a2a_first <= flow_id <= a2a_last]
    incast = [(finish, fct) for flow_id, finish, fct in completions
              if incast_first <= flow_id <= incast_last]
    a2a_fcts = [fct for _, fct in a2a]
    incast_fcts = [fct for _, fct in incast]
    queue = _diag(output, "QueueDiag")
    shared = _diag(output, "SharedBufferDiag")
    roce = _diag(output, "RoceDiag")
    explicit_cc = _diag(output, "ExplicitCcDiag")
    packets = re.search(r"^New:\s+(\d+)\s+Rtx:\s+(\d+)$", output,
                        flags=re.MULTILINE)
    return {
        "a2a_completed": len(a2a),
        "a2a_cct_us": max((finish for finish, _ in a2a), default=0.0),
        "a2a_mean_fct_us": (sum(a2a_fcts) / len(a2a_fcts)
                             if a2a_fcts else 0.0),
        "a2a_p99_fct_us": _percentile(a2a_fcts, 0.99),
        "a2a_max_fct_us": max(a2a_fcts, default=0.0),
        "incast_completed": len(incast),
        "incast_mean_fct_us": (sum(incast_fcts) / len(incast_fcts)
                                if incast_fcts else 0.0),
        "incast_p50_fct_us": _percentile(incast_fcts, 0.50),
        "incast_p99_fct_us": _percentile(incast_fcts, 0.99),
        "incast_max_fct_us": max(incast_fcts, default=0.0),
        "pfc_pause": shared.get("pfc_pause", 0),
        "pfc_resume": shared.get("pfc_resume", 0),
        "shared_overflows": shared.get("overflows", 0),
        "shared_max_used_bytes": shared.get("max_used_bytes", 0),
        "ecn_marks": queue.get("lossless_ecn_marks", 0),
        "max_queue_bytes": queue.get("max_queue_bytes", 0),
        "rtos": roce.get("rtos", 0),
        "retransmissions": int(packets.group(2)) if packets else 0,
        "dcqcn_override_flows": explicit_cc.get("dcqcn_override_flows", 0),
    }


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--topology", type=Path)
    parser.add_argument("--nodes", type=int, choices=tuple(TOPOLOGIES),
                        default=128)
    parser.add_argument("--output", type=Path, default=(
        ROOT / "experiments/n-mrc/output/a2a_p4_periodic_incast"))
    parser.add_argument("--seeds", type=int, nargs="+", default=[13])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    cells = plan(args.output, args.binary, args.topology, args.seeds,
                 args.nodes)
    if args.dry_run:
        for cell in cells:
            print(cell["scheme"], " ".join(map(str, cell["command"])))
        return 0
    if args.output.exists():
        raise SystemExit(f"output exists: {args.output}")
    (args.output / "inputs").mkdir(parents=True)
    rows = []
    for cell in cells:
        cell["traffic"].write_text(cell["traffic_text"], encoding="utf-8")
        cell["data"].parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            cell["command"], cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=300, check=False)
        cell["log"].write_text(result.stdout, encoding="utf-8")
        if result.returncode:
            raise RuntimeError(f"failed {cell['log']}\n{result.stdout[-4000:]}")
        metrics = parse_result(result.stdout, cell["metadata"])
        metrics.update({
            "scheme": cell["scheme"], "seed": cell["seed"],
            "lb": SCHEMES[cell["scheme"]]["lb"],
            "cc": SCHEMES[cell["scheme"]]["cc"],
            "traffic_sha256": cell["traffic_sha256"],
        })
        if metrics["a2a_completed"] != cell["metadata"]["a2a_flows"]:
            raise RuntimeError(f"incomplete A2A flows in {cell['log']}: {metrics}")
        if metrics["incast_completed"] != cell["metadata"]["incast_flows"]:
            raise RuntimeError(f"incomplete incast flows in {cell['log']}: {metrics}")
        if metrics["dcqcn_override_flows"] != cell["metadata"]["incast_flows"]:
            raise RuntimeError(f"missing per-flow DCQCN overrides in {cell['log']}: {metrics}")
        rows.append(metrics)
        print("completed", cell["scheme"], "seed", cell["seed"], flush=True)

    _write_csv(args.output / "results.csv", rows)
    manifest = {
        "description": (f"full {args.nodes}-node A2A P=4 plus periodic "
                        "ECMP+DCQCN 8-to-1 incast"),
        "nodes": args.nodes,
        "topology": {
            **TOPOLOGIES[args.nodes],
            "path": str(TOPOLOGIES[args.nodes]["path"]),
        },
        "seeds": args.seeds, "schemes": SCHEMES,
        "traffic": cells[0]["metadata"],
        "commands": {cell["scheme"]: list(map(str, cell["command"]))
                     for cell in cells},
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    report = [
        "# A2A P=4 + periodic ECMP incast smoke", "",
        "All flows are RoCE flows. Incast explicitly overrides LB to ECMP and "
        "CC to DCQCN; A2A uses the tested LB and its bound CC.", "",
        "| Scheme | CC | A2A CCT us | Incast p99 us | PFC pause | ECN marks | Rtx |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        report.append(
            f"| {row['scheme']} | {row['cc']} | {row['a2a_cct_us']:.3f} | "
            f"{row['incast_p99_fct_us']:.3f} | {row['pfc_pause']} | "
            f"{row['ecn_marks']} | {row['retransmissions']} |")
    (args.output / "report.md").write_text(
        "\n".join(report) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

