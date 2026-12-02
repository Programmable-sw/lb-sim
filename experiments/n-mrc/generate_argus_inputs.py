#!/usr/bin/env python3
"""Generate auditable traffic inputs matching the axes disclosed by Argus."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import random


def _load_feedback_common():
    path = Path(__file__).with_name("feedback_eval_common.py")
    spec = importlib.util.spec_from_file_location("argus_feedback_common", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FEEDBACK = _load_feedback_common()


WEBSEARCH_CDF = (
    (6 * 1024, .15), (13 * 1024, .20), (19 * 1024, .30),
    (33 * 1024, .40), (53 * 1024, .53), (133 * 1024, .60),
    (667 * 1024, .70), (1333 * 1024, .80), (3333 * 1024, .90),
    (6667 * 1024, .97), (20000 * 1024, .99), (30000 * 1024, 1.0),
)


def experiment_spec():
    return {
        "paper": "Argus: Enabling Early Reaction to PFC HoL-Blocking",
        "websearch_load_pct": [40, 50, 60, 70, 80],
        "short_load_pct": [0, 5, 10, 15],
        "topologies": {
            "128": {"rnics": 128, "leaves": 16,
                    "rnics_per_leaf": 8, "spines": 4,
                    "fabric_to_host_ratio": 0.5},
            "512": {"rnics": 512, "leaves": 32,
                    "rnics_per_leaf": 16, "spines": 8,
                    "fabric_to_host_ratio": 0.5},
        },
        "traffic": {
            "offered_load_basis": "fabric_bisection",
            "alltoall_parallel_per_source": 4,
            "alltoall_supported_parallelism": [4, 8, 16],
        },
        "network": {"link_gbps": 400, "mtu_bytes": 4096,
                    "hop_latency_us": 1,
                    "pfc": True, "pfc_xoff_xon_gap_bytes": 32768},
        "receiver": {"ooo_bitmap_bits": 64},
        "assumptions": {
            "websearch_cdf": "repository digitization",
            "traffic_window_us": 500,
            "collective_bytes_per_source": 16 * 1024 * 1024,
            "shared_buffer_bytes": 9 * 1024 * 1024,
            "ecn_kmin_bytes": 128 * 1024,
            "ecn_kmax_bytes": 384 * 1024,
            "ecn_pmax": .2,
            "seeds": [13, 29, 47],
            "topology_512": "32 leaf x 16 RNIC x 8 spine",
        },
        "provenance": {
            "topologies.128": "paper-specified",
            "topologies.512.rnics": "paper-specified",
            "topologies.512.decomposition": "assumed",
            "network.link_gbps": "paper-specified",
            "network.mtu_bytes": "paper-specified",
            "network.hop_latency_us": "paper-specified",
            "network.pfc": "paper-specified",
            "network.pfc_xoff_xon_gap_bytes": "paper-specified",
            "receiver.ooo_bitmap_bits": "paper-specified",
            "websearch_load_pct": "paper-specified",
            "short_load_pct": "paper-specified",
            "switch.shared_buffer_bytes": "assumed",
            "switch.ecn": "assumed",
            "traffic.websearch_cdf": "assumed",
            "traffic.collective_bytes_per_source": "assumed",
            "traffic.arrival_process": "assumed",
            "random_seeds": "assumed",
        },
    }


def _sample_size(rng):
    value = rng.random()
    for size, cumulative in WEBSEARCH_CDF:
        if value < cumulative:
            return size
    return WEBSEARCH_CDF[-1][0]


def _mean_size():
    total, previous = 0.0, 0.0
    for size, cumulative in WEBSEARCH_CDF:
        total += size * (cumulative - previous)
        previous = cumulative
    return total


def _host_offered_load(fabric_load, spines, rnics_per_leaf):
    return fabric_load * spines / rnics_per_leaf


def _websearch(nodes, seed, load, duration_us, spines, rnics_per_leaf):
    host_load = _host_offered_load(load, spines, rnics_per_leaf)
    rate = host_load * 400000 / (8 * _mean_size())
    flows = []
    for src in range(nodes):
        rng = random.Random(f"argus:{seed}:{src}:{load}")
        start = 0.0
        while True:
            start += rng.expovariate(rate)
            if start > duration_us:
                break
            dst = rng.randrange(nodes - 1)
            if dst >= src:
                dst += 1
            flows.append((src, dst, _sample_size(rng), start, False))
    return sorted(flows, key=lambda flow: (flow[3], flow[0], flow[1]))


def _collective(nodes, seed, kind, compact):
    active = min(nodes, 8) if compact else nodes
    bytes_per_source = 256 * 1024 if compact else 16 * 1024 * 1024
    rng = random.Random(f"argus-collective:{seed}:{kind}:{nodes}")
    if kind == "permutation":
        destinations = list(range(active))
        while True:
            rng.shuffle(destinations)
            if all(src != destinations[src] for src in range(active)):
                break
        return [(src, destinations[src], bytes_per_source, 0.0, False)
                for src in range(active)]
    flow_bytes = max(4096, bytes_per_source // (active - 1))
    return [(src, dst, flow_bytes, 0.0, False)
            for src in range(active) for dst in range(active) if src != dst]


def _mixed(nodes, seed, kind, short_load_pct, compact, spines,
           rnics_per_leaf):
    flows = _collective(nodes, seed, kind, compact)
    if short_load_pct == 0:
        return flows
    duration = 50 if compact else 500
    short = _websearch(nodes, seed + 1000 + short_load_pct,
                       short_load_pct / 100.0, duration, spines,
                       rnics_per_leaf)
    return flows + [(s, d, size, start, True)
                    for s, d, size, start, _ in short]


def _write_matrix(path, nodes, flows):
    lines = [f"Nodes {nodes}", f"Connections {len(flows)}"]
    for flow_id, (src, dst, size, start_us, force_ecmp) in enumerate(flows, 1):
        line = (f"{src}->{dst} id {flow_id} start "
                f"{int(round(start_us * 1_000_000))} size {size}")
        if force_ecmp:
            line += " lb ecmp"
        lines.append(line)
    payload = "\n".join(lines) + "\n"
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(payload.encode()).hexdigest(), len(flows)


def _write_batched_alltoall(path, nodes, seed, short_load_pct, compact,
                            parallel, spines, rnics_per_leaf):
    if parallel not in (4, 8, 16):
        raise ValueError("All-to-All parallelism must be 4, 8, or 16")
    active = min(nodes, 8) if compact else nodes
    bytes_per_source = 256 * 1024 if compact else 16 * 1024 * 1024
    flow_bytes = max(4096, bytes_per_source // (active - 1))
    plan = FEEDBACK.alltoall_plan(
        active, active, min(parallel, active - 1), flow_bytes, 0, seed)
    records = list(FEEDBACK.iter_alltoall_connections(plan))
    duration = 50 if compact else 500
    short = [] if short_load_pct == 0 else _websearch(
        nodes, seed + 1000 + short_load_pct, short_load_pct / 100.0,
        duration, spines, rnics_per_leaf)
    lines = [f"Nodes {nodes}",
             f"Connections {len(records) + len(short)}",
             f"Triggers {plan.trigger_count}"]
    for record in records:
        line = f"{record.src}->{record.dst} id {record.flow_id}"
        if record.trigger is None:
            line += f" start {record.start_ps}"
        else:
            line += f" trigger {record.trigger}"
        line += f" size {record.size_bytes}"
        if record.send_done_trigger is not None:
            line += f" send_done_trigger {record.send_done_trigger}"
        lines.append(line)
    first_short_id = len(records) + 1
    for offset, (src, dst, size, start_us, _) in enumerate(short):
        lines.append(
            f"{src}->{dst} id {first_short_id + offset} start "
            f"{int(round(start_us * 1_000_000))} size {size} lb ecmp")
    for trigger_id in range(1, plan.trigger_count + 1):
        lines.append(f"trigger id {trigger_id} multishot")
    payload = "\n".join(lines) + "\n"
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(payload.encode()).hexdigest(), len(records) + len(short)


def generate_suite(output, seeds=(13, 29, 47), scales=(128, 512),
                   compact=False, alltoall_parallel=4):
    output = Path(output)
    traffic = output / "traffic"
    traffic.mkdir(parents=True, exist_ok=True)
    artifacts = []
    duration = 50 if compact else 500
    topology = experiment_spec()["topologies"]
    for seed in seeds:
        if 128 in scales:
            for load_pct in (40, 50, 60, 70, 80):
                name = f"n128_websearch_load{load_pct}_seed{seed}.cm"
                digest, count = _write_matrix(
                    traffic / name, 128,
                    _websearch(128, seed, load_pct / 100.0, duration,
                               topology["128"]["spines"],
                               topology["128"]["rnics_per_leaf"]))
                artifacts.append({"file": f"traffic/{name}", "sha256": digest,
                                  "connections": count, "role": "websearch"})
            for kind in ("permutation", "alltoall"):
                for short_pct in (0, 5, 10, 15):
                    suffix = (f"_p{alltoall_parallel}"
                              if kind == "alltoall" else "")
                    name = f"n128_{kind}{suffix}_short{short_pct}_seed{seed}.cm"
                    if kind == "alltoall":
                        digest, count = _write_batched_alltoall(
                            traffic / name, 128, seed, short_pct, compact,
                            alltoall_parallel, topology["128"]["spines"],
                            topology["128"]["rnics_per_leaf"])
                    else:
                        digest, count = _write_matrix(
                            traffic / name, 128,
                            _mixed(128, seed, kind, short_pct, compact,
                                   topology["128"]["spines"],
                                   topology["128"]["rnics_per_leaf"]))
                    artifacts.append({"file": f"traffic/{name}", "sha256": digest,
                                      "connections": count,
                                      "role": "hybrid_collective"})
        if 512 in scales:
            for short_pct in (0, 5, 10, 15):
                name = (f"n512_alltoall_p{alltoall_parallel}_short"
                        f"{short_pct}_seed{seed}.cm")
                digest, count = _write_batched_alltoall(
                    traffic / name, 512, seed, short_pct, compact,
                    alltoall_parallel, topology["512"]["spines"],
                    topology["512"]["rnics_per_leaf"])
                artifacts.append({"file": f"traffic/{name}", "sha256": digest,
                                  "connections": count,
                                  "role": "hybrid_collective_scaleout"})
    manifest = experiment_spec()
    manifest["generated"] = {"compact": compact, "seeds": list(seeds),
                             "scales": list(scales),
                             "alltoall_parallel_per_source":
                                 alltoall_parallel}
    manifest["artifacts"] = artifacts
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).parent / "output/argus-paper-inputs")
    parser.add_argument("--seeds", default="13,29,47")
    parser.add_argument("--scales", default="128,512")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--a2a-parallel", type=int, choices=(4, 8, 16),
                        default=4)
    args = parser.parse_args()
    generate_suite(args.out,
                   tuple(map(int, args.seeds.split(","))),
                   tuple(map(int, args.scales.split(","))), args.compact,
                   args.a2a_parallel)
    print(args.out / "manifest.json")


if __name__ == "__main__":
    main()
