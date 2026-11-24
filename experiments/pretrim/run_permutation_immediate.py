"""Two frozen permutation 0G/200us immediate-gate timing ablations."""
import json,shlex,shutil
from concurrent.futures import ThreadPoolExecutor
from build import BASE,sha
from run_regular import save
from experiment_io import run,write_csv
from run_adaptive_permutation import observe

OUT=BASE/'results/permutation-immediate-gate-20261110'
BUILD=BASE/'results/adaptive-immediate-gate-20261110'

def main():
    OUT.mkdir(exist_ok=True)
    identity=json.loads((BUILD/'BUILD_IDENTITY.json').read_text())
    assert sha(BUILD/'htsim_pretrim')==identity['binary_sha256']
    shutil.copy2(BUILD/'BUILD_IDENTITY.json',OUT/'BUILD_IDENTITY.json')
    shutil.copy2(__file__,OUT/'reproduce.py')
    sources=[BASE/'results/adaptive-gamma005-20261110/permutation-c0-d200-A005',
             BASE/'results/adaptive-permutation-gamma01-20261110/ops-c0-d200-A01']
    tasks=[]
    for source in sources:
        t=json.loads((source/'TASK.json').read_text());d=OUT/source.name;d.mkdir(exist_ok=True)
        shutil.copy2(source/'TRAFFIC.csv',d/'TRAFFIC.csv')
        cmd=list(t['argv']);cmd[0]=str(BUILD/'htsim_pretrim')
        cmd[cmd.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
        cmd[cmd.index('--trim-writeback-us')+1]='0'
        assert sha(d/'TRAFFIC.csv')==t['traffic_sha256']
        t.update(directory=str(d),argv=cmd,command=shlex.join(cmd),
                 binary_sha256=identity['binary_sha256'],variant='immediate_gate',parent_directory=str(source))
        assert t['seed']==41 and t['consume_gbps']==0 and t['pause_duration_us']==200
        save(d/'TASK.json',t);tasks.append(t)
    save(OUT/'FROZEN.json',dict(tasks=tasks,build_directory=str(BUILD),scope='Only two permutation immediate-gate points; no other parameter changes.'))
    results=[]
    save(OUT/'PROGRESS.json',dict(completed=0,total=2,status='running'))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for t,r in zip(tasks,pool.map(run,tasks)):
                results.append(dict(observe(t,r),variant='immediate_gate'))
                write_csv(OUT/'RESULTS.csv',results)
                save(OUT/'PROGRESS.json',dict(completed=len(results),total=2,status='complete' if len(results)==2 else 'running'))
                print('DONE',t['gamma'],flush=True)
    except Exception as e:
        save(OUT/'PROGRESS.json',dict(completed=len(results),total=2,status='stopped',error=str(e)));raise

if __name__=='__main__':main()
