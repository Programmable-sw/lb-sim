#!/usr/bin/env python3
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "sim/datacenter/htsim_roce"


def check(lb, cc, paths=4, nodes=16, extra_marker=None, rx=None,
          extra_args=()):
    with tempfile.TemporaryDirectory() as directory:
        traffic = Path(directory) / "empty.cm"
        traffic.write_text(f"Nodes {nodes}\nConnections 0\n", encoding="utf-8")
        result = subprocess.run(
            [str(BIN), "-tm", str(traffic), "-nodes", str(nodes), "-conns", "0",
             "-tiers", "2", "-paths", str(paths), "-lb", lb, "-end", "1",
             *extra_args],
            cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            raise AssertionError(result.stdout)
        marker = f"cc profile {cc}"
        if marker not in result.stdout:
            raise AssertionError(f"{lb}: expected {marker!r}\n{result.stdout}")
        if extra_marker and extra_marker not in result.stdout:
            raise AssertionError(f"{lb}: expected {extra_marker!r}\n{result.stdout}")
        semantics = "sack" if rx == "sp" else rx
        if rx and f"RoceTransportConfig semantics={semantics}" not in result.stdout:
            raise AssertionError(f"{lb}: expected receive mode {rx!r}\n{result.stdout}")


def reject_cc_alias(alias):
    with tempfile.TemporaryDirectory() as directory:
        traffic = Path(directory) / "empty.cm"
        traffic.write_text("Nodes 16\nConnections 0\n", encoding="utf-8")
        result = subprocess.run(
            [str(BIN), "-tm", str(traffic), "-nodes", "16", "-conns", "0",
             "-tiers", "2", "-paths", "4", "-lb", "ecmp", "-cc", alias,
             "-end", "1"], cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        if result.returncode == 0 or "Unknown cc mode" not in result.stdout:
            raise AssertionError(f"obsolete CC alias accepted: {alias}\n{result.stdout}")


def reject_lb_alias(alias):
    with tempfile.TemporaryDirectory() as directory:
        traffic = Path(directory) / "empty.cm"
        traffic.write_text("Nodes 16\nConnections 0\n", encoding="utf-8")
        result = subprocess.run(
            [str(BIN), "-tm", str(traffic), "-nodes", "16", "-conns", "0",
             "-tiers", "2", "-paths", "4", "-lb", alias, "-end", "1"],
            cwd=ROOT, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        if result.returncode == 0 or "Unknown lb mode" not in result.stdout:
            raise AssertionError(f"obsolete LB alias accepted: {alias}\n{result.stdout}")


def main():
    check("ecmp", "dcqcn", rx="gbn")
    check("conga", "dcqcn", rx="gbn")
    check("mprdma", "dctcp_variant")
    check("reps", "dctcp_variant")
    check("mrc", "nscc", paths=4, nodes=16,
          extra_marker="logical_evs 64, active_evs 64")
    check("mrc-glb", "nscc", paths=4, nodes=16,
          extra_marker="endpoint_lb=mrc fabric_lb=glb", rx="sp")
    check("reps-glb", "dctcp_variant",
          extra_marker="endpoint_lb=reps fabric_lb=glb", rx="sp")
    check("glb", "dctcp_variant", extra_marker="granularity packet", rx="sp")
    check("glb", "dcqcn", extra_marker="granularity flowlet", rx="gbn",
          extra_args=("-ar_granularity", "flowlet"))
    check("ar", "dctcp_variant", extra_marker="granularity packet", rx="sp")
    check("avail", "dctcp_variant")
    check("grade", "dctcp_variant")
    check("netaware", "dctcp_variant")
    check("conweave", "dcqcn")
    check("ops", "dctcp_variant")
    check("rr", "dctcp_variant")
    for alias in ("dctcp", "dctcp-variant", "dcqcn_variant", "dcqcn-variant"):
        reject_cc_alias(alias)
    for alias in ("adaptive-routing", "sglb", "sglb-paper", "sglb-old",
                  "sglb-ecn-filter", "sglb-ecn-clear"):
        reject_lb_alias(alias)


if __name__ == "__main__":
    main()
