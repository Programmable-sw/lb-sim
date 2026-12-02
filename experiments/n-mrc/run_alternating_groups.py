"""Fixed A/A/B/A/B path-group input and MRC-only feasibility gate; no tuning."""
import argparse,gzip,hashlib,json,os,subprocess,time
from collections import Counter,defaultdict
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,HASH,sha,command
from run_dynamic_hotspot_check import STATIC,StreamCheck
from analyze_mrc_glb_conflict import row
from run_remote_sync import percentile

BASE=ROOT/'experiments/n-mrc/output/remote_sync_seed13_20261019/stage32/15/H-shadow/manifest.json'

def phase_paths(phase):return (0,1) if phase<2 or phase%2 else (2,3)

def application_cct(rows):return (max(r['finish_ps'] for r in rows)-min(r['start_ps'] for r in rows))/1e6

def make_input(nics,salts,fib,mapper):
    fs=[dict(id=1+4*i+j,src=nics[0,i],dst=nics[4,j],start=160000000,size=8<<20,background=False)
        for i in range(4) for j in range(4)]
    pool=[(leaf,nic) for nic in range(16) for leaf in (1,2,3,5,6,7)][:40]
    fid=1000
    for phase in range(16):
        for spine in phase_paths(phase):
            for i in range(10):
                leaf,nic=pool[spine*10+i];entropy=None
                while entropy is None:
                    fid+=1
                    for ent in range(8):
                        if mapper(fid,ent,salts[leaf])==fib[leaf,spine]:entropy=ent;break
                fs.append(dict(id=fid,src=nics[leaf,nic],dst=nics[4,4+i],start=phase*80000000,size=240<<10,
                    rate_mbps=25000,background=True,phase=phase,spine=spine,index=fib[leaf,spine],member=0,entropy=entropy))
    return fs

class HObserver(StreamCheck):
    def __init__(self,fs,spines):
        super().__init__(fs,spines,sample_cap=5000,mode='H')
        self.q=defaultdict(Counter);self.arrival=defaultdict(Counter);self.source=defaultdict(Counter)
        self.ev_events=[];self.cuts=[];self.lastmask={};self.extra_meta={};self.lastCC={}

    def consume(self,line):
        super().consume(line)
        l=line.lstrip('.');tag=l.split(' ',1)[0]
        if tag.startswith(('Dual','Sync')) or tag=='GlbFeedbackConfig':
            self.final_lines.append(l.rstrip())
            if tag=='GlbFeedbackConfig':self.extra_meta[tag]=row(l)
            return
        if tag not in ('ConflictRoute','ConflictNscc','ConflictEvState','ConflictWaitTransition'):return
        r=row(l);fid=r.get('flow_id',r.get('flowid',0));t=r.get('ts_ps',r.get('time_ps',0))
        if tag=='ConflictRoute' and r['kind']=='data':
            if fid not in self.fg:
                f=self.inputs[fid]
                if r['location']=='source-up':
                    self.source[f['phase'],f['spine'],t//1000000]['wire_bytes']+=4160
                elif r['queue'].startswith('US') and r['queue'].endswith('->LS_4(0)'):
                    self.arrival[f['phase'],f['spine'],t//1000000]['wire_bytes']+=4160
                    self.arrival[f['phase'],f['spine'],t//1000000]['packets']+=1
            return
        if fid not in self.fg:return
        q=self.q[fid]
        if tag=='ConflictNscc':
            for k in ('MD','QA','FI','fair','proportional'):q[k]+=r[k]
            gain=r['cwnd_after']-r['cwnd_before'];q['growth_bytes']+=max(0,gain);q['cut_bytes']+=max(0,-gain)
            q['min_cwnd']=min(q.get('min_cwnd',r['cwnd_after']),r['cwnd_after']);q['max_cwnd']=max(q.get('max_cwnd',0),r['cwnd_after'])
            q['EWMA_max_us']=max(q.get('EWMA_max_us',0),r['smooth_qdelay_after_ps']/1e6)
            q['max_inflight']=max(q.get('max_inflight',0),r['inflight_after'])
            if r.get('fast_before') and not r.get('fast_after'):q['FI_active_interruptions']+=1
            if r.get('fast_bytes_before',0)>0 and r.get('fast_bytes_after')==0:q['FI_credit_resets']+=1
            if gain<0:
                fb=self.last_feedback.get(fid,{})
                if r['call']!='ack' or fb.get('feedback_ps')!=t or fb.get('psn')!=r['bytePSN']:fb={}
                self.cuts.append(dict(r,feedback=fb));q['actual_cuts']+=1
                q['MD_cut_bytes' if r['MD'] else 'QA_cut_bytes' if r['QA'] else 'other_cut_bytes']+=-gain
        elif tag=='ConflictEvState' and r['cause'] in ('ECN','skip_consumed'):
            origin=self.ev_feedback.get((fid,r['EV']))
            self.ev_events.append(dict(state=r,origin=origin))
        elif tag=='ConflictWaitTransition':
            if r['mask']==1 and self.lastmask.get(fid)!=1:q['independent_cwnd_episodes']+=1
            self.lastmask[fid]=r['mask']

    def result(self):
        assert set(self.flows)==set(self.inputs)
        assert self.meta['ConflictCompletion']['all_done']==len(self.inputs)
        fgrows=[self.flows[f] for f in self.fg]
        for fid in self.fg:
            f=self.flows[fid];q=self.q[fid];masks=[int(x) for x in f['masks'].strip(',').split(',')]
            q['FCT_us']=(f['finish_ps']-f['start_ps'])/1e6;q['finish_us']=f['finish_ps']/1e6
            q['goodput_Gbps']=f['size']*8/(q['FCT_us']*1000)
            q['independent_cwnd_us']=masks[1]/1e6
            for name,bit in [('cwnd_any',1),('PSN',2),('PFC',4),('NIC_busy',8),('no_application_data',16)]:q[name+'_us']=sum(v for m,v in enumerate(masks) if m&bit)/1e6
        for fid,f in self.inputs.items():
            assert self.flows[fid]['start_ps']==f['start'] and self.flows[fid]['size']==f['size']
            if f['background']:assert self.transit[fid]['source_packets']==self.transit[fid]['target_packets']==60
        bg=sorted((x['finish_ps']-x['start_ps'])/1e6 for f,x in self.flows.items() if f not in self.fg)
        return dict(mode='H',foreground_CCT_us=application_cct(fgrows),foreground_absolute_finish_us=max(f['finish_ps'] for f in fgrows)/1e6,
            foreground_start_us=160,foreground_effective_Gbps=(128<<20)*8/(application_cct(fgrows)*1000),
            foreground_completed=len(fgrows),background_completed=len(bg),background_mean_FCT_us=sum(bg)/len(bg),background_P99_FCT_us=percentile(bg,.99),
            all_business_finish_us=max(f['finish_ps'] for f in self.flows.values())/1e6,
            metadata=dict(self.meta,**self.extra_meta),counters=dict(self.counters),retransmissions=self.retx,
            qp={f:dict(self.q[f]) for f in sorted(self.fg)},cuts=self.cuts,EV_feedback_and_SKIP=self.ev_events,
            source_route_bins_10us=[dict(bin=b,**v) for b,v in sorted(self.route_bins.items())],
            qp_route_bins_10us=[dict(flow_id=f,bin=b,**v) for (f,b),v in sorted(self.qp_bins.items())],
            EV_bins_10us=[dict(flow_id=f,spine=s,bin=b,**v) for (f,s,b),v in sorted(self.ev_bins.items())],
            background_source_1us=[dict(phase=p,spine=s,bin=b,**v) for (p,s,b),v in sorted(self.source.items())],
            background_target_arrival_1us=[dict(phase=p,spine=s,bin=b,**v) for (p,s,b),v in sorted(self.arrival.items())],
            background_transit=self.transit,all_flow_completion=self.flows)

def run(out):
    mapping=json.loads((STATIC/'mapping.json').read_text());base=json.loads(BASE.read_text())
    assert sha(BINARY)==base['binary_sha256'],'Binary differs from verified inherited configuration'
    nics={(int(r['leaf']),int(r['local'])):int(r['nic']) for r in mapping['nics']}
    salts={int(r['leaf']):int(r['hash_salt']) for r in mapping['switches']}
    fib={(int(r['leaf']),int(r['spine'])):int(r['index']) for r in mapping['fibs']}
    spines={int(r['index']):int(r['spine']) for r in mapping['fibs'] if r['leaf']=='0'}
    mapper=lambda fid,e,s:int(subprocess.check_output([str(HASH),str(fid),str(e),str(s),'8'],text=True))
    fs=make_input(nics,salts,fib,mapper);out.mkdir(parents=True,exist_ok=False)
    cm=out/'input.cm';lines=[]
    for f in fs:
        l=f'{f["src"]}->{f["dst"]} id {f["id"]} start {f["start"]} size {f["size"]}'
        if f['background']:l+=f' lb ecmp cc dcqcn ecmp_entropy {f["entropy"]} rate_mbps {f["rate_mbps"]}'
        lines.append(l)
    cm.write_text('Nodes 128\nConnections '+str(len(fs))+'\n'+'\n'.join(lines)+'\n');(out/'flows.json').write_text(json.dumps(fs,indent=2)+'\n')
    c=command(base['command'],cm,out/'logout.dat','H')
    assert '-experiment_downlink' not in c and not any(x.startswith('-mrc_qa_no_cut') for x in c)
    env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
    env.update(HTSIM_CONFLICT_TRACE_FLOWS=','.join(str(f['id']) for f in fs if not f['background']),
        HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in fs),HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',
        HTSIM_A2A_QA_AGGREGATE='1',HTSIM_DUAL_LOOP_AUDIT='1',HTSIM_GLB_SYNC_AUDIT='1',HTSIM_CONFLICT_QA_AUDIT='1',HTSIM_GLB_TRACE='0')
    m=dict(mode='H',seed=13,source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),binary_sha256=sha(BINARY),
        input_sha256=sha(cm),mapping_sha256=sha(STATIC/'mapping.json'),inherited_manifest_sha256=sha(BASE),
        topology_sha256=sha(Path(c[c.index('-topo')+1])),command=c,environment={k:v for k,v in env.items() if k.startswith('HTSIM_')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    observer=HObserver(fs,spines);digest=hashlib.sha256();size=0;start=time.monotonic()
    proc=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for raw in proc.stdout:digest.update(raw);size+=len(raw);observer.consume(raw.decode())
    except BaseException:proc.terminate();proc.wait();raise
    assert proc.wait()==0;result=observer.result();assert sha(BINARY)==m['binary_sha256']
    fibs=[row(l) for l in observer.final_lines if l.startswith('ConflictFib ')];links=[row(l) for l in observer.final_lines if l.startswith('ConflictLink ')]
    assert [{k:str(v) for k,v in r.items()} for r in fibs]==mapping['fibs']
    assert links and all(l['bitrate']==400000000000 and l['member']==0 for l in links)
    assert observer.meta['ConflictQaConfig']['no_cut']==0
    with gzip.open(out/'analysis.json.gz','wt') as f:json.dump(result,f,separators=(',',':'))
    with gzip.open(out/'port_and_final.log.gz','wt') as f:f.write('\n'.join(observer.final_lines)+'\n')
    with gzip.open(out/'events.jsonl.gz','wt') as f:
        for x in observer.samples:f.write(json.dumps(x)+'\n')
    m.update(completed=True,wall_seconds=time.monotonic()-start,stdout_stream_bytes=size,stdout_sha256=digest.hexdigest(),
        artifact_sha256={name:sha(out/name) for name in ('input.cm','flows.json','analysis.json.gz','port_and_final.log.gz','events.jsonl.gz')})
    (out/'manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('foreground_CCT_us','foreground_effective_Gbps','foreground_completed','background_completed','background_mean_FCT_us','background_P99_FCT_us')},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();run(a.output.resolve())
