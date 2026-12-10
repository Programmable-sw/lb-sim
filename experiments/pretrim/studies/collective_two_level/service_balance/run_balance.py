"""Freeze, compile and run the separate service-balance matrix with the primary backend.o."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import build as primary
import run as primary_runner

OUTPUT = primary.RESULTS / "service_balance"
BUILD = primary.BUILD / "service_balance"
BINARY = BUILD / "simulate"
WORK = "a2a-service-balance"
POLICIES = ("off", "f32", "f16", "adaptive")
SEEDS = (137, 211)
POINTS = [dict(work=WORK, seed=s, profile="full100", policy=p) for s in SEEDS for p in POLICIES]


def freeze(path, value):
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise ValueError(f"frozen study record differs: {path}")
    else:
        path.write_text(json.dumps(value, indent=2) + "\n")


def build():
    BUILD.mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    root = primary.P.parents[1]
    primary_manifest = primary.RESULTS / "BUILD.json"
    inputs = json.loads(primary_manifest.read_text())["inputs"]
    for relative, expected in inputs.items():
        if primary.sha(root / relative) != expected:
            raise ValueError(f"shared build input changed: {relative}")
    primary_object = primary.BUILD / "backend.o"
    source = OUTPUT / "source"
    source.mkdir(exist_ok=True)
    for name in ("driver.cpp", "balanced_workload.h", "test_workload.cpp", "run_balance.py"):
        target = source / name
        if target.exists() and primary.sha(target) != primary.sha(HERE / name):
            raise ValueError(f"archived source differs: {target}")
        if not target.exists():
            shutil.copy2(HERE / name, target)
    # The checks of physical paths, true PAUSE intervals and per-frame trim decisions
    # are shared with the main experiment. Pin its exact auditor with this supplement.
    audit = source / "network_audit.py"
    if not audit.exists():
        shutil.copy2(primary.RESULTS / "verify.py", audit)
    freeze(OUTPUT / "plan.json", dict(points=POINTS, even_peer_bytes=262144, odd_peer_bytes=1048576,
           slot_window=8, start_us=0, fault_start_us=50, nominal_gbps=400, impaired_gbps=100,
           guard_bytes=196608, poll_us=1, read_us=1, plan_sha256=primary.sha(OUTPUT / "PLAN.md")))
    manifest = OUTPUT / "BUILD.json"
    headers = [primary.ADAPTER / "backend.h", primary.ADAPTER / "direct_schedule.h",
               primary.P / "studies/snapshot_beta/pair_keys.h"]
    deps = [*sorted(p for p in source.iterdir() if p.is_file()), *headers, primary_object,
            primary.SIM / "libhtsim.a", primary_manifest, HERE.parent / "run.py", HERE.parent / "build.py",
            OUTPUT / "PLAN.md", OUTPUT / "plan.json"]
    dep_hashes = {str(p.relative_to(root)): primary.sha(p) for p in deps}
    if manifest.exists():
        existing = json.loads(manifest.read_text())
        if existing["inputs"] != dep_hashes or primary.sha(BINARY) != existing["binary_sha256"]:
            raise ValueError("supplemental build drift")
        return existing["binary_sha256"]
    compile_opts = ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", *primary.INCLUDES]
    test_cmd = [*compile_opts, str(HERE / "test_workload.cpp"), "-o", str(BUILD / "test_workload")]
    subprocess.run(test_cmd, check=True)
    subprocess.run([BUILD / "test_workload"], check=True)
    link_cmd = [*compile_opts, str(HERE / "driver.cpp"), str(primary_object), str(primary.SIM / "libhtsim.a"),
                "-o", str(BINARY)]
    subprocess.run(link_cmd, check=True)
    fingerprint = primary.sha(BINARY)
    freeze(manifest, dict(binary_sha256=fingerprint, shared_backend_object_sha256=primary.sha(primary_object),
                         compiler=subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
                         unit_test="passed", test_command=test_cmd, link_command=link_cmd, inputs=dep_hashes))
    return fingerprint


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()
    fingerprint = build()
    primary_runner.RESULTS, primary_runner.BINARY = OUTPUT, BINARY
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(lambda pt: primary_runner.run(pt, fingerprint), POINTS))


if __name__ == "__main__":
    main()
