"""Five fixed A2A configurations: measured scopes only, no simulator invocation."""
import argparse,csv,gzip,hashlib,json,math
from pathlib import Path
import numpy as np
from extract_sync_visuals import load_run,sha,quantile,contained_bins,group_balance,hist_quantile_interval,age_group,write_csv,PS_US,KI
from analyze_a2a_qa_factorial import percentile
from analyze_mrc_glb_conflict import row

ROOT=Path(__file__).resolve().parents[2]
ARCHIVE=ROOT/'experiments/n-mrc/output/final_sync_seed13_20261019'
LABELS=('H','HG15','HG30','HG50','HG100')
PAIRS={'H':(15,30),'HG15':(15,30),'HG30':(30,45),'HG50':(50,70),'HG100':(100,120)}
TARGETS=(1685,31929,46382,54920)

def common_end(ccts):return int(min(11100,min(ccts))//100)*100

def terminal_queues(run,start_us):
    area=0;peak=0;gcn=None
    for line in gzip.open(run['directory']/'aggregate.log.gz','rt'):
        tag=line.lstrip('.').split(' ',1)[0]
        if tag=='PaperGlbDiag':gcn=row(line)
        elif tag=='ConflictPortQueueBin':
            r=row(line)
            if r['bin']*100>=start_us:
                area+=r['area_byte_ps'];peak=max(peak,r['peak_bytes'])
    assert gcn is not None and gcn['gcn_packets']==gcn['gcn_deliveries'],'GCN packets not drained'
    assert area==0 and peak==0,'Observed physical queues not empty in terminal idle window'
    return dict(all_observed_PG_tail_area_byte_ps=area,all_observed_PG_tail_peak_bytes=peak,gcn_packets=gcn['gcn_packets'],gcn_deliveries=gcn['gcn_deliveries'])

def key_qp(flows,id,barrier_ps):
    f=flows[str(id)];nxt=flows.get(str(id+8));roundno=(id-1)//16256+1
    if nxt is not None:
        assert nxt['src']==f['src'] and nxt['start_ps']==f['finish_ps']
    return dict(flow_id=id,round=roundno,src=f['src'],lane_root_id=id-8*(((id-1)%127)//8),
        MD=f['md'],QA=f['qa'],minimum_cwnd_bytes=None,independent_cwnd_us=f['masks'][1]/PS_US,
        FCT_us=(f['finish_ps']-f['start_ps'])/PS_US,start_us=f['start_ps']/PS_US,finish_us=f['finish_ps']/PS_US,
        successor_id=nxt['flow_id'] if nxt else None,successor_start_us=nxt['start_ps']/PS_US if nxt else None,
        barrier_us=barrier_ps/PS_US)

def verify_cell(run,reference):
    m=run['manifest'];a=run['analysis'];v=a['metrics'];r=reference
    assert m['binary_sha256']==r['binary_sha256'] and m['input_sha256']==r['input_sha256'] and m['topology_sha256']==r['topology_sha256']
    assert m['seed']==13 and (m['interval_us'],m['lease_us'])==PAIRS[run['label']]
    def norm(c):
        c=c[:]
        for flag in ('-o','-glb_gcn_update_us','-glb_remote_lease_us','-mrc_glb_experiment'):c[c.index(flag)+1]='AUTHORIZED'
        return c
    assert norm(m['command'])==norm(r['command'])
    assert m['environment']==r['environment']
    for name,h in m['artifact_sha256'].items():assert sha(run['directory']/name)==h,name
    assert v['completed']==65024 and v['background_completed']==3200 and len(a['rounds'])==4
    assert all(x['completed']==16256 and x['barrier_roots']==1024 for x in a['rounds'])
    assert v['retransmissions']==v['roce']['rtos']==v['roce']['ooo_bitmap_overflows']==v['buffer']['overflows']==0
    assert v['buffer']['pfc_active']==0 and v['buffer']['pfc_pause']==v['buffer']['pfc_resume']
    assert a['metadata']['ConflictCompletion']['all_done']==a['metadata']['ConflictCompletion']['all_submitted']==68224
    bg=json.loads((run['directory']/'background_mapping.json').read_text())
    assert bg==json.loads((ARCHIVE/'W3/HG15/background_mapping.json').read_text())

def scoped(run,scope,start,end):
    a=run['analysis'];arr=run['arrays'];bs=list(contained_bins(start,end));assert bs
    duration=len(bs)*100;q=arr['area'][:,:,bs]/(100*PS_US*KI);u=arr['bytes'][:,:,bs]*8/(100*1000*400)
    spreads=[];cvs=[]
    for i in range(len(bs)):
        for leaf in range(8):
            spread,_=group_balance(q[leaf,:,i]);_,cv=group_balance(u[leaf,:,i]);spreads.append(spread)
            if cv is not None:cvs.append(cv)
    pfc=[x for x in a['pfcbins'] if x['kind']=='fabric' and x['bin'] in bs]
    # Per-QP waiting is stored in 100us aggregate bins; use exactly the same scoped bins.
    waits=[x for x in a['waitbins'] if x['bin'] in bs and x['mask']==1]
    hist=np.zeros(8,dtype=np.int64);n=fresh=excluded=0;agesum=0;maxage=0
    for x in run['age']:
        if x['bin'] not in bs:continue
        n+=x['count'];fresh+=x['accepted']
        if age_group(x)!='fresh':excluded+=x['accepted'];continue
        hist+=np.array([int(z) for z in x['age_hist'].strip(',').split(',')]);agesum+=x['generated_age_ps_sum'];maxage=max(maxage,x['generated_age_ps_max']/PS_US)
    p95=hist_quantile_interval(hist.tolist(),[0,1,5,10,15,30,100,1000,float('inf')],.95) if hist.sum() else (None,None)
    return dict(label=run['label'],scope=scope,requested_start_us=start,requested_end_us=end,
        observed_start_us=bs[0]*100,observed_end_us=(bs[-1]+1)*100,trimmed_left_us=bs[0]*100-start,trimmed_right_us=end-(bs[-1]+1)*100,
        CV_mean=float(np.mean(cvs)),CV_P99=percentile(cvs,.99),active_leaf_bins=len(cvs),data_util=float(u.mean()),data_Gbps=float(arr['bytes'][:,:,bs].sum()*8/(duration*1000)),
        queue_mean_KiB=float(q.mean()),queue_bin_mean_P95_KiB=quantile(q.flatten().tolist(),.95),queue_peak_KiB=float(arr['peak'][:,:,bs].max()/KI),
        spread_mean_KiB=float(np.mean(spreads)),spread_P95_KiB=quantile(spreads,.95),ecn_actions=int(arr['ecn'][:,:,bs].sum()),
        fabric_xoff=sum(x['xoff'] for x in pfc),fabric_paused_us=sum(x['paused_ps'] for x in pfc)/PS_US,fabric_blocked_us=sum(x['blocked_ps'] for x in pfc)/PS_US,
        independent_cwnd_us=sum(x['ps'] for x in waits)/PS_US,
        pending_idle_NIC_us=sum(x['ps'] for x in a['idlebins'] if x['bin'] in bs)/PS_US,
        age_mean_us=agesum/int(hist.sum())/PS_US if hist.sum() else None,
        age_P95_lower_us=p95[0],age_P95_upper_us=min(p95[1],maxage) if p95[1] is not None else None,
        age_max_us=maxage if n else None,age_queries=n,age_expired=n-fresh,age_fresh_coverage=(fresh-excluded)/fresh if fresh else None,
        instantaneous_queue_P95_KiB=None,QueueError_mean=None)

def extract(newroot,out):
    assert not out.exists(),'Separate output directory required; no overwrite'
    archive=json.loads((ARCHIVE/'archive_manifest.json').read_text())
    for name,h in archive['artifact_sha256'].items():assert sha(ARCHIVE/name)==h,name
    ref=json.loads((ARCHIVE/'W3/HG15/manifest.json').read_text())
    runs=[]
    for label in LABELS:
        source=newroot if label in ('HG30','HG50') else ARCHIVE
        run=load_run(source,label);run['directory']=source/'W3'/label;verify_cell(run,ref);runs.append(run)
    common=common_end([r['analysis']['metrics']['cct_us'] for r in runs]);assert common>0
    allscopes=[];globalrows=[];keyrows=[];critical=[];roundrows=[];paths=[];qp_rows=[];drain=[]
    for run in runs:
        l=run['label'];a=run['analysis'];v=a['metrics'];flows=a['flows'];fg=[f for f in flows.values() if not f['background']]
        windows=[('common',0,common),('full_run',0,run['end_us'])]+[(f"round{x['round']}",x['start_ps']/PS_US,x['finish_ps']/PS_US) for x in a['rounds']]
        for scope,start,end in windows:
            allscopes.append(scoped(run,scope,start,end));bs=list(contained_bins(start,end));duration=len(bs)*100
            for leaf in range(8):
                for spine in range(8):
                    q=run['arrays']['area'][leaf,spine,bs]/(100*PS_US*KI)
                    paths.append(dict(label=l,scope=scope,leaf=leaf,spine=spine,physical_port=f'US{spine}->LS_{leaf}(0)',pg=3,duration_us=duration,
                        mean_queue_KiB=float(q.mean()),P95_of_100us_mean_KiB=quantile(q.tolist(),.95),peak_KiB=float(run['arrays']['peak'][leaf,spine,bs].max()/KI),
                        data_bytes=int(run['arrays']['bytes'][leaf,spine,bs].sum()),data_util=float(run['arrays']['bytes'][leaf,spine,bs].sum()*8/(duration*1000*400)),ecn_actions=int(run['arrays']['ecn'][leaf,spine,bs].sum())))
        wait=[f['masks'][1]/PS_US for f in fg];n4=sum(x>0 for x in wait)
        g=dict(label=l,interval_us=PAIRS[l][0] if l!='H' else None,lease_us=PAIRS[l][1] if l!='H' else None,CCT_ms=v['cct_us']/1000,
            FCT_mean_us=v['mean_fct_us'],FCT_P99_us=v['p99_fct_us'],FCT_max_us=v['max_fct_us'],MD=v['MD'],QA=v['QA'],
            QPs_MD=sum(f['md']>0 for f in fg),QPs_QA=sum(f['qa']>0 for f in fg),FI=run['glb']['NsccDiag']['fast'],N4=n4,
            independent_cwnd_us=v['cwnd_alone_us'],wait_P50_us=quantile(wait,.5),wait_P95_us=quantile(wait,.95),wait_P99_us=quantile(wait,.99),wait_max_us=max(wait),
            limited_QP_wait_mean_us=v['cwnd_alone_us']/n4 if n4 else 0,QA_cut_bytes=v['qa_cut_bytes'],MD_cut_bytes=None,FI_growth_bytes=None,
            PSN_us=v['psn_us'],PFC_QP_us=v['source_pfc_us'],NIC_busy_us=v['nic_busy_us'],pending_idle_NIC_us=v['actual_pending_nic_idle_us'],
            background_mean_FCT_us=v['background_mean_fct_us'],background_P99_FCT_us=v['background_p99_fct_us'],
            retx=v['retransmissions'],RTO=v['roce']['rtos'],bitmap_overflow=v['roce']['ooo_bitmap_overflows'],buffer_drop=v['buffer']['overflows'],
            foreground_completed=v['completed'],background_completed=v['background_completed'],barriers=4,
            fabric_xoff_full=sum(x['episodes'] for direction,x in v['pfc_by_direction'].items() if direction in ('leaf-spine','spine-leaf')),
            fabric_blocked_full_us=v['fabric_blocked_us'],fabric_paused_full_us=v['fabric_paused_us'],all_xoff_full=v['buffer']['pfc_pause'])
        commonrow=next(x for x in allscopes if x['label']==l and x['scope']=='common')
        g.update({f'common_{k}':val for k,val in commonrow.items() if k not in ('label','scope')})
        for rnd in a['rounds']:
            roundrows.append(dict(label=l,round=rnd['round'],CCT_ms=rnd['cct_us']/1000,start_us=rnd['start_ps']/PS_US,barrier_us=rnd['finish_ps']/PS_US))
        for id in TARGETS:keyrows.append(dict(label=l,**key_qp(flows,id,a['rounds'][(id-1)//16256]['finish_ps'])))
        for c in a['critical']:
            lane=c['critical_lane'];critical.append(dict(label=l,round=c['round'],src=lane[0]['src'],root_id=lane[0]['flow_id'],last_id=lane[-1]['flow_id'],
                lane_independent_cwnd_us=sum(f['cwnd_alone_us'] for f in lane),barrier_us=lane[-1]['finish_ps']/PS_US))
        for f in fg:qp_rows.append(dict(label=l,flow_id=f['flow_id'],MD=f['md'],QA=f['qa'],independent_cwnd_us=f['masks'][1]/PS_US,FCT_us=(f['finish_ps']-f['start_ps'])/PS_US))
        # Exact archive bins integrate queue occupancy until stop. Last 500us must be idle.
        endbin=int(run['end_us']//100);idlebegin=endbin-5
        idle_area=run['arrays']['area'][:,:,idlebegin:endbin].sum();idle_bytes=run['arrays']['bytes'][:,:,idlebegin:endbin].sum()
        assert idle_area==0 and idle_bytes==0,'Spine->Leaf data queues did not drain'
        terminal=terminal_queues(run,idlebegin*100)
        drain.append(dict(label=l,stop_us=run['end_us'],last_business_finish_us=v['business_finish_us'],
            verified_idle_start_us=idlebegin*100,spine_leaf_PG3_tail_area_byte_ps=int(idle_area),spine_leaf_tail_bytes=int(idle_bytes),
            all_68224_QPs_done=True,pfc_active=v['buffer']['pfc_active'],**terminal,scope='all observed physical queues idle; business and GCN drained; future timer events not required empty'))
        globalrows.append(g)
        print('Extracted '+l,flush=True)
    baseline=globalrows[0]['CCT_ms']
    for g in globalrows:g['CCT_vs_H_pct']=(g['CCT_ms']/baseline-1)*100
    out.mkdir(parents=True);(out/'data').mkdir()
    for name,rs in [('global_metrics',globalrows),('scope_metrics',allscopes),('physical_paths',paths),('key_QPs',keyrows),('critical_lanes',critical),('round_CCT',roundrows),('QP_metrics',qp_rows),('drain_validation',drain)]:write_csv(out/'data'/f'{name}.csv',rs)
    manifest=dict(source_archive_manifest_sha256=sha(ARCHIVE/'archive_manifest.json'),new_run_root=str(newroot),common_window_us=[0,common],labels=LABELS,
        binary_sha256=ref['binary_sha256'],input_sha256=ref['input_sha256'],topology_sha256=ref['topology_sha256'],seed=13,new_runs=['HG30','HG50'],protocol_changes=False,
        sources={r['label']:dict(directory=str(r['directory']),manifest_sha256=sha(r['directory']/'manifest.json'),aggregate_sha256=sha(r['directory']/'aggregate.log.gz')) for r in runs},
        data_sha256={p.name:sha(p) for p in (out/'data').glob('*.csv')},extractor_sha256=sha(Path(__file__)))
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    return globalrows

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--new-runs',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();extract(a.new_runs.resolve(),a.output.resolve())
