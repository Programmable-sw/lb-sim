"""Run matched policies and export validated results as figures."""
import argparse
import csv
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from comparison_plot import render, render_sweep
from replay import BINARY, measure, policy_name
import replay_ndp

SEED = 41
POLICIES = ("off", "ndp", "tail", "fixed", "smart", "smart1", "smart2", "smart3")


SCENARIOS = {"single10": "single10", "incast-victim": "incast-victim",
             "AB-A2A": "strict8", "MoE-A2A": "moe64"}


def run_single_rate(args, directory):
    schedule = SCENARIOS.get(args.scene, args.scene)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        workspace = Path(temporary)
        rows = collect_metrics(args, schedule, workspace)
        write_metrics(workspace / "metrics.csv", rows)
        plotted = [p for p in args.policies if p != "ndp"]
        if args.scene == "single10" and plotted:
            from single10_plot import plot
            plot(workspace, args.cc, args.rate, plotted)
        if args.scene != "single10" or "ndp" in args.policies:
            render(workspace, schedule, rows, args.cc, label_values=args.label_values)
        suffix = f"{args.cc}_{args.rate}G"
        if set(args.policies) != set(POLICIES):
            suffix += "_" + "-".join(args.policies)
        for figure in workspace.iterdir():
            if figure.suffix in (".png", ".pdf") or figure.name == "metrics.csv":
                shutil.copyfile(figure, directory / f"{figure.stem}_{suffix}{figure.suffix}")
    return rows


def collect_metrics(args, schedule, samples=None):
    rows = []
    for policy in args.policies:
        native = policy == "ndp"
        if native:
            cmd = [str(replay_ndp.BINARY), schedule, str(SEED), str(args.rate)]
        else:
            cmd = [str(BINARY), schedule, policy, str(args.rate), str(SEED), args.cc]
        with tempfile.TemporaryFile(mode="w+t") as log:
            subprocess.run(cmd, stdout=log, check=True)
            log.seek(0)
            metrics = replay_ndp.measure(log, schedule) if native else measure(log, schedule, policy)
            if args.scene == "single10" and samples is not None and not native:
                from single10_plot import extract
                log.seek(0)
                extract(log, metrics, samples / (policy + "-samples.csv"))
        if args.scene == "single10":
            metrics["host_goodput_gbps"] = metrics["delivered_unique_bytes"] * 8 / (1000 * metrics["total_us"])
        row = dict(scene=args.scene, cc="ndp" if native else args.cc, policy=policy, seed=SEED,
                   slow_nic_gbps=args.rate, **metrics)
        rows.append(row)
    return rows


def write_metrics(path, rows):
    records = []
    for row in rows:
        record = {key: value for key, value in row.items() if not isinstance(value, (dict, list))}
        for qp, fct in row.get("fct_us_by_qp", {}).items():
            record[f"qp_{qp}_fct_us"] = fct
        records.append(record)
    columns = list(dict.fromkeys(key for record in records for key in record))
    with path.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        writer.writerows(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", choices=[*SCENARIOS, "strict8", "moe64"])
    parser.add_argument("--cc", choices=["dcqcn", "mprdma_cc", "nscc"], default="dcqcn")
    parser.add_argument("--rate", type=int, nargs="+", choices=[50, 100, 200], default=[100])
    parser.add_argument("--policies", nargs="+", type=policy_name, choices=POLICIES, default=("off",))
    parser.add_argument("--label-values", action="store_true", help="label the bars with their values")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "results" / "local")
    args = parser.parse_args()
    if not BINARY.is_file():
        sys.exit("Build the simulator with make -C experiments/pretrim/studies/snapshot_beta")
    if "ndp" in args.policies and not replay_ndp.BINARY.is_file():
        sys.exit("Build the NDP simulator with make -C experiments/pretrim/studies/snapshot_beta ndp")
    args.scene = {"strict8": "AB-A2A", "moe64": "MoE-A2A"}.get(args.scene, args.scene)
    rates = list(dict.fromkeys(args.rate))
    directory = args.out / args.scene
    if len(rates) == 1:
        args.rate = rates[0]
        run_single_rate(args, directory)
    else:
        directory.mkdir(parents=True, exist_ok=True)
        rows = []
        for rate in rates:
            point = argparse.Namespace(**vars(args))
            point.rate = rate
            rows.extend(collect_metrics(point, SCENARIOS[args.scene]))
        rate_label = "-".join(map(str, rates))
        prefix = directory / f"rate_sweep_{args.cc}_{rate_label}G_{'-'.join(args.policies)}"
        render_sweep(prefix.with_suffix(".png"), SCENARIOS[args.scene], rows, args.label_values)
        write_metrics(prefix.with_suffix(".csv"), rows)
    print(f"Figures: {directory.resolve()}")
