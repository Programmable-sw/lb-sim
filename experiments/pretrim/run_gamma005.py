"""Frozen gamma0.05 replay of Victim and permutation; eighteen new points."""
import json
import shlex
import shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from build import BASE, sha
from run_regular import save
from experiment_io import run, write_csv
import run_adaptive_permutation as permutation

OUT = BASE / 'results/adaptive-gamma005-20261110'
SOURCES = {
    'victim': [BASE / 'results/adaptive-victim-20261110',
               BASE / 'results/adaptive-victim-extra-20261110'],
    'permutation': [BASE / 'results/adaptive-permutation-20261110',
                    BASE / 'results/adaptive-permutation-gamma01-20261110'],
}


def prepare():
    if (OUT / 'FROZEN.json').exists():
        return json.loads((OUT / 'FROZEN.json').read_text())['tasks']
    OUT.mkdir(parents=True)
    shutil.copy2(__file__, OUT / 'reproduce.py')
    tasks = []
    for workload, sources in SOURCES.items():
        for prior in json.loads((sources[0] / 'FROZEN.json').read_text())['tasks']:
            if prior['strategy'] != 'A025':
                continue
            d = OUT / f"{workload}-c{prior['consume_gbps']}-d{prior['pause_duration_us']}-A005"
            d.mkdir()
            shutil.copy2(Path(prior['directory']) / 'TRAFFIC.csv', d / 'TRAFFIC.csv')
            assert sha(d / 'TRAFFIC.csv') == prior['traffic_sha256']
            cmd = list(prior['argv'])
            cmd[cmd.index('--traffic-csv') + 1] = str(d / 'TRAFFIC.csv')
            cmd[cmd.index('--trim-adaptive-gamma') + 1] = '0.05'
            assert sha(cmd[0]) == prior['binary_sha256']
            t = dict(prior, workload=workload, strategy='A005', gamma=.05,
                     directory=str(d), argv=cmd, command=shlex.join(cmd))
            save(d / 'TASK.json', t)
            tasks.append(t)
    assert len(tasks) == 18
    save(OUT / 'FROZEN.json', dict(tasks=tasks, scope='Only gamma0.05; OPS seed41; six Victim and twelve permutation conditions.'))
    return tasks


def observe(t, r):
    if t['workload'] == 'permutation':
        r = permutation.observe(t, r)
    return dict(r, workload=t['workload'], strategy=t['strategy'], gamma=t['gamma'],
                consume_gbps=t['consume_gbps'], pause_duration_us=t['pause_duration_us'])


def main():
    tasks = prepare()
    results = []
    for workload, sources in SOURCES.items():
        for source in sources:
            for t in json.loads((source / 'FROZEN.json').read_text())['tasks']:
                p = Path(t['directory']) / 'PILOT_RESULT.json'
                if not p.exists():
                    continue
                r = json.loads(p.read_text())
                assert r['status'] == 'complete_valid'
                results.append(observe(dict(t, workload=workload), r))
    count = 0
    save(OUT / 'PROGRESS.json', dict(completed=0, total=18, status='running'))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for t, r in zip(tasks, pool.map(run, tasks)):
                results.append(observe(t, r))
                write_csv(OUT / 'RESULTS.csv', results)
                for workload in SOURCES:
                    write_csv(OUT / (workload.upper() + '_RESULTS.csv'),
                              [x for x in results if x['workload'] == workload])
                count += 1
                save(OUT / 'PROGRESS.json', dict(completed=count, total=18,
                     status='complete' if count == 18 else 'running'))
                print('DONE', t['workload'], t['consume_gbps'], t['pause_duration_us'], flush=True)
    except Exception as e:
        save(OUT / 'PROGRESS.json', dict(completed=count, total=18, status='stopped', error=str(e)))
        raise


if __name__ == '__main__':
    main()
