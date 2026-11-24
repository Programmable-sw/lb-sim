"""Re-run only the two frozen 10QP cases with the PG release correction."""
import difflib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import run_single_flow_model as m
import run_ten_qp_dctcp_model as runner

BASE = Path(__file__).resolve().parent
OUT = BASE/'results/headroom-xon-fix-20261124'
OLD = BASE/'results/ten-qp-dctcp-model-20261122'


def function(text):
    start=text.index('void account_switch_release(')
    end=text.index('{',start)+1;depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[start:end]


def prepare():
    OUT.mkdir(exist_ok=True)
    snap=OUT/'source_snapshot'
    binary=OUT/'htsim_pretrim'
    if binary.exists():
        assert m.sha(binary)==m.read(OUT/'BUILD.json')['binary_sha256']
        return
    assert not snap.exists(), 'Preserve partial snapshot; inspect before restart'
    shutil.copytree(OLD/'source_snapshot',snap)
    before=(snap/'main.cpp').read_text()
    current=(BASE/'src/main.cpp').read_text()
    after=before.replace(function(before),function(current),1)
    old_call='account_switch_release(frame.owner,frame.ingress,frame.memory,frame.reserve,frame.shared,frame.headroom)'
    assert after.count(old_call)==1
    after=after.replace(old_call,'account_switch_release(frame.owner,frame.ingress,frame.memory)',1)
    after=after.replace('#include <algorithm>','#include <algorithm>\n#include <cassert>',1)
    (snap/'main.cpp').write_text(after)
    changed=[p.name for p in snap.iterdir() if p.is_file() and m.sha(p)!=m.sha(OLD/'source_snapshot'/p.name)]
    assert changed==['main.cpp'],changed
    cmd=[x.replace(str(OLD),str(OUT)) for x in m.read(OLD/'BUILD.json')['command']]
    subprocess.run(cmd,check=True)
    m.save(OUT/'BUILD.json',dict(command=cmd,binary_sha256=m.sha(binary),reference=str(OLD),
        diff=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True))),
        source_files={p.name:m.sha(p) for p in snap.iterdir() if p.is_file()}))


def main():
    prepare()
    for cc,reference,config in [
        ('dcqcn',BASE/'results/ten-qp-dcqcn-model-20261123',runner.REF),
        ('dctcp',OLD,BASE/'results/single-flow-os1-model-20261122')]:
        d=OUT/cc;d.mkdir(exist_ok=True)
        if not (d/'htsim_pretrim').exists():shutil.copy2(OUT/'htsim_pretrim',d/'htsim_pretrim')
        assert m.sha(d/'htsim_pretrim')==m.sha(OUT/'htsim_pretrim')
        m.save(d/'FROZEN.json',dict(reference=str(reference),configuration=m.read(reference/'FROZEN.json'),
                                  change='aggregate_pg_headroom_first_release_only'))
        runner.OUT=d;runner.OLD=config
        a=runner.run('main',True);b=runner.run('observer-off',False)
        for k in ('summary','budget_status','pause_summary','unordered_summary'):
            assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in b['checks'][k].items() if x!='group'},k
        assert a['flows']==b['flows'] and a['paths']==b['paths']
        m.save(d/'EQUIVALENCE.json',dict(exact_flows_summary_budget_pause_paths=True))
        print('VERIFIED',cc,flush=True)
    import plot_ten_qp_cc_three_metrics as plot
    plot.CASES=[('DCQCN · Headroom释放修正',OUT/'dcqcn'),('DCTCP_variant · Headroom释放修正',OUT/'dctcp')]
    sys.argv=[sys.argv[0],'--xon','--end-us','729']
    plot.main()
    m.save(OUT/'STATUS.json',dict(complete=True,cases=2,observer_equivalence_runs=2))


if __name__=='__main__':
    try:main()
    except Exception as exc:
        if OUT.exists():m.save(OUT/'STATUS.json',dict(complete=False,error=repr(exc)))
        raise
