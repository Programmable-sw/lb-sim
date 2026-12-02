"""QA whole-epoch and closed-loop factorial evidence; never estimates offline performance."""
import argparse
from collections import Counter,defaultdict
import csv
from itertools import zip_longest
import json
from pathlib import Path
import re
import subprocess
from analyze_mrc_glb_conflict import row
from run_qa_causal import OLD,ROOT

def original_events(mode,out):
    with (OLD/'scene3'/mode/'logout.log').open() as f:
        p=subprocess.run([str(ROOT/'sim/tests/htsim_mrc_qa_replay')],stdin=f,capture_output=True,text=True,check=True)
    (out/f'original-{mode}-epoch-replay.log').write_text(p.stdout+p.stderr)
    return [row(l) for l in p.stdout.splitlines() if l.startswith('ReplayQa ')]

def observed_events(log):
    events={}
    for l in log.open():
        l=l.lstrip('.')
        if l.startswith('ConflictQa '):
            r=row(l);events[r['flow_id'],r['ts_ps']]=r
        elif l.startswith('ConflictNscc ') and ' QA=1 ' in l:
            r=row(l);events[r['flow_id'],r['ts_ps']]['bytePSN']=r['bytePSN']
    return list(events.values())

def overlap(a,b,c,d):return max(0,min(b,d)-max(a,c))
def intervals(trans,stop):
    for i,t in enumerate(trans):
        end=trans[i+1]['ts_ps'] if i+1<len(trans) else stop
        yield t['ts_ps'],end,t
def percent(values,p):
    return sorted(values)[min(len(values)-1,int((len(values)-1)*p))] if values else 0

def analyze(log,events):
    targets=defaultdict(list)
    for q in events:targets[q['flow_id'],q['bytePSN']].append(q)
    bytime={(q['flow_id'],q['ts_ps']):q for q in events}
    finish={};lastacktime={};previous_ack={};jumps=defaultdict(list)
    trans=defaultdict(list);wait={};ports=[];queues=[];pfc=[];samples=[];meta={};delays=[]
    sends=Counter();healthy=Counter();counts=Counter();selected_candidates={}
    windows={'common_0_1ms':(0,1000000000),'event1_50us':(147289280,197289280),
             'event2_50us':(931016000,981016000)}
    traffic_windows=defaultdict(Counter)
    for line in log.open():
        line=line.lstrip('.')
        if line.startswith('Flow '):
            m=re.search(r'finished at ([0-9.]+).* flowid (\d+)',line)
            if m:finish[int(m[2])]=float(m[1])
        tag=line.split(' ',1)[0]
        if tag=='ConflictGlbCandidate':
            # Only retain candidates for the QA-associated PSNs.
            if not any(f' psn={psn} ' in line for _,psn in targets):continue
        if tag not in ('ConflictNscc','ConflictFeedback','ConflictSend','ConflictRoute','ConflictWaitTransition',
            'ConflictWait','AuditPfc','AuditPfcSample','AuditPort','ConflictPortQueue','ConflictCompletion',
            'RoceDiag','SharedBufferDiag','NsccDiag','ConflictPacketEcn','ConflictGlbCandidate'):continue
        r=row(line)
        if tag=='ConflictNscc':
            counts['MD']+=r['MD'];counts['QA']+=r['QA']
            if r['call']=='ack':delays.append(r['raw_qdelay_ps']/1e6)
            q=bytime.get((r['flow_id'],r['ts_ps']))
            # ACK processing can immediately send at the same simulator time.
            # Keep the actual QA call, not a later onSend with identical ts.
            if q and r['QA']:q['model']=r
            for e in events:
                if e['flow_id']==r['flow_id'] and r['ts_ps']>e['ts_ps'] and 'restore_ps' not in e and r['cwnd_after']>=e['before']:
                    e['restore_ps']=r['ts_ps']
        elif tag=='ConflictWaitTransition':trans[r['flow_id']].append(r)
        elif tag=='ConflictWait':wait[r['flow_id'],r['mask']]=r
        elif tag=='ConflictFeedback' and r['kind']=='ACK':
            fid=r['flow_id'];lastacktime[fid]=r['ts_ps'];prev=previous_ack.get(fid,0)
            if r['ack_bytePSN']-prev>4096:jumps[fid].append(dict(time_ps=r['ts_ps'],before=prev,after=r['ack_bytePSN']))
            previous_ack[fid]=max(prev,r['ack_bytePSN'])
            q=bytime.get((fid,r['ts_ps']))
            if q:q['feedback']=r
        elif tag=='ConflictSend':
            sends[r['flow_id']]+=1
            for q in targets.get((r['flow_id'],r['bytePSN']),[]):q['send']=r
        elif tag=='ConflictGlbCandidate':
            selected_candidates[r['flowid'],r['psn'],r['attempt'],r['spine']]=r
        elif tag=='ConflictRoute' and not r['background'] and r['kind']=='data' and r['location']=='source-up':
            if r['actual_spine'] in (2,3,4,5,6,7):healthy[r['flowid']]+=4096
            for name,(lo,hi) in windows.items():
                if lo<=r['time_ps']<hi:
                    traffic_windows[name][f'QP{r["flowid"]}_payload_bytes']+=4096
                    if r['actual_spine']>=2:traffic_windows[name][f'QP{r["flowid"]}_healthy_payload_bytes']+=4096
            for q in targets.get((r['flowid'],r['psn']),[]):
                q['route']=r;q['selected_candidate']=selected_candidates.get((r['flowid'],r['psn'],r['attempt'],r['actual_spine']))
        elif tag=='ConflictPacketEcn':
            for q in targets.get((r['flowid'],r['psn']),[]):q.setdefault('ecn_marks',[]).append(r)
        elif tag=='AuditPort':ports.append(r)
        elif tag=='ConflictPortQueue':queues.append(r)
        elif tag=='AuditPfc':pfc.append(r)
        elif tag=='AuditPfcSample':samples.append(r)
        elif tag in ('ConflictCompletion','RoceDiag','SharedBufferDiag','NsccDiag'):meta[tag]=r
    stop=meta['ConflictCompletion']['time_ps'];metrics=dict(cct_us=max(finish[f] for f in range(1,5)),**counts)
    metrics['foreground_fct_us']={f:finish[f] for f in range(1,5)}
    metrics['background_fct_us']={f:t-100 for f,t in finish.items() if f>4}
    metrics['background_mean_fct_us']=sum(metrics['background_fct_us'].values())/16
    metrics['background_max_fct_us']=max(metrics['background_fct_us'].values())
    metrics['ack_qdelay_mean_us']=sum(delays)/len(delays);metrics['ack_qdelay_p99_us']=percent(delays,.99)
    metrics['healthy_payload_bytes']=dict(healthy)
    for name,test in (('cwnd_alone',lambda m:m==1),('psn',lambda m:m&2),('nic_busy',lambda m:m&8),('source_pfc',lambda m:m&4)):
        metrics[name+'_us']=sum(r['full_ps'] for (f,m),r in wait.items() if test(m))/1e6
    metrics['source_nic_idle_active_us']=sum(lastacktime[f] for f in range(1,5))/1e6-metrics['nic_busy_us']
    metrics['fabric_paused_us']=sum(r['paused_ps'] for r in pfc if r['kind']=='fabric')/1e6
    metrics['fabric_blocked_us']=sum(r['blocked_ps'] for r in pfc if r['kind']=='fabric')/1e6
    metrics['fabric_episodes']=sum(r['episodes'] for r in pfc if r['kind']=='fabric')
    metrics['fabric_queue_peak_bytes']=max(r['peak_bytes'] for r in queues if r['pg']==3 and r['direction'] in ('leaf-spine','spine-leaf'))
    metrics['rx_bitmap_overflows']=meta['RoceDiag']['ooo_bitmap_overflows'];metrics['nacks']=meta['RoceDiag']['nacks']
    metrics['rtos']=meta['RoceDiag']['rtos'];metrics['buffer_overflows']=meta['SharedBufferDiag']['overflows']
    metrics['completed']=len(finish)
    for name,(lo,hi) in windows.items():
        for fid in range(1,5):
            for a,b,t in intervals(trans[fid],stop):
                dt=overlap(a,b,lo,min(hi,lastacktime[fid]))
                if not dt:continue
                for key,condition in (('cwnd_alone',t['mask']==1),('psn',t['mask']&2),
                    ('nic_busy',t['mask']&8),('nic_idle',not t['mask']&8)):
                    if condition:traffic_windows[name][f'QP{fid}_{key}_us']+=dt/1e6
    metrics['windows']={k:dict(v) for k,v in traffic_windows.items()}
    for q in events:
        fid=q['flow_id'];start=q['epoch_start_ps'];at=q['ts_ps'];end=q.get('restore_ps',lastacktime[fid])
        if not q['actual_shrink']:end=at
        before=Counter();after=[];state_at=None
        for a,b,t in intervals(trans[fid],stop):
            dt=overlap(a,b,start,at)
            if dt:before[str(t['mask'])]+=dt
            if a<=at<b:state_at=t
            if t['mask']==1 and overlap(a,b,at,end):after.append([max(a,at),min(b,end)])
        q['epoch_wait_masks_ps']=dict(before);q['wait_at_qa']=state_at
        q['post_independent_cwnd_intervals_ps']=after;q['post_independent_cwnd_us']=sum(b-a for a,b in after)/1e6
        q['cack_jumps_near_epoch']=[j for j in jumps[fid] if start<=j['time_ps']<=end]
        route=q.get('route',{});port=f"US{route.get('actual_spine','unknown')}->LS_4(0)"
        q['path_pfc_episodes']=[s for s in samples if s['port']==port and overlap(s['xoff_ps'],s['xon_ps'],start,end)]
        q['epoch_path_paused_ps']=sum(overlap(s['xoff_ps'],s['xon_ps'],start,at) for s in samples if s['port']==port)
        q['pfc_samples_complete']=all(sum(s['port']==p['port'] for s in samples)==p['episodes'] for p in pfc)
        assert q['model']['QA']==1
    return dict(metrics=metrics,events=events,physical_ports=ports,queues=queues,pfc=pfc,pfc_samples=samples)

def prefix_check(normal,single,at):
    def lines(p):
        for l in p.open():
            l=l.lstrip('.')
            if l.startswith(('ConflictQa ','ConflictQaConfig ')):continue
            if l.startswith('Logging to '):l='Logging to <output-path>\n'
            yield l
    n=0
    for a,b in zip_longest(lines(normal),lines(single)):
        if a!=b:
            assert a.startswith('ConflictNscc ') and b.startswith('ConflictNscc '),(a,b)
            x,y=row(a),row(b);assert x['ts_ps']==y['ts_ps']==at
            assert x['cwnd_before']==y['cwnd_before'] and x['QA']==y['QA']==1
            assert x['cwnd_after']<y['cwnd_after'] and x['unique_bytes']==y['unique_bytes']
            assert {k:v for k,v in x.items() if k!='cwnd_after'}=={k:v for k,v in y.items() if k!='cwnd_after'}
            return dict(equal_protocol_lines_before=n,first_difference_normal=x,first_difference_intervention=y)
        n+=1
    raise AssertionError('intervention had no target cut difference')

def export_event_catalog(result,out):
    rows=[]
    for name,r in result.items():
        if not name.startswith('original/'):continue
        for q in r['events']:
            m=q['model'];route=q['route'];s=q['send'];masks=q['epoch_wait_masks_ps']
            duration=lambda bit:sum(v for k,v in masks.items() if int(k)&bit)/1e6
            rows.append(dict(mode=name.split('/')[1],QP=q['flow_id'],time_us=q['ts_ps']/1e6,
                bytePSN=q['bytePSN'],attempt=s['attempt'],EV=s['EV'],stable_spine=route['stable_spine'],
                actual_spine=route['actual_spine'],epoch_start_us=q['epoch_start_ps']/1e6,
                scheduled_end_us=q['epoch_end_ps']/1e6,raw_received=q['raw_achieved'],effective_received=q['achieved'],
                gate=q['low_gate'],delay_high=q['delay_high'],trigger=q['trigger'],loss=q['loss'],ECN=m['ECN'],
                qdelay_us=q['delay_ps']/1e6,stale_epoch=q['stale_epoch'],cwnd_before=q['before'],cwnd_after=q['after'],
                inflight_before=m['inflight_before'],inflight_after=m['inflight_after'],
                would_shrink=q['would_shrink'],actual_shrink=q['actual_shrink'],
                epoch_cwnd_us=duration(1),epoch_PSN_us=duration(2),epoch_NIC_busy_us=duration(8),
                epoch_source_PFC_us=duration(4),epoch_actual_path_PG_paused_us=q['epoch_path_paused_ps']/1e6,
                post_independent_cwnd_us=q['post_independent_cwnd_us']))
    with (out/'all_original_qa_events.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--export-only',action='store_true')
    args=p.parse_args();out=args.root;result={}
    if args.export_only:
        export_event_catalog(json.loads((out/'qa_analysis.json').read_text()),out);return
    for mode in ('H','H-shadow','HG'):
        events=original_events(mode,out)
        result['original/'+mode]=analyze(OLD/'scene3'/mode/'logout.log',events)
        print('analyzed original/'+mode,flush=True)
    for phase in ('no-cut','single-147289280','single-931016000'):
        for mode in ('H-shadow','HG'):
            log=out/phase/'scene3'/mode/'logout.log'
            if not log.exists():continue
            result[phase+'/'+mode]=analyze(log,observed_events(log));print('analyzed '+phase+'/'+mode,flush=True)
            if phase.startswith('single-'):
                result[phase+'/'+mode]['prefix_check']=prefix_check(out/'normal/scene3/HG/logout.log',log,int(phase.split('-')[1]))
    g=result['original/HG']['metrics'];gn=result['no-cut/HG']['metrics']
    s=result['original/H-shadow']['metrics'];sn=result['no-cut/H-shadow']['metrics']
    contrast=dict(J_G_us=g['cct_us']-gn['cct_us'],J_S_us=s['cct_us']-sn['cct_us'])
    contrast['I_QA_us']=contrast['J_G_us']-contrast['J_S_us'];result['contrast']=contrast
    (out/'qa_analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    export_event_catalog(result,out)
    print(json.dumps(contrast),flush=True)
    columns=('cct_us','QA','MD','cwnd_alone_us','psn_us','source_nic_idle_active_us','background_mean_fct_us',
        'background_max_fct_us','ack_qdelay_mean_us','ack_qdelay_p99_us','fabric_paused_us','fabric_blocked_us',
        'fabric_episodes','fabric_queue_peak_bytes','nacks','rtos','rx_bitmap_overflows','buffer_overflows','completed')
    with (out/'qa_results.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=('cell',)+columns,lineterminator='\n');w.writeheader()
        for name,r in result.items():
            if 'metrics' in r:w.writerow(dict(cell=name,**{k:r['metrics'][k] for k in columns}))

if __name__=='__main__':main()
