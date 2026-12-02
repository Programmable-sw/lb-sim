"""Frozen dynamic-hotspot H/HG checks; legacy3MiB/H defaults unchanged."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from run_mrc_glb_conflict import ROOT,BINARY,HASH,sha,fields,command
from analyze_mrc_glb_conflict import row

STATIC=ROOT/'experiments/n-mrc/output/local_capacity_conflict_seed13_20261017'
BIN=10_000_000
FINAL_TAGS={'A2aFlow','A2aLastQa','A2aWaitBin','A2aNicIdle','A2aNicIdleBin','AuditPort','AuditDataBin',
 'AuditPfc','AuditPfcBin','ConflictPortQueue','ConflictPortQueueBin','AuditDelay','RoceDiag','SharedBufferDiag',
 'PaperGlbDiag','NsccDiag','ConflictNsccConfig','ConflictConfig','ConflictQaConfig','GlbQualityConfig',
 'ExperimentDownlink','ConflictCompletion','ConflictNic','ConflictFib','ConflictSwitch','ConflictLink','A2aAuditLimits'}

def make_flows(nics,salts,fib,mapper,foreground_mib=3):
    fs=[dict(id=1+4*i+j,src=nics[0,i],dst=nics[4,j],start=0,size=foreground_mib<<20,background=False)
        for i in range(4) for j in range(4)]
    fid=1000
    for wave in range(62):
        spine=wave%2
        for i,(leaf,nic) in enumerate((l,n) for l in (1,2,3,5) for n in (0,1)):
            entropy=None
            while entropy is None:
                fid+=1
                for ent in range(8):
                    if mapper(fid,ent,salts[leaf])==fib[leaf,spine]:entropy=ent;break
            fs.append(dict(id=fid,src=nics[leaf,nic],dst=nics[4,4+i],start=(150+30*wave)*1000000,
                size=128<<10,background=True,wave=wave,spine=spine,member=0,entropy=entropy,index=fib[leaf,spine]))
    return fs

def make_command(base,cm,out,mode='H'):
    c=command(base,cm,out,mode)
    assert '-stop_when_all_flows_complete' in c and int(c[c.index('-end')+1])>2000
    assert '-mrc_qa_no_cut' not in c
    return c

class StreamCheck:
    def __init__(self,flows,spines,sample_cap=2000,mode='H'):
        self.mode=mode
        self.inputs={f['id']:f for f in flows};self.fg={f['id'] for f in flows if not f['background']}
        self.spines=spines;self.sample_cap=sample_cap;self.samples=[];self.sample_keys=Counter()
        self.counters=Counter();self.route_bins=defaultdict(Counter);self.qp_bins=defaultdict(Counter)
        self.feedback_bins=defaultdict(Counter);self.ev_bins=defaultdict(Counter);self.mark_bins=defaultdict(Counter)
        self.sends={};self.routes={};self.marks=defaultdict(set);self.last_feedback={};self.ev_feedback={}
        self.causes=[];self.flows={};self.meta={};self.final_lines=[];self.transit=defaultdict(dict)
        self.cc=Counter();self.feedback_by_path=defaultdict(list);self.last_new_send={};self.first_new_send={}
        self.ev_causes=Counter();self.first_events={};self.retx=None

    def sample(self,tag,r):
        fid=r.get('flow_id',r.get('flowid',0));ts=r.get('time_ps',r.get('ts_ps',0))
        # At most two examples per tag/QP/30us; a global finite cap is authoritative.
        key=(tag,fid,int(ts)//30_000_000)
        if len(self.samples)<self.sample_cap and self.sample_keys[key]<2:
            self.samples.append(dict(tag=tag,**r));self.sample_keys[key]+=1
        else:self.counters['sample_dropped']+=1

    def consume(self,l):
        self.counters['stdout_lines']+=1;l=l.lstrip('.');tag=l.split(' ',1)[0]
        if l.startswith('New: '):self.retx=int(re.search(r'Rtx: (\d+)',l)[1]);return
        if tag in FINAL_TAGS:
            self.final_lines.append(l.rstrip());r=row(l)
            if tag=='A2aFlow':self.flows[r['flow_id']]=r
            elif tag in ('RoceDiag','SharedBufferDiag','ConflictCompletion','ExperimentDownlink','GlbQualityConfig','ConflictQaConfig','A2aAuditLimits'):self.meta[tag]=r
            return
        if tag not in ('ConflictSend','ConflictRoute','ConflictFeedback','ConflictEvState','ConflictPacketEcn','ConflictNscc'):return
        r=row(l);fid=r.get('flow_id',r.get('flowid',0));t=int(r.get('ts_ps',r.get('time_ps',0)))
        if tag=='ConflictRoute':
            if r['location']=='source-up':
                if r['kind']=='data':
                    f=self.inputs[fid];tr=self.transit[fid]
                    tr.setdefault('first_source_leaf_ps',t);tr['last_source_leaf_ps']=t
                    tr['source_packets']=tr.get('source_packets',0)+1
                    if fid in self.fg:
                        if self.mode=='H':
                            assert r['actual']==r['stable'] and r['actual_spine']==r['stable_spine'],'H remapped foreground'
                        self.counters['foreground_remapped_packets']+=int(r['actual']!=r['stable'])
                        self.counters['stable_nonS0_to_actual_S0']+=int(r['stable_spine']!=0 and r['actual_spine']==0)
                        b=self.route_bins[t//BIN];q=self.qp_bins[fid,t//BIN]
                        for z in (b,q):
                            z['packets']+=1;z['S'+str(r['actual_spine'])]+=1
                            z['stable_S'+str(r['stable_spine'])]+=1
                        self.routes[fid,r['psn'],r['attempt']]=r
                        self.sample(tag,r)
                    else:
                        assert r['actual_spine']==f['spine'] and r['actual']==f['index']
                        assert r['queue'].endswith('US'+str(f['spine'])+'(0)')
                        self.counters['background_actual_path_verified_packets']+=1
                elif fid in self.fg:
                    assert r['actual']==r['stable'],'control remapped'
                    self.counters['stable_control_packets']+=1
            if r['kind']=='data' and fid not in self.fg and r['queue'].startswith('US') and '->LS_4(0)' in r['queue']:
                f=self.inputs[fid];assert r['queue']==f'US{f["spine"]}->LS_4(0)'
                tr=self.transit[fid];tr.setdefault('first_target_queue_ps',t);tr['last_target_queue_ps']=t
                tr['target_packets']=tr.get('target_packets',0)+1
        elif tag=='ConflictSend':
            self.sends[fid,r['bytePSN'],t]=r
            if r['wire_attempt']==0:
                self.first_new_send.setdefault(fid,t);self.last_new_send[fid]=t
        elif tag=='ConflictPacketEcn':
            self.marks[fid,r['psn'],r['attempt']].add(r['port'])
            b=self.mark_bins[r['port'],t//BIN];b['marks']+=1
            b['marked_packet_queue_peak_bytes']=max(b['marked_packet_queue_peak_bytes'],r['queue_bytes'])
            self.sample(tag,r)
        elif tag=='ConflictFeedback' and r['kind']=='ACK':
            s=self.sends.get((fid,r['delivered_bytePSN'],r['echoed_ts_ps']))
            if not s:self.counters['ACK_unmatched_or_cumulative']+=1;return
            route=self.routes.get((fid,s['bytePSN'],s['wire_attempt']))
            if not route:self.counters['ACK_missing_route']+=1;return
            assert r['echoed_EV']==s['EV'] and r['echoed_path']==route['actual'],'false EV/path echo'
            self.counters['ACK_joined']+=1
            marked=sorted(self.marks[fid,s['bytePSN'],s['wire_attempt']])
            ctx=dict(flow_id=fid,feedback_ps=t,psn=s['bytePSN'],attempt=s['wire_attempt'],EV=s['EV'],
                send_ps=s['ts_ps'],actual_spine=route['actual_spine'],stable_spine=route['stable_spine'],
                mark_ports=marked,ECN=r['ECN'],raw_rtt_ps=r['raw_rtt_ps'],extra_delay_ps=r['raw_qdelay_before_ps'])
            self.last_feedback[fid]=ctx
            b=self.feedback_bins[route['actual_spine'],t//BIN];b['ACKs']+=1;b['ECN']+=r['ECN']
            b['rtt_ps_sum']+=r['raw_rtt_ps'];b['extra_delay_ps_sum']+=r['raw_qdelay_before_ps']
            self.feedback_by_path[route['actual_spine']].append(ctx)
        elif tag=='ConflictEvState':
            spine=self.spines[r['EV']%8];b=self.ev_bins[fid,spine,t//BIN];b[r['cause']]+=1
            self.ev_causes[spine,r['cause']]+=1
            if r['cause']=='ECN':
                ctx=self.last_feedback.get(fid)
                matched=ctx and ctx['feedback_ps']==t and ctx['EV']==r['EV']
                event=dict(state=r,feedback=ctx if matched else None,stable_spine=spine)
                self.ev_feedback[fid,r['EV']]=event
                if matched and f'US{spine}->LS_4(0)' in ctx['mark_ports']:
                    self.counters['target_mark_ACK_to_EV_SKIP']+=1
                    self.first_events.setdefault('target_mark_ACK_to_EV_SKIP_ps',t)
            elif r['cause']=='skip_consumed':
                origin=self.ev_feedback.get((fid,r['EV']))
                if origin and origin['feedback'] and f'US{spine}->LS_4(0)' in origin['feedback']['mark_ports']:
                    self.counters['target_mark_to_skip_consumed']+=1
                    if len(self.causes)<128:self.causes.append(dict(skip=r,origin=origin))
                    self.first_events.setdefault('target_mark_to_skip_consumed_ps',t)
            self.sample(tag,r)
        elif tag=='ConflictNscc':
            for k in ('MD','QA','FI'):self.cc[k]+=r[k]
            if r['cwnd_after']<r['cwnd_before']:self.cc['window_decrease_events']+=1
            self.sample(tag,r)

    def result(self):
        assert set(self.flows)==set(self.inputs),'some fixed future flows did not complete'
        assert int(self.meta['ConflictCompletion']['all_done'])==len(self.inputs)
        for fid,f in self.inputs.items():
            x=self.flows[fid];assert x['start_ps']==f['start'] and x['size']==f['size']
            if f['background']:assert self.transit[fid]['source_packets']>=32 and self.transit[fid]['target_packets']>=32
        fg_finish=max(self.flows[f]['finish_ps'] for f in self.fg)
        last_new=max(self.last_new_send.values());first_bg=min(x['first_source_leaf_ps'] for f,x in self.transit.items() if f not in self.fg)
        waves=[]
        for j in range(62):
            ids=[fid for fid,f in self.inputs.items() if f.get('wave')==j]
            start=min(self.transit[f]['first_source_leaf_ps'] for f in ids)-500000-83200
            end=max(self.transit[f]['last_source_leaf_ps'] for f in ids)-500000
            target_start=min(self.transit[f]['first_target_queue_ps'] for f in ids)
            target_end=max(self.transit[f]['last_target_queue_ps'] for f in ids)
            # Foreground sending starts at0; last new packet occupies83.2ns at source.
            waves.append(dict(wave=j,spine=j%2,submit_us=150+30*j,actual_NIC_send_start_us=start/1e6,
                actual_NIC_send_end_us=end/1e6,source_wire_average_Gbps=sum(self.transit[f]['source_packets'] for f in ids)*4160*8000/(end-start),
                target_queue_arrival_start_us=target_start/1e6,target_queue_arrival_end_us=target_end/1e6,
                overlapping_foreground_new_data_us=max(0,min(end,last_new+83200)-max(start,0))/1e6,
                foreground_QPs_with_unsent_data=sum(self.last_new_send[f]>=start for f in self.fg),
                foreground_QPs_not_completed=sum(self.flows[f]['finish_ps']>start for f in self.fg)))
        masks=[sum(int(self.flows[f]['masks'].strip(',').split(',')[m]) for f in self.fg) for m in range(32)]
        return dict(overlap_semantics='time-envelope overlap while foreground has unsent data; NOT actual simultaneous packet serialization',
            foreground_CCT_us=fg_finish/1e6,foreground_last_new_data_start_us=last_new/1e6,
            foreground_QP_FCT_us={f:self.flows[f]['finish_ps']/1e6 for f in sorted(self.fg)},
            first_background_actual_source_leaf_us=first_bg/1e6,
            overlap_clock_with_new_data_us=max(0,last_new+83200-(first_bg-500000-83200))/1e6,
            overlap_clock_with_foreground_completion_us=max(0,fg_finish-(first_bg-500000-83200))/1e6,
            background_waves_overlapping_new_data=sum(w['overlapping_foreground_new_data_us']>0 for w in waves),
            all_business_last_completion_us=max(x['finish_ps'] for x in self.flows.values())/1e6,
            simulation_stop_us=self.meta['ConflictCompletion']['time_ps']/1e6,
            completed_foreground=len(self.fg),completed_background=len(self.inputs)-len(self.fg),
            retransmissions=self.retx,cwnd_alone_QP_sum_us=masks[1]/1e6,
            PSN_QP_sum_us=sum(v for m,v in enumerate(masks) if m&2)/1e6,
            PFC_QP_sum_us=sum(v for m,v in enumerate(masks) if m&4)/1e6,
            NIC_busy_QP_sum_us=sum(v for m,v in enumerate(masks) if m&8)/1e6,
            counters=dict(self.counters),CC=dict(self.cc),first_events=self.first_events,metadata=self.meta,
            route_bins=[dict(bin=b,**v) for b,v in sorted(self.route_bins.items())],
            qp_route_bins=[dict(flow_id=f,bin=b,**v) for (f,b),v in sorted(self.qp_bins.items())],
            feedback_bins=[dict(spine=s,bin=b,**v) for (s,b),v in sorted(self.feedback_bins.items())],
            ev_bins=[dict(flow_id=f,stable_spine=s,bin=b,**v) for (f,s,b),v in sorted(self.ev_bins.items())],
            marked_packet_bins=[dict(port=p,bin=b,**v) for (p,b),v in sorted(self.mark_bins.items())],
            wave_actuals=waves,causal_examples=self.causes,
            path_feedback={s:dict(count=len(v),ECN=sum(f['ECN'] for f in v),
                mean_RTT_us=sum(f['raw_rtt_ps'] for f in v)/len(v)/1e6,
                mean_extra_delay_us=sum(f['extra_delay_ps'] for f in v)/len(v)/1e6) for s,v in self.feedback_by_path.items()})

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    p.add_argument('--foreground-mib',type=int,choices=(3,8),default=3)
    p.add_argument('--mode',choices=('H','HG'),default='H')
    args=p.parse_args();out=args.output.resolve()
    old=json.loads((STATIC/'manifest.json').read_text());mapping=json.loads((STATIC/'mapping.json').read_text())
    assert sha(BINARY)==old['binary_sha256'],'do not rebuild or silently change verified binary'
    assert subprocess.run(['git','merge-base','--is-ancestor','3fd2fca','HEAD'],cwd=ROOT).returncode==0
    assert os.statvfs(ROOT).f_bavail*os.statvfs(ROOT).f_frsize>128<<20,'less than128MiB disk headroom'
    out.mkdir(parents=True,exist_ok=False)
    nics={(int(x['leaf']),int(x['local'])):int(x['nic']) for x in mapping['nics']}
    salts={int(x['leaf']):int(x['hash_salt']) for x in mapping['switches']}
    fib={(int(x['leaf']),int(x['spine'])):int(x['index']) for x in mapping['fibs']}
    spines={int(x['index']):int(x['spine']) for x in mapping['fibs'] if x['leaf']=='0'}
    mapper=lambda fid,e,s:int(subprocess.check_output([str(HASH),str(fid),str(e),str(s),'8'],text=True))
    fs=make_flows(nics,salts,fib,mapper,args.foreground_mib)
    frozen=json.loads((ROOT/'experiments/n-mrc/output/dynamic_hotspot_H_3mib_seed13_20261018/flows.json').read_text())
    assert [f for f in fs if f['background']]==[f for f in frozen if f['background']],'background changed'
    lines=[]
    for f in fs:
        line=f'{f["src"]}->{f["dst"]} id {f["id"]} start {f["start"]} size {f["size"]}'
        if f['background']:line+=f' lb ecmp cc dcqcn ecmp_entropy {f["entropy"]}'
        lines.append(line)
    cm=out/'input.cm';cm.write_text(f'Nodes 128\nConnections {len(fs)}\n'+'\n'.join(lines)+'\n')
    (out/'flows.json').write_text(json.dumps(fs,indent=2)+'\n')
    base=next(x['command'] for x in old['cells'] if x['label']=='E');c=make_command(base,cm,out/'logout.dat',args.mode)
    fg=','.join(str(f['id']) for f in fs if not f['background'])
    env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS=fg,HTSIM_CONFLICT_ROUTE_FLOWS=','.join(str(f['id']) for f in fs),
        HTSIM_A2A_QA_AGGREGATE='1',HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1')
    manifest=dict(base_commit='3fd2fca',source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),input_sha256=sha(cm),mapping_sha256=sha(STATIC/'mapping.json'),
        inherited_manifest_sha256=sha(STATIC/'manifest.json'),seed=13,background_generation_end_us=2000,
        foreground_bytes_per_QP=args.foreground_mib<<20,mode=args.mode,command=c,environment={k:v for k,v in env.items() if k.startswith('HTSIM_')},
        logging='stream aggregation; no full packet log; at most2000 sampled events; final port summaries retained')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    a=StreamCheck(fs,spines,mode=args.mode);raw_hash=hashlib.sha256();raw_bytes=0;start=time.monotonic()
    proc=subprocess.Popen(c,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for data in proc.stdout:
            raw_hash.update(data);raw_bytes+=len(data);a.consume(data.decode())
    except BaseException:
        proc.terminate();proc.wait();raise
    assert proc.wait()==0,'simulation failed'
    result=a.result()
    assert sha(BINARY)==manifest['binary_sha256'] and sha(cm)==manifest['input_sha256']
    actual=[row(l) for l in a.final_lines if l.startswith('ConflictFib ')]
    assert [{k:str(v) for k,v in x.items()} for x in actual]==mapping['fibs'],'actual FIB differs from frozen mapping'
    cfg=a.meta['ExperimentDownlink'];assert cfg['down_bps']==200000000000 and cfg['up_bps']==400000000000
    assert a.meta['ConflictQaConfig']['no_cut']==0
    with gzip.open(out/'port_and_final.log.gz','wt') as f:f.write('\n'.join(a.final_lines)+'\n')
    with gzip.open(out/'events.jsonl.gz','wt') as f:
        for e in a.samples:f.write(json.dumps(e)+'\n')
    (out/'analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    manifest.update(completed=True,wall_seconds=time.monotonic()-start,stdout_stream_bytes=raw_bytes,
        stdout_stream_sha256=raw_hash.hexdigest(),event_samples=len(a.samples),protocol_binary_unchanged=True)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('foreground_CCT_us','foreground_last_new_data_start_us',
        'overlap_clock_with_new_data_us','background_waves_overlapping_new_data','completed_foreground','completed_background',
        'all_business_last_completion_us','simulation_stop_us','counters','CC')},indent=2))
if __name__=='__main__':main()
