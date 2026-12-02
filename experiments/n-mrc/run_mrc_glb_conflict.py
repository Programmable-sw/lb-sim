"""Frozen three-scenario causal control; real ECMP hash key selection before runs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'experiments/n-mrc/output/glb_weight_audit_20mib_4round_seed13_ee686a6/manifest.json'
BINARY=ROOT/'sim/datacenter/htsim_roce'
HASH=ROOT/'sim/tests/htsim_conflict_ecmp_map'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def fields(line):return dict(w.split('=',1) for w in line.split()[1:] if '=' in w)

def inherited():
    c=json.loads(BASE.read_text())['commands'][1][:]
    c.remove('-stop_when_flows_complete')
    c[c.index('-lb')+1]='mrc-glb';c[c.index('-cc')+1]='nscc'
    return c+['-stop_when_all_flows_complete','-mrc_glb_experiment','H']

def command(base,cm,out,mode,end=None):
    c=base[:]
    for k,v in (('-tm',str(cm)),('-o',str(out)),('-mrc_glb_experiment',mode)):
        c[c.index(k)+1]=v
    if end is not None:c[c.index('-end')+1]=str(end)
    return c

def prepare(out):
    base=inherited();probe=out/'mapping_probe.cm'
    probe.write_text('Nodes 128\nConnections 1\n0->64 id 1 start 2000000 size 4096\n')
    cmd=command(base,probe,out/'mapping_probe.dat','H',1)
    p=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=20,
        env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS=''))
    (out/'mapping_probe.log').write_text(p.stdout+p.stderr)
    assert p.returncode==0,p.stdout[-2000:]+p.stderr
    rows=lambda tag:[fields(l) for l in p.stdout.splitlines() if l.startswith(tag+' ')]
    nics={(int(r['leaf']),int(r['local'])):int(r['nic']) for r in rows('ConflictNic')}
    salts={int(r['leaf']):int(r['hash_salt']) for r in rows('ConflictSwitch')}
    links=rows('ConflictLink');fibs=rows('ConflictFib');assert len(nics)==128 and len(salts)==8
    assert all(r['member']=='0' and r['bitrate']=='400000000000' for r in links), 'unexpected LAG/rate; do not conflate members'
    assert len(fibs)==64,'actual FIB candidate export required before selecting any inputs'
    fib_index={(int(r['leaf']),int(r['spine']),int(r['member'])):int(r['index']) for r in fibs}
    foreground=[f'{nics[0,i]}->{nics[4,i]} id {i+1} start 0 size {64<<20}' for i in range(4)]
    next_id=1000;inputs={};mappings={}
    for scene in (1,2,3):
        lines=foreground[:];planned=[]
        waves=range(18) if scene==2 else range(1)
        for wave in waves:
            sources=[(leaf,nic) for leaf in (1,2,3,5) for nic in range(4 if scene==3 else 2)]
            for index,(leaf,nic) in enumerate(sources):
                target=(index//8 if scene==3 else wave%2 if scene==2 else 0)
                target_index=fib_index[leaf,target,0]
                destination=nics[4,15 if scene==3 else 4+index]
                entropy=None
                while entropy is None:
                    fid=next_id;next_id+=1
                    for e in range(8):
                        actual=int(subprocess.check_output([str(HASH),str(fid),str(e),str(salts[leaf]),'8'],text=True))
                        if actual==target_index:entropy=e;break
                planned.append(dict(flowid=fid,source=nics[leaf,nic],destination=destination,source_leaf=leaf,
                    input_entropy=entropy,target_spine=target,physical_member=0,physical_index=target_index,
                    hash_salt=salts[leaf],submit_us=100+50*wave,
                    payload_bytes=1<<20 if scene==3 else 128<<10))
                lines.append(f'{nics[leaf,nic]}->{destination} id {fid} start {(100+50*wave)*1000000} '
                    f'size {1<<20 if scene==3 else 128<<10} lb ecmp cc dcqcn ecmp_entropy {entropy}')
        cm=out/f'scene{scene}.cm';cm.write_text('Nodes 128\n'+f'Connections {len(lines)}\n'+'\n'.join(lines)+'\n')
        inputs[scene]=cm;mappings[scene]=planned
    export=dict(nics=rows('ConflictNic'),links=links,fibs=fibs,switches=rows('ConflictSwitch'),
        mappings=mappings,probe_command=cmd,probe_input_sha256=sha(probe))
    (out/'mapping.json').write_text(json.dumps(export,indent=2)+'\n')
    return base,inputs,mappings

def run_cell(out,base,cm,mapping,scene,mode):
    d=out/f'scene{scene}'/mode;d.mkdir(parents=True,exist_ok=False)
    c=command(base,cm,d/'logout.dat',mode)
    route_ids=[1,2,3,4]+[r['flowid'] for r in mapping]
    env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS='1,2,3,4',
             HTSIM_CONFLICT_ROUTE_FLOWS=','.join(map(str,route_ids)),
             HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1')
    before=time.monotonic()
    with (d/'logout.log').open('w') as f:
        result=subprocess.run(c,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,env=env,timeout=240)
    assert result.returncode==0,f'{scene}/{mode} simulation exit {result.returncode}'
    done=set();background={r['flowid']:set() for r in mapping};background_queues={r['flowid']:set() for r in mapping}
    count=None;switches=[];links=[];fibs=[];quality=None
    with (d/'logout.log').open() as f:
        for line in f:
            m=re.search(r'finished at ([0-9.]+).* flowid (\d+)',line)
            if m:done.add(int(m[2]))
            if line.startswith('ConflictCompletion '):count=fields(line)
            if line.startswith('ConflictSwitch '):switches.append(fields(line))
            if line.startswith('ConflictLink '):links.append(fields(line))
            if line.startswith('ConflictFib '):fibs.append(fields(line))
            if line.startswith('GlbQualityConfig '):quality=fields(line)
            if line.startswith('ConflictRoute '):
                r=fields(line);fid=int(r['flowid'])
                if fid in background and r['kind']=='data' and r['location']=='source-up':
                    background[fid].add(int(r['actual']));background_queues[fid].add(r['queue'])
    assert count and int(count['all_done'])==int(count['all_submitted'])==len(mapping)+4,(scene,mode,count)
    assert len(done)==len(mapping)+4
    export=json.loads((out/'mapping.json').read_text())
    assert switches==export['switches'] and links==export['links'] and fibs==export['fibs'],'physical hash/candidate/LAG mapping changed'
    assert quality and quality['thresholds']=='0.05/0.1/0.2' and quality['queue_reference_bytes']=='0','nonlegacy calibration leaked into experiment'
    assert all(background[r['flowid']]=={r['physical_index']} for r in mapping),'actual ECMP differs from frozen hash prediction'
    physical={(int(r['leaf']),int(r['spine']),int(r['member'])):r['up'] for r in export['links']}
    assert all(background_queues[r['flowid']]=={physical[r['source_leaf'],r['target_spine'],r['physical_member']]}
               for r in mapping),'hash index does not correspond to the requested physical member'
    return dict(scene=scene,mode=mode,command=c,traffic_sha256=sha(cm),expected_flows=len(mapping)+4,
        completed=len(done),wall_seconds=time.monotonic()-before,
        environment={k:env[k] for k in ('HTSIM_CONFLICT_TRACE_FLOWS','HTSIM_CONFLICT_ROUTE_FLOWS','HTSIM_FABRIC_AUDIT','HTSIM_CONFLICT_PORT_AUDIT')})

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    p.add_argument('--shadow-scene',type=int,choices=(1,2,3));args=p.parse_args();out=args.output.resolve()
    if args.shadow_scene:
        manifest=json.loads((out/'manifest.json').read_text());assert sha(BINARY)==manifest['binary_sha256']
        assert sha(BASE)==manifest['inherited_manifest_sha256']
        assert sha(out/'mapping.json')==manifest['mapping_sha256']
        assert sha(out/f'scene{args.shadow_scene}.cm')==manifest['inputs_sha256'][str(args.shadow_scene)]
        frozen=next(c for c in manifest['planned_commands']
                    if c[c.index('-mrc_glb_experiment')+1]=='H' and
                    Path(c[c.index('-tm')+1]).name==f'scene{args.shadow_scene}.cm')
        assert sha(Path(frozen[frozen.index('-topo')+1]))==manifest['topology_sha256']
        mapping=json.loads((out/'mapping.json').read_text())['mappings'][str(args.shadow_scene)]
        result=run_cell(out,frozen,out/f'scene{args.shadow_scene}.cm',mapping,args.shadow_scene,'H-shadow')
        manifest['cells'].append(result);(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(result);return
    out.mkdir(parents=True,exist_ok=False);base,inputs,mappings=prepare(out)
    topo=Path(base[base.index('-topo')+1]);manifest=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),ecmp_mapper_sha256=sha(HASH),topology_sha256=sha(topo),inherited_manifest=str(BASE),inherited_manifest_sha256=sha(BASE),
        mapping_sha256=sha(out/'mapping.json'),seed=13,cells=[])
    manifest['inputs_sha256']={str(scene):sha(cm) for scene,cm in inputs.items()}
    manifest['planned_commands']=[command(base,inputs[s],out/f'scene{s}'/m/'logout.dat',m)
                                   for s in (1,2,3) for m in ('H','HG')]
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    for scene in (1,2,3):
        for mode in ('H','HG'):
            result=run_cell(out,base,inputs[scene],mappings[scene],scene,mode);manifest['cells'].append(result)
            (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps(result),flush=True)
    assert sha(BINARY)==manifest['binary_sha256'],'binary changed during experiment'

if __name__=='__main__':main()
