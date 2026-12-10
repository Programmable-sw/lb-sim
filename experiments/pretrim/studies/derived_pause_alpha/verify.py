"""Replay every derived DATA admission and verify paired application and physical-link outcomes."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from fractions import Fraction
import gzip
import hashlib
from itertools import zip_longest
import json
from pathlib import Path

from build import BINARY, PREVIOUS, RESULTS, ROOT, STUDY, checked_manifest, load_file, sha
from run import CONTROL, equivalence, name

original = load_file("original_physical_audit", PREVIOUS / "verify.py")
derived = load_file("derived_physical_audit", PREVIOUS / "verify.py")
check = original.check
GRID = [(0, 1)] + [(1, 1 << -i) if i < 0 else (1 << i, 1) for i in range(-7, 4)]
CAPACITY = 18481152


def level_text(level):
    n, d = level
    return str(n) if d == 1 else f"{n}/{d}"


def select_independently(capacity, q, pg, xoff, guard):
    # Check the largest legal additional load with integer inequalities. This
    # independently uses arbitrary precision and exact rational comparisons.
    h = xoff - pg
    usable = max(0, h - guard)
    budget = 16 * usable // 17 if capacity else 0
    cap = q + budget
    if capacity:
        check(budget + (budget + 15) // 16 <= usable < budget + 1 + (budget + 16) // 16,
              "additional load is not maximal")
    certified = Fraction(cap, capacity) if capacity and budget else Fraction(0)
    level = max((candidate for candidate in GRID if Fraction(*candidate) <= certified),
                key=lambda pair: Fraction(*pair))
    return budget, cap, certified, level


class DerivedGates(original.Gates):
    def __init__(self, policy, pauses):
        super().__init__(policy, pauses)
        check(policy == "derived", "incorrect verifier for policy")
        self.by_level = {level: Counter() for level in GRID}
        self.arrivals_by_message = Counter()
        self.predicted_actions = {}

    def publish(self, e, t):
        port, stamp, on = e["port"], original.ps(e["sample_us"]), e["paused"]
        key = (port, stamp)
        check(isinstance(on, bool) and stamp + original.PS_PER_US == t and key not in self.published and
              self.captures.get(key) == (on, self.snapshot(e)), ("mixed or stale PAUSE inputs", e))
        q, pg, free, xoff, capacity = self.snapshot(e)
        guard = e["guard"]
        check(guard == original.GUARD and e["headroom"] == max(0, xoff - pg)
              and e["cumulative_trims"] == self.count["trims"], ("headroom or trim count at read", e))
        budget, cap, certificate, level = select_independently(capacity, q, pg, xoff, guard)
        check((e["additional"], e["queue_cap"], e["cert_den"]) == (budget, cap, capacity)
              and Fraction(e["cert_num"], e["cert_den"]) == certificate, ("continuous certificate", e))
        expected = level if on else (0, 1)
        check((e["num"], e["den"]) == expected, ("visible coefficient", expected, e))
        self.published[key] = (t, on)
        if on:
            check(port not in self.installed, ("duplicate observed PAUSE", e))
            self.installed[port] = level
            self.episodes[port] += 1
            self.by_level[level]["installs"] += 1
            if port == original.TARGET:
                capture = self.target_episodes[-1]
                check(capture["sample_us"] == e["sample_us"], ("NIC56 capture association", e))
                capture.update(visible_us=original.as_us(t), guard_bytes=guard, headroom_bytes=xoff-pg,
                               additional_bytes=budget, queue_cap_bytes=cap, cert_num=e["cert_num"],
                               cert_den=capacity, numerator=level[0], denominator=level[1],
                               sampled_threshold_bytes=free * level[0] // level[1])
        else:
            check(port in self.installed, ("XON without visible PAUSE", e))
            del self.installed[port]
        check(self.episodes[port] == e["episode"], ("PAUSE episode", e))

    def admit(self, e, t, jobs):
        msg, seq, attempt = e["message"], e["psn"], e["attempt"]
        port, dst, q, size, free = (e[k] for k in ("port", "dst", "q", "size", "free"))
        ingress, payload = e["ingress"], e["payload"]
        check(port == original.nic_port(dst) and jobs.spec[msg][1] == dst and 0 <= ingress < 16
              and 64 < size <= 4150 and payload == size - 64 and bool(e["retransmit"]) == bool(attempt)
              and 0 <= free <= CAPACITY and q >= 0, ("full DATA admission", e))
        real, armed = port in self.pauses.active, port in self.installed
        level = self.installed.get(port, (0, 1))
        n, d = level
        k = free * n // d if armed else 0
        trim = armed and q + size > k
        check((bool(e["actual_pause"]), bool(e["gate"]), e["num"], e["den"], e["k"], bool(e["trim"]))
              == (real, armed, n, d, k, trim), ("frame coefficient, limit or disposition", e))
        identity = (seq, attempt)
        check(identity not in self.wire_ids, ("duplicate last-hop admission", e))
        self.wire_ids.add(identity)
        self.arrivals_by_message[msg] += 1
        self.count["checked_frames"] += 1
        self.by_dst[dst]["frames"] += 1
        if armed:
            self.by_level[level]["gated_frames"] += 1
            self.count["active_frames"] += 1
        if attempt:
            self.wire_retries[msg] += 1
            self.wire_retry_bytes[msg] += payload
        if trim:
            self.by_level[level]["trims"] += 1
            self.by_dst[dst]["trims"] += 1
            self.count["trims"] += 1
            self.count["repeat_trims"] += seq in self.trim_psns
            self.trim_psns.add(seq)
            self.predicted_actions[identity] = (t, msg, port, size)
        if port != original.TARGET:
            return
        self.target_service(q)
        timing = self.target_timing[msg]
        label = "retry_arrival" if attempt else "original_arrival"
        timing.setdefault("first_" + label + "_us", original.as_us(t))
        timing["last_" + label + "_us"] = original.as_us(t)
        if trim:
            timing.setdefault("first_trim_us", original.as_us(t))
            timing["last_trim_us"] = original.as_us(t)
        if real:
            counts = self.physical_episodes[len(self.pauses.intervals[port])]
            counts["frames"] += 1
            counts["trims"] += trim
            counts["retries"] += bool(attempt)
        if not attempt:
            self.target_originals.add(seq)
        if trim:
            self.count["target_trims_while_real_paused"] += real
        else:
            self.target_fifo.append((ingress, size))
            self.target_by_pg[ingress] += size
            self.target_depth += size


class DerivedNetwork(original.Network):
    def __init__(self):
        super().__init__()
        self.actual_actions = {}

    def event(self, e, kind, t, jobs, pauses):
        if kind == "derived_trim_applied":
            identity = (e["psn"], e["attempt"])
            check(identity not in self.actual_actions and e["after"] == 64 < e["before"] and e["header"]
                  and e["reason"] == "trim_feedback", ("invalid physical header conversion", e))
            self.actual_actions[identity] = (t, e["message"], e["port"], e["before"])
        else:
            super().event(e, kind, t, jobs, pauses)

    def finish(self, jobs, gates, pauses, seed, profile, work, policy):
        row = super().finish(jobs, gates, pauses, seed, profile, work, policy)
        check(self.actual_actions == gates.predicted_actions and len(self.actual_actions) == row["trims"],
              "header conversions differ from independent predicted packet dispositions")
        check(all(gates.arrivals_by_message[i] == starts for i, (starts, _) in self.source_starts.items())
              and gates.count["checked_frames"] == row["physical_source_frames"],
              "a source-transmitted DATA frame lacks an audited destination admission")
        if profile == "healthy":
            check(not gates.episodes and not self.actual_actions and not row["wire_retry_frames"],
                  "unexpected healthy-point gate or recovery activity")
        return row


def derived_pause_details(row, net, gates, pauses):
    detail = original.pause_details(row, net, gates, pauses)
    # Remove the previous study's two-level-only columns before exporting.
    for column in ("all_f32_installs", "all_f16_installs", "nic56_f32_installs", "nic56_f16_installs",
                   "nic56_wide_eligible", "nic56_wide_pct_installs", "all_f16_gated_frames", "all_f32_gated_frames"):
        del row[column]
    for counter, column in (("installs", "installs_by_alpha"), ("gated_frames", "gated_frames_by_alpha"),
                            ("trims", "trims_by_alpha")):
        detail[column] = {level_text(level): gates.by_level[level][counter] for level in GRID}
    detail["ports_with_installs"] = dict(gates.episodes)
    detail["physical_header_conversions"] = len(net.actual_actions)
    detail["all_arrivals_verified_against_per_message_source_wire_starts"] = True
    detail["physical_checks"] = dict(
        switch_budgets=len(net.budgets), unique_delivered_bytes=net.stats["summary"]["delivered_unique_bytes"],
        mmu_violations=net.stats["budget_status"]["mmu_budget_violations"],
        headroom_violations=net.stats["budget_status"]["headroom_violations"],
        admission_drops=net.stats["budget_status"]["admission_drops"],
        paused_tx_start_violations=net.stats["budget_status"]["paused_tx_start_violations"],
        final_queued_frames=net.stats["budget_status"]["queued_frames_final"],
        final_inflight_frames=net.stats["budget_status"]["inflight_frames_final"],
        outstanding_psns=net.stats["summary"]["outstanding_psns_final"],
        unfilled_trimmed_psns=net.stats["study_receiver_summary"]["unfilled_trimmed_psns"])
    row.update(pause_installs=sum(gates.episodes.values()), ports_with_installs=len(gates.episodes),
               physical_header_conversions=len(net.actual_actions))
    check(sum(detail["trims_by_alpha"].values()) == row["trims"]
          and sum(detail["gated_frames_by_alpha"].values()) == row["checked_gated_frames"]
          and sum(detail["installs_by_alpha"].values()) == row["pause_installs"],
          "per-tier totals differ from the physical actions")
    return detail


# Reuse the complete event reader, coherent-capture checker, DAG/slot replay,
# physical MMU and PAUSE accounting, reliable-QP and OPS route audits.
derived.Gates = DerivedGates
derived.Network = DerivedNetwork
derived.pause_details = derived_pause_details


def verify_one(task):
    suite, label, binary = task
    if suite == "derived":
        row, audit, routes = derived.verify_point(RESULTS / "runs" / label, binary)
    else:
        directory = (PREVIOUS if suite == "archive" else RESULTS) / "runs" / label
        row, audit, routes = original.verify_point(directory, binary)
    return suite, label, row, audit, routes


METRICS = ("healthy_jct_us", "slow_jct_us", "max_jct_us", "mean_jct_us", "host_max_jct_us",
           "callback_max_jct_us", "fabric_pause_link_us", "inbound_leaf7_pause_link_us", "trims",
           "repeated_trims", "wire_retry_frames", "retransmit_payload_bytes", "retransmit_payload_mib",
           "nic56_real_pause_us", "rto_events")


def compare(new, archive, routes, archived_routes):
    pair = {k: new[k] for k in ("workload", "seed", "profile", "jct_endpoint")}
    check(new["paired_input_config_sha256"] == archive["paired_input_config_sha256"]
          and new["demand_sha256"] == archive["demand_sha256"], ("different inputs within pair", pair))
    common = routes.keys() & archived_routes.keys()
    check(common and all(routes[qp] == archived_routes[qp] for qp in common), ("OPS spine counts", pair))
    identical = new["callback_timeline_sha256"] == archive["callback_timeline_sha256"]
    if new["profile"] == "healthy":
        check(identical, ("changed healthy application callback timeline", pair))
    pair.update(candidate=new["policy"], reference=archive["policy"], identical_callback_timeline=identical,
                matched_remote_retry_free_qp_spine_histograms=len(common))
    for metric in METRICS:
        a, b = new[metric], archive[metric]
        delta = round(a-b, 9)
        pair["derived_" + metric] = a
        pair["reference_" + metric] = b
        pair[metric + "_delta"] = delta
        pair[metric + "_change_pct"] = original.rate_pct(delta, b)
    for metric in ("healthy_jct_us", "slow_jct_us", "max_jct_us"):
        delta = pair[metric + "_delta"]
        pair[metric + "_outcome"] = "faster" if delta < 0 else "slower" if delta > 0 else "equal"
    return pair


def matched_stream(path, all_destinations_logged):
    history = hashlib.sha256()
    installed, messages = {}, {}
    callbacks = {b'astra_submit', b'astra_host_complete', b'astra_send_complete', b'study_rank_complete'}
    markers = tuple(b'{"event":"' + event + b'"' for event in callbacks | {b'gate_capture'})
    physical = tuple(b'"kind":"' + kind + b'"' for kind in (
        b'NIC_PFC_RX', b'PFC_RX', b'leaf_pfc_expire', b'upstream_pfc_expire', b'trim_execution_sample'))
    # The frozen original logger records precisely these admissions. It is
    # always read without a filter and acts as an independent coverage check.
    relevant = (b'"dst":56,', b'"gate":1,', b'"actual_pause":1,', b'"retransmit":true,')
    with gzip.open(path, "rb") as trace:
        for line in trace:
            if line.startswith(b'{"event":"curve_admit"'):
                if all_destinations_logged and not any(marker in line for marker in relevant):
                    continue
                event = json.loads(line)
                yield event, installed.get(event["port"]), messages[event["message"]], history.digest()
            elif line.startswith(b'{"event":"pause_alpha_gate"'):
                event = json.loads(line)
                if event["paused"]:
                    installed[event["port"]] = event
                else:
                    installed.pop(event["port"])
            elif line.startswith(markers):
                history.update(line)
                if line.startswith(b'{"event":"astra_submit"'):
                    event = json.loads(line)
                    messages[event["message"]] = (event["src_nic"], event["round"])
            elif line.startswith(b'{"event":"astra_causal"') and any(kind in line for kind in physical):
                history.update(line)
    yield None, None, None, history.digest()


def first_change(candidate, reference):
    fields = ("time_us", "port", "dst", "message", "attempt", "retransmit", "payload",
              "q", "size", "free", "ingress", "psn", "gate", "actual_pause")
    matched = 0
    for new, old in zip_longest(matched_stream(candidate, True), matched_stream(reference, False)):
        check(new and old, "unmatched admission stream before first different action")
        a, gate, source_round, h = new
        b, _, old_source_round, prior_h = old
        check(h == prior_h and source_round == old_source_round,
              "callback, physical PAUSE, capture or observed-gate prefix differs before packet action")
        if a is None or b is None:
            check(a is None and b is None, "unmatched trailing admission")
            return dict(identical_actions=True, identical_admissions_before_divergence=matched,
                        application_pause_and_capture_prefix_sha256=h.hex(), first_packet=None)
        check(all(a[k] == b[k] for k in fields), ("different physical packet before first changed action", a, b))
        if bool(a["trim"]) != bool(b["trim"]):
            pkt = {k:a[k] for k in fields}
            pkt.update(source_nic=source_round[0], workload_round=source_round[1],
                       derived_numerator=a["num"], derived_denominator=a["den"],
                       derived_live_threshold_bytes=a["k"], derived_trim=bool(a["trim"]),
                       previous_numerator=b["num"], previous_denominator=b["den"],
                       previous_live_threshold_bytes=b["k"], previous_trim=bool(b["trim"]),
                       sample={k:gate[k] for k in ("sample_us", "time_us", "episode", "sample_q", "pg",
                                                   "xoff", "sampled_free", "capacity", "guard",
                                                   "additional", "queue_cap", "cert_num", "cert_den")})
            return dict(identical_actions=False, identical_admissions_before_divergence=matched,
                        application_pause_and_capture_prefix_sha256=h.hex(), first_packet=pkt)
        matched += 1
    raise ValueError("missing trace terminator")


def emit(new_rows, new_audits, pairs, completed, hashes, control):
    original.write_csv(RESULTS / "NEW_RESULTS.csv", new_rows)
    original.write_csv(RESULTS / "COMPARISON.csv", pairs)
    levels = []
    for row in new_rows:
        point = dict(work=row["workload"], seed=row["seed"], profile=row["profile"], policy="derived")
        audit = new_audits[name(point)]
        for level in GRID:
            label = level_text(level)
            levels.append(dict(workload=point["work"], seed=point["seed"], profile=point["profile"],
                               alpha=label, alpha_numerator=level[0], alpha_denominator=level[1],
                               installs=audit["installs_by_alpha"][label],
                               gated_data_frames=audit["gated_frames_by_alpha"][label],
                               physically_trimmed_data_frames=audit["trims_by_alpha"][label]))
    original.write_csv(RESULTS / "CLOSED_LOOP_LEVELS.csv", levels)
    manifest = dict(passed=True, new_points=len(new_rows), archived_points_replayed=len(completed),
                    new_legacy_equivalence_controls=1, paired_comparisons=len(pairs),
                    new_original_messages=sum(r["messages"] for r in new_rows),
                    new_unique_payload_bytes=sum(r["offered_payload_bytes"] for r in new_rows),
                    new_all_checked_data_admissions=sum(r["checked_frame_decisions"] for r in new_rows),
                    new_with_observed_gate=sum(r["checked_gated_frames"] for r in new_rows),
                    new_physical_header_conversions=sum(r["trims"] for r in new_rows),
                    new_actual_wire_retransmissions=sum(r["wire_retry_frames"] for r in new_rows),
                    new_actual_wire_retransmission_bytes=sum(r["retransmit_payload_bytes"] for r in new_rows),
                    healthy_zero_action_points=sum(r["profile"] == "healthy" for r in new_rows),
                    checksums=hashes, equivalence=control, archive_sources=completed, points=new_audits,
                    units=dict(us="microseconds from collective launch at zero",
                               fabric_pause_link_us="sum of physical switch-to-switch directed-link PAUSE intervals",
                               trims="full DATA payloads physically converted to headers",
                               wire_retry_frames="actual source-serializer retransmissions",
                               delta="derived minus reference", paired_percent="100*delta/reference; blank at zero"))
    manifest["result_files_sha256"] = {p:sha(RESULTS / p) for p in (
        "NEW_RESULTS.csv", "COMPARISON.csv", "CLOSED_LOOP_LEVELS.csv")}
    target = RESULTS / "VERIFY.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    temporary.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    registered = json.loads((RESULTS / "plan.json").read_text())
    build = json.loads((RESULTS / "BUILD.json").read_text())
    check(all(sha(ROOT / path) == value for path, value in build["inputs"].items())
          and sha(BINARY) == build["binary_sha256"] == registered["binary_sha256"]
          and sha(STUDY / "formula.h") == registered["formula_sha256"]
          and sha(STUDY / "run.py") == registered["runner_sha256"]
          and sha(RESULTS / "BUILD.json") == registered["build_sha256"]
          and sha(RESULTS / "PLAN.md") == registered["study_plan_sha256"], "frozen inputs changed")
    new_names = [name(p) for p in registered["points"]]
    expected = {f"{w}__s{s}__{p}__derived" for w in ("a2a", "allgather") for s in (73, 101)
                for p in ("full100", "pulse100", "healthy")}
    check(len(new_names) == len(expected) and set(new_names) == expected and registered["equivalence_control"] == CONTROL,
          "unexpected experiment matrix")
    prior = checked_manifest()
    check(prior["binary_sha256"] == build["previous_binary_sha256"]
          and sha(PREVIOUS / "VERIFICATION.json") == build["previous_verification_sha256"],
          "archived evidence differs from the baseline used for this build")
    equivalence()
    control = json.loads((RESULTS / "CONTROL.json").read_text())
    old_names = list(original.point_names())
    with (PREVIOUS / "RESULTS.csv").open() as data:
        archived_csv = {name(dict(work=r["workload"], seed=int(r["seed"]), profile=r["profile"], policy=r["policy"])): r
                        for r in csv.DictReader(data)}
    tasks = ([("derived", point, build["binary_sha256"]) for point in new_names]
             + [("control", name(CONTROL), build["binary_sha256"])]
             + [("archive", point, prior["binary_sha256"]) for point in old_names])
    new_rows, new_audits, new_routes, previous, previous_routes, evidence = [], {}, {}, {}, {}, {}
    with ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for suite, label, row, audit, routes in pool.map(verify_one, tasks):
            print("Replayed", suite, label, flush=True)
            if suite == "derived":
                new_rows.append(row)
                new_audits[label] = audit
                new_routes[label] = routes
            elif suite == "archive":
                check(row.keys() == archived_csv[label].keys()
                      and all(("" if v is None else str(v)) == archived_csv[label][k] for k, v in row.items())
                      and audit == prior["points"][label], ("archived replay changed", label))
                previous[label], previous_routes[label] = row, routes
                evidence[label] = {k:audit[k] for k in ("events_sha256", "status_sha256", "event_lines", "drained")}
            else:
                check(sha(RESULTS / "runs" / label / "events.jsonl.gz") == audit["events_sha256"]
                      and control["event_lines"] == audit["event_lines"], "equivalence control replay changed")
                control.update(physical_replay_passed=True, physical_frames=row["physical_source_frames"],
                               physical_retransmissions=row["wire_retry_frames"], verified_trims=row["trims"],
                               fabric_pause_link_us=row["fabric_pause_link_us"])
    pairs = []
    for new in new_rows:
        p = dict(work=new["workload"], seed=new["seed"], profile=new["profile"], policy="derived")
        references = ("off", "adaptive") if new["profile"] == "healthy" else ("off", "f32", "f16", "adaptive")
        adaptive_name = name(dict(p, policy="adaptive"))
        prefix = first_change(RESULTS / "runs" / name(p) / "events.jsonl.gz",
                              PREVIOUS / "runs" / adaptive_name / "events.jsonl.gz")
        if prefix["identical_actions"]:
            check(prefix["identical_admissions_before_divergence"] == previous[adaptive_name]["checked_frame_decisions"],
                  "missing admission in complete adaptive prefix")
        new_audits[name(p)]["matched_history_vs_previous_adaptive"] = prefix
        for reference in references:
            old_label = name(dict(p, policy=reference))
            pairs.append(compare(new, previous[old_label], new_routes[name(p)], previous_routes[old_label]))
    check((len(new_rows), len(pairs), len(evidence)) == (12, 40, 40), "incomplete output matrix")
    hashes = dict(binary=build["binary_sha256"], formula=registered["formula_sha256"], verifier=sha(Path(__file__)),
                  plan=sha(RESULTS / "plan.json"), plan_text=registered["study_plan_sha256"], build=sha(RESULTS / "BUILD.json"),
                  archive_build=sha(PREVIOUS / "BUILD.json"), archive_verification=sha(PREVIOUS / "VERIFICATION.json"),
                  archive_verifier=sha(PREVIOUS / "verify.py"), archive_results=sha(PREVIOUS / "RESULTS.csv"))
    emit(new_rows, new_audits, pairs, evidence, hashes, control)
    print("Verified 12 derived runs, 40 archived runs, one active control and 40 paired comparisons.", flush=True)


if __name__ == "__main__":
    main()
