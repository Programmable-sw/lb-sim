"""Exactly four original A2A cells; complete every fixed future background flow."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from run_mrc_glb_conflict import ROOT,BINARY,sha,inherited,command,fields

BASE=ROOT/'experiments/n-mrc/output/glb_weight_audit_20mib_4round_seed13_ee686a6'
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    old=json.loads((BASE/'manifest.json').read_text());traffic=BASE/'traffic.cm'
    assert sha(traffic)==old['traffic_sha256']=='227cb7d05863a52000717376721d1e2032a0563114fd63e47d116c9dfb0a477b'
    meta=old['metadata'];assert meta['a2a_ids']==[1,65024] and meta['flow_bytes']==528416 and meta['incast_flows']==3200
    base=inherited()+['-progress_interval_us','1000']
    topo=Path(base[base.index('-topo')+1]);assert sha(topo)==old['topology_sha256']
    env=dict(os.environ,HTSIM_A2A_QA_AGGREGATE='1',HTSIM_FABRIC_AUDIT='1',
        HTSIM_CONFLICT_PORT_AUDIT='1',HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS='')
    cells=[]
    for label,mode,nocut in [('S','H-shadow',False),('G','HG',False),('S-no-cut','H-shadow',True),('G-no-cut','HG',True)]:
        d=out/label;c=command(base,traffic,d/'logout.dat',mode)+(['-mrc_qa_no_cut'] if nocut else [])
        cells.append(dict(label=label,mode=mode,no_cut=nocut,command=c))
    manifest=dict(base_commit='1a176c7',source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),traffic_path=str(traffic),traffic_sha256=sha(traffic),topology_sha256=sha(topo),
        inherited_manifest=str(BASE/'manifest.json'),inherited_manifest_sha256=sha(BASE/'manifest.json'),
        metadata=meta,seed=13,environment={k:env[k] for k in env if k.startswith('HTSIM_')},cells=cells)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    reference=None
    for cell in cells:
        d=out/cell['label'];d.mkdir();start=time.monotonic()
        with (d/'logout.log').open('w') as f:
            result=subprocess.run(cell['command'],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=7200)
        assert result.returncode==0,cell['label']
        bg={};done={};completion=None
        for line in (d/'logout.log').open():
            line=line.lstrip('.')
            if line.startswith('A2aBackgroundRoute '):
                r=fields(line);bg[int(r['flow_id'])]=r
            elif line.startswith('A2aFlow '):
                r=fields(line);fid=int(r['flow_id']);assert fid not in done;done[fid]=r
            elif line.startswith('ConflictCompletion '):completion=fields(line)
        assert set(done)==set(range(1,68225)) and completion['all_done']=='68224'
        assert set(bg)==set(range(65025,68225))
        if reference is None:reference=bg
        else:assert bg==reference,'background actual physical mapping changed'
        assert sha(BINARY)==manifest['binary_sha256'] and sha(traffic)==manifest['traffic_sha256']
        cell.update(completed=68224,a2a_completed=65024,background_completed=3200,
            wall_seconds=time.monotonic()-start,actual_background_mapping_equal=True)
        (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        print(f'PASS {cell["label"]} all 65024 A2A + 3200 fixed background complete, wall={cell["wall_seconds"]:.1f}s',flush=True)
    (out/'background_mapping.json').write_text(json.dumps(reference,indent=2)+'\n')
if __name__=='__main__':main()
