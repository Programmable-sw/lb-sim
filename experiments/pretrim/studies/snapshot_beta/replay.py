"""Replay a single study point and compare its measured metrics with the paired reference."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
BINARY = HERE.parents[1] / ".build/snapshot_beta/simulate"


def measure(lines, schedule, policy):
    starts, ends, states, reports = {}, {}, {}, {}
    trim_count = None
    for line in lines:
        if not line.startswith("{"):
            continue
        e = json.loads(line)
        event = e["event"]
        if event in ("astra_submit", "astra_host_complete"):
            pair = e["src_nic"], e["dst_nic"]
            if event == "astra_submit":
                starts[pair] = min(starts.get(pair, math.inf), e["time_us"])
            else:
                ends[pair] = max(ends.get(pair, 0), e["time_us"])
        elif event == "snapshot_gate":
            t, port = e["time_us"], e["port"]
            num = 16 * max(0, e["xoff"] - e["pg"] - 196608)
            den = 17 * (16 * (e["xoff"] - 8192) + 15)
            code = 256 * num // den
            expected = (code, 256) if policy == "beta-discrete" else (num, den)
            if (e["num"], e["den"]) != expected or not 0 <= code <= 12:
                raise ValueError(f"unexpected beta on {port} at {t} us")
            last, paused = states.get(port, (None, False))
            if t != e["sample_us"] + 1 or (paused and t != last + 1):
                raise ValueError(f"unexpected sample time on {port} at {t} us")
            states[port] = t, e["paused"]
            trim_count = e["cumulative_trims"]
        elif event in ("summary", "pause_summary", "budget_status", "direct_result"):
            reports[event] = e

    summary, result, budget = (reports[k] for k in ("summary", "direct_result", "budget_status"))
    messages = 3968 if schedule == "linear-sync8-2qp" else 1984
    if (not result["valid"] or result["messages"] != messages or len(starts) != 1984
            or starts.keys() != ends.keys() or summary["delivered_unique_bytes"] != 1984 * 2**20
            or not all(budget[k] for k in ("receiver_delivery_valid", "final_drained", "run_valid"))
            or budget["admission_drops"]):
        raise ValueError("incomplete delivery or invalid simulation")
    if policy.startswith("beta-"):
        if trim_count != summary["trimmed_packets"] or any(paused for _, paused in states.values()):
            raise ValueError("final gate state or trim counter mismatch")
    jct = [max(t for (s, d), t in ends.items() if s % 2 == group) -
           min(t for (s, d), t in starts.items() if s % 2 == group) for group in (0, 1)]
    victims = sorted(ends[s, d] - t for (s, d), t in starts.items()
                     if s % 2 and s // 8 != 7 and d // 8 == 7)
    if len(victims) != 112:
        raise ValueError("unexpected victim pair count")
    return dict(healthy_us=jct[1], blocked_us=jct[0], total_us=max(jct),
                fabric_link_us=reports["pause_summary"]["fabric_pause_link_us"],
                retx_mib=summary["retransmit_bytes"] / 2**20, trimmed_packets=summary["trimmed_packets"],
                rto=summary["rto_events"], victim_pair_p99_us=victims[math.ceil(.99 * len(victims)) - 1],
                healthy_tbps=992 * 2**20 * 8 / (1e6 * jct[1]), total_tbps=1984 * 2**20 * 8 / (1e6 * max(jct)))


def check(lines, reference):
    metrics = measure(lines, reference["schedule"], reference["policy"])
    for key, value in metrics.items():
        if not math.isclose(value, float(reference[key]), abs_tol=1e-6, rel_tol=0):
            raise ValueError(f"{key}: got {value}, expected {reference[key]}")
    return metrics


def main():
    with (HERE / "per_seed.csv").open() as data:
        rows = list(csv.DictReader(data))
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("schedule", "policy", "rate", "seed"):
        parser.add_argument(field, choices=list(dict.fromkeys(row[field] for row in rows)))
    options = vars(parser.parse_args())
    reference, = (row for row in rows if all(row[k] == v for k, v in options.items()))
    if not BINARY.is_file():
        parser.error(f"build the simulator with make -C {HERE}")
    cmd = [BINARY, options["schedule"], options["policy"], options["rate"], options["seed"]]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as process:
        try:
            metrics = check(process.stdout, reference)
        except BaseException:
            process.kill()
            raise
        if process.wait():
            raise SystemExit("simulation failed")
    print(json.dumps({**options, **metrics}, indent=2))


if __name__ == "__main__":
    main()
