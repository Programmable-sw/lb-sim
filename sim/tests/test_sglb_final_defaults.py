#!/usr/bin/env python3

import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "sim/datacenter/htsim_roce"


def run(traffic, output, extra_args):
    command = [
        str(BINARY), "-o", str(output), "-tm", str(traffic),
        "-nodes", "256", "-conns", "0", "-tiers", "2", "-lb", "glb",
        "-queue_type", "composite_ecn_lb", "-host_queue_type", "prio",
        "-end", "1", "-linkspeed", "400000",
        "-paths", "64",
        *extra_args,
    ]
    return subprocess.run(
        command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, check=False)


def require_config(result, k=8, weights="0.5/0/0.5/0/0"):
    if result.returncode != 0:
        raise AssertionError(result.stdout)
    expected = f"Paper GLB effective config: five-factor weights {weights}"
    if expected not in result.stdout:
        raise AssertionError(f"missing factor profile {expected!r}")
    if "selector strict_topk" not in result.stdout:
        raise AssertionError("canonical GLB selector is not strict top-K")
    if f"top-K {k}" not in result.stdout:
        raise AssertionError(f"GLB top-K is not {k}")
    if "local 1us, GCN 15us" not in result.stdout:
        raise AssertionError("GLB refresh cadence does not match the paper")


def main():
    with tempfile.TemporaryDirectory() as temp_dir:
        temp = Path(temp_dir)
        traffic = temp / "empty.cm"
        traffic.write_text("Nodes 256\nConnections 0\n", encoding="utf-8")

        default = run(traffic, temp / "default.dat", [])
        require_config(default)
        required = (
            "Paper GLB effective config: five-factor weights ",
            "selector strict_topk",
            "top-K 8",
            "local 1us, GCN 15us",
            "cc profile dctcp_variant",
            "GLB default receive mode sp for packet granularity",
        )
        for marker in required:
            if marker not in default.stdout:
                raise AssertionError(
                    f"missing canonical GLB marker {marker!r}\n"
                    f"{default.stdout}")

        flowlet = run(
            traffic, temp / "flowlet.dat",
            ["-ar_granularity", "flowlet"])
        if "cc profile dcqcn" not in flowlet.stdout:
            raise AssertionError(flowlet.stdout)
        if "GLB default receive mode gbn for flowlet granularity" not in flowlet.stdout:
            raise AssertionError(flowlet.stdout)

        topk2 = run(
            traffic, temp / "topk2.dat", ["-glb_topk", "2"])
        require_config(topk2, k=2)

        all_factors = run(
            traffic, temp / "all_factors.dat",
            ["-glb_factors", "0.2", "0.2", "0.2", "0.2", "0.2"])
        require_config(all_factors, weights="0.2/0.2/0.2/0.2/0.2")

        for index, removed_mode in enumerate(
                ("nmrc_grade", "nmrc_grade_ranked")):
            removed = run(
                traffic, temp / f"removed_{index}.dat",
                ["-glb_score_mode", removed_mode])
            if removed.returncode == 0:
                raise AssertionError(
                    f"removed GLB mode was accepted: {removed_mode}")


if __name__ == "__main__":
    main()
