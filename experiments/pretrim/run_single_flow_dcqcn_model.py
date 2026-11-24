"""Controlled DCQCN replay of the existing single-flow downgrade experiment."""
import difflib
import shutil
import subprocess
from pathlib import Path
import run_single_flow_model as model

BASE=Path(__file__).resolve().parent
OLD=BASE/'results/single-flow-os1-model-20261122'
REF=BASE/'results/single-flow-dequeue-alpha16-20261119'
OUT=BASE/'results/single-flow-dcqcn-model-20261122'

def main():
    snap=OUT/'source_snapshot'
    binary=OUT/'htsim_pretrim'
    if not binary.exists():
        cmd=model.read(REF/'BUILD.json')['command']
        cmd=[s.replace(str(REF),str(OUT)) for s in cmd]
        subprocess.run(cmd,check=True)
        changes={}
        for p in snap.iterdir():
            before=REF/'source_snapshot'/p.name
            if p.is_file() and model.sha(p)!=model.sha(before):
                changes[p.name]=''.join(difflib.unified_diff(before.read_text().splitlines(True),p.read_text().splitlines(True)))
        assert set(changes)=={'single_flow_observer.inc'}
        model.save(OUT/'BUILD.json',dict(command=cmd,binary_sha256=model.sha(binary),observer_only_changes=changes,source_sha256={p.name:model.sha(p) for p in snap.iterdir() if p.is_file()}))
    conf=OUT/'config/main';conf.mkdir(parents=True,exist_ok=True)
    original=model.read(OLD/'main/TASK.json')['argv']
    remove={'--window-cc','--window-initial-cwnd','--window-cc-profile'}
    argv=[original[0]]
    for i in range(1,len(original),2):
        if original[i] not in remove:argv+=original[i:i+2]
    argv+=['--dcqcn-model','dcqcn','--dcqcn-initial-rate-gbps','400']
    model.save(conf/'TASK.json',dict(argv=argv))
    model.save(OUT/'FROZEN.json',dict(reference=str(OLD),fault_us=129,initial_rate_gbps=400,reason='already-at-line-rate transient; no claim of default 20G startup',keep_ecn_bdp_profile='uet',no_algorithm_changes=True))
    model.REF=OUT/'config';model.OUT=OUT
    a=model.run('main',128,129)
    b=model.run('observer-off',128,129,False)
    for k in ('flow_complete','summary','budget_status','pause_summary'):
        assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in b['checks'][k].items() if x!='group'},k
    assert a['paths']==b['paths']
    assert a['checks']['summary']['rate_changes']>0
    assert 'window_cc_profile' not in a['checks']
    model.save(OUT/'EQUIVALENCE.json',dict(exact_flow_summary_budget_pause_paths=True))
    # Full event logging for exact CNP/rate-change timestamps; same simulation.
    argv[argv.index('--trace-level')+1]='full'
    model.save(conf/'TASK.json',dict(argv=argv))
    detail=model.run('detail',128,129)
    for k in ('flow_complete','summary','budget_status','pause_summary'):
        assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in detail['checks'][k].items() if x!='group'},k
    model.save(OUT/'EQUIVALENCE.json',dict(exact_flow_summary_budget_pause_paths=True,full_trace_same_summary=True))
    print('DCQCN runs verified',flush=True)

if __name__=='__main__':main()
