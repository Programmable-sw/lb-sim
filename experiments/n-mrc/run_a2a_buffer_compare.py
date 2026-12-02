"""Paired 9/20 MiB comparison with identical full A2A+ECMP incast."""
import concurrent.futures
import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
import run_a2a_p4_periodic_incast as work

OUT = work.ROOT / 'experiments/n-mrc/output/a2a_incast_buffer_9_20_seed13'

def run(cell):
    cell['data'].parent.mkdir(parents=True, exist_ok=True)
    command = cell['command'] + ['-stop_when_flows_complete']
    result = subprocess.run(command, cwd=work.ROOT, text=True,
                            capture_output=True, timeout=300)
    output = result.stdout + result.stderr
    cell['log'].write_text(output)
    metrics = work.parse_result(output, cell['metadata'])
    shared = work._diag(output, 'SharedBufferDiag')
    metrics.update(buffer_mib=cell['buffer_mib'], scheme=cell['scheme'],
                   parallel=cell['metadata']['a2a_parallel'],
                   cc=work.SCHEMES[cell['scheme']]['cc'],
                   peak_buffer_bytes=shared.get('peak_bytes', 0),
                   ingress_peak_bytes=shared.get('ingress_peak_bytes', 0),
                   min_pause_threshold_bytes=shared.get('min_pause_threshold_bytes', 0),
                   pfc_paused_time_us=shared.get('pfc_paused_time_ps', 0)/1e6)
    assert result.returncode == 0
    assert metrics['a2a_completed'] == 16256
    assert metrics['incast_completed'] == 40
    assert metrics['dcqcn_override_flows'] == 40
    print(cell['buffer_mib'], cell['scheme'], metrics['a2a_cct_us'], flush=True)
    return metrics, {'buffer_mib':cell['buffer_mib'], 'scheme':cell['scheme'],
                     'command':command,'traffic_sha256':cell['traffic_sha256']}

def main():
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument('--parallel', type=int, default=4)
    parser.add_argument('--buffers', type=int, nargs='+', default=[9,20])
    parser.add_argument('--schemes', nargs='+', choices=tuple(work.SCHEMES))
    parser.add_argument('--output', type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.output
    if OUT.exists(): raise RuntimeError('output already exists')
    OUT.mkdir(parents=True)
    cells=[]
    for buffer_mib in args.buffers:
        group=work.plan(OUT/str(buffer_mib), nodes=128, parallel=args.parallel)
        group[0]['traffic'].parent.mkdir(parents=True,exist_ok=True)
        group[0]['traffic'].write_text(group[0]['traffic_text'])
        for cell in group:
            if args.schemes and cell['scheme'] not in args.schemes: continue
            cell['buffer_mib']=buffer_mib
            index=cell['command'].index('-shared_buffer_mb')
            cell['command'][index+1]=str(buffer_mib)
            cells.append(cell)
    binary_hash=hashlib.sha256(work.DEFAULT_BINARY.read_bytes()).hexdigest()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(run,cells))
    with (OUT/'results.csv').open('w') as handle:
        writer=csv.DictWriter(handle,fieldnames=results[0][0].keys())
        writer.writeheader();writer.writerows(r for r,m in results)
    (OUT/'manifest.json').write_text(json.dumps({
        'binary_sha256':binary_hash,'seed':13,'parallel':args.parallel,
        'runs':[m for r,m in results]},indent=2))

if __name__ == '__main__': main()
