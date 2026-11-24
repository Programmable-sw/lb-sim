"""Only gamma=0.1 extension to the frozen twelve-condition permutation scan."""
import json
import shlex
import shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import run_adaptive_permutation as base
from build import sha
from run_regular import save
from experiment_io import run

OLD = base.OUT
OUT = OLD.parent / 'adaptive-permutation-gamma01-20261110'


def prepare():
    if (OUT / 'FROZEN.json').exists():
        return json.loads((OUT / 'FROZEN.json').read_text())['tasks']
    OUT.mkdir(parents=True)
    shutil.copy2(__file__, OUT / 'reproduce.py')
    tasks = []
    for prior in json.loads((OLD / 'FROZEN.json').read_text())['tasks']:
        if prior['strategy'] != 'A025':
            continue
        d = OUT / f"ops-c{prior['consume_gbps']}-d{prior['pause_duration_us']}-A01"
        d.mkdir()
        shutil.copy2(Path(prior['directory']) / 'TRAFFIC.csv', d / 'TRAFFIC.csv')
        assert sha(d / 'TRAFFIC.csv') == prior['traffic_sha256']
        cmd = list(prior['argv'])
        cmd[cmd.index('--traffic-csv') + 1] = str(d / 'TRAFFIC.csv')
        cmd[cmd.index('--trim-adaptive-gamma') + 1] = '0.1'
        assert sha(cmd[0]) == prior['binary_sha256']
        t = dict(prior, directory=str(d), argv=cmd, command=shlex.join(cmd),
                 strategy='A01', gamma=.1)
        save(d / 'TASK.json', t)
        tasks.append(t)
    assert len(tasks) == 12
    save(OUT / 'FROZEN.json', dict(tasks=tasks, original=str(OLD),
         scope='OPS seed41; original permutation; only gamma changes to0.1; twelve new runs.'))
    return tasks


def main():
    tasks = prepare()
    results = []
    for t in json.loads((OLD / 'FROZEN.json').read_text())['tasks']:
        if t['strategy'] not in ('B0', 'S100', 'A025', 'A05'):
            continue
        r = json.loads((Path(t['directory']) / 'PILOT_RESULT.json').read_text())
        assert r['status'] == 'complete_valid'
        results.append(base.observe(t, r))
    base.OUT = OUT
    count = 0
    save(OUT / 'PROGRESS.json', dict(completed=0, total=12, status='running'))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for t, r in zip(tasks, pool.map(run, tasks)):
                results.append(base.observe(t, r))
                base.report(results)
                count += 1
                save(OUT / 'PROGRESS.json', dict(completed=count, total=12,
                     status='complete' if count == 12 else 'running'))
                print('DONE', t['consume_gbps'], t['pause_duration_us'], flush=True)
    except Exception as e:
        save(OUT / 'PROGRESS.json', dict(completed=count, total=12, status='stopped', error=str(e)))
        raise


if __name__ == '__main__':
    main()
