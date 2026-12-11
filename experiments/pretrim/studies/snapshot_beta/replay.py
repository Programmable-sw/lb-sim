"""Run a single study point and validate delivery and snapshot timing."""
import argparse
import json
import math
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
BINARY = HERE.parents[1] / ".build/snapshot_beta/simulate"


def policy_name(value):
    return {"pause-alpha": "smart", "fixed-1over128": "fixed"}.get(value, value)


def measure(lines, schedule, policy):
    policy = policy_name(policy)
    starts, ends, states, reports = {}, {}, {}, {}
    single_fct, incast_fct = {}, {}
    initial_rate = {}
    single_group = schedule == "moe64"
    sizes = {}
    incast = schedule == "incast-victim"
    trim_count = 0
    episodes = {}
    qa = {"nack_qa": 0, "ack_qa": 0}
    installations = {2**i: 0 for i in range(1,8)}
    insufficient = zero_free = 0
    for line in lines:
        if not line.startswith("{"):
            continue
        e = json.loads(line)
        event = e["event"]
        if event in ("astra_submit", "astra_host_complete"):
            pair = e["src_nic"], e["dst_nic"]
            if single_group and event == "astra_submit":
                if pair in sizes:
                    raise ValueError("duplicate MoE pair")
                sizes[pair] = e["bytes"]
            if event == "astra_submit":
                starts[pair] = min(starts.get(pair, math.inf), e["time_us"])
            else:
                ends[pair] = max(ends.get(pair, 0), e["time_us"])
        elif event == "incast_qp_complete":
            qp = e["qp"]
            route = (32, 57, 55) if qp == 20 else (8 * (qp % 2), 56, 0)
            if (qp in incast_fct or not 0 <= qp <= 20
                    or (e["src_nic"], e["dst_nic"], e["start_us"]) != route):
                raise ValueError(f"invalid incast QP {qp}")
            incast_fct[qp] = e["time_us"] - e["start_us"]
        elif (schedule == "single10" and event == "fixed_sender_sample"
              and e["time_us"] == 0 and e["rate_gbps"] > 0):
            initial_rate["initial_gbps_per_qp"] = e["rate_gbps"] / 10
        elif event == "single10_complete":
            single_fct[e["qp"]] = e["fct_us"]
        elif event == "pause_alpha_gate":
            port, t = e["port"], e["time_us"]
            last, paused = states.get(port, (-1, False))
            if (policy not in ("smart", "fixed", "smart1", "smart2", "smart3") or e["paused"] == paused or t <= last
                    or t != e["sample_us"] + 1 or e["sample_us"] % 1):
                raise ValueError(f"unexpected PAUSE transition on {port} at {t} us")
            epoch = episodes.get(port, 0)
            if e["paused"]:
                epoch += 1
                free = e["sampled_free"]
                expected_xoff = 8192 + free // 16
                if policy in ("smart1", "smart2", "smart3"):
                    expected_xoff = expected_xoff // 256 * 256
                if e["xoff"] != expected_xoff:
                    raise ValueError(f"inconsistent occupancy snapshot on {port}")
                if policy in ("smart1", "smart2", "smart3"):
                    if free % 256 or e["pg"] % 256:
                        raise ValueError("non-cell-aligned register snapshot")
                    margin = max(0, e["xoff"] - e["pg"])
                    d = next((v for v in installations if free and v * margin >= free), None)
                else:
                    usable = max(0, e["xoff"] - e["pg"] - 192 * 1024)
                    d = next((v for v in installations if e["capacity"] <= v * (e["sample_q"] + 16 * usable // 17)), None)
                expected = (128 if policy == "fixed" else (d or 128), d is not None)
                if policy == "smart1":
                    if e["sample_q"] % 256 or e["absolute_limit"] != margin:
                        raise ValueError("incorrect absolute cell threshold")
                    expected = (0, True)
                elif policy == "smart3":
                    if e["pg"] <= (3 * expected_xoff // 4 // 256) * 256:
                        raise ValueError("ingress gate opened below trigger")
                    expected = (128, True)
                if (e["divisor"], e["within_budget"]) != expected:
                    raise ValueError(f"incorrect coefficient on {port} at {t} us")
                if e["divisor"]:
                    installations[e["divisor"]] += 1
                insufficient += not e["within_budget"]
                zero_free += free == 0
            elif e["divisor"] != 0:
                raise ValueError(f"coefficient retained after resume on {port}")
            if e["episode"] != epoch:
                raise ValueError(f"incorrect PAUSE episode on {port}")
            episodes[port] = epoch
            states[port] = t, e["paused"]
            trim_count = e["cumulative_trims"]
        elif event == "nscc_qa_summary":
            for key in qa:
                qa[key] += e[key]
        elif event in ("summary", "pause_summary", "budget_status", "direct_result"):
            reports[event] = e

    summary, result, budget = (reports[k] for k in ("summary", "direct_result", "budget_status"))
    single = schedule == "single10"
    messages = 10 if single else (3968 if schedule == "linear-sync8-2qp" else 1984)
    expected_bytes = (30 if single else 1984) * 2**20
    if incast:
        messages, expected_bytes = 21, 42 * 2**20
    if single_group:
        messages, expected_bytes = 4032, 248 * 2**20
    if (not result["valid"] or result["messages"] != messages
            or summary["delivered_unique_bytes"] != expected_bytes
            or not all(budget[k] for k in ("receiver_delivery_valid", "final_drained", "run_valid"))
            or budget["admission_drops"]):
        raise ValueError("incomplete delivery or invalid simulation")
    if policy in ("smart", "fixed", "smart1", "smart2", "smart3"):
        if trim_count != summary["trimmed_packets"] or any(paused for _, paused in states.values()):
            raise ValueError("final gate state or trim counter mismatch")
    costs = dict(fabric_link_us=reports["pause_summary"]["fabric_pause_link_us"],
                 last_hop_link_us=reports["pause_summary"]["nic_last_hop_pause_link_us"],
                 source_link_us=reports["pause_summary"]["source_nic_pause_link_us"],
                 trimmed_packets=summary["trimmed_packets"], retx_mib=summary["retransmit_bytes"]/2**20,
                 rto=summary["rto_events"], nacks=summary["nack_events"],
                 admission_drops=budget["admission_drops"])
    if incast:
        if set(incast_fct) != set(range(21)):
            raise ValueError("missing incast or victim QP completion")
        slow = [incast_fct[qp] for qp in range(20)]
        victim = incast_fct[20]
        return dict(messages=21, delivered_unique_bytes=expected_bytes, final_drained=True,
                    fct_us_by_qp=incast_fct, incast_mean_fct_us=sum(slow)/20,
                    incast_cct_us=max(slow), victim_fct_us=victim, total_us=max(max(slow), 55 + victim),
                    **costs, **qa)
    if single:
        if set(single_fct) != set(range(10)):
            raise ValueError("missing single-source QP completion")
        return dict(messages=10, fct_us_by_qp=single_fct, mean_fct_us=sum(single_fct.values())/10,
                    total_us=max(single_fct.values()), delivered_unique_bytes=expected_bytes,
                    final_drained=True, **costs, **qa, **initial_rate)
    if single_group:
        from moe64_metrics import expert_metrics
        return dict(messages=messages, delivered_unique_bytes=expected_bytes, final_drained=True,
                    **expert_metrics(starts, ends, sizes), **costs, **qa)
    if len(starts) != 1984 or starts.keys() != ends.keys():
        raise ValueError("incomplete collective pairs")
    jct = [max(t for (s, d), t in ends.items() if s % 2 == group) -
           min(t for (s, d), t in starts.items() if s % 2 == group) for group in (0, 1)]
    victims = sorted(ends[s, d] - t for (s, d), t in starts.items()
                     if s % 2 and s // 8 != 7 and d // 8 == 7)
    if len(victims) != 112:
        raise ValueError("unexpected victim pair count")
    counts = dict(delivered_unique_bytes=summary["delivered_unique_bytes"],
                  final_drained=budget["final_drained"], messages=messages,
                  same_leaf_pairs=sum(s // 8 == d // 8 for s, d in ends))
    if policy in ("smart", "fixed", "smart1", "smart2", "smart3"):
        counts.update(installs_by_divisor=installations, insufficient_budget=insufficient, zero_free=zero_free)
    return dict(**counts, **qa, healthy_us=jct[1], blocked_us=jct[0], total_us=max(jct),
                **costs, victim_pair_p99_us=victims[math.ceil(.99 * len(victims)) - 1],
                healthy_tbps=(expected_bytes // 2) * 8 / (1e6 * jct[1]), total_tbps=expected_bytes * 8 / (1e6 * max(jct)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", choices=("strict8", "single10", "moe64", "incast-victim", "linear-sync8", "linear-sync16", "linear-sync8-2qp"))
    parser.add_argument("policy", type=policy_name, choices=("off", "tail", "smart", "fixed", "smart1", "smart2", "smart3"))
    parser.add_argument("rate", choices=("50", "100", "200"))
    parser.add_argument("seed", choices=("41", "42"))
    parser.add_argument("--cc",choices=("mprdma_cc","nscc","dcqcn"),default="mprdma_cc")
    parser.add_argument("--lb",choices=("ecmp","ops","fixed"))
    options = vars(parser.parse_args())
    if not BINARY.is_file():
        parser.error(f"build the simulator with make -C {HERE}")
    cmd = [BINARY, options["schedule"], options["policy"], options["rate"], options["seed"], options["cc"]]
    if options["lb"] is None:
        primary = options["schedule"] in ("strict8", "single10", "incast-victim", "moe64")
        options["lb"] = "fixed" if options["schedule"] in ("single10", "incast-victim") else "ops" if primary or options["cc"] != "dcqcn" else "ecmp"
    cmd.append(options["lb"])
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as process:
        try:
            metrics = measure(process.stdout, options["schedule"], options["policy"])
        except BaseException:
            process.kill()
            raise
        if process.wait():
            raise SystemExit("simulation failed")
    print(json.dumps({**options, **metrics}, indent=2))


if __name__ == "__main__":
    main()
