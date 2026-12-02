"""One-factor paired ECMP/CONGA ablations, full 128-node A2A P=4."""
import concurrent.futures
import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
import run_a2a_p4_periodic_incast as work

OUT = work.ROOT / 'experiments/n-mrc/output/conga_remaining_ablation'
CASES = {
    'baseline': [],
    'dre_global_phase': ['-conga_dre_global_phase'],
    'dcqcn_min_100mbps': ['-dcqcn_min_rate_mbps', '100'],
    'dcqcn_ai_160mbps': ['-dcqcn_ai_mbps', '160'],
    'dcqcn_rate_300us': ['-dcqcn_rate_us', '300'],
    'dcqcn_alpha_1us': ['-dcqcn_alpha_us', '1'],
    'dcqcn_recovery_1': ['-dcqcn_fast_recovery_steps', '1'],
    'rx_gbn': ['-roce_rx_mode', 'gbn'],
    'ingress_alpha_1_16': ['-shared_ingress_alpha', '0.0625'],
    'pfc_off': ['-pfc', 'off'],
    'rx_tracked_64': ['-roce_rx_mode', 'tracked-64'],
    'flight_cap_relaxed': ['-cc_iw_pkts', '4096'],
    'xon_16cells': ['-shared_xon_gap_bytes', '16768'],
    'trace_source': ['-roce_debug_flow_id', '1'],
}

def run(cell):
    log = cell['log']
    log.parent.mkdir(parents=True, exist_ok=True)
    command = cell['command'] + CASES[cell['case']] + ['-stop_when_flows_complete']
    result = subprocess.run(command, cwd=work.ROOT, capture_output=True,
                            text=True, timeout=300)
    text = result.stdout + result.stderr
    log.write_text(text)
    metrics = work.parse_result(text, cell['metadata'])
    shared = work._diag(text, 'SharedBufferDiag')
    metrics.update(case=cell['case'], scheme=cell['scheme'],
                   returncode=result.returncode,
                   complete=int(metrics['a2a_completed'] == 16256 and
                                metrics['incast_completed'] == 40),
                   shared_peak_bytes=shared.get('peak_bytes', 0),
                   paused_us=shared.get('pfc_paused_time_ps', 0) / 1e6)
    print(cell['case'], cell['scheme'], metrics['a2a_cct_us'],
          'complete', metrics['complete'], flush=True)
    return metrics, {'case': cell['case'], 'scheme': cell['scheme'],
                     'command': command, 'traffic_sha256': cell['traffic_sha256']}

def main():
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', nargs='+', choices=tuple(CASES))
    parser.add_argument('--output', type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.output
    if OUT.exists(): raise RuntimeError('output already exists')
    OUT.mkdir(parents=True)
    cells = []
    for name in args.only or CASES:
        group = work.plan(OUT / name, nodes=128)
        group[0]['traffic'].parent.mkdir(parents=True, exist_ok=True)
        group[0]['traffic'].write_text(group[0]['traffic_text'])
        for cell in group:
            if cell['scheme'] in ('ecmp', 'conga'):
                cell['case'] = name
                cells.append(cell)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, cells))
    rows = [r[0] for r in results]
    with (OUT / 'results.csv').open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    (OUT / 'manifest.json').write_text(json.dumps({
        'binary_sha256': hashlib.sha256(work.DEFAULT_BINARY.read_bytes()).hexdigest(),
        'runs': [r[1] for r in results]}, indent=2))
    assert all(r['returncode'] == 0 and r['complete'] for r in rows)

if __name__ == '__main__': main()
