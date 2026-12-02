"""Paired CONGA/ECMP smoke scenarios with fixed public network profile."""
import concurrent.futures
import argparse
import csv
import hashlib
import json
import os
import random
import re
import subprocess
from pathlib import Path
import run_a2a_p4_periodic_incast as work

OUT = work.ROOT / 'experiments/n-mrc/output/conga_scenarios_seed13'
CONGA_ARGS = []

def traffic(name):
    if name == 'a2a_incast':
        text, meta = work.traffic_text(13)
        return text, meta
    rng = random.Random(13)
    flows = []
    if name == 'permutation_8mib':
        destinations = list(range(128))
        while True:
            rng.shuffle(destinations)
            if all(s != d for s, d in enumerate(destinations)): break
        flows = [(s, d, 8 << 20, 0) for s, d in enumerate(destinations)]
    elif name == 'bidirectional_8mib':
        flows = [(s, (s + 64) % 128, 8 << 20, 0) for s in range(128)]
    elif name == 'incast_32_256kib':
        flows = [(s, 0, 256 << 10, 0) for s in range(16, 48)]
    elif name == 'staggered_bidirectional_8mib':
        flows = [(s, (s + 64) % 128, 8 << 20, rng.randrange(200))
                 for s in range(128)]
    else:
        raise ValueError(name)
    lines = ['Nodes 128', f'Connections {len(flows)}']
    for i, (s, d, size, start) in enumerate(flows, 1):
        lines.append(f'{s}->{d} id {i} start {start * 1000000} size {size}')
    return '\n'.join(lines) + '\n', {
        'a2a_ids': (1, len(flows)), 'incast_ids': (len(flows)+1, len(flows)),
        'a2a_flows': len(flows), 'incast_flows': 0,
        'starts': {i: f[3] for i, f in enumerate(flows, 1)}}

def run(cell):
    name, scheme, text, meta = cell
    directory = OUT / name / scheme
    directory.mkdir(parents=True)
    tm = directory / 'traffic.cm'; tm.write_text(text)
    command = work.build_command(work.DEFAULT_BINARY, work.TOPOLOGIES[128]['path'],
        tm, directory / 'logout.dat', 13, scheme, 128)
    command += ['-stop_when_flows_complete']
    if scheme == 'conga': command += CONGA_ARGS
    env = dict(os.environ)
    if scheme == 'conga': env['HTSIM_CONGA_DIAG'] = '1'
    process = subprocess.run(command, cwd=work.ROOT, env=env,
        text=True, capture_output=True, timeout=300)
    output = process.stdout + process.stderr
    (directory / 'stdout.log').write_text(output)
    parsed = work.parse_result(output, meta)
    assert process.returncode == 0
    assert parsed['a2a_completed'] == meta['a2a_flows']
    assert parsed['incast_completed'] == meta['incast_flows']
    completion = re.findall(r'^\.*Flow\s+\S+\s+\d+\s+finished at ([0-9.]+).*flowid (\d+)$', output, re.M)
    fcts = [float(t)-meta.get('starts', {}).get(int(i), 0) for t,i in completion]
    decisions = re.findall(r'^CongaDecision .*flow=(\d+) .*selected=(\d+)', output, re.M)
    ids = {f for f,p in decisions}
    switches = sum(1 for f in ids if len({p for flow,p in decisions if flow == f}) > 1)
    parsed.update(scenario=name, scheme=scheme,
        fct_p99_us=work._percentile(fcts, .99) if 'starts' in meta else parsed['a2a_p99_fct_us'],
        conga_decisions=len(decisions), conga_flows_reselected=len(decisions)-len(ids),
        conga_flows_changed_path=switches)
    print(name, scheme, parsed['a2a_cct_us'], flush=True)
    return parsed, {'scenario':name,'scheme':scheme,'command':command,
                    'traffic_sha256':hashlib.sha256(text.encode()).hexdigest()}

def main():
    global OUT, CONGA_ARGS
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=OUT)
    parser.add_argument('--only', nargs='+')
    parser.add_argument('--uniform-sample', action='store_true')
    parser.add_argument('--flowlet-us', type=float)
    args = parser.parse_args()
    OUT = args.output
    if args.uniform_sample: CONGA_ARGS += ['-conga_uniform_sample']
    if args.flowlet_us is not None: CONGA_ARGS += ['-conga_flowlet_us', str(args.flowlet_us)]
    if OUT.exists(): raise RuntimeError('output exists')
    OUT.mkdir(parents=True)
    cells=[]
    for name in args.only or ['a2a_incast','permutation_8mib','bidirectional_8mib',
                             'incast_32_256kib','staggered_bidirectional_8mib']:
        text,meta=traffic(name)
        cells += [(name,s,text,meta) for s in ['ecmp','conga']]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(run,cells))
    rows=[r for r,m in results]
    with (OUT/'results.csv').open('w') as handle:
        writer=csv.DictWriter(handle,fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    (OUT/'manifest.json').write_text(json.dumps({
        'binary_sha256':hashlib.sha256(work.DEFAULT_BINARY.read_bytes()).hexdigest(),
        'runs':[m for r,m in results]},indent=2))

if __name__ == '__main__': main()
