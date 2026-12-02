"""Frozen W1/W2 real feedback comparison, bounded persistence, no protocol changes."""
import argparse,gzip,hashlib,json,os,re,subprocess,time
from collections import Counter,defaultdict
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,HASH,sha,command
from run_alternating_groups import BASE,phase_paths
from run_dynamic_hotspot_check import STATIC
from run_remote_sync import Observer,percentile
from analyze_mrc_glb_conflict import row

def packet_wire_bytes(size,psn):return min(4096,size-psn+1)+64

def make_input(nics,salts,fib,mapper,dests):
    fs=[dict(id=1+dests*i+j,src=nics[0,i],dst=nics[4,j],start=160000000,size=(32<<20)//dests,background=False)
        for i in range(4) for j in range(dests)]
    pool=[(l,n) for n in range(16) for l in (1,2,3,5,6,7)][:48];fid=1000
    for p in range(16):
        for s in phase_paths(p):
            for i in range(12):
                l,n=pool[s*12+i];e=None
                while e is None:
                    fid+=1
                    for entropy in range(8):
                        if mapper(fid,entropy,salts[l])==fib[l,s]:e=entropy;break
                fs.append(dict(id=fid,src=nics[l,n],dst=nics[4,8+i%8],start=p*80000000,size=150<<10,
                    rate_mbps=25000,background=True,phase=p,spine=s,index=fib[l,s],member=0,entropy=e))
    return fs

class FinalObserver(Observer):
    def __init__(self,fs,mode,interval,lease):
        super().__init__(fs,mode,interval,lease,tracked=(0,1,2,3))
        self.bgarr=defaultdict(Counter);self.bgsend=defaultdict(Counter);self.choices=defaultdict(Counter)
        self.all_candidates={};self.full_feedback=[];self.ev_states=[]

    def consume(self,line):
        l=line.lstrip('.');tag=l.split(' ',1)[0]
        if tag not in ('ConflictRoute','ConflictGlbCandidate','ConflictFeedback','ConflictEvState'):
            return super().consume(line)
        r=row(l);fid=r.get('flowid',r.get('flow_id',0));t=r.get('time_ps',r.get('ts_ps',0))
        if tag=='ConflictRoute' and r['kind']=='data':
            f=self.inputs[fid];wire=packet_wire_bytes(f['size'],r['psn'])
            if fid not in self.fg:
                if r['location']=='source-up':self.bgsend[f['phase'],f['spine'],t//1000000]['bytes']+=wire
                elif r['queue'].startswith('US'):self.bgarr[f['phase'],f['spine'],t//1000000]['bytes']+=wire
            elif r['location']=='source-up':
                key=(fid,r['psn'],r['attempt']);b=self.choices[fid,t//10000000]
                b['packets']+=1;b['S'+str(r['actual_spine'])]+=1;b['stable_S'+str(r['stable_spine'])]+=1
                if self.mode=='H':
                    assert r['stable']==r['actual']
                    self.routes[key]=dict(r,profiles={},p={},chosen_wire_q=0,healthy_ev=False,remapped=False,chosen_category='unobserved_H',skip=None)
                    self.q[fid]['packets']+=1;self.q[fid]['wire_S'+str(r['actual_spine'])]+=wire
                    return
                self.all_candidates[key]=dict(self.cands[key])
        elif tag=='ConflictEvState':self.ev_states.append(r)
        before=len(self.target_feedback)
        super().consume(line)
        if tag=='ConflictFeedback' and fid in self.fg:
            fb=self.lastfb.get(fid,{})
            if fb.get('time_ps')==t:
                self.q[fid]['healthy_path_ACKs']+=int(fb['actual']>=4)
            if len(self.target_feedback)>before:
                key=(fid,fb['psn'],fb['attempt'])
                self.full_feedback.append(dict(fb,candidates=self.all_candidates.get(key,{})))

    def result(self):
        a=super().result();a['foreground_CCT_us']-=160
        a['foreground_Gbps']=(128<<20)*8/(a['foreground_CCT_us']*1000)
        a.update(background_arrival_1us=[dict(phase=p,spine=s,bin=b,**v) for (p,s,b),v in sorted(self.bgarr.items())],
            background_source_1us=[dict(phase=p,spine=s,bin=b,**v) for (p,s,b),v in sorted(self.bgsend.items())],
            source_choices_10us=[dict(flow_id=f,bin=b,**v) for (f,b),v in sorted(self.choices.items())],
            linked_feedback_full_candidates=self.full_feedback,all_flow_completion=self.flows,EV_state_events=self.ev_states)
        a['limitations'][3]='Complete foreground decision/ACK aggregation; state/probability changes cover S0..S3. H does not synthesize GLB state.'
        return a

def run(out,workload,label):
    mapping=json.loads((STATIC/'mapping.json').read_text());base=json.loads(BASE.read_text())
    nics={(int(r['leaf']),int(r['local'])):int(r['nic']) for r in mapping['nics']}
    salts={int(r['leaf']):int(r['hash_salt']) for r in mapping['switches']}
    fib={(int(r['leaf']),int(r['spine'])):int(r['index']) for r in mapping['fibs']}
    mapper=lambda f,e,s:int(subprocess.check_output([str(HASH),str(f),str(e),str(s),'8'],text=True))
    fs=make_input(nics,salts,fib,mapper,4 if workload=='W1' else 8)
    mode='H' if label=='H' else 'H-shadow' if label.startswith('S') else 'HG'
    interval=int(re.search(r'\d+',label)[0]) if label!='H' else 15;lease={15:30,30:45,60:80,100:120}[interval]
    out.mkdir(parents=True,exist_ok=False);cm=out/'input.cm';lines=[]
    for f in fs:
        text=f'{f["src"]}->{f["dst"]} id {f["id"]} start {f["start"]} size {f["size"]}'
        if f['background']:text+=f' lb ecmp cc dcqcn ecmp_entropy {f["entropy"]} rate_mbps {f["rate_mbps"]}'
        lines.append(text)
    cm.write_text('Nodes 128\nConnections '+str(len(fs))+'\n'+'\n'.join(lines)+'\n')
    (out/'flows.json').write_text(json.dumps(fs,indent=2)+'\n')
    c=command(base['command'],cm,out/'logout.dat',mode)
    for k,v in (('-glb_gcn_update_us',interval),('-glb_remote_lease_us',lease)):
        if k in c:c[c.index(k)+1]=str(v)
        else:c.extend([k,str(v)])
    assert '-experiment_downlink' not in c and not any(x.startswith('-mrc_qa_no_cut') for x in c)
    env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
    env.update(HTSIM_CONFLICT_TRACE_FLOWS=','.join(str(f['id']) for f in fs if not f['background']),
        HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in fs),HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',
        HTSIM_A2A_QA_AGGREGATE='1',HTSIM_DUAL_LOOP_AUDIT='1',HTSIM_GLB_SYNC_AUDIT='1',HTSIM_GLB_TRACE='0',HTSIM_CONFLICT_QA_AUDIT='1')
    m=dict(workload=workload,label=label,mode=mode,interval_us=interval,lease_us=lease,seed=13,
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),input_sha256=sha(cm),mapping_sha256=sha(STATIC/'mapping.json'),
        topology_sha256=sha(c[c.index('-topo')+1]),inherited_manifest_sha256=sha(BASE),command=c,
        environment={k:v for k,v in env.items() if k.startswith('HTSIM_')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n');obs=FinalObserver(fs,mode,interval,lease)
    obs.index_spine_inverse={int(f['spine']):int(f['index']) for f in mapping['fibs'] if f['leaf']=='0'}
    start=time.monotonic();digest=hashlib.sha256();n=0
    proc=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for raw in proc.stdout:digest.update(raw);n+=len(raw);obs.consume(raw.decode())
    except BaseException:proc.terminate();proc.wait();raise
    assert proc.wait()==0;a=obs.result();assert sha(BINARY)==m['binary_sha256']
    links=[row(l) for l in obs.final if l.startswith('ConflictLink ')];assert len(links)==64 and all(r['bitrate']==400000000000 and r['member']==0 for r in links)
    assert a['metadata']['GlbQualityConfig']['thresholds']=='0.05/0.1/0.2'
    assert a['metadata']['GlbQualityConfig']['queue_reference_bytes']==0
    assert set(obs.flows)==set(obs.inputs)
    for f in fs:
        if f['background']:assert obs.paths[f['id'],'source']==obs.paths[f['id'],'target']==38
    with gzip.open(out/'analysis.json.gz','wt') as f:json.dump(a,f,separators=(',',':'))
    with gzip.open(out/'port_and_final.log.gz','wt') as f:f.write('\n'.join(obs.final)+'\n')
    with gzip.open(out/'events.jsonl.gz','wt') as f:
        for e in obs.events:f.write(json.dumps(e)+'\n')
    m.update(completed=True,wall_seconds=time.monotonic()-start,stdout_sha256=digest.hexdigest(),stdout_stream_bytes=n,
        artifact_sha256={name:sha(out/name) for name in ('input.cm','flows.json','analysis.json.gz','port_and_final.log.gz','events.jsonl.gz')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    print(json.dumps(dict(workload=workload,label=label,CCT_us=a['foreground_CCT_us'],N={k:len(v) for k,v in a['N'].items()},wall_seconds=m['wall_seconds'])),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--workload',choices=('W1','W2'),required=True)
    p.add_argument('--label',choices=('H','S100','S15','HG15','HG100','HG30','HG60','S30','S60'),required=True);args=p.parse_args()
    run(args.output.resolve()/args.workload/args.label,args.workload,args.label)
