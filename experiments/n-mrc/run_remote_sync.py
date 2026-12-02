"""Frozen real-GCN treatments; exhaustive streaming counters, bounded evidence on disk."""
import argparse,gzip,hashlib,json,os,re,subprocess,time
from collections import Counter,defaultdict
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,sha,command
from run_dynamic_hotspot_check import FINAL_TAGS,STATIC
from analyze_mrc_glb_conflict import row

HIST=ROOT/'experiments/n-mrc/output/dynamic_hotspot_H_8mib_seed13_20261018'
BINPUT=ROOT/'experiments/n-mrc/output/dual_loop_seed13_20261019/B/H-shadow'
KMIN=102400;KMAX=409600;BUFFER=20<<20;TARGET=5000000

def category(c):
    if c['wire_q']<KMAX:return 'healthy_now'
    if not c['fresh']:return 'C_expired'
    if c['remote_q']*BUFFER>=KMIN:return 'B_known_hot'
    if c['remote_generated_ps']<c['hot_start_ps']:return 'A_stale_low'
    return 'low_current_sample'

def probability(cs,s):
    if s not in cs or not cs[s]['available']:return 0.
    a=[c for c in cs.values() if c['available']];level=cs[s]['level'];k=min(4,len(a))
    return min(1.,max(0.,(k-sum(c['level']<level for c in a))/sum(c['level']==level for c in a)))/k if k else 0.

def feedback_context(r,fb):
    return fb if r['call']=='ack' and r['ts_ps']==fb.get('time_ps') and r['bytePSN']==fb.get('psn') else {}

def percentile(xs,p):
    return sorted(xs)[max(0,min(len(xs)-1,int(len(xs)*p+.999999)-1))] if xs else 0

class Observer:
    def __init__(self,fs,mode,interval,lease,tracked=(0,1)):
        self.inputs={f['id']:f for f in fs};self.fg={f['id'] for f in fs if not f['background']}
        self.mode=mode;self.interval=interval;self.lease=lease
        self.q=defaultdict(Counter);self.bins=defaultdict(Counter);self.cands=defaultdict(dict);self.top={}
        self.sends={};self.routes={};self.marks=defaultdict(list);self.lastfb={};self.ev_feedback={};self.skip={}
        self.flows={};self.meta={};self.final=[];self.paths=Counter();self.counts=Counter();self.retx=None
        self.ev_events=[];self.gcn=[];self.remote=[];self.cross=[];self.changes=[];self.prev={}
        self.events=[];self.event_counts=Counter();self.delays=defaultdict(list);self.ewma=defaultdict(list)
        self.age=defaultdict(Counter);self.waits={};self.waitsegments=[];self.ccstate={};self.lastcut={};self.fi_active={}
        self.target_feedback=[];self.cuts=[];self.qa={};self.next_sends={};self.N={n:set() for n in ('N1','N2','N3','N4')}
        self.tracked=tracked

    def sample(self,tag,r):
        t=r.get('time_ps',r.get('ts_ps',0));fid=r.get('flow_id',r.get('flowid',0))
        # Independent cap for every tag/QP/30us wave, not a global pre-disturbance cap.
        key=(tag,fid,int(t)//30000000)
        if self.event_counts[key]<2 and len(self.events)<16000:
            self.events.append(dict(tag=tag,**r));self.event_counts[key]+=1

    def wait_advance(self,fid,t):
        old,mask=self.waits.get(fid,(t,0));assert t>=old
        if mask==1 and t>old:
            self.q[fid]['independent_cwnd_ps']+=t-old
            self.waitsegments.append(dict(flow_id=fid,start_ps=old,end_ps=t,state=self.ccstate.get(fid),last_cut=self.lastcut.get(fid)))
        self.waits[fid]=(t,mask)

    def consume(self,line):
        l=line.lstrip('.');tag=l.split(' ',1)[0];self.counts['lines']+=1
        if l.startswith('New: '):self.retx=int(re.search(r'Rtx: (\d+)',l)[1]);return
        if tag in FINAL_TAGS or tag.startswith(('GLB_AUDIT','Dual','Sync')) or tag=='GlbFeedbackConfig':
            r=row(l)
            if tag=='DualGlbSample':
                if r['time_ps']<=3000000000:self.remote.append(r)
                return
            if tag=='DualGcnService':
                if r['port'] in tuple(f'US{s}->LS_0(0)' for s in self.tracked):self.gcn.append(dict(tag=tag,**r))
                return
            if tag=='SyncQueueCross':
                if r['port'] in tuple(f'US{s}->LS_4(0)' for s in self.tracked):self.cross.append(r)
                return
            if tag=='A2aFlow':self.flows[r['flow_id']]=r
            if tag in ('RoceDiag','SharedBufferDiag','NsccDiag','ConflictCompletion','ExperimentDownlink','GlbQualityConfig','ConflictQaConfig','GlbFeedbackConfig'):
                self.meta[tag]=r
            self.final.append(l.rstrip());return
        if tag=='GLB_GCN':
            r=row(l)
            if r['switch']==0 and r['sender'] in self.tracked:self.gcn.append(dict(tag=tag,**r))
            return
        if tag not in ('ConflictSend','ConflictRoute','ConflictFeedback','ConflictEvState','ConflictPacketEcn','ConflictNscc','ConflictGlbCandidate','ConflictGlbTop4','ConflictWaitTransition','ConflictQa'):return
        r=row(l);fid=r.get('flow_id',r.get('flowid',0));t=r.get('ts_ps',r.get('time_ps',0))
        if fid not in self.fg:
            if tag=='ConflictRoute' and r['kind']=='data':
                f=self.inputs[fid]
                if r['location']=='source-up':
                    assert r['actual']==f['index'] and r['actual_spine']==f['spine'];self.paths[fid,'source']+=1
                elif r['queue'].startswith('US'):
                    assert r['queue']==f'US{f["spine"]}->LS_4(0)';self.paths[fid,'target']+=1
            return
        q=self.q[fid]
        if tag=='ConflictSend':self.sends[fid,r['bytePSN'],t]=r
        elif tag=='ConflictGlbCandidate':self.cands[fid,r['psn'],r['attempt']][r['spine']]=r
        elif tag=='ConflictGlbTop4':self.top[fid,r['psn'],r['attempt']]=r
        elif tag=='ConflictRoute':
            if r['kind']!='data':
                assert r['actual']==r['stable'];self.counts['stable_control_routes']+=1;return
            if r['location']!='source-up':return
            if self.mode=='H-shadow':assert r['actual']==r['stable']
            key=(fid,r['psn'],r['attempt']);cs=self.cands.pop(key);assert len(cs)==8
            top=self.top.pop(key,None);chosen=r['actual_spine'];stable=r['stable_spine']
            if top:
                indices=[int(x) for x in str(top['candidates']).strip(',').split(',') if x!='']
                assert len(indices)==4 and r['actual'] in indices
            else:indices=[]
            r=dict(r,profiles={s:cs[s] for s in self.tracked},p={s:probability(cs,s) for s in self.tracked},
                stable_wire_q=cs[stable]['wire_q'],chosen_wire_q=cs[chosen]['wire_q'],
                chosen_category=category(cs[chosen]),skip=self.skip.get((fid,chosen)),
                healthy_ev=cs[stable]['wire_q']<KMIN,remapped=chosen!=stable)
            self.routes[key]=r;q['packets']+=1;q['wire_S'+str(chosen)]+=4160;q['remapped']+=r['remapped']
            if r['remapped'] and r['healthy_ev'] and r['chosen_wire_q']>=KMAX:
                self.N['N1'].add(fid);q['N1_packets']+=1;q[r['chosen_category']+'_remap']+=1
            for s in self.tracked:
                c=cs[s];cat=category(c);p=probability(cs,s);b=self.bins[fid,t//10000000,s]
                b['decisions']+=1;b['stable']+=stable==s;b['actual']+=chosen==s;b['expected_p_sum']+=p
                b[cat]+=1;b['fresh']+=c['fresh']
                if top:
                    # Physical FIB index-to-spine comes from the exported route candidates below in runner.
                    b['Top4_contains']+=self.index_spine_inverse[s] in indices
                age=t-c['remote_generated_ps'];bucket=next((bound for bound in (1000000,5000000,15000000,30000000,60000000,100000000,120000000) if age<=bound),10**15)
                self.age[s][bucket]+=1;b['age_ps_sum']+=age;b['age_max_ps']=max(b['age_max_ps'],age)
                sk=self.skip.get((fid,s))
                if sk and sk['time_ps']>=c['hot_start_ps'] and sk['time_ps']<t:
                    b['after_same_episode_skip']+=1
                    if chosen==s:b['chosen_after_same_episode_skip']+=1
                signature=(p,c['fresh'],c['remote_version'],cat)
                if self.prev.get((fid,s))!=signature:
                    self.changes.append(dict(flow_id=fid,spine=s,time_ps=t,p=p,profile=c))
                    self.prev[fid,s]=signature
            if r['remapped'] and r['chosen_wire_q']>=KMAX:self.sample('hot_remap',r)
        elif tag=='ConflictPacketEcn':self.marks[fid,r['psn'],r['attempt']].append(r)
        elif tag=='ConflictFeedback' and r['kind']=='ACK':
            send=self.sends.get((fid,r['delivered_bytePSN'],r['echoed_ts_ps']))
            if send is None:self.counts['ACK_unmatched']+=1;return
            key=(fid,send['bytePSN'],send['wire_attempt']);rt=self.routes.get(key)
            if rt is None:self.counts['ACK_route_missing']+=1;return
            assert r['echoed_EV']==send['EV'] and r['echoed_path']==rt['actual']
            self.counts['ACK_joined']+=1
            marks=self.marks.get(key,[]);sp=rt['actual_spine'];target=any(x['port']==f'US{sp}->LS_4(0)' for x in marks)
            high=r['raw_qdelay_before_ps']>=TARGET;hot=rt['chosen_wire_q']>=KMAX
            fb=dict(flow_id=fid,time_ps=t,psn=send['bytePSN'],attempt=send['wire_attempt'],EV=send['EV'],send_ps=send['ts_ps'],
                lookup_ps=rt['time_ps'],stable=rt['stable_spine'],actual=sp,ECN=r['ECN'],delay_ps=r['raw_qdelay_before_ps'],
                RTT_ps=r['raw_rtt_ps'],remapped=rt['remapped'],healthy_ev=rt['healthy_ev'],hot=hot,target_mark=target,
                category=rt['chosen_category'],skip=rt['skip'],profile=rt['profiles'].get(sp),probability=rt['p'].get(sp))
            self.lastfb[fid]=fb
            q['ACKs']+=1;q['ECN']+=r['ECN'];q['delay_ge_target']+=high;q['ACK_S'+str(sp)]+=1;q['ECN_S'+str(sp)]+=r['ECN']
            self.delays[fid,'all'].append(fb['delay_ps']);self.delays[fid,sp].append(fb['delay_ps'])
            if fb['remapped'] and fb['healthy_ev'] and hot:
                q['N1_ACKs']+=1;q['N1_ECN']+=target;q['N1_high_delay']+=high
                if target or high:self.N['N2'].add(fid);q['N2_ACKs']+=1
            if fb['remapped'] and target:q['all_remap_target_ECN']+=1
            if fb['remapped'] and fb['healthy_ev'] and hot and (target or high):
                self.target_feedback.append(fb)
        elif tag=='ConflictEvState':
            if r['cause']=='ECN':
                fb=self.lastfb.get(fid,{})
                if fb.get('time_ps')==t and fb.get('EV')==r['EV']:self.ev_feedback[fid,r['EV']]=fb
            elif r['cause']=='skip_consumed':
                fb=self.ev_feedback.get((fid,r['EV']))
                if fb and fb['target_mark']:
                    e=dict(flow_id=fid,time_ps=t,EV=r['EV'],origin=fb,stable=fb['stable'],actual=fb['actual'])
                    self.ev_events.append(e)
                    if fb['stable']==fb['actual']:self.skip[fid,fb['stable']]=e
                    else:q['healthy_EV_skipped_after_remap_ECN']+=1
        elif tag=='ConflictQa':self.qa[fid,t]=r
        elif tag=='ConflictNscc':
            self.wait_advance(fid,t);self.ccstate[fid]=r
            ctx=feedback_context(r,self.lastfb.get(fid,{}))
            for z in ('MD','QA','FI','fair','proportional'):q[z]+=r[z]
            gain=r['cwnd_after']-r['cwnd_before'];q['growth_bytes']+=max(0,gain);q['cut_bytes']+=max(0,-gain)
            q['min_cwnd']=min(q.get('min_cwnd',r['cwnd_after']),r['cwnd_after']);q['max_cwnd']=max(q.get('max_cwnd',0),r['cwnd_after'])
            q['max_inflight']=max(q.get('max_inflight',0),r['inflight_after'])
            if r['call']=='ack':
                self.ewma[fid].append(r['smooth_qdelay_after_ps'])
                q['ECN_raw_high']=q['ECN_raw_high']+int(bool(r['ECN']) and r['raw_qdelay_ps']>=TARGET)
                q['ECN_raw_EWMA_high']+=int(bool(r['ECN']) and r['raw_qdelay_ps']>=TARGET and r['smooth_qdelay_after_ps']>TARGET)
            if r.get('fast_before') and not r.get('fast_after'):q['FI_active_interruptions']+=1;self.sample('FI_off',dict(r,feedback=ctx))
            if r.get('fast_bytes_before',0)>0 and r.get('fast_bytes_after')==0:q['FI_credit_resets']+=1
            # Clear recovery association once FI resumes: no lifetime-after-first-reset accumulation.
            if r.get('fast_after'):self.fi_active.pop(fid,None)
            if gain<0:
                e=dict(r,feedback=ctx,qa_detail=self.qa.get((fid,t)));self.cuts.append(e);self.lastcut[fid]=e
                q['window_cuts']+=1;q['QA_cut_bytes' if r['QA'] else 'MD_cut_bytes' if r['MD'] else 'other_cut_bytes']+=-gain
                if ctx.get('remapped') and ctx.get('hot') and ctx.get('healthy_ev'):self.N['N3'].add(fid)
            if r['MD'] or r['QA'] or (ctx and ctx['remapped'] and ctx['hot'] and r['ECN'] and r['raw_qdelay_ps']>=TARGET):
                self.sample('CC_gate',dict(r,feedback=ctx))
        elif tag=='ConflictWaitTransition':
            self.wait_advance(fid,t);oldmask=self.waits[fid][1]
            if r['mask']==1 and oldmask!=1:self.q[fid]['independent_cwnd_episodes']+=1
            self.waits[fid]=(t,r['mask'])

    def result(self):
        assert set(self.flows)==set(self.inputs)
        assert self.meta['ConflictCompletion']['all_done']==len(self.inputs)
        cfg=self.meta['GlbFeedbackConfig'];assert cfg['gcn_min_ps']==self.interval*1000000 and cfg['remote_lease_ps']==self.lease*1000000
        assert self.meta['ConflictQaConfig']['no_cut']==0
        for f in self.inputs.values():
            if f['background']:
                assert self.paths[f['id'],'source']>=32 and self.paths[f['id'],'target']>=32
        for fid in self.fg:
            f=self.flows[fid];self.wait_advance(fid,f['finish_ps']);q=self.q[fid]
            masks=[int(x) for x in f['masks'].strip(',').split(',')]
            assert abs(q['independent_cwnd_ps']-masks[1])<1
            for label,bit in [('cwnd_any',1),('PSN',2),('PFC',4),('NIC_busy',8),('no_application_data',16)]:
                q[label+'_us']=sum(x for m,x in enumerate(masks) if m&bit)/1e6
            if masks[1]>0:self.N['N4'].add(fid)
            q['independent_cwnd_us']=masks[1]/1e6;q['FCT_us']=(f['finish_ps']-f['start_ps'])/1e6
            for label,values in [('delay',self.delays[fid,'all']),('EWMA',self.ewma[fid])]:
                for stat,value in [('mean',sum(values)/len(values) if values else 0),('p50',percentile(values,.5)),('p99',percentile(values,.99)),('max',max(values,default=0))]:q[label+'_'+stat+'_us']=value/1e6
            for s in range(8):
                values=self.delays[fid,s]
                q['delay_S'+str(s)+'_mean_us']=(sum(values)/len(values)/1e6) if values else 0
                q['delay_S'+str(s)+'_p99_us']=percentile(values,.99)/1e6
        for s in self.waitsegments:
            cut=s['last_cut'];s['linked_remap_cut']=bool(cut and cut['feedback'].get('remapped') and cut['feedback'].get('hot'))
        cct=max(self.flows[f]['finish_ps'] for f in self.fg)/1e6
        bg=sorted((v['finish_ps']-v['start_ps'])/1e6 for f,v in self.flows.items() if f not in self.fg)
        return dict(mode=self.mode,interval_us=self.interval,lease_us=self.lease,foreground_CCT_us=cct,
            foreground_Gbps=sum(self.inputs[f]['size'] for f in self.fg)*8/(cct*1000),
            foreground_completed=len(self.fg),background_completed=len(bg),background_mean_FCT_us=sum(bg)/len(bg),
            background_P99_FCT_us=percentile(bg,.99),all_business_last_finish_us=max(x['finish_ps'] for x in self.flows.values())/1e6,
            qp={f:dict(self.q[f]) for f in sorted(self.fg)},N={n:sorted(fs) for n,fs in self.N.items()},metadata=self.meta,
            counters=dict(self.counts),retransmissions=self.retx,
            decision_bins=[dict(flow_id=f,bin=b,spine=s,**v) for (f,b,s),v in sorted(self.bins.items())],
            lookup_age_hist={s:dict(h) for s,h in self.age.items()},cuts=self.cuts,independent_cwnd_segments=self.waitsegments,
            remote_samples=self.remote,queue_crossings=self.cross,gcn=self.gcn,probability_and_state_changes=self.changes,
            consumed_skip_chains=self.ev_events,marked_or_high_delay_hot_remaps=self.target_feedback,
            limitations=['Wire queue observation not MMU/PFC occupancy; hot is >=400KiB, stable path healthy is <100KiB at lookup.',
                'N2/N3 are linked associations; extra relative to stable control must be evaluated paired by QP.',
                'A_stale_low requires valid cached queue below100KiB, actual wire queue>=400KiB, source generation before current100KiB crossing.',
                'State/probability changes are complete for(foregroundQP,S0/S1); actual exposure and feedback aggregates cover every decision/ACK.'])

def run(out,stage,interval,lease,mode):
    history=HIST if stage=='16' else BINPUT
    fs=json.loads((history/'flows.json').read_text());old=json.loads((history/'manifest.json').read_text())
    out.mkdir(parents=True,exist_ok=False)
    (out/'input.cm').write_text((history/'input.cm').read_text());(out/'flows.json').write_text(json.dumps(fs,indent=2)+'\n')
    cm=out/'input.cm';assert sha(cm)==old['input_sha256']
    c=command(old['command'],cm,out/'logout.dat',mode)
    for k,v in [('-glb_gcn_update_us',interval),('-glb_remote_lease_us',lease)]:
        if k in c:c[c.index(k)+1]=str(v)
        else:c += [k,str(v)]
    assert not any(x.startswith('-mrc_qa_no_cut') for x in c)
    if stage=='16':assert '-experiment_downlink' in c
    else:assert '-experiment_downlink' not in c
    env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
    env.update(HTSIM_CONFLICT_TRACE_FLOWS=','.join(str(f['id']) for f in fs if not f['background']),
        HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in fs),HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',
        HTSIM_A2A_QA_AGGREGATE='1',HTSIM_DUAL_LOOP_AUDIT='1',HTSIM_GLB_SYNC_AUDIT='1',HTSIM_GLB_TRACE='0',HTSIM_CONFLICT_QA_AUDIT='1')
    manifest=dict(stage=stage,interval_us=interval,lease_us=lease,mode=mode,seed=13,
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),binary_sha256=sha(BINARY),
        input_sha256=sha(cm),historical_input_sha256=old['input_sha256'],command=c,environment={k:v for k,v in env.items() if k.startswith('HTSIM_')})
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    observer=Observer(fs,mode,interval,lease)
    mapping=json.loads((STATIC/'mapping.json').read_text())
    observer.index_spine_inverse={int(f['spine']):int(f['index']) for f in mapping['fibs'] if f['leaf']=='0'}
    digest=hashlib.sha256();start=time.monotonic();nbytes=0
    proc=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for data in proc.stdout:digest.update(data);nbytes+=len(data);observer.consume(data.decode())
    except BaseException:proc.terminate();proc.wait();raise
    assert proc.wait()==0
    result=observer.result();assert sha(BINARY)==manifest['binary_sha256']
    fibs=[row(x) for x in observer.final if x.startswith('ConflictFib ')]
    assert [{k:str(v) for k,v in x.items()} for x in fibs]==mapping['fibs']
    if stage=='16':assert result['metadata']['ExperimentDownlink']['down_bps']==200000000000
    with gzip.open(out/'port_and_final.log.gz','wt') as f:f.write('\n'.join(observer.final)+'\n')
    with gzip.open(out/'events.jsonl.gz','wt') as f:
        for x in observer.events:f.write(json.dumps(x)+'\n')
    with gzip.open(out/'analysis.json.gz','wt') as f:json.dump(result,f,separators=(',',':'))
    manifest.update(completed=True,wall_seconds=time.monotonic()-start,stdout_sha256=digest.hexdigest(),stdout_stream_bytes=nbytes,
        retained_file_sha256={name:sha(out/name) for name in ('input.cm','flows.json','analysis.json.gz','events.jsonl.gz','port_and_final.log.gz')})
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(dict(stage=stage,mode=mode,interval=interval,CCT_us=result['foreground_CCT_us'],N={k:len(v) for k,v in result['N'].items()},cuts=len(result['cuts']))),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--stage',choices=('16','32'),default='16')
    p.add_argument('--interval',type=int,choices=(15,30,60,100),required=True);p.add_argument('--mode',choices=('H-shadow','HG'));a=p.parse_args()
    lease={15:30,30:45,60:80,100:120}[a.interval]
    for mode in (a.mode,) if a.mode else ('H-shadow','HG'):run(a.output.resolve()/('stage'+a.stage)/str(a.interval)/mode,a.stage,a.interval,lease,mode)
if __name__=='__main__':main()
