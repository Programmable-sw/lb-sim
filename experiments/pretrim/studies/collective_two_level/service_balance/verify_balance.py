"""Audit the two service-scaled A2As against their frozen demand and physical network records."""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import re
import shutil

from run_balance import BINARY, HERE, OUTPUT, POINTS, SEEDS, WORK, primary

spec = importlib.util.spec_from_file_location("network_audit", OUTPUT / "source/network_audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
check = audit.check
MIB = 1 << 20


def ops_keys():
    table = (primary.P / "studies/snapshot_beta/pair_keys.h").read_text()
    rows = [tuple(map(int, m.split(","))) for m in re.findall(r"^\s*\{(-?\d+[\d,\s-]*)\},?\s*$", table, re.M)]
    check(len(rows) == 64 and all(len(row) == 32 for row in rows), "unrecognized OPS pair table")
    return rows


class ServiceJobs(audit.Jobs):
    def __init__(self, keys):
        super().__init__(WORK)
        self.keys = keys

    def event(self, e, kind, t):
        check(kind != "study_rank_complete", "unexpected gather rank release in all-to-all")
        i, src, dst, size = (e[k] for k in ("message", "src_nic", "dst_nic", "bytes"))
        group = e["group"]
        check(0 <= src < 64 and 0 <= dst < 64 and src != dst and src % 2 == dst % 2 == group
              and e["round"] == -1 and size == (MIB if group else MIB // 4)
              and e["ops_key"] == self.keys[src][dst // 2], ("unexpected balanced transfer", e))
        if kind != "astra_submit":
            super().event(e, kind, t)
            return
        check(i not in self.spec and (src, dst) not in self.by_pair, ("duplicate submission", e))
        self.spec[i] = (src, dst, group, -1, size, None)
        self.by_pair[src, dst] = i
        self.begin[i] = t
        self.launch_order[src].append(i)

    def finish(self, direct):
        group_bytes = [sum(s[4] for s in self.spec.values() if s[2] == group) for group in (0, 1)]
        check(group_bytes == [248 * MIB, 992 * MIB], ("group byte totals", group_bytes))
        check(direct["valid"] and direct["messages"] == direct["acked"] == direct["received"] == len(self.spec) == 1984
              and direct["payload_bytes"] == sum(group_bytes) and self.spec.keys() == self.ack.keys() == self.host.keys(),
              ("missing host delivery or source ACK", direct))
        for nic in range(64):
            ids = self.launch_order[nic]
            size = MIB if nic % 2 else MIB // 4
            check(sum(self.spec[i][4] for i in ids) == sum(s[4] for s in self.spec.values() if s[1] == nic)
                  == 31 * size, ("per-rank directional bytes", nic))
            peers = [((nic // 2 + offset) % 32) * 2 + nic % 2 for offset in range(1, 32)]
            check([self.spec[i][1] for i in ids] == peers, ("cyclic all-to-all schedule", nic))
            releases = [0] * 8 + sorted(self.ack[i] for i in ids)[:23]
            check([self.begin[i] for i in ids] == [r + 10000 for r in releases], ("Strict8 ACK-driven slots", nic))
        row = dict(messages=1984, offered_payload_bytes=sum(group_bytes), slow_payload_bytes=group_bytes[0],
                   healthy_payload_bytes=group_bytes[1], local_readiness_checks=64 * 23, jct_endpoint="host_delivery",
                   demand_sha256=audit.digest(sorted(self.spec.values())),
                   callback_timeline_sha256=audit.digest(sorted((self.spec[i], self.begin[i], self.ack[i], self.host[i])
                                                               for i in self.spec)))
        host = [max(self.host[i] for i, s in self.spec.items() if s[2] == g) for g in (0, 1)]
        both = [max(max(self.host[i], self.ack[i]) for i, s in self.spec.items() if s[2] == g) for g in (0, 1)]
        for prefix, times in (("", host), ("host_", host), ("callback_", both)):
            for label, time in (("slow", times[0]), ("healthy", times[1]), ("max", max(times))):
                row[prefix + label + "_jct_us"] = audit.as_us(time)
            row[prefix + "mean_jct_us"] = audit.as_us(sum(times)) / 2
        target = max(self.host[i] for i, s in self.spec.items() if s[1] == 56)
        row.update(nic56_last_host_delivery_us=audit.as_us(target), slow_jct_after_nic56_last_host_us=audit.as_us(host[0]-target))
        self.critical = {label: [dict(src=s[0], dst=s[1], message=i, bytes=s[4], submit_us=audit.as_us(self.begin[i]),
                                      host_us=audit.as_us(self.host[i]), source_ack_us=audit.as_us(self.ack[i]))
                                 for i, s in self.spec.items() if s[2] == g and self.host[i] == host[g]]
                         for g, label in ((0, "slow"), (1, "healthy"))}
        return row


def verify_point(directory, point, binary_hash, keys):
    trace = directory / "events.jsonl.gz"
    status = json.loads((directory / "status.json").read_text())
    check(all(status[k] == v for k, v in point.items()) and status["workload"] == WORK and status["exit_code"] == 0
          and status["binary_sha256"] == binary_hash and status["events_sha256"] == audit.sha_file(trace), status)
    cmd = [str(BINARY), WORK, point["policy"], str(point["seed"]), "full100"]
    check(status["command"] == cmd, ("incorrect recorded command", status))
    jobs, network = ServiceJobs(keys), audit.Network()
    pauses = audit.Pauses()
    gates = audit.Gates(point["policy"], pauses)
    with gzip.open(trace, "rb") as stream:
        for line in stream:
            if not line.startswith(b"{"):
                continue
            e = json.loads(line)
            kind, t = e.get("kind", e["event"]), audit.ps(e.get("time_us", 0))
            if kind in ("astra_submit", "astra_send_complete", "astra_host_complete", "study_rank_complete"):
                jobs.event(e, kind, t)
            elif kind in ("PFC_RX", "NIC_PFC_RX", "leaf_pfc_expire", "upstream_pfc_expire"):
                pauses.observe(e, t)
            elif kind == "gate_capture":
                gates.capture(e, t)
            elif kind == "pause_alpha_gate":
                gates.publish(e, t)
            elif kind == "trim_execution_sample":
                gates.apply(e, t)
            elif kind == "curve_admit":
                gates.admit(e, t, jobs)
            else:
                network.event(e, kind, t, jobs, pauses)
    config = network.stats["study_config"]
    check((config["even_peer_bytes"], config["odd_peer_bytes"], config["fault_duration_us"]) == (262144, MIB, 19949), config)
    row = dict(workload=WORK, seed=point["seed"], profile="full100", policy=point["policy"])
    row.update(network.finish(jobs, gates, pauses, point["seed"], "full100", WORK, point["policy"]))
    details = audit.pause_details(row, network, gates, pauses)
    details.update(critical_messages=jobs.critical, exit_code=0, events_sha256=status["events_sha256"],
                   status_sha256=audit.sha_file(directory / "status.json"), drained=row["drained"])
    return row, details, network.clean_routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--point", help="verify one completed directory without writing matrix results")
    args = parser.parse_args()
    manifest = json.loads((OUTPUT / "BUILD.json").read_text())
    for path, expected in manifest["inputs"].items():
        check(audit.sha_file(primary.P.parents[1] / path) == expected, ("changed frozen input", path))
    check(audit.sha_file(BINARY) == manifest["binary_sha256"], "supplement executable changed")
    plan = json.loads((OUTPUT / "plan.json").read_text())
    check(plan["points"] == POINTS and plan["even_peer_bytes"] == 262144 and plan["odd_peer_bytes"] == MIB, plan)
    rows, points, routes = [], {}, {}
    for point in POINTS:
        name = "{work}__s{seed}__{profile}__{policy}".format(**point)
        if args.point and args.point != name:
            continue
        row, details, paths = verify_point(OUTPUT / "runs" / name, point, manifest["binary_sha256"], ops_keys())
        rows.append(row)
        points[name] = details
        routes[WORK, point["seed"], "full100", point["policy"]] = paths
        print(name, "verified", round(row["max_jct_us"], 3), flush=True)
    if args.point:
        check(len(rows) == 1, "unregistered point")
        return
    paired = audit.pairs(rows, routes)
    check(len(rows) == 8 and len(paired) == 12, "incomplete supplemental matrix")
    first, second = [routes[WORK, s, "full100", "off"] for s in SEEDS]
    common = set(first) & set(second)
    different = sum(first[p] != second[p] for p in common)
    check(different > 0, "OPS routes do not reflect the distinct seeds")
    audit.write_csv(OUTPUT / "RESULTS.csv", rows)
    audit.write_csv(OUTPUT / "PAIRED.csv", paired)
    shutil.copy2(Path(__file__), OUTPUT / "verify_balance.py")
    result = dict(passed=True, runs=len(rows), paired_comparisons=len(paired),
                  messages=sum(r["messages"] for r in rows), payload_bytes=sum(r["offered_payload_bytes"] for r in rows),
                  original_spine_histograms_changed_across_seeds=different, common_qps_across_seeds=len(common),
                  source_sha256=audit.sha_file(Path(__file__)), build_sha256=audit.sha_file(OUTPUT / "BUILD.json"),
                  results_sha256=audit.sha_file(OUTPUT / "RESULTS.csv"), pairs_sha256=audit.sha_file(OUTPUT / "PAIRED.csv"),
                  points=points)
    temporary = OUTPUT / "VERIFIED.json.tmp"
    temporary.write_text(json.dumps(result, indent=2) + "\n")
    temporary.replace(OUTPUT / "VERIFIED.json")


if __name__ == "__main__":
    main()
