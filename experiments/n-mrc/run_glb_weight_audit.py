"""Exactly two approved full runs; preserve baseline input and all old results."""
import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import run_multiround_a2a as rounds

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'experiments/n-mrc/output/a2a_4round_64mib_p8_20mib_glb_mrc_repaired_163a919'

def run(cell):
    start=time.monotonic()
    cell['log'].parent.mkdir(parents=True,exist_ok=True)
    with cell['log'].open('w') as log:
        env=dict(os.environ,HTSIM_FABRIC_AUDIT='1')
        try:
            rc=subprocess.run(cell['command'],cwd=ROOT,env=env,stdout=log,
                              stderr=subprocess.STDOUT,timeout=1800).returncode
        except subprocess.TimeoutExpired:
            rc=124;print('RunStatus wall_timeout_s=1800 returncode=124',file=log)
    text=cell['log'].read_text()
    metric,rs=rounds.parse_cell(text,cell,rc)
    metric['preset']=cell['preset'];metric['wall_seconds']=time.monotonic()-start
    metric['rx_bitmap_overflows']=int(re.search(r'ooo_bitmap_overflows=(\d+)',text)[1])
    for row in rs:row['preset']=cell['preset']
    return metric,rs

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    source=json.loads((BASE/'manifest.json').read_text())
    traffic=out/'traffic.cm';traffic.write_bytes((BASE/'traffic.cm').read_bytes())
    cells=[]
    for preset,weights in [('old',['0.5','0','0.5','0','0']),('new',['0.35','0.1','0.35','0.1','0.1'])]:
        log=out/preset/'20/glb/logout.log';cmd=list(source['commands'][0])
        cmd[cmd.index('-tm')+1]=str(traffic);cmd[cmd.index('-o')+1]=str(log.with_suffix('.dat'))
        i=cmd.index('-glb_factors');cmd[i+1:i+6]=weights
        cells.append(dict(preset=preset,buffer_mib=20,scheme='glb',log=log,
                          metadata=source['metadata'],command=cmd))
    binary=Path(cells[0]['command'][0]);topo=Path(cells[0]['command'][cells[0]['command'].index('-topo')+1])
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    manifest=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=digest(binary),traffic_sha256=digest(traffic),topology_sha256=digest(topo),
        baseline_commit=source['source_commit'],baseline_binary_sha256=source['binary_sha256'],
        metadata=source['metadata'],environment={'HTSIM_FABRIC_AUDIT':'1'},
        commands=[c['command'] for c in cells],presets=[c['preset'] for c in cells])
    assert manifest['traffic_sha256']==source['traffic_sha256']
    assert manifest['topology_sha256']==source['topology_sha256']
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    metrics=[];rr=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for future in concurrent.futures.as_completed([pool.submit(run,c) for c in cells]):
            metric,rs=future.result();metrics.append(metric);rr.extend(rs)
            for filename,rows in [('results.csv',metrics),('rounds.csv',rr)]:
                with (out/filename).open('w',newline='') as handle:
                    w=csv.DictWriter(handle,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    assert all(m['complete'] and m['barrier_ok'] and m['incast_covered'] for m in metrics),metrics
    assert digest(binary)==manifest['binary_sha256'],'binary changed during experiments'

if __name__=='__main__':main()
