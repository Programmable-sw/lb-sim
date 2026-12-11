"""Export the actual fixed-path single-source trace, aligned at two-microsecond boundaries."""
import csv
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from comparison_plot import POLICY_COLORS


def extract(lines, metrics, output):
    sender, queue = {}, {}
    for line in lines:
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event["event"] in ("fixed_sender_sample", "astra_queue_sample"):
            time = event["time_us"]
            if time % 2 == 0 and time <= metrics["total_us"] + 2:
                target = sender if event["event"] == "fixed_sender_sample" else queue
                target[time] = event
    if not sender or sender.keys() != queue.keys():
        raise ValueError("incomplete single-source samples")
    previous_tx = previous_host = previous_trims = 0
    with output.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time_us", "source_gbps", "rate_sum_gbps", "cwnd_KiB", "pg_KiB",
                         "xoff_KiB", "egress_KiB", "egress_shared_KiB", "threshold_KiB", "trims_per_2us", "host_gbps"])
        for time in sorted(sender):
            s, q = sender[time], queue[time]
            if any(p["ingress"] != 8 and p["bytes"] for p in q["pgs"]):
                raise ValueError("sampled payload traversed an unexpected Leaf7 ingress")
            threshold = s["active_threshold_bytes"] if s.get("threshold_active",s["divisor"]) else None
            shared = s.get("egress_shared_bytes")
            tx, host, trims = s["wire_bytes"], q["host_payload_bytes"], s["trims"]
            writer.writerow([time, (tx - previous_tx) * .004, s["rate_gbps"], s["cwnd_bytes"] / 1024,
                             max((p["bytes"] for p in q["pgs"]), default=0) / 1024,
                             q["xoff_bytes"] / 1024, q["egress_bytes"] / 1024, float("nan") if shared is None else shared / 1024,
                             float("nan") if threshold is None else threshold / 1024,
                             trims - previous_trims, (host - previous_host) * .004])
            previous_tx, previous_host, previous_trims = tx, host, trims
    if previous_trims != metrics["trimmed_packets"]:
        raise ValueError("sampled trim counts disagree with run total")


def plot(directory, cc, rate, policies):
    fig, axes = plt.subplots(6, 1, figsize=(11, 10), sharex=True, constrained_layout=True)
    keys = ["source_gbps", "rate_sum_gbps" if cc == "dcqcn" else "cwnd_KiB",
            "pg_KiB", "egress_KiB", "trims_per_2us", "host_gbps"]
    for policy in policies:
        with (directory / (policy + "-samples.csv")).open() as f:
            samples = list(csv.DictReader(f))
        def column(key):
            return [float(row[key]) for row in samples]
        t = column("time_us")
        for ax, key in zip(axes, keys):
            ax.plot(t, column(key), color=POLICY_COLORS[policy], lw=1, label=policy)
        axes[2].plot(t, column("xoff_KiB"), "--", lw=.8, color=POLICY_COLORS[policy], label=f"{policy} XOFF")
        if policy == "tail":
            axes[3].plot(t, column("egress_shared_KiB"), "--", lw=.8, color=POLICY_COLORS[policy], label="tail shared")
            axes[3].set_yscale("symlog", linthresh=64)
        if policy != "off":
            axes[3].plot(t, column("threshold_KiB"), ".", ms=2, color=POLICY_COLORS[policy], label=f"{policy} threshold")
    labels = ["Source wire TX (Gbit/s)", "Sum of rates (Gbit/s)" if cc == "dcqcn" else "Sum of cwnd (KiB)",
              "Ingress PG (KiB)", "Egress (KiB)", "Trims / 2 us", "Host payload (Gbit/s)"]
    for ax, label in zip(axes, labels):
        ax.set_ylabel(label)
        ax.axvline(50, color="grey", lw=.8, ls=":")
        ax.set(xlim=(0, None), ylim=(0, None))
        ax.grid(alpha=.2)
    for ax in (axes[0], axes[2], axes[3]):
        ax.legend(ncol=3, fontsize=7)
    axes[-1].set_xlabel("Time since QP start (us)")
    fig.suptitle(f"Single source, 10 QPs | {cc} | NIC56 host falls to {rate} Gbit/s at 50 us")
    fig.savefig(directory / "single10.png", dpi=160)
    plt.close(fig)
