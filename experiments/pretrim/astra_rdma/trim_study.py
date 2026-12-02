"""Replay a margin study with the current adapter and the frozen Direct8 workload."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import time

from analyze_groups_pfc import analyze as analyze_pfc, write_csv
from run_validation import analyze, save, sha


INPUT = Path(__file__).resolve().parents[1] / 'results/astra-rdma-adapter-20261128/a2a64-1MiB'


def run_case(out, binary, policy, margin_kib, extra_args):
    d = out / policy
    d.mkdir()
    shutil.copytree(INPUT / 'workload', d / 'workload')
    for name in ('system.json', 'memory.json'):
        shutil.copy2(INPUT / name, d / name)
    shutil.copy2(binary, d / 'AstraSim_RDMA_HTSim')
    inputs = {p.name: sha(p) for p in (d / 'workload').iterdir()}
    expected = json.loads((INPUT / 'TASK.json').read_text())['trace_sha256']
    if inputs != expected:
        raise ValueError(f'Workload hash mismatch in {d}')
    argv = [str(d / 'AstraSim_RDMA_HTSim'), '--ranks', '64', '--workload', str(d / 'workload/a2a'),
            '--system', str(d / 'system.json'), '--memory', str(d / 'memory.json'), '--lb', 'ops',
            '--observe-nic', '56', '--observe-until-us', '3000', '--fault-nic', '56',
            '--consume-gbps', '200', '--fault-start-us', '50', '--fault-duration-us', '1000',
            '--trim-policy', policy, '--trim-execution-model', 'ideal',
            '--trim-ingress-margin-kib', str(margin_kib), *extra_args]
    save(d / 'TASK.json', dict(argv=argv, binary_sha256=sha(d / 'AstraSim_RDMA_HTSim'),
                               inputs_sha256={'workload/'+name: digest for name,digest in inputs.items()},
                               source_workload=str(INPUT)))
    start = time.monotonic()
    with (d / 'stdout.log').open('w') as out_log, (d / 'stderr.log').open('w') as err_log:
        proc = subprocess.run(['/usr/bin/time', '-o', str(d / 'RESOURCE.txt'), '-f',
                               'wall_s=%e\nuser_s=%U\nmax_rss_kib=%M', *argv],
                              cwd=d, stdout=out_log, stderr=err_log)
    save(d / 'PROCESS.json', dict(exit_code=proc.returncode, wall_s=time.monotonic()-start))
    proc.check_returncode()
    save(d / 'RESULT.json', analyze(d, 64, 1048576, 1, expected_messages=4032))
    row = analyze_pfc(d)
    row.update(policy=policy, margin_kib=margin_kib, binary_sha256=sha(d / 'AstraSim_RDMA_HTSim'))
    checks = json.loads((d / 'CHECKS.json').read_text())
    row['repeat_trim'] = checks['summary']['duplicate_trims']
    with (d / 'MESSAGES.csv').open() as messages:
        early = [float(r['host_complete_us'])-float(r['time_us']) for r in csv.DictReader(messages)
                 if r['dst_nic']=='56' and 48<=int(r['src_nic'])<=55]
    row['early8_fct_us'] = sum(early)/len(early)
    thresholds = []
    first_trim = None
    with (d / 'stdout.log').open() as handle:
        for line in handle:
            if not line.startswith('{'):
                continue
            event = json.loads(line)
            kind = event.get('event')
            if kind == 'light_qp_reliable_summary' and 'first_trim_us' in event:
                t = event['first_trim_us']
                first_trim = t if first_trim is None else min(first_trim, t)
            elif kind == 'trim_ecn_summary':
                for key in ('suppressed_decisions','suppressed_marks','preserved_ce'):
                    row[key] = event[key]
            elif kind == 'trim_nack_summary':
                for key in ('exemptions','exempt_decreases'):
                    row[key] = event[key]
            elif policy == 'tx-margin' and event.get('kind') == 'trim_execution_sample':
                if event['observed_paused']:
                    thresholds.append(event)
    row['first_trim_us'] = first_trim
    if thresholds:
        write_csv(d / 'TX_THRESHOLDS.csv', thresholds)
    if '--trim-gated-ecn' in extra_args and row['suppressed_decisions'] == 0:
        raise ValueError('The ingress gate did not exercise ECN suppression')
    if '--trim-nack-ecn-only' in extra_args and (row['exemptions'] == 0 or row['exempt_decreases'] != 0):
        raise ValueError('The ingress gate did not exercise the NACK exemption as configured')
    return row


def run_study(margin_kib, policies, extra_args=()):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True, help='current AstraSim_RDMA_HTSim')
    parser.add_argument('--out', type=Path, required=True, help='new output directory')
    parser.add_argument('--policy', choices=policies, help='run only this control')
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = [run_case(out, binary, p, margin_kib, extra_args) for p in ([args.policy] if args.policy else policies)]
    write_csv(out / 'RESULTS.csv', rows)
    for row in rows:
        print(json.dumps(row))


def show_results():
    parser = argparse.ArgumentParser(description='Print the result table recorded by a margin study.')
    parser.add_argument('--out', type=Path, required=True, help='study directory containing RESULTS.csv')
    path = parser.parse_args().out / 'RESULTS.csv'
    print(path.read_text(), end='')
