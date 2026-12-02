"""Original unmodified A2A, three cells, compressed aggregate-only evidence."""
import argparse,gzip,hashlib,json,os,re,subprocess,time
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,sha,inherited,command,fields
from run_a2a_qa_factorial import BASE
from analyze_a2a_qa_factorial import read
from analyze_mrc_glb_conflict import row

def validate_metadata(meta,mode,interval,lease,bg,reference):
    cfg=meta['ConflictConfig'];assert cfg['mode']==mode and cfg['endpoint']=='mrc' and cfg['cc']=='nscc'
    assert cfg['controls']=='stable' and cfg['monitor']==int(mode!='H')
    q=meta['GlbQualityConfig'];assert q['profile']=='legacy' and q['thresholds']=='0.05/0.1/0.2' and q['queue_reference_bytes']==0
    g=meta['GlbFeedbackConfig'];assert g['gcn_min_ps']==interval*1000000 and g['remote_lease_ps']==lease*1000000
    assert g['lease_clock']=='generated_at' and g['local_sample_ps']==1000000 and g['util_window_ps']==30000000
    if reference is not None:assert bg==reference,'actual background mapping differs between cells'

class CompressedLog:
    def __init__(self,p):self.p=p
    def open(self):return gzip.open(self.p,'rt')

def feedback_pair(label):
    pairs={'H':(15,30),'HG15':(15,30),'HG30':(30,45),'HG50':(50,70),'HG100':(100,120)}
    if label not in pairs:raise ValueError(label)
    return pairs[label]

def run(out,label):
    out.mkdir(parents=True,exist_ok=False)
    old=json.loads((BASE/'manifest.json').read_text());traffic=BASE/'traffic.cm'
    assert sha(traffic)==old['traffic_sha256']=='227cb7d05863a52000717376721d1e2032a0563114fd63e47d116c9dfb0a477b'
    mode='H' if label=='H' else 'HG';interval,lease=feedback_pair(label)
    c=command(inherited(),traffic,out/'logout.dat',mode)+['-progress_interval_us','1000','-glb_remote_lease_us',str(lease)]
    c[c.index('-glb_gcn_update_us')+1]=str(interval)
    env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
    env.update(HTSIM_A2A_QA_AGGREGATE='1',HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS='')
    siblings=[d for d in out.parent.iterdir() if d!=out and (d/'manifest.json').exists() and json.loads((d/'manifest.json').read_text()).get('completed')]
    for d in siblings:
        previous=json.loads((d/'manifest.json').read_text())
        assert previous['binary_sha256']==sha(BINARY) and previous['input_sha256']==sha(traffic)
    reference=json.loads((siblings[0]/'background_mapping.json').read_text()) if siblings else None
    m=dict(label=label,mode=mode,seed=13,interval_us=interval,lease_us=lease,
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),binary_sha256=sha(BINARY),
        input_path=str(traffic),input_sha256=sha(traffic),inherited_manifest_sha256=sha(BASE/'manifest.json'),
        topology_sha256=sha(c[c.index('-topo')+1]),command=c,environment={k:v for k,v in env.items() if k.startswith('HTSIM_')})
    assert m['topology_sha256']==old['topology_sha256']
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n');digest=hashlib.sha256();bg={};start=time.monotonic();n=0;meta={};links=[]
    proc=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        with gzip.open(out/'aggregate.log.gz','wb',compresslevel=3) as log:
            for raw in proc.stdout:
                log.write(raw);digest.update(raw);n+=len(raw)
                if raw.startswith(b'A2aBackgroundRoute '):
                    r=fields(raw.decode());bg[int(r['flow_id'])]=r
                if raw.startswith((b'ConflictConfig ',b'GlbQualityConfig ',b'GlbFeedbackConfig ')):
                    text=raw.decode();meta[text.split(' ',1)[0]]=row(text)
                if raw.startswith(b'ConflictLink '):links.append(row(raw.decode()))
                if b'progress' in raw.lower() and len(raw)<500:print(label,raw.decode().strip(),flush=True)
    except BaseException:proc.terminate();proc.wait();raise
    assert proc.wait()==0 and sha(BINARY)==m['binary_sha256'] and sha(traffic)==m['input_sha256']
    assert set(bg)==set(range(65025,68225))
    validate_metadata(meta,mode,interval,lease,{str(k):v for k,v in bg.items()},reference)
    assert len(links)==64 and all(l['bitrate']==400000000000 and l['member']==0 for l in links)
    a=read(CompressedLog(out/'aggregate.log.gz'))
    assert a['metrics']['buffer']['overflows']==0,'lossless shared MMU dropped data: do not rank'
    a['metrics']['N4']=sum(f['masks'][1]>0 for f in a['flows'].values() if not f['background'])
    a['metrics']['QP_with_MD']=sum(f['md']>0 for f in a['flows'].values() if not f['background'])
    a['metrics']['QP_with_QA']=sum(f['qa']>0 for f in a['flows'].values() if not f['background'])
    # Trace-free A2A aggregates do not supply packet-to-CC provenance: don't fabricate N1/N2.
    a['limitations']=['A2A uses complete per-QP wait/MD/QA aggregates, no full packet trace; N1/N2 and all-action causal provenance unavailable.',
        'Cross-QP summed waiting is not application wall time; only critical lane/barrier timings establish wall-time effects.']
    with gzip.open(out/'analysis.json.gz','wt') as f:json.dump(a,f,separators=(',',':'))
    (out/'background_mapping.json').write_text(json.dumps(bg,sort_keys=True)+'\n')
    (out/'summary.json').write_text(json.dumps(dict(metrics=a['metrics'],rounds=a['rounds'],limitations=a['limitations']),indent=2)+'\n')
    m.update(completed=True,validated_config=meta,actual_background_mapping_equal=True if reference is not None else None,wall_seconds=time.monotonic()-start,stdout_sha256=digest.hexdigest(),stdout_stream_bytes=n,
        artifact_sha256={k:sha(out/k) for k in ('aggregate.log.gz','analysis.json.gz','summary.json','background_mapping.json')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n');print(label,json.dumps(a['metrics']),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--label',choices=('H','HG15','HG30','HG50','HG100'),required=True);a=p.parse_args()
    run(a.output.resolve()/'W3'/a.label,a.label)
