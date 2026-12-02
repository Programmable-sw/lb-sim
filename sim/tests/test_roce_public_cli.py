#!/usr/bin/env python3
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "sim/datacenter/htsim_roce"


def run(traffic, *args, nodes=16, paths=4):
    return subprocess.run(
        [str(BINARY), "-tm", str(traffic), "-nodes", str(nodes), "-conns", "0",
         "-tiers", "2", "-paths", str(paths), "-end", "1", *args],
        cwd=ROOT, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, check=False,
    )


def require_ok(result, marker):
    if result.returncode:
        raise AssertionError(result.stdout)
    if marker not in result.stdout:
        raise AssertionError(f"missing {marker!r}\n{result.stdout}")


def require_rejected(result, marker):
    if result.returncode == 0:
        raise AssertionError(f"obsolete value accepted\n{result.stdout}")
    if marker not in result.stdout:
        raise AssertionError(f"missing rejection {marker!r}\n{result.stdout}")


def main():
    with tempfile.TemporaryDirectory() as directory:
        traffic = Path(directory) / "empty.cm"
        traffic.write_text("Nodes 16\nConnections 0\n", encoding="utf-8")

        public_lbs = (
            "ecmp", "ecmp_rr", "rr", "ops", "conga", "mprdma", "reps",
            "mrc", "drill", "ar", "glb", "conweave", "avail", "grade",
            "netaware", "ndp", "mrc-glb", "reps-glb",
        )
        for lb in public_lbs:
            require_ok(run(traffic, "-lb", lb), f"lb mode {lb}")
        require_ok(run(traffic, "-lb", "glb"), "top-K 4")
        require_ok(run(traffic, "-lb", "glb", "-glb_topk", "2"), "top-K 2")
        traffic_256 = Path(directory) / "empty_256.cm"
        traffic_256.write_text("Nodes 256\nConnections 0\n", encoding="utf-8")
        for lb in ("n-mrc", "n-mrc-fixed0.5", "n-mrc-delta"):
            require_ok(run(traffic_256, "-lb", lb, nodes=256, paths=64),
                       f"lb mode {lb}")
        for old in ("adaptive-routing", "sglb"):
            require_rejected(run(traffic, "-lb", old), "Unknown lb mode")

        require_ok(
            run(traffic, "-lb", "mrc", "-cc", "nscc",
                "-roce_rx_mode", "sp"),
            "NSCC effective config",
        )

        require_ok(
            run(traffic, "-lb", "ops", "-roce_rx_mode", "sp"),
            "SP policy bounded-64",
        )
        require_ok(
            run(traffic, "-lb", "ops", "-roce_rx_mode", "tracked-64"),
            "RoCE receive mode tracked-64",
        )
        require_ok(
            run(traffic, "-lb", "ecmp", "-roce_rx_mode", "gbn"),
            "RoCE receive mode gbn",
        )
        for old in ("default", "sack", "selective"):
            require_rejected(
                run(traffic, "-lb", "ops", "-roce_rx_mode", old),
                "Unknown RoCE receive mode",
            )

        queues = (
            "random", "composite", "composite_ecn", "composite_ecn_lb",
            "lossless", "lossless_input", "lossless_input_ecn",
            "shared_buffer_ecn",
        )
        for queue in queues:
            require_ok(
                run(traffic, "-lb", "ecmp", "-queue_type", queue),
                "queue_type ",
            )
        for pfc in ("on", "off"):
            require_ok(
                run(traffic, "-lb", "ecmp", "-queue_type",
                    "shared_buffer_ecn", "-pfc", pfc),
                f"PFC {'enabled' if pfc == 'on' else 'disabled'}",
            )
            for rx in ("gbn", "sp", "tracked-64"):
                args = ("-lb", "ecmp", "-queue_type", "shared_buffer_ecn",
                        "-pfc", pfc, "-roce_rx_mode", rx)
                require_ok(run(traffic, *args),
                           f"RoCE RTO config pfc={pfc} rto_us="
                           f"{200 if pfc == 'on' else 70} source=default")
                require_ok(run(traffic, *args, "-roce_rto_us", "175"),
                           f"RoCE RTO config pfc={pfc} rto_us=175 source=explicit")

        for lb, cc in (("ecmp", "dcqcn"), ("conga", "dcqcn"),
                       ("mprdma", "dctcp_variant"), ("reps", "dctcp_variant"),
                       ("mrc", "nscc"), ("glb", "dctcp_variant")):
            result = run(traffic, "-lb", lb, "-cc", cc,
                         "-queue_type", "shared_buffer_ecn", "-roce_rx_mode", "sp")
            for marker in ("350000 bytes, estimated RTT 7us",
                           "flight cap 1BDP = 86 packets",
                           "REPS post-freeze exploration 84 packets",
                           "headroom_per_port_bytes=58288",
                           "total_bytes=20971520"):
                require_ok(result, marker)


if __name__ == "__main__":
    main()
