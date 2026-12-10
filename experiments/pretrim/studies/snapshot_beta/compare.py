"""Run matched RDMA trimming policies; retain validated metrics and single-source traces."""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from replay import BINARY, measure, policy_name
import replay_ndp

POLICIES = ("off", "ndp", "tail", "fixed", "smart")


def run(args, directory):
    directory.mkdir(parents=True, exist_ok=True)
    rows = []
    for policy in args.policies:
        native = policy == "ndp"
        if native:
            cmd = [str(replay_ndp.BINARY), args.scene, str(args.seed), str(args.rate)]
        else:
            cmd = [str(BINARY), args.scene, policy, str(args.rate), str(args.seed), args.cc]
        with tempfile.TemporaryFile(mode="w+t") as log:
            subprocess.run(cmd, stdout=log, check=True)
            log.seek(0)
            metrics = replay_ndp.measure(log, args.scene) if native else measure(log, args.scene, policy)
            if args.scene == "single10" and not native:
                from single10_plot import extract
                log.seek(0)
                extract(log, metrics, directory / (policy + "-samples.csv"))
        if args.scene == "single10":
            metrics["host_goodput_gbps"] = metrics["delivered_unique_bytes"] * 8 / (1000 * metrics["total_us"])
        row = dict(scene=args.scene, cc="ndp" if native else args.cc, policy=policy, seed=args.seed,
                   slow_nic_gbps=args.rate, **metrics)
        (directory / (policy + ".json")).write_text(json.dumps(row, indent=2) + "\n")
        rows.append(row)
    write_summary(directory, rows)
    plotted = [p for p in args.policies if p != "ndp"]
    if args.scene == "single10" and plotted:
        from single10_plot import plot
        plot(directory, args.cc, args.rate, plotted)
    print((directory / "metrics.csv").read_text(), end="")


def write_summary(directory, rows):
    keys = list(dict.fromkeys(k for row in rows for k, v in row.items()
                              if isinstance(v, (bool, int, float, str)) or v is None))
    with (directory / "metrics.csv").open("w", newline="") as output:
        writer = csv.DictWriter(output, keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", choices=["single10", "incast-victim", "strict8", "moe64"])
    parser.add_argument("--cc", choices=["dcqcn", "mprdma_cc", "nscc"], default="dcqcn")
    parser.add_argument("--rate", type=int, choices=[50, 100, 200], default=100)
    parser.add_argument("--seed", type=int, choices=[41, 42], default=41)
    parser.add_argument("--policies", nargs="+", type=policy_name, choices=POLICIES, default=POLICIES)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not BINARY.is_file():
        sys.exit("Build the simulator with make -C experiments/pretrim/studies/snapshot_beta")
    if "ndp" in args.policies and not replay_ndp.BINARY.is_file():
        sys.exit("Build the NDP simulator with make -C experiments/pretrim/studies/snapshot_beta ndp")
    run(args, args.out / args.scene / args.cc / f"seed{args.seed}-{args.rate}G")
