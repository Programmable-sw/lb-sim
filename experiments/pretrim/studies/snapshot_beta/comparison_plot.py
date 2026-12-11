"""Publication-style comparisons of validated simulation results."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

POLICY_COLORS = {"off": "#748BA3", "ndp": "#BBAB82", "tail": "#829B89",
                 "fixed": "#998BA6", "smart": "#BE907C", "smart1": "#A7905D",
                 "smart2": "#587891", "smart3": "#976F83"}
TIMES = {
    "single10": [("Mean FCT", "mean_fct_us"), ("Last QP", "total_us")],
    "incast-victim": [("Victim FCT", "victim_fct_us"), ("Blocked\nmean FCT", "incast_mean_fct_us"),
                     ("Blocked\nCCT", "incast_cct_us")],
    "strict8": [("Healthy group", "healthy_us"), ("Slow-NIC group", "blocked_us")],
    "moe64": [("Dispatch", "total_us"), ("Hot expert", "hot_expert_cct_us"),
              ("Regular P50", "healthy_expert_median_cct_us"), ("Regular P95", "healthy_expert_p95_cct_us"),
              ("Regular max", "healthy_expert_max_cct_us")],
}


def render(directory, schedule, rows, cc, label_values=False):
    directory.mkdir(parents=True, exist_ok=True)
    scene = {"moe64": "MoE-A2A", "strict8": "AB-A2A"}.get(schedule, schedule)
    performance = [("Completion time (µs)", TIMES[schedule])]
    if schedule == "strict8":
        performance.append(("Effective throughput (Tbit/s)", [("Healthy group", "healthy_tbps")]))
    network = [
        ("Fabric PAUSE (link-µs)", [("Fabric", "fabric_link_us")]),
        ("Retransmitted payload (MiB)", [("Retransmission", "retx_mib")]),
        ("Count", [("Trimmed", "trimmed_packets"), ("NACK", "nacks"), ("RTO", "rto")]),
    ]
    groups = [("performance", performance), ("network", network)]
    with plt.rc_context({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"],
                         "font.size": 11, "pdf.fonttype": 42}):
        for filename, panels in groups:
            widths = [max(1.8, len(metrics)) for _, metrics in panels]
            fig, axes = plt.subplots(1, len(panels), squeeze=False, figsize=(max(6, 1.45 * sum(widths)), 4),
                                     gridspec_kw={"width_ratios": widths})
            fig.subplots_adjust(left=.11, right=.98, bottom=.18, top=.75, wspace=.55)
            for ax, (ylabel, metrics) in zip(axes[0], panels):
                width = .8 / len(rows)
                for i, row in enumerate(rows):
                    for j, (_, key) in enumerate(metrics):
                        x = j + (i - (len(rows) - 1) / 2) * width
                        value = row[key]
                        if value is None or value == 0:
                            ax.annotate("N/A" if value is None else "0", (x, 0), xytext=(0, 3),
                                        textcoords="offset points", ha="center", fontsize=8)
                        else:
                            ax.bar(x, value, width, color=POLICY_COLORS[row["policy"]], edgecolor="#333333", linewidth=.5)
                            if label_values:
                                label = str(value) if isinstance(value, int) else f"{value:.2f}"
                                ax.annotate(label, (x, value), xytext=(0, 3), textcoords="offset points",
                                            ha="center", va="bottom", fontsize=8, rotation=90 if len(rows) > 2 else 0)
                ax.set_xlim(-.55, len(metrics) - .45)
                ax.set_ylim(bottom=0, top=max(1, ax.get_ylim()[1] * (1.28 if label_values else 1)))
                ax.set_xticks(range(len(metrics)))
                ax.set_xticklabels([label for label, _ in metrics])
                ax.set_ylabel(ylabel)
                ax.tick_params(direction="in", top=True)
            handles = [Patch(facecolor=POLICY_COLORS[r["policy"]], label=r["policy"]) for r in rows]
            fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(.5, .92),
                       ncol=len(handles), frameon=False)
            fig.suptitle(f"{scene}  |  RDMA CC: {cc}  |  {rows[0]['slow_nic_gbps']} Gbit/s", y=.99)
            fig.savefig(directory / (filename + ".pdf"), bbox_inches="tight")
            fig.savefig(directory / (filename + ".png"), bbox_inches="tight", dpi=600)
            plt.close(fig)


def render_sweep(path, schedule, rows, label_values=False):
    panels = [(label.replace("\n", " ") + " (µs)", key) for label, key in TIMES[schedule]]
    panels += [("Fabric PAUSE (link-µs)", "fabric_link_us"), ("Retransmission (MiB)", "retx_mib")]
    if schedule == "strict8":
        panels.append(("Healthy throughput (Tbit/s)", "healthy_tbps"))
    rates = list(dict.fromkeys(row["slow_nic_gbps"] for row in rows))
    policies = list(dict.fromkeys(row["policy"] for row in rows))
    fig, grid = plt.subplots((len(panels) + 1) // 2, 2, squeeze=False,
                             figsize=(11, 1.7 * len(panels) + 1), constrained_layout=True)
    width = .8 / len(policies)
    for ax, (label, key) in zip(grid.flat, panels):
        for row in rows:
            policy = row["policy"]
            x = rates.index(row["slow_nic_gbps"]) + (policies.index(policy) - (len(policies)-1)/2) * width
            value = row[key]
            if value is None:
                ax.text(x, 0, "N/A", rotation=90, ha="center", va="bottom", fontsize=7)
                continue
            ax.bar(x, value, width, color=POLICY_COLORS[policy])
            if label_values:
                ax.annotate(f"{value:.2f}", (x, value), xytext=(0, 2), textcoords="offset points",
                            rotation=90, ha="center", va="bottom", fontsize=7)
        ax.set_xticks(range(len(rates)))
        ax.set_xticklabels(rates)
        ax.set_xlim(-.5, len(rates)-.5)
        ax.set_ylim(0, max(1, ax.get_ylim()[1] * (1.3 if label_values else 1)))
        ax.set_xlabel("Slow NIC consumption (Gbit/s)")
        ax.set_ylabel(label)
    if len(panels) % 2:
        grid.flat[-1].set_visible(False)
    grid.flat[0].legend(handles=[Patch(color=POLICY_COLORS[p], label=p) for p in policies],
                        fontsize=8, ncol=min(3, len(policies)))
    fig.suptitle(rows[0]["scene"] + " · NIC rate sweep")
    fig.savefig(path, dpi=180)
    plt.close(fig)
