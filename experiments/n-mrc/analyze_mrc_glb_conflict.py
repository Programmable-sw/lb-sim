"""Stream target-QP traces; preserve evidence and label unproved causal links."""
import argparse
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import re
from analyze_glb_weight_audit import fields,number,pfc

def row(line):return {k:number(v) for k,v in fields(line).items()}
def analyze(log):
    counts=Counter();early=Counter();finishes={};sends={};routes={};marks=defaultdict(list)
    glb_candidates={};feedback={};shrink=[];held=Counter();ports=[];qports=[];qbins=[];pfcrows=[];pfcbins=[]
    configs={};initial_configs={};waits={};transition_counts=Counter();pathbins=defaultdict(Counter);evstates=Counter();meta={}
    ev_actual_paths=defaultdict(Counter)
    wait_state={fid:(0,0) for fid in range(1,5)};reduction_owner={};integrals=defaultdict(Counter);early_integrals=defaultdict(Counter)
    def finish_wait(fid,now):
        if fid not in wait_state:return
        old_time,mask=wait_state[fid];dt=now-old_time;assert dt>=0
        integrals[fid][mask]+=dt
        early_integrals[fid][mask]+=max(0,min(now,1_000_000_000)-min(old_time,1_000_000_000))
        owner=reduction_owner.get(fid)
        if owner is not None and mask==1:
            event=shrink[owner];event['later_cwnd_alone_ps']=event.get('later_cwnd_alone_ps',0)+dt
            event['later_cwnd_alone_common_ps']=event.get('later_cwnd_alone_common_ps',0)+max(0,min(now,1_000_000_000)-min(old_time,1_000_000_000))
        wait_state[fid]=(now,mask)
    for line in log.open():
        line=line.lstrip('.')
        m=re.search(r'finished at ([0-9.]+).* flowid (\d+)',line)
        if m:finishes[int(m[2])]=float(m[1])
        tag=line.split(' ',1)[0]
        if not tag.startswith(('Conflict','Audit','SharedBuffer','PaperGlb','RoceDiag','NsccDiag')):continue
        r=row(line)
        if tag=='ConflictSend':sends[r['flow_id'],r['bytePSN'],r['ts_ps']]=r;counts['sends']+=1
        elif tag=='ConflictGlbCandidate':
            glb_candidates[r['flowid'],r['psn'],r['attempt'],r['spine']]=r
        elif tag=='ConflictRoute':
            if r['background'] or r['kind']!='data' or r['location']!='source-up':continue
            key=(r['flowid'],r['psn'],r['attempt']);candidate=glb_candidates.pop((*key,r.get('actual_spine',r['actual'])),None)
            r['selected_observation']=candidate
            # Keep only chosen observation, release other paths for this packet.
            for spine in range(8):glb_candidates.pop((*key,spine),None)
            routes[key]=r;counts['routes']+=1;counts['remapped']+=r['stable']!=r['actual']
            ev_actual_paths[f"{r['flowid']}/{r['ev']}"][str(r.get('actual_spine',r['actual']))]+=1
            if r['time_ps']<1_000_000_000:early['routes']+=1;early['remapped']+=r['stable']!=r['actual']
            b=r['time_ps']//100_000_000
            pathbins[b]['actual_spine_'+str(r.get('actual_spine',r['actual']))]+=1
            pathbins[b]['stable_spine_'+str(r.get('stable_spine',r['stable']))]+=1
        elif tag=='ConflictPacketEcn':marks[r['flowid'],r['psn'],r['attempt']].append(r)
        elif tag=='ConflictPortHeld':held[r['port']]+=1
        elif tag=='ConflictFeedback':
            psn=r.get('delivered_bytePSN',r.get('missing_bytePSN',r.get('trigger_bytePSN',0)))
            feedback[r['flow_id'],r['ts_ps'],psn]=r
            counts['feedback_'+r['kind']]+=1
        elif tag=='ConflictNscc':
            finish_wait(r['flow_id'],r['ts_ps'])
            for k in ('MD','QA','FI','fair','proportional','adjustment'):
                counts[k]+=r[k]
                if r['ts_ps']<1_000_000_000:early[k]+=r[k]
            if r['call']=='ack':
                target=configs[r['flow_id']]['target_ps']
                counts[f"quadrant_ECN{r['ECN']}_delay{'high' if r['raw_qdelay_ps']>=target else 'low'}"]+=1
            if r['cwnd_after']<r['cwnd_before']:
                counts['window_shrink_'+r['call']]+=1
                f=feedback.get((r['flow_id'],r['ts_ps'],r['bytePSN']))
                send=None;route=None;ecn=[]
                if f and f['kind']=='ACK':
                    send=sends.get((r['flow_id'],f.get('delivered_bytePSN',0),f.get('echoed_ts_ps',-1)))
                    if send:
                        key=(r['flow_id'],send['bytePSN'],send['wire_attempt']);route=routes.get(key);ecn=marks.get(key,[])
                shrink.append(dict(model=r,feedback=f,send=send,route=route,actual_local_ecn=ecn))
                reduction_owner[r['flow_id']]=len(shrink)-1
            else:
                owner=reduction_owner.get(r['flow_id'])
                if owner is not None and r['cwnd_after']>=shrink[owner]['model']['cwnd_before']:
                    reduction_owner.pop(r['flow_id'],None)
        elif tag=='ConflictWait':waits[r['flow_id'],r['mask']]=r
        elif tag=='ConflictWaitTransition':
            finish_wait(r['flow_id'],r['ts_ps']);wait_state[r['flow_id']]=(r['ts_ps'],r['mask'])
            transition_counts[r['flow_id']]+=1
        elif tag=='ConflictEvState':evstates[str(r.get('cause','state_change'))]+=1
        elif tag=='ConflictNsccConfig':
            configs[r['flow_id']]=r;initial_configs.setdefault(r['flow_id'],r)
        elif tag=='AuditPort':ports.append(r)
        elif tag=='AuditPfc':pfcrows.append(r)
        elif tag=='AuditPfcBin':pfcbins.append(r)
        elif tag=='ConflictPortQueue':qports.append(r)
        elif tag=='ConflictPortQueueBin':qbins.append(r)
        elif tag in ('ConflictCompletion','SharedBufferDiag','PaperGlbDiag','RoceDiag','NsccDiag'):
            meta[tag]=r
            if tag=='ConflictCompletion':
                for fid in range(1,5):finish_wait(fid,r['time_ps'])
    wait_summary={}
    for fid in range(1,5):
        c=Counter()
        for mask in range(32):
            r=waits.get((fid,mask),{})
            assert r.get('full_ps',0)==integrals[fid][mask],(fid,mask,'full wait transition mismatch')
            assert r.get('common_0_1ms_ps',0)==early_integrals[fid][mask],(fid,mask,'common wait transition mismatch')
            for window,key in (('full','full_ps'),('common','common_0_1ms_ps')):
                dt=r.get(key,0)
                for bit,name in ((1,'cwnd'),(2,'psn'),(4,'pfc'),(8,'nic_busy'),(16,'no_app')):
                    if mask&bit:c[window+'_'+name+'_us']+=dt/1e6
                if mask==1:c[window+'_cwnd_alone_us']+=dt/1e6
                if mask==2:c[window+'_psn_alone_us']+=dt/1e6
                if mask==4:c[window+'_pfc_alone_us']+=dt/1e6
                if mask==8:c[window+'_nic_alone_us']+=dt/1e6
                if mask&1 and not mask&(2|4|16):c[window+'_cwnd_without_psn_pfc_noapp_us']+=dt/1e6
        wait_summary[fid]=dict(c)
    # Link identities must match actual sends; do not silently accept corrupted EV/path echo.
    joins=Counter()
    for (fid,ts,_),f in feedback.items():
        if f['kind']!='ACK':continue
        s=sends.get((fid,f.get('delivered_bytePSN',0),f.get('echoed_ts_ps',-1)))
        if not s:joins['unmatched_or_cumulative']+=1;continue
        route=routes.get((fid,s['bytePSN'],s['wire_attempt']))
        if not route:joins['missing_route']+=1;continue
        joins['joined']+=1
        joins['ev_mismatch']+=f['echoed_EV']!=s['EV']
        joins['actual_path_mismatch']+=f['echoed_path']!=route['actual']
    assert not joins['ev_mismatch'] and not joins['actual_path_mismatch'],joins
    main_cct=max(finishes[f] for f in (1,2,3,4))
    pfc_full=pfc(pfcrows);pfc_early=pfc([r for r in pfcbins if r['bin']<10])
    return dict(foreground_cct_us=main_cct,foreground_goodput_Gbps=4*(64<<20)*8/main_cct/1000,
        completed=len(finishes),foreground_finishes= {f:finishes[f] for f in (1,2,3,4)},all_finish_us=max(finishes.values()),
        counts=dict(counts),common_0_1ms=dict(early),wait=wait_summary,nscc_initial_config=initial_configs,nscc_actual_config=configs,
        feedback_route_join=dict(joins),window_shrink_events=shrink,
        physical_ports=ports,queues=qports,queue_bins=qbins,pfc=pfc_full,pfc_common=pfc_early,
        held_foreground_by_port=dict(held),path_by_100us={str(b):dict(v) for b,v in pathbins.items()},
        ev_state_events=dict(evstates),ev_actual_path_hist={k:dict(v) for k,v in ev_actual_paths.items()},
        metadata=meta,wait_transition_counts=dict(transition_counts))

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();result={};table=[]
    for scene in (1,2,3):
        for mode in ('H','HG','H-shadow'):
            log=args.root/f'scene{scene}'/mode/'logout.log'
            if not log.exists():continue
            r=analyze(log);result[f'{scene}/{mode}']=r
            c=r['counts'];pf=r['pfc'].get('fabric',{})
            entry=dict(scene=scene,mode=mode,cct_us=r['foreground_cct_us'],goodput_Gbps=r['foreground_goodput_Gbps'],
                completed=r['completed'],remapped=c.get('remapped',0),MD=c.get('MD',0),QA=c.get('QA',0),FI=c.get('FI',0),
                cwnd_alone_us=sum(w.get('full_cwnd_alone_us',0) for w in r['wait'].values()),
                psn_us=sum(w.get('full_psn_us',0) for w in r['wait'].values()),
                fabric_pfc=pf.get('episodes',0),fabric_blocked_us=pf.get('blocked_ps',0)/1e6,
                rtos=r['metadata']['RoceDiag']['rtos'],rx_overflows=r['metadata']['RoceDiag']['ooo_bitmap_overflows'])
            table.append(entry);print(json.dumps(entry),flush=True)
    (args.root/'analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    with (args.root/'results.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(table[0]),lineterminator='\n');w.writeheader();w.writerows(table)

if __name__=='__main__':main()
