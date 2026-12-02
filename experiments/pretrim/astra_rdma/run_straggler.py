"""Trace message 4031 against matched No Trim and ingress reference runs."""
import argparse
import concurrent.futures
import csv
import json
from pathlib import Path
import subprocess
import sys

from run_validation import analyze, save, sha
from analyze_groups_pfc import analyze as causal


def reference_arguments(base, policy):
    task = json.loads((base / 'TASK.json').read_text())
    args = task['argv']
    recorded = args[args.index('--trim-policy') + 1] if '--trim-policy' in args else 'off'
    if recorded != policy:
        raise ValueError(f'{base} recorded trim policy {recorded}, expected {policy}')
    if sha(Path(args[0])) != task['binary_sha256']:
        raise ValueError(f'Binary differs from the reference in {base}')
    return args + ['--trace-message', '4031']


def timings(path):
    with path.open() as handle:
        return {int(row['message']): tuple(float(row[key]) for key in
                ('src_nic', 'dst_nic', 'time_us', 'host_complete_us', 'ack_complete_us'))
                for row in csv.DictReader(handle)}


def run(out, base, policy, args):
    d = out / policy
    d.mkdir()
    save(d / 'TASK.json', dict(argv=args, baseline=str(base), binary_sha256=sha(Path(args[0]))))
    with (d / 'stdout.log').open('w') as stdout, (d / 'stderr.log').open('w') as stderr:
        proc = subprocess.run(args, cwd=d, stdout=stdout, stderr=stderr)
    save(d / 'PROCESS.json', dict(exit_code=proc.returncode))
    proc.check_returncode()
    save(d / 'RESULT.json', analyze(d, 64, 1048576, 1, expected_messages=4032))
    causal(d)
    if timings(d / 'MESSAGES.csv') != timings(base / 'MESSAGES.csv'):
        raise ValueError(f'Instrumented message completion times differ from {base}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--off-run', type=Path, required=True)
    parser.add_argument('--ingress-run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='new directory for both traces')
    args = parser.parse_args()
    out = args.out.resolve()
    references = [(base.resolve(), policy, reference_arguments(base, policy))
                  for base, policy in ((args.off_run, 'off'), (args.ingress_run, 'ingress'))]
    out.mkdir(parents=True, exist_ok=False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, out, base, policy, argv) for base, policy, argv in references]
        for future in futures:
            future.result()
    subprocess.run([sys.executable, str(Path(__file__).with_name('plot_straggler.py')), '--out', str(out)], check=True)
