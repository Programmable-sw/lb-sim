"""Fixed staged physical-capacity experiment. Never searches loads/thresholds/seeds."""
import argparse
import gzip
import json
import os
from pathlib import Path
import subprocess
import time
from run_mrc_glb_conflict import ROOT,BINARY,HASH,BASE,sha,inherited,command,fields

def foreground(nics,width):
    return [dict(id=1+i*width+j,src=nics[0,i],dst=nics[4,j],start=0,size=8<<20,background=False)
            for i in range(width) for j in range(width)]

def background(nics,salts,indices,mapper):
    result=[];fid=1000
    for i,(leaf,nic) in enumerate((l,n) for l in (1,2,3,5) for n in (0,1)):
        entropy=None
        while entropy is None:
            fid+=1
            for ent in range(8):
                if mapper(fid,ent,salts[leaf])==indices[leaf]:entropy=ent;break
        result.append(dict(id=fid,src=nics[leaf,nic],dst=nics[4,4+i],start=0,size=8<<20,
            background=True,rate_mbps=20000,entropy=entropy,spine=0,member=0,index=indices[leaf]))
    return result

def cm_text(flows):
    lines=[]
    for f in flows:
        s=f'{f["src"]}->{f["dst"]} id {f["id"]} start {f["start"]} size {f["size"]}'
        if f['background']:s+=f' lb ecmp cc dcqcn rate_mbps {f["rate_mbps"]} ecmp_entropy {f["entropy"]}'
        lines.append(s)
    return f'Nodes 128\nConnections {len(lines)}\n'+'\n'.join(lines)+'\n'

def run_logged(c,log,env):
    start=time.monotonic()
    with gzip.open(log,'wb',compresslevel=3) as f:
        p=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        while True:
            block=p.stdout.read(65536)
            if not block:break
            f.write(block)
        result=p.wait()
    assert result==0,f'exit {result}; see {log}'
    return time.monotonic()-start

def prepare(out):
    base=inherited()+['-progress_interval_us','1000']
    probe=out/'mapping_probe.cm';probe.write_text('Nodes 128\nConnections 1\n0->64 id 1 start 2000000 size 4096\n')
    c=command(base,probe,out/'mapping_probe.dat','H',1)
    p=subprocess.run(c,cwd=ROOT,capture_output=True,text=True,timeout=30,
        env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS=''))
    assert p.returncode==0,p.stdout[-1000:]
    with gzip.open(out/'mapping_probe.log.gz','wt') as f:f.write(p.stdout+p.stderr)
    rows=lambda tag:[fields(l) for l in p.stdout.splitlines() if l.startswith(tag+' ')]
    nics={(int(r['leaf']),int(r['local'])):int(r['nic']) for r in rows('ConflictNic')}
    salts={int(r['leaf']):int(r['hash_salt']) for r in rows('ConflictSwitch')}
    fibs=rows('ConflictFib');links=rows('ConflictLink')
    assert len(nics)==128 and len(fibs)==64 and len(links)==64
    assert all(r['member']=='0' and r['bitrate']=='400000000000' for r in links)
    indices={int(r['leaf']):int(r['index']) for r in fibs if r['spine']=='0'}
    mapper=lambda fid,e,s:int(subprocess.check_output([str(HASH),str(fid),str(e),str(s),'8'],text=True))
    low=foreground(nics,2);medium=foreground(nics,4)+background(nics,salts,indices,mapper)
    for name,flows in [('low',low),('medium',medium)]:
        (out/f'{name}.cm').write_text(cm_text(flows))
        (out/f'{name}_flows.json').write_text(json.dumps(flows,indent=2)+'\n')
    (out/'mapping.json').write_text(json.dumps(dict(nics=rows('ConflictNic'),switches=rows('ConflictSwitch'),
        fibs=fibs,links=links,probe_command=c),indent=2)+'\n')
    return base

def run_cell(out,base,stage,label,mode,rate,manifest):
    flows=json.loads((out/f'{stage}_flows.json').read_text());d=out/label;d.mkdir(exist_ok=False)
    fg=[f['id'] for f in flows if not f['background']]
    c=command(base,out/f'{stage}.cm',d/'logout.dat',mode)+['-experiment_downlink','0','4','0',str(rate)]
    env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS=','.join(map(str,fg)),
        HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in flows),HTSIM_A2A_QA_AGGREGATE='1',
        HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1')
    entry=dict(label=label,stage=stage,mode=mode,downlink_mbps=rate,command=c,
        input_sha256=sha(out/f'{stage}.cm'),environment={k:v for k,v in env.items() if k.startswith('HTSIM_')})
    manifest['planned']=entry;(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    entry['wall_seconds']=run_logged(c,d/'logout.log.gz',env)
    done=set();bg={f['id']:set() for f in flows if f['background']};overrides=0;controls=0
    real_feedback=0;cfg=None;completion=None;last_meta={}
    with gzip.open(d/'logout.log.gz','rt') as log:
        for l in log:
            l=l.lstrip('.')
            tag=l.split(' ',1)[0]
            if tag not in ('A2aFlow','ConflictRoute','ConflictFeedback','ExperimentDownlink','ConflictCompletion','RoceDiag','SharedBufferDiag','GlbQualityConfig'):continue
            r=fields(l)
            if tag=='A2aFlow':done.add(int(r['flow_id']))
            elif tag=='ExperimentDownlink':cfg=r
            elif tag=='ConflictCompletion':completion=r
            elif tag=='ConflictFeedback':real_feedback+=r.get('kind')=='ACK'
            elif tag=='GlbQualityConfig':assert r['thresholds']=='0.05/0.1/0.2' and r['queue_reference_bytes']=='0'
            elif tag=='ConflictRoute' and r['location']=='source-up':
                fid=int(r['flowid'])
                if fid in bg and r['kind']=='data':bg[fid].add(int(r['actual_spine']))
                elif fid in fg:
                    if r['kind']=='data':overrides+=r['actual']!=r['stable']
                    else:assert r['actual']==r['stable'];controls+=1
            else:last_meta[tag]=r
    assert done=={f['id'] for f in flows} and int(completion['all_done'])==len(flows)
    assert cfg['down_bps']==str(rate*1000000) and cfg['up_bps']=='400000000000' and cfg['matched']=='1'
    assert controls and real_feedback
    if mode!='HG':assert overrides==0
    assert all(s=={0} for s in bg.values()),'background physical mapping differs from frozen hash'
    if stage=='low':
        assert all(int(last_meta['RoceDiag'][k])==0 for k in ('rtos','ooo_bitmap_overflows'))
        assert int(last_meta['SharedBufferDiag']['overflows'])==0
    assert sha(BINARY)==manifest['binary_sha256']
    entry.update(completed=len(done),remapped=overrides,controls_stable=controls,background_physical_path_verified=True)
    manifest['cells'].append(entry);manifest.pop('planned',None)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'PASS {label} {mode} down={rate}Mbps all{len(done)} complete remapped={overrides}',flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    p.add_argument('--stage',choices=('low','medium','shadow'),required=True);args=p.parse_args();out=args.output.resolve()
    if args.stage=='low':
        out.mkdir(parents=True,exist_ok=False);base=prepare(out)
        topo=Path(base[base.index('-topo')+1])
        manifest=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            binary_sha256=sha(BINARY),mapper_sha256=sha(HASH),inherited_manifest=str(BASE),inherited_manifest_sha256=sha(BASE),
            topology_sha256=sha(topo),input_hashes={n:sha(out/f'{n}.cm') for n in ('low','medium')},
            base_command=base,seed=13,cells=[])
        cells=[('A','H',400000),('B','HG',400000),('C','H',200000),('D','HG',200000)]
    else:
        manifest=json.loads((out/'manifest.json').read_text());base=manifest['base_command']
        assert sha(BINARY)==manifest['binary_sha256'] and sha(BASE)==manifest['inherited_manifest_sha256']
        assert all(sha(out/f'{n}.cm')==h for n,h in manifest['input_hashes'].items())
        assert {c['label'] for c in manifest['cells']} >= set('ABCD'),'low-load gates not complete'
        cells=[('E','H',200000),('F','HG',200000),('E0','H',400000),('F0','HG',400000)] if args.stage=='medium' else [('E-shadow','H-shadow',200000)]
    for label,mode,rate in cells:run_cell(out,base,'low' if args.stage=='low' else 'medium',label,mode,rate,manifest)
if __name__=='__main__':main()
