"""Independent final checks and portable provenance for the 72-point replay."""
import csv
import json
import shlex
import shutil
from collections import Counter
from pathlib import Path
from build import BASE, ROOT, sha
from experiment_io import write_csv
from run_regular import save
from run_dequeue_rho_matrix import OUT, read, check_task, validate_row, report


def main():
    tasks = read(OUT / 'FROZEN.json')['tasks']
    assert len(tasks) == 72
    assert Counter(t['workload'] for t in tasks) == {'victim': 24, 'permutation': 48}
    assert sum(t['reused'] for t in tasks) == 24
    identity = read(OUT / 'BUILD_IDENTITY.json')
    assert sha(OUT / 'htsim_pretrim') == identity['binary_sha256']
    for name, digest in identity['source_files'].items():
        assert sha(OUT / 'source_snapshot' / name) == digest, name
    rows = []
    evidence = []
    normalized_pairs = {}
    all_flows = []
    for t in tasks:
        check_task(t)
        d = Path(t['directory'])
        r = validate_row(t, read(d / 'RHO_RESULT.json'))
        assert r['binary_sha256'] == identity['binary_sha256']
        assert r['traffic_sha256'] == sha(d / 'TRAFFIC.csv')
        # Pairing differs only by treatment flags and file locations.
        cmd = t['argv'][1:]
        cmd[cmd.index('--traffic-csv') + 1] = '<identical-input-sha256>'
        cmd[cmd.index('--trim-threshold') + 1] = '<treatment>'
        if '--trim-ingress-rho' in cmd:
            i = cmd.index('--trim-ingress-rho')
            del cmd[i:i+2]
        key = (t['workload'], t['consume_gbps'], t['pause_duration_us'])
        canonical = (cmd, t['traffic_sha256'])
        if key in normalized_pairs:
            assert canonical == normalized_pairs[key], key
        else:
            normalized_pairs[key] = canonical
        with (d / 'FLOWS.csv').open() as f:
            flows = list(csv.DictReader(f))
        assert len(flows) == (658 if t['workload'] == 'victim' else 128)
        assert all(float(x['complete_us']) >= float(x['start_us']) for x in flows)
        for flow in flows:
            all_flows.append(dict(flow, workload=t['workload'], consume_gbps=t['consume_gbps'],
                                  pause_duration_us=t['pause_duration_us'], strategy=t['strategy']))
        rows.append(r)
        evidence.append(dict(case=d.name, binary_sha256=r['binary_sha256'],
                             traffic_sha256=r['traffic_sha256'],
                             trace_sha256=sha(d / 'trace.jsonl.gz'),
                             flow_csv_sha256=sha(d / 'FLOWS.csv'),
                             reused=t['reused'], complete_flows=len(flows)))
    assert len(normalized_pairs) == 18
    report(rows)
    write_csv(OUT / 'ALL_FLOWS.csv', all_flows)
    write_csv(OUT / 'RESULT_MANIFEST.csv', evidence)
    (OUT / 'ORIGINAL_COMMANDS.txt').write_text('\n'.join(t['command'] for t in tasks) + '\n')
    commands = []
    compile_cmd = ['g++', '-std=c++11', '-O2', '-I' + str(OUT / 'source_snapshot'),
                   '-I' + str(ROOT / 'sim'), '-I' + str(ROOT / 'sim/datacenter'),
                   str(OUT / 'source_snapshot/main.cpp'), str(ROOT / 'sim/libhtsim.a'),
                   '-o', str(OUT / 'htsim_pretrim.rebuilt')]
    commands.append('# Optional rebuild into a separate filename; preserve frozen binary.')
    commands.append(shlex.join(compile_cmd))
    for t in tasks:
        cmd = t['argv'][:]
        cmd[0] = str(OUT / 'htsim_pretrim')
        cmd[cmd.index('--traffic-csv') + 1] = str(Path(t['directory']) / 'TRAFFIC.csv')
        commands.append(shlex.join(cmd))
    (OUT / 'REPRODUCE.txt').write_text('\n'.join(commands) + '\n')
    for name in ['run_dequeue_rho_matrix.py', 'verify_dequeue_rho_matrix.py']:
        shutil.copy2(BASE / name, OUT / 'analysis_snapshot' / name)
    summary = dict(points=72, reused=24, new=48, paired_cases=18,
                   complete_flow_records=len(all_flows),
                   unique_delivery=True, physical_valid=True, final_drained=True,
                   incomplete_flows=0, binary_sha256=identity['binary_sha256'],
                   max_rto=max(r['rto_events'] for r in rows),
                   max_metadata_rejections=max(r['metadata_rejections'] for r in rows),
                   total_rto=sum(r['rto_events'] for r in rows),
                   total_metadata_rejections=sum(r['metadata_rejections'] for r in rows),
                   source_hashes_valid=True, paired_commands_and_input_identical=True)
    save(OUT / 'FINAL_VALIDATION.json', summary)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
