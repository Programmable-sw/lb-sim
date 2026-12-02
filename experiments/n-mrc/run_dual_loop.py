"""Fixed A1/A2/A3/B paired experiment; complete stream aggregation, bounded disk."""
import argparse,gzip,hashlib,json,os,subprocess,time
from collections import Counter,defaultdict
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,HASH,sha,command
from analyze_mrc_glb_conflict import row
from run_dynamic_hotspot_check import STATIC,FINAL_TAGS

def flows_for(scene,phase,nics,salts,fib,mapper):
    dests=4 if scene=='A' else 8
    fs=[dict(id=1+dests*i+j,src=nics[0,i],dst=nics[4,j],start=0,size=(8 if scene=='A' else 4)<<20,background=False)
        for i in range(4) for j in range(dests)]
    fid=1000
    for wave in range(4):
        for i,(leaf,nic) in enumerate((l,n) for l in (1,2,3,5) for n in (0,1)):
            entropy=None
            while entropy is None:
                fid+=1
                for ent in range(8):
                    if mapper(fid,ent,salts[leaf])==fib[leaf,0]:entropy=ent;break
            fs.append(dict(id=fid,src=nics[leaf,nic],dst=nics[4,8+i],start=(phase+30*wave)*1000000,
                size=128<<10,background=True,wave=wave,spine=0,member=0,entropy=entropy,index=fib[leaf,0]))
    return fs

def normal_command(base,cm,out,mode):
    c=command(base,cm,out,mode)
    while '-experiment_downlink' in c:
        i=c.index('-experiment_downlink');del c[i:i+5]
    assert not any(x.startswith('-mrc_qa_no_cut') for x in c)
    return c

def expected_p0(candidates,k=4):
    avail=[r for r in candidates.values() if r['available']]
    if 0 not in candidates or not candidates[0]['available']:return 0.
    level=candidates[0]['level'];better=sum(r['level']<level for r in avail);equal=sum(r['level']==level for r in avail)
    slots=min(k,len(avail))
    return min(1.,max(0.,(slots-better)/equal))/slots if slots else 0.

class Audit:
    def __init__(self,flows,mode,phase,spines):
        self.inputs={f['id']:f for f in flows};self.fg={f['id'] for f in flows if not f['background']}
        self.mode=mode;self.phase=phase;self.spines=spines;self.final=[];self.flows={}
        self.sends={};self.routes={};self.marks=defaultdict(list);self.candidates=defaultdict(dict);self.top={}
        self.feedback={};self.ev_origins={};self.bad_skip={};self.Q=defaultdict(Counter)
        self.bins=defaultdict(Counter);self.wait_state={};self.cwnd={};self.cuts={};self.interrupts={}
        self.cut_events=[];self.interruption_events=[];self.samples=[];self.sample_counts=Counter();self.counts=Counter()
        self.edges=[];self.gcn=[];self.profiles=[];self.level_changes=[];self.prev_p={}
        self.qa={};self.skip_events=[];self.remap_feedback=[];self.bg_paths=Counter();self.meta={};self.last_new={}
        self.queuefirst={};self.actual_links=[];self.retx=None;self.bounded_cap=4000

    def sample(self,kind,r):
        key=(kind,r.get('flow_id',r.get('flowid',0)),r.get('time_ps',r.get('ts_ps',0))//1000000)
        if len(self.samples)<self.bounded_cap and self.sample_counts[key]<1:
            self.samples.append(dict(tag=kind,**r));self.sample_counts[key]+=1
    def advance(self,fid,t):
        if fid not in self.wait_state:self.wait_state[fid]=(t,0);return
        last,mask=self.wait_state[fid];dt=t-last;assert dt>=0
        self.Q[fid]['wait_mask_'+str(mask)]+=dt
        if mask==1:
            cut=self.cuts.get(fid)
            if cut and self.cwnd.get(fid,0)<cut['cwnd_before']:
                self.Q[fid]['after_cut_cwnd_ps']+=dt
                if cut.get('feedback',{}).get('remapped_to_S0_marked'):
                    self.Q[fid]['after_remap_cut_cwnd_ps']+=dt
            intr=self.interrupts.get(fid)
            if intr:self.Q[fid]['after_FI_interrupt_cwnd_ps']+=dt
        self.wait_state[fid]=(t,mask)

    def consume(self,line):
        line=line.lstrip('.');tag=line.split(' ',1)[0];self.counts['stdout_lines']+=1
        if line.startswith('New: '):
            import re
            self.retx=int(re.search(r'Rtx: (\d+)',line)[1]);return
        if tag in FINAL_TAGS or tag.startswith('Dual') or tag.startswith('GLB_AUDIT'):
            r=row(line)
            if tag=='A2aFlow':self.flows[r['flow_id']]=r
            if tag in ('ConflictCompletion','RoceDiag','SharedBufferDiag','ConflictQaConfig','GlbQualityConfig','ConflictConfig'):self.meta[tag]=r
            if tag=='ExperimentDownlink':raise AssertionError('restricted link leaked')
            if tag=='ConflictLink':self.actual_links.append(r)
            if tag in ('DualQueueEdge','DualEcnFirst'):
                self.edges.append(dict(kind=tag,**r))
                if tag=='DualEcnFirst':self.queuefirst[r['port']]=r['time_ps']
            if tag=='DualGcnService':
                if r['port']=='US0->LS_0(0)':self.gcn.append(dict(kind=tag,**r))
                return
            if tag=='DualGlbSample':
                if (self.phase-15)*1000000<=r['time_ps']<=(self.phase+160)*1000000:self.profiles.append(r)
                return
            self.final.append(line.rstrip());return
        if tag=='GLB_GCN':
            r=row(line)
            if r['switch']==0 and r['sender']==0:self.gcn.append(dict(kind=tag,**r))
            return
        if tag not in ('ConflictSend','ConflictRoute','ConflictGlbCandidate','ConflictGlbTop4','ConflictFeedback',
                       'ConflictEvState','ConflictPacketEcn','ConflictNscc','ConflictQa','ConflictWaitTransition'):return
        r=row(line);fid=r.get('flow_id',r.get('flowid'));t=int(r.get('ts_ps',r.get('time_ps',0)))
        if tag=='ConflictRoute' and fid not in self.fg:
            if r['kind']=='data':
                f=self.inputs[fid]
                if r['location']=='source-up':
                    assert r['actual']==f['index'] and r['actual_spine']==0
                    self.bg_paths[fid]+=1
                elif r['queue'].startswith('US'):
                    assert r['queue']=='US0->LS_4(0)';self.counts['background_target_packets']+=1
            return
        if fid not in self.fg:return
        q=self.Q[fid]
        if tag=='ConflictSend':
            self.sends[fid,r['bytePSN'],t]=r
            if r['wire_attempt']==0:self.last_new[fid]=t
        elif tag=='ConflictGlbCandidate':
            self.candidates[fid,r['psn'],r['attempt']][r['spine']]=r
        elif tag=='ConflictGlbTop4':
            self.top[fid,r['psn'],r['attempt']]=r
        elif tag=='ConflictRoute':
            if r['kind']!='data':
                assert r['actual']==r['stable'],'control remapped';self.counts['stable_controls']+=1;return
            if r['location']!='source-up':return
            if self.mode=='H-shadow':assert r['actual']==r['stable'],'shadow remapped'
            key=(fid,r['psn'],r['attempt']);cs=self.candidates.pop(key);p=expected_p0(cs)
            if self.prev_p.get(fid)!=p:
                if (self.phase-10)*1000000<=t<=(self.phase+160)*1000000:
                    self.level_changes.append(dict(time_ps=t,flow_id=fid,p0=p,levels={s:c['level'] for s,c in cs.items()},S0=cs.get(0)))
                self.prev_p[fid]=p
            snap=cs.get(0,{});top=self.top.pop(key,None)
            if top:
                indices=[int(x) for x in str(top['candidates']).strip(',').split(',') if x!='']
                assert r['actual'] in indices and len(indices)==4
            route=dict(r,S0=snap,p0=p,last_bad_skip_ps=self.bad_skip.get(fid),top4=top)
            self.routes[key]=route
            b=self.bins[fid,t//1000000];b['packets']+=1;b['S'+str(r['actual_spine'])]+=1;b['stableS'+str(r['stable_spine'])]+=1;b['p0_sum']+=p
            q['actualS'+str(r['actual_spine'])+'_bytes']+=4160
            q['remapped']+=r['actual']!=r['stable'];q['healthyEV_to_S0']+=r['stable_spine']!=0 and r['actual_spine']==0
            self.sample(tag,r)
        elif tag=='ConflictPacketEcn':self.marks[fid,r['psn'],r['attempt']].append(r)
        elif tag=='ConflictFeedback' and r['kind']=='ACK':
            s=self.sends.get((fid,r['delivered_bytePSN'],r['echoed_ts_ps']));assert s is not None
            key=(fid,s['bytePSN'],s['wire_attempt']);route=self.routes[key]
            assert r['echoed_EV']==s['EV'] and r['echoed_path']==route['actual']
            self.counts['ACK_joined']+=1
            marks=self.marks.get(key,[]);target=any(x['port']=='US0->LS_4(0)' for x in marks)
            fb=dict(flow_id=fid,time_ps=t,psn=s['bytePSN'],attempt=s['wire_attempt'],EV=s['EV'],send_ps=s['ts_ps'],
                stable_spine=route['stable_spine'],actual_spine=route['actual_spine'],ECN=r['ECN'],raw_rtt_ps=r['raw_rtt_ps'],
                raw_qdelay_ps=r['raw_qdelay_before_ps'],marks=marks,S0=route['S0'],p0=route['p0'],last_bad_skip_ps=route['last_bad_skip_ps'],
                remapped_to_S0_marked=bool(route['stable_spine']!=0 and route['actual_spine']==0 and target))
            self.feedback[fid]=fb
            if fb['remapped_to_S0_marked']:self.remap_feedback.append(fb)
        elif tag=='ConflictEvState':
            if r['cause']=='ECN':
                fb=self.feedback.get(fid);self.ev_origins[fid,r['EV']]=fb
            elif r['cause']=='skip_consumed':
                fb=self.ev_origins.get((fid,r['EV']))
                if fb and fb['stable_spine']==0 and any(x['port']=='US0->LS_4(0)' for x in fb['marks']):
                    self.bad_skip[fid]=t;self.skip_events.append(dict(time_ps=t,flow_id=fid,EV=r['EV'],feedback=fb))
        elif tag=='ConflictQa':self.qa[fid,t]=r
        elif tag=='ConflictNscc':
            self.advance(fid,t);self.cwnd[fid]=r['cwnd_after']
            for z in ('MD','QA','FI','fair','proportional'):q[z]+=r[z]
            gain=r['cwnd_after']-r['cwnd_before'];q['growth_bytes']+=max(0,gain);q['shrink_bytes']+=max(0,-gain)
            if r['FI']:q['FI_nominal_bytes']+=r['unique_bytes']*(7/12)
            if gain<0:
                e=dict(r,feedback=self.feedback.get(fid,{}),qa_detail=self.qa.get((fid,t)))
                q['window_drop_events']+=1;q['QA_drop_events' if r['QA'] else 'MD_drop_events' if r['MD'] else 'other_drop_events']+=1
                self.cuts[fid]=e;self.cut_events.append(e)
            if r.get('fast_before') and not r.get('fast_after') or r.get('fast_bytes_before',0)>0 and r.get('fast_bytes_after')==0:
                q['FI_interruptions']+=1;e=dict(r,feedback=self.feedback.get(fid,{}));self.interrupts[fid]=e
                self.interruption_events.append(e)
            self.sample(tag,r)
        elif tag=='ConflictWaitTransition':
            self.advance(fid,t);self.wait_state[fid]=(t,r['mask'])

    def result(self):
        assert set(self.flows)==set(self.inputs)
        for fid in self.fg:
            x=self.flows[fid];self.advance(fid,x['finish_ps']);masks=[int(x) for x in self.flows[fid]['masks'].strip(',').split(',')]
            # Authoritative observer masks, foreground IDs only (background mask0 never mixed).
            self.Q[fid]['independent_cwnd_us']=masks[1]/1e6
            self.Q[fid]['PSN_us']=sum(v for m,v in enumerate(masks) if m&2)/1e6
            self.Q[fid]['PFC_us']=sum(v for m,v in enumerate(masks) if m&4)/1e6
            self.Q[fid]['NIC_busy_us']=sum(v for m,v in enumerate(masks) if m&8)/1e6
            assert abs(self.Q[fid]['wait_mask_1']/1e6-self.Q[fid]['independent_cwnd_us'])<1e-5
            self.Q[fid]['FCT_us']=(x['finish_ps']-x['start_ps'])/1e6
        assert all(self.bg_paths[f['id']]>=32 for f in self.inputs.values() if f['background'])
        assert self.counts['background_target_packets']>=1024
        assert self.meta['ConflictCompletion']['all_done']==len(self.inputs)
        assert self.meta['ConflictQaConfig']['no_cut']==0
        assert self.actual_links and all(int(x['bitrate'])==400000000000 for x in self.actual_links)
        cct=max(self.flows[f]['finish_ps'] for f in self.fg)/1e6
        bgfcts=sorted((x['finish_ps']-x['start_ps'])/1e6 for f,x in self.flows.items() if f not in self.fg)
        return dict(mode=self.mode,foreground_CCT_us=cct,foreground_effective_Gbps=(128<<20)*8/(cct*1000),
            foreground_completed=len(self.fg),background_completed=len(self.inputs)-len(self.fg),
            background_mean_FCT_us=sum(bgfcts)/len(bgfcts),background_P99_FCT_us=bgfcts[-1],
            all_business_last_finish_us=max(x['finish_ps'] for x in self.flows.values())/1e6,
            counters=dict(self.counts),metadata=self.meta,retransmissions=self.retx,
            qp={f:dict(self.Q[f]) for f in sorted(self.fg)},
            source_route_1us=[dict(flow_id=f,bin=b,**v) for (f,b),v in sorted(self.bins.items())],
            queue_edges=self.edges,gcn=self.gcn,remote_samples=self.profiles,expected_probability_changes=self.level_changes,
            bad_EV_skip_consumed=self.skip_events,cuts=self.cut_events,FI_interruptions=self.interruption_events,
            marked_remap_feedback=self.remap_feedback,
            limitations=['FI_nominal_bytes is formula credit before clamp, growth_bytes is actual whole-ACK net increase',
                'post-cut/interrupt cwnd waits are associations, not single-event counterfactual proof',
                'DualQueueEdge thresholds are wire-queue landmarks, not ingress PFC thresholds or exact MMU ECN thresholds'])

def run(out,scene,phase,mode):
    old=json.loads((STATIC/'manifest.json').read_text());mapping=json.loads((STATIC/'mapping.json').read_text())
    nics={(int(x['leaf']),int(x['local'])):int(x['nic']) for x in mapping['nics']};salts={int(x['leaf']):int(x['hash_salt']) for x in mapping['switches']}
    fib={(int(x['leaf']),int(x['spine'])):int(x['index']) for x in mapping['fibs']};spines={int(x['index']):int(x['spine']) for x in mapping['fibs'] if x['leaf']=='0'}
    mapper=lambda fid,e,s:int(subprocess.check_output([str(HASH),str(fid),str(e),str(s),'8'],text=True))
    fs=flows_for(scene,phase,nics,salts,fib,mapper);out.mkdir(parents=True,exist_ok=False)
    lines=[f'{f["src"]}->{f["dst"]} id {f["id"]} start {f["start"]} size {f["size"]}'+(f' lb ecmp cc dcqcn ecmp_entropy {f["entropy"]}' if f['background'] else '') for f in fs]
    cm=out/'input.cm';cm.write_text('Nodes 128\nConnections '+str(len(fs))+'\n'+'\n'.join(lines)+'\n');(out/'flows.json').write_text(json.dumps(fs,indent=2)+'\n')
    base=next(x['command'] for x in old['cells'] if x['label']=='E');cmd=normal_command(base,cm,out/'logout.dat',mode)
    env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
    env.update(HTSIM_CONFLICT_TRACE_FLOWS=','.join(str(f['id']) for f in fs if not f['background']),
        HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in fs),HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',
        HTSIM_A2A_QA_AGGREGATE='1',HTSIM_DUAL_LOOP_AUDIT='1',HTSIM_GLB_TRACE='1',HTSIM_CONFLICT_QA_AUDIT='1')
    manifest=dict(scene=scene,phase_us=phase,mode=mode,seed=13,source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),input_sha256=sha(cm),mapping_sha256=sha(STATIC/'mapping.json'),command=cmd,
        environment={k:v for k,v in env.items() if k.startswith('HTSIM_')},all_links_Gbps=400)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    audit=Audit(fs,mode,phase,spines);digest=hashlib.sha256();nbytes=0;start=time.monotonic()
    proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for data in proc.stdout:digest.update(data);nbytes+=len(data);audit.consume(data.decode())
    except BaseException:proc.terminate();proc.wait();raise
    assert proc.wait()==0
    result=audit.result();assert sha(BINARY)==manifest['binary_sha256']
    actual=[row(l) for l in audit.final if l.startswith('ConflictFib ')]
    assert [{k:str(v) for k,v in x.items()} for x in actual]==mapping['fibs']
    with gzip.open(out/'port_and_final.log.gz','wt') as f:f.write('\n'.join(audit.final)+'\n')
    with gzip.open(out/'events.jsonl.gz','wt') as f:
        for x in audit.samples:f.write(json.dumps(x)+'\n')
    (out/'analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    manifest.update(completed=True,wall_seconds=time.monotonic()-start,stdout_bytes=nbytes,stdout_sha256=digest.hexdigest(),event_samples=len(audit.samples))
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(dict(scene=scene,phase=phase,mode=mode,CCT_us=result['foreground_CCT_us'],
        cc_limited_QPs=sum(x['independent_cwnd_us']>0 for x in result['qp'].values()),cuts=len(audit.cut_events)),ensure_ascii=False),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--cell',choices=('A1','A2','A3','B'));p.add_argument('--mode',choices=('H-shadow','HG'));args=p.parse_args()
    cells=[('A1','A',150),('A2','A',155),('A3','A',160),('B','B',150)]
    for label,scene,phase in cells:
        if args.cell and args.cell!=label:continue
        for mode in ('H-shadow','HG'):
            if args.mode and args.mode!=mode:continue
            run(args.output.resolve()/label/mode,scene,phase,mode)
if __name__=='__main__':main()
