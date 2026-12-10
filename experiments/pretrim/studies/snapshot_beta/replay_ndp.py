"""Run native NDP and measure unique payload at host DMA completion."""
import argparse
import json
import math
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
BINARY = HERE.parents[1] / ".build/snapshot_beta/ndp"
VOLUMES_MIB = {"single10": 30, "incast-victim": 42, "strict8": 1984, "moe64": 248}


def measure(lines, schedule):
    submitted, ends = {}, {}
    summary = None
    for line in lines:
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event["event"] == "submit":
            index = event["id"]
            if index in submitted:
                raise ValueError(f"duplicate submission {index}")
            submitted[index] = event
        elif event["event"] == "consumed":
            index = event["id"]
            start = submitted[index]
            if (index in ends or start["time_us"] >= event["time_us"]
                    or any(start[k] != event[k] for k in ("src", "dst", "bytes"))):
                raise ValueError(f"inconsistent host completion {index}")
            ends[index] = event["time_us"]
        elif event["event"] == "ndp_summary":
            summary = event
    volume = VOLUMES_MIB[schedule] << 20
    count = {"single10": 10, "incast-victim": 21, "moe64": 4032}.get(schedule, 1984)
    if (submitted.keys() != set(range(count)) or submitted.keys() != ends.keys()
            or sum(e["bytes"] for e in submitted.values()) != volume or not summary
            or summary["delivered_unique_bytes"] != volume or not summary["run_valid"]
            or not summary["final_drained"]):
        raise ValueError("incomplete NDP workload or transport")
    fct = {i: ends[i] - e["time_us"] for i, e in submitted.items()}
    origin = min(e["time_us"] for e in submitted.values())
    total = max(ends.values()) - origin
    result = dict(messages=count, total_us=total, delivered_unique_bytes=volume, final_drained=True,
                  fabric_link_us=None, last_hop_link_us=None, source_link_us=None,
                  trimmed_packets=summary["trimmed_packets"], retx_mib=summary["retransmit_bytes"]/2**20,
                  rto=summary["rto_events"], nacks=summary["nack_events"],
                  rx_rejects=summary["rx_rejects"], pull_credits=summary["pull_credits"],
                  nic56_pull_rate_gbps=summary["nic56_pull_rate_gbps"],
                  header_drops=summary["header_drops"], header_bounces=summary["header_bounces"])
    if schedule == "moe64":
        from moe64_metrics import expert_metrics
        pairs = {(e["src"], e["dst"]): i for i, e in submitted.items()}
        result.update(expert_metrics({p: submitted[i]["time_us"] for p, i in pairs.items()},
                                     {p: ends[i] for p, i in pairs.items()},
                                     {p: submitted[i]["bytes"] for p, i in pairs.items()}))
    elif schedule == "single10":
        result.update(fct_us_by_qp=fct, mean_fct_us=sum(fct.values())/count)
    elif schedule == "incast-victim":
        slow = [fct[i] for i in range(20)]
        result.update(fct_us_by_qp=fct, incast_mean_fct_us=sum(slow)/20,
                      incast_cct_us=max(slow), victim_fct_us=fct[20])
    else:
        if len({(e["src"], e["dst"]) for e in submitted.values()}) != 1984:
            raise ValueError("incomplete NDP collective pairs")
        groups = [[i for i, e in submitted.items() if e["src"] % 2 == g] for g in (0, 1)]
        jct = [max(ends[i] for i in group) - min(submitted[i]["time_us"] for i in group)
               for group in groups]
        victims = sorted(fct[i] for i in groups[1]
                         if submitted[i]["src"]//8 != 7 and submitted[i]["dst"]//8 == 7)
        if len(victims) != 112:
            raise ValueError("unexpected victim pair count")
        result.update(healthy_us=jct[1], blocked_us=jct[0], total_tbps=volume*8/(total*1e6),
                      healthy_tbps=sum(submitted[i]["bytes"] for i in groups[1])*8/(jct[1]*1e6),
                      victim_pair_p99_us=victims[math.ceil(.99*len(victims))-1],
                      same_leaf_pairs=sum(e["src"]//8 == e["dst"]//8 for e in submitted.values()))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", choices=VOLUMES_MIB)
    parser.add_argument("rate", choices=("50", "100", "200"))
    parser.add_argument("seed", choices=("41", "42"))
    args = parser.parse_args()
    if not BINARY.is_file():
        parser.error(f"build native NDP with make -C {HERE} ndp")
    with subprocess.Popen([BINARY, args.schedule, args.seed, args.rate],
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            metrics = measure(proc.stdout, args.schedule)
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise SystemExit("NDP simulator failed")
    route = "fixed" if args.schedule in ("single10", "incast-victim") else "ops"
    print(json.dumps(dict(**vars(args), policy="ndp", cc="ndp", lb=route, **metrics), indent=2))


if __name__ == "__main__":
    main()
