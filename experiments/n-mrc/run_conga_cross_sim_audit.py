"""Paired before/after CONGA checks with identical full A2A and CC."""
import csv
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
import run_a2a_p4_periodic_incast as workload

ROOT = workload.ROOT
OUT = ROOT / 'experiments/n-mrc/output/conga_cross_sim_audit'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--final-only', action='store_true')
    args = parser.parse_args()
    binaries = {'before': OUT / 'htsim_roce_before',
                'after_ecn': workload.DEFAULT_BINARY}
    if args.final_only:
        binaries = {'after_ecn': workload.DEFAULT_BINARY}
    rows = []
    manifests = []
    for version, binary in binaries.items():
        for cell in workload.plan(OUT / version, binary=binary, nodes=128):
            if cell['scheme'] not in ('ecmp', 'conga'):
                continue
            cell['traffic'].parent.mkdir(parents=True, exist_ok=True)
            cell['traffic'].write_text(cell['traffic_text'])
            cell['log'].parent.mkdir(parents=True, exist_ok=True)
            process = subprocess.run(cell['command'], cwd=ROOT,
                text=True, capture_output=True, timeout=300)
            output = process.stdout + process.stderr
            cell['log'].write_text(output)
            if process.returncode:
                raise RuntimeError(output[-3000:])
            result = workload.parse_result(output, cell['metadata'])
            assert result['a2a_completed'] == 16256
            assert result['incast_completed'] == 40
            shared = workload._diag(output, 'SharedBufferDiag')
            result['shared_peak_bytes'] = shared.get('peak_bytes', 0)
            result['pfc_paused_time_us'] = shared.get('pfc_paused_time_ps', 0) / 1e6
            result.update(version=version, scheme=cell['scheme'])
            rows.append(result)
            manifests.append({'version': version, 'scheme': cell['scheme'],
                'command': cell['command'], 'traffic_sha256': cell['traffic_sha256'],
                'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest()})
            print(version, cell['scheme'], result['a2a_cct_us'], flush=True)
    suffix = '_after_ecn' if args.final_only else ''
    with (OUT / ('results' + suffix + '.csv')).open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    (OUT / ('manifest' + suffix + '.json')).write_text(json.dumps(manifests, indent=2))

if __name__ == '__main__':
    main()
