"""Run the registered twelve derived-policy points and one active legacy control."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path

from build import BINARY, ORIGINAL, PREVIOUS, RESULTS, STUDY, load_file, sha

CONTROL = dict(work="a2a", seed=73, profile="pulse100", policy="adaptive")


def name(point):
    return "{work}__s{seed}__{profile}__{policy}".format(**point)


def freeze():
    build = json.loads((RESULTS / "BUILD.json").read_text())
    if sha(BINARY) != build["binary_sha256"]:
        raise RuntimeError("executable differs from the isolated build")
    planned = [dict(work=work, seed=seed, profile=profile, policy="derived")
               for profile in ("full100", "pulse100", "healthy") for seed in (73, 101)
               for work in ("a2a", "allgather")]
    record = dict(points=planned, equivalence_control=CONTROL,
                  fault_start_us=50, pulse_duration_us=200, slow_gbps=100, healthy_gbps=400,
                  guard_bytes=196608, poll_us=1, read_us=1,
                  formula_sha256=sha(STUDY / "formula.h"), study_plan_sha256=sha(RESULTS / "PLAN.md"),
                  runner_sha256=sha(Path(__file__)), archive_runner_sha256=sha(ORIGINAL / "run.py"),
                  build_sha256=sha(RESULTS / "BUILD.json"), binary_sha256=build["binary_sha256"])
    path = RESULTS / "plan.json"
    if path.exists() and json.loads(path.read_text()) != record:
        raise RuntimeError("registered plan or executable differs")
    if not path.exists():
        path.write_text(json.dumps(record, indent=2) + "\n")
    return record


def uncompressed_sha(trace):
    value = hashlib.sha256()
    with gzip.open(trace, "rb") as data:
        for block in iter(lambda: data.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def equivalence():
    point = name(CONTROL)
    new = RESULTS / "runs" / point
    old = PREVIOUS / "runs" / point
    verified = json.loads((PREVIOUS / "VERIFICATION.json").read_text())["points"][point]
    old_trace = old / "events.jsonl.gz"
    new_trace = new / "events.jsonl.gz"
    if sha(old_trace) != verified["events_sha256"] or sha(old / "status.json") != verified["status_sha256"]:
        raise RuntimeError("original control trace or run identity changed")
    old_digest = uncompressed_sha(old_trace)
    new_digest = uncompressed_sha(new_trace)
    if new_digest != old_digest:
        raise RuntimeError("legacy control differs from its recorded physical/application event stream")
    info = dict(point=point, byte_identical_decompressed_event_stream=True, event_stream_sha256=new_digest,
                event_lines=verified["event_lines"], original_gzip_sha256=sha(old_trace),
                isolated_gzip_sha256=sha(new_trace), original_status_sha256=sha(old / "status.json"),
                isolated_status_sha256=sha(new / "status.json"))
    (RESULTS / "CONTROL.json").write_text(json.dumps(info, indent=2) + "\n")
    print("Matched complete legacy event stream", point, new_digest, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--phase", choices=("all", "plan", "matrix", "control"), default="all")
    args = parser.parse_args()
    registered = freeze()
    if args.phase == "plan":
        return
    archive_runner = load_file("archived_collective_runner", ORIGINAL / "run.py")
    archive_runner.BINARY, archive_runner.RESULTS = BINARY, RESULTS
    fingerprint = registered["binary_sha256"]

    def execute(point):
        archive_runner.run(point, fingerprint)
        if point == CONTROL:
            equivalence()

    points = ([CONTROL] if args.phase in ("control", "all") else []) + (
        registered["points"] if args.phase in ("matrix", "all") else [])
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(execute, points))


if __name__ == "__main__":
    main()
