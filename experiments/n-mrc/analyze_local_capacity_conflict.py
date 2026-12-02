"""Physical-path evidence; no inferred idle capacity or cumulative waits are wall-clock loss."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
import json
import math
from pathlib import Path
import re
from analyze_mrc_glb_conflict import row

BIN=100_000_000
def pct(v,p=.99):return sorted(v)[max(0,math.ceil(len(v)*p)-1)] if v else None
def split_wait(masks):
    r={name:sum(v for m,v in enumerate(masks) if m&bit) for bit,name in
       ((1,'cwnd_ps'),(2,'psn_ps'),(4,'pfc_ps'),(8,'nic_busy_ps'),(16,'no_app_ps'))}
    r['cwnd_alone_ps']=masks[1];return r
def avoidance_onset(bins):
    """First two consecutive100us bins below half first-bin bad-EV fraction; >=256packets each."""
    if not bins or not bins[0]['count'] or not bins[0]['stable_bad']:return None
    ref=bins[0]['stable_bad']/bins[0]['count'];previous=None
    for b in bins[1:]:
        good=b['count']>=256 and b['stable_bad']/b['count']<ref/2
        if good and previous is not None and b['bin']==previous+1:return previous*100
        previous=b['bin'] if good else None
    return None

def common_window(r,end_us):
    bs=[b for b in r['bins'] if b['bin']<end_us//100]
    count=sum(b['count'] for b in bs)
    return dict(end_us=end_us,all_foreground_QPs_active_through_window=all(q['FCT_us']>=end_us for q in r['qp']),
        stable_bad_fraction=sum(b['stable_bad'] for b in bs)/count,
        actual_bad_fraction=sum(b['actual_bad'] for b in bs)/count,
        background_source_Gbps=sum(b['background_source_wire_bytes'] for b in bs)*8/(end_us*1000),
        background_target_arrival_Gbps=sum(b.get('background_arrival_packets',0)*4160 for b in bs)*8/(end_us*1000),
        S0_total_Gbps=sum(b['wire_S0'] for b in bs)*8/(end_us*1000),
        healthy_total_Gbps=sum(sum(b['wire_S'+str(i)] for i in range(1,8)) for b in bs)*8/(end_us*1000),
        healthy_spare_capacity_upper_bound_Gbps=sum(b['healthy_spare_wire_bytes'] for b in bs)*8/(end_us*1000))

def read(out,label):
    manifest=json.loads((out/'manifest.json').read_text());cell=next(c for c in manifest['cells'] if c['label']==label)
    inputs=json.loads((out/f'{cell["stage"]}_flows.json').read_text());fg={f['id']:f for f in inputs if not f['background']}
    bg={f['id']:f for f in inputs if f['background']};flows={};sends={};routes={};feedback=[]
    bins=defaultdict(Counter);ports=[];data=[];queues=[];qbins=[];pfcs=[];meta={};branch=Counter();shrinks=Counter()
    forward=Counter();first_nscc={};last_nscc={};evs=defaultdict(Counter);background_routes=defaultdict(set)
    fabric_paused=Counter();ctrl=Counter();retx=None;nscc_delay=[];qp_bins=defaultdict(Counter);ev_state_samples=[]
    relevant={'A2aFlow','ConflictSend','ConflictRoute','ConflictFeedback','ConflictNscc','ConflictEvState',
        'AuditPort','AuditDataBin','ConflictPortQueue','ConflictPortQueueBin','AuditPfc','RoceDiag','SharedBufferDiag',
        'PaperGlbDiag','ConflictNsccConfig','ExperimentDownlink','A2aNicIdle','A2aNicIdleBin','A2aWaitBin'}
    nic_idle=[];nic_bins=[];waitbins=[];nscc_windows=defaultdict(list)
    with gzip.open(out/label/'logout.log.gz','rt') as log:
        for l in log:
            l=l.lstrip('.');tag=l.split(' ',1)[0]
            if l.startswith('New: '):retx=int(re.search(r'Rtx: (\d+)',l)[1])
            if tag not in relevant:continue
            r=row(l)
            if tag=='A2aFlow':
                for k in ('masks','post_masks'):r[k]=[int(x) for x in r[k].strip(',').split(',')]
                flows[r['flow_id']]=r
            elif tag=='ConflictSend':sends[r['flow_id'],r['bytePSN'],r['ts_ps']]=r
            elif tag=='ConflictRoute':
                fid=r['flowid']
                if r['location']=='source-up':
                    if r['kind']=='data':
                        if fid in fg:
                            b=bins[r['time_ps']//BIN];b['count']+=1;b['stable_bad']+=r['stable_spine']==0
                            b['actual_bad']+=r['actual_spine']==0;b['remapped']+=r['stable']!=r['actual']
                            b[f'actual_S{r["actual_spine"]}']+=1;b[f'stable_S{r["stable_spine"]}']+=1
                            z=qp_bins[fid,r['time_ps']//BIN];z['count']+=1
                            z['stable_bad']+=r['stable_spine']==0;z['actual_bad']+=r['actual_spine']==0
                            routes[fid,r['psn'],r['attempt']]=r
                            evs[fid][r['ev']]+=1
                        elif fid in bg:
                            background_routes[fid].add(r['actual_spine'])
                            forward['bg_source_packets']+=1
                            forward.setdefault('bg_source_leaf_first_ps',r['time_ps'])
                            forward['bg_source_leaf_last_ps']=r['time_ps']
                    elif fid in fg:
                        ctrl['seen']+=1;ctrl['remapped']+=r['actual']!=r['stable']
                if r['kind']=='data' and r['queue']=='US0->LS_4(0)':
                    forward['bad_fg_packets' if fid in fg else 'bad_bg_packets']+=1
                    if fid in bg:
                        b=bins[r['time_ps']//BIN];b['background_arrival_packets']+=1
                        forward.setdefault('bg_bad_first_ps',r['time_ps']);forward['bg_bad_last_ps']=r['time_ps']
            elif tag=='ConflictFeedback' and r['flow_id'] in fg and r['kind']=='ACK':feedback.append(r)
            elif tag=='ConflictNscc' and r['flow_id'] in fg:
                fid=r['flow_id'];first_nscc.setdefault(fid,r);last_nscc[fid]=r
                for k in ('MD','QA','FI','fair','proportional','adjustment'):branch[k]+=r[k]
                if r['cwnd_after']<r['cwnd_before']:shrinks['QA' if r['QA'] else 'MD' if r['MD'] else str(r['call'])]+=1
                nscc_windows[fid].append(r['cwnd_after']);nscc_delay.append(r['smooth_qdelay_after_ps'])
            elif tag=='AuditPort':ports.append(r)
            elif tag=='AuditDataBin':data.append(r)
            elif tag=='ConflictPortQueue':queues.append(r)
            elif tag=='ConflictPortQueueBin':qbins.append(r)
            elif tag=='AuditPfc':pfcs.append(r)
            elif tag=='A2aNicIdle':nic_idle.append(r)
            elif tag=='A2aNicIdleBin':nic_bins.append(r)
            elif tag=='A2aWaitBin':waitbins.append(r)
            elif tag=='ConflictEvState':
                branch['EV_state_events']+=1;ev_state_samples.append(r)
            else:meta[tag]=r
    assert set(flows)==set(fg)|set(bg)
    assert not ctrl['remapped']
    assert all(background_routes[fid]=={0} for fid in bg)
    joins=Counter();path_feedback=defaultdict(list)
    for f in feedback:
        s=sends.get((f['flow_id'],f['delivered_bytePSN'],f['echoed_ts_ps']))
        if not s:joins['unmatched_or_cumulative']+=1;continue
        r=routes.get((f['flow_id'],s['bytePSN'],s['wire_attempt']))
        if not r:joins['missing_route']+=1;continue
        joins['joined']+=1;joins['EV_mismatch']+=f['echoed_EV']!=s['EV']
        joins['actual_path_mismatch']+=f['echoed_path']!=r['actual']
        path_feedback[r['actual_spine']].append(f)
    assert not joins['EV_mismatch'] and not joins['actual_path_mismatch'] and joins['joined']
    for f in fg.values():
        x=flows[f['id']];assert x['size']==f['size'] and x['start_ps']==0
    cct=max(flows[f]['finish_ps'] for f in fg)/1e6;fcts=[(flows[f]['finish_ps']-flows[f]['start_ps'])/1e6 for f in fg]
    bfcts=[(flows[f]['finish_ps']-flows[f]['start_ps'])/1e6 for f in bg]
    fore_src={f['src'] for f in fg.values()};bg_src={f['src'] for f in bg.values()}
    def nic_source(port):
        m=re.search(r'SRC(\d+)',port);return int(m[1]) if m else None
    physical=[]
    finish=max(x['finish_ps'] for x in flows.values())
    for spine in range(8):
        name=f'US{spine}->LS_4(0)';d=[x for x in data if x['port']==name and x['pg']==3]
        q=[x for x in queues if x['port']==name and x['pg']==3]
        physical.append(dict(spine=spine,wire_data_bytes=sum(x['bytes'] for x in d),
            run_average_Gbps=sum(x['bytes'] for x in d)*8000/finish,
            during_foreground_full_bins_total_Gbps=sum(x['bytes'] for x in d if x['bin']<int(cct//100))*8/(max(1,int(cct//100))*100000),
            queue_peak_bytes=max((x['peak_bytes'] for x in q),default=0),ecn=sum(x['ecn'] for x in q)))
    final_bins=[]
    for b in sorted(bins):
        x=dict(bin=b,**bins[b]);x.setdefault('count',0);x.setdefault('stable_bad',0);x.setdefault('actual_bad',0)
        for spine in range(8):
            x[f'wire_S{spine}']=sum(d['bytes'] for d in data if d['port']==f'US{spine}->LS_4(0)' and d['pg']==3 and d['bin']==b)
        qb=[q for q in qbins if q['port']=='US0->LS_4(0)' and q['pg']==3 and q['bin']==b]
        x['bad_mean_queue_bytes']=sum(q['area_byte_ps'] for q in qb)/BIN
        x['bad_peak_queue_bytes']=max((q['peak_bytes'] for q in qb),default=0)
        x['bad_ecn']=sum(q['ecn'] for q in qb)
        x['healthy_spare_wire_bytes']=sum(max(0,5000000-x[f'wire_S{s}']) for s in range(1,8))
        x['foreground_pending_nic_idle_ps']=sum(n['ps'] for n in nic_bins if n['bin']==b and nic_source(n['port']) in fore_src)
        x['foreground_cwnd_alone_ps']=sum(w['ps'] for w in waitbins if w['bin']==b and w['mask']==1)
        x['background_source_wire_bytes']=sum(d['bytes'] for d in data if d['bin']==b and nic_source(d['port']) in bg_src)
        final_bins.append(x)
    waits=[sum(flows[f]['masks'][m] for f in fg) for m in range(32)]
    stats=dict(label=label,mode=cell['mode'],rate_Mbps=cell['downlink_mbps'],foreground_completed=len(fg),background_completed=len(bg),
        cct_us=cct,mean_fct_us=sum(fcts)/len(fcts),p99_fct_us=pct(fcts),max_fct_us=max(fcts),
        goodput_Gbps=sum(f['size'] for f in fg.values())*8/cct/1000,
        background_mean_fct_us=sum(bfcts)/len(bfcts) if bg else None,background_p99_fct_us=pct(bfcts),
        background_last_complete_us=max((flows[f]['finish_ps'] for f in bg),default=0)/1e6,
        foreground_actual_pending_nic_idle_us=sum(n['pending_idle_ps'] for n in nic_idle if nic_source(n['port']) in fore_src)/1e6,
        waits_us={k.replace('_ps','_us'):v/1e6 for k,v in split_wait(waits).items()},
        branch=dict(branch),actual_window_decrease_events=dict(shrinks),feedback_join=dict(joins),
        fabric_blocked_us=sum(p['blocked_ps'] for p in pfcs if p['kind']=='fabric')/1e6,
        fabric_paused_us=sum(p['paused_ps'] for p in pfcs if p['kind']=='fabric')/1e6,
        pfc_by_direction={direction:dict(episodes=sum(p['episodes'] for p in pfcs if p['direction']==direction),
            blocked_us=sum(p['blocked_ps'] for p in pfcs if p['direction']==direction)/1e6) for direction in ('nic-leaf','leaf-spine','spine-leaf','leaf-nic')},
        retransmissions=retx,roce=meta['RoceDiag'],buffer=meta['SharedBufferDiag'],
        stable_bad_fraction=sum(b['stable_bad'] for b in final_bins)/sum(b['count'] for b in final_bins),
        actual_bad_fraction=sum(b['actual_bad'] for b in final_bins)/sum(b['count'] for b in final_bins),
        remap_fraction=sum(b.get('remapped',0) for b in final_bins)/sum(b['count'] for b in final_bins),
        avoidance_onset_us=avoidance_onset([b for b in final_bins if b['count']]),
        path_feedback={s:dict(count=len(v),ECN_fraction=sum(f['ECN'] for f in v)/len(v),
            mean_raw_rtt_us=sum(f['raw_rtt_ps'] for f in v)/len(v)/1e6,
            mean_raw_qdelay_us=sum(f['raw_qdelay_before_ps'] for f in v)/len(v)/1e6,
            p99_raw_qdelay_us=pct([f['raw_qdelay_before_ps']/1e6 for f in v])) for s,v in path_feedback.items()},
        forward_counts=dict(forward))
    if bg:
        span=forward['bg_source_leaf_last_ps']-forward['bg_source_leaf_first_ps']
        arrival_span=forward['bg_bad_last_ps']-forward['bg_bad_first_ps']
        stats['background_observed']=dict(nominal_wire_pacing_Gbps=160,
            source_leaf_packet_span_us=span/1e6,
            target_queue_arrival_span_us=arrival_span/1e6,
            source_span_average_wire_Gbps=forward['bg_source_packets']*4160*8000/span,
            target_arrival_span_average_wire_Gbps=forward['bad_bg_packets']*4160*8000/arrival_span,
            source_wire_bytes=sum(d['bytes'] for d in data if d['pg']==3 and nic_source(d['port']) in bg_src),
            all_packets_on_S0=forward['bg_source_packets']==forward['bad_bg_packets']==sum(x['size']//4096 for x in bg.values()))
    mapping=json.loads((out/'mapping.json').read_text())
    stable_spines={int(x['index']):int(x['spine']) for x in mapping['fibs'] if x['leaf']=='0'}
    states_by_stable=defaultdict(Counter)
    for e in ev_state_samples:states_by_stable[stable_spines[e['EV']%8]][e['cause']]+=1
    return dict(stats=stats,physical=physical,bins=final_bins,metadata=meta,
        EV_state_events_by_stable_spine={s:dict(c) for s,c in states_by_stable.items()},
        qp_path_bins=[dict(flow_id=f,bin=b,**v) for (f,b),v in sorted(qp_bins.items())],
        ev_state_samples=ev_state_samples,
        qp=[dict(flow_id=f,FCT_us=(flows[f]['finish_ps']-flows[f]['start_ps'])/1e6,
            qa=flows[f]['qa'],md=flows[f]['md'],cut_bytes=flows[f]['cut_bytes'],waits=split_wait(flows[f]['masks']),
            min_cwnd=min(nscc_windows[f]),max_cwnd=max(nscc_windows[f])) for f in fg])

def main():
    p=argparse.ArgumentParser();p.add_argument('out',type=Path);a=p.parse_args()
    manifest=json.loads((a.out/'manifest.json').read_text());result={}
    for c in manifest['cells']:
        result[c['label']]=read(a.out,c['label']);print('analyzed '+c['label'],flush=True)
    medium=[k for k in result if k in ('E','F','E0','F0','E-shadow')]
    if medium:
        end_us=int(min(result[k]['stats']['cct_us'] for k in medium)//100)*100
        for k in medium:result[k]['common']=common_window(result[k],end_us)
    (a.out/'analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    for label,r in result.items():
        if not r['bins']:continue
        keys=sorted(set().union(*(x.keys() for x in r['bins'])))
        with (a.out/f'{label}_bins.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n');w.writeheader();w.writerows(r['bins'])
    with (a.out/'results.csv').open('w',newline='') as f:
        rs=[{k:v for k,v in r['stats'].items() if not isinstance(v,dict)} for r in result.values()]
        w=csv.DictWriter(f,fieldnames=sorted(set().union(*(x.keys() for x in rs))),lineterminator='\n');w.writeheader();w.writerows(rs)
    print(json.dumps({k:{x:v['stats'][x] for x in ('cct_us','goodput_Gbps','actual_bad_fraction')} for k,v in result.items()},indent=2))
if __name__=='__main__':main()
