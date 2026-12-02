"""Four frozen cases; no changes to historical inputs or outputs."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from run_validation import analyze, save, sha

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--case',choices=['grouped','normal','consume200','consume100'],required=True)
    a=p.parse_args();out=a.out.resolve();d=out/a.case;d.mkdir(exist_ok=False)
    prior=out.parent/'astra-rdma-adapter-20261128/a2a64-1MiB'
    src=out/'grouped-workload' if a.case=='grouped' else prior/'workload'
    shutil.copytree(src,d/'workload')
    for filename in ['system.json','memory.json']:
        shutil.copy2(prior/filename,d/filename)
    shutil.copy2(out/'build/AstraSim_RDMA_HTSim',d/'AstraSim_RDMA_HTSim')
    argv=[str(d/'AstraSim_RDMA_HTSim'),'--ranks','64','--workload',str(d/'workload/a2a'),
          '--system',str(d/'system.json'),'--memory',str(d/'memory.json'),'--lb','ops',
          '--observe-nic','56','--observe-until-us','3000']
    expected=4032
    if a.case=='grouped':
        argv+=['--comm-groups',str(d/'workload/communicator_groups.json')];expected=576
    elif a.case!='normal':
        argv+=['--fault-nic','56','--consume-gbps',a.case[len('consume'):],
               '--fault-start-us','50','--fault-duration-us','1000']
    save(d/'TASK.json',dict(argv=argv,binary_sha256=sha(d/'AstraSim_RDMA_HTSim'),
         inputs_sha256={str(f.relative_to(d)):sha(f) for f in (d/'workload').iterdir()},
         expected_messages=expected,pair_bytes=1048576))
    start=time.monotonic()
    with (d/'stdout.log').open('w') as o,(d/'stderr.log').open('w') as e:
        result=subprocess.run(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f',
              'wall_s=%e\nuser_s=%U\nsystem_s=%S\nmax_rss_kib=%M']+argv,cwd=d,stdout=o,stderr=e)
    save(d/'PROCESS.json',dict(exit_code=result.returncode,wall_s=time.monotonic()-start))
    if result.returncode:raise RuntimeError(f'{a.case} failed: {result.returncode}')
    result=analyze(d,64,1048576,1,expected_messages=expected)
    if a.case=='grouped':
        groups=json.loads((d/'workload/communicator_groups.json').read_text())
        expected_pairs={(s,t) for members in groups.values() for s in members for t in members if s!=t}
        rows=list(csv.DictReader((d/'MESSAGES.csv').open()))
        actual_pairs=[(int(r['src_rank']),int(r['dst_rank'])) for r in rows]
        assert len(actual_pairs)==len(set(actual_pairs))==len(expected_pairs)==576
        assert set(actual_pairs)==expected_pairs
        axes={}
        for axis,begin in [('DP',1),('PP',17),('TP',33)]:
            pairs={(s,t) for k in range(begin,begin+16) for s in groups[str(k)] for t in groups[str(k)] if s!=t}
            selected=[r for r in rows if (int(r['src_rank']),int(r['dst_rank'])) in pairs]
            axes[axis]=dict(messages=len(selected),first_submit_us=min(float(r['time_us']) for r in selected),
                 last_submit_us=max(float(r['time_us']) for r in selected),last_host_complete_us=max(float(r['host_complete_us']) for r in selected))
        save(d/'GROUP_AXIS_TIMES.json',axes)
    save(d/'RESULT.json',result);print(json.dumps(result),flush=True)

if __name__=='__main__':main()
