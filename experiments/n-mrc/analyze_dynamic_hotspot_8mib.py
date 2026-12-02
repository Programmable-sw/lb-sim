"""Read-only fixed-window physical-path comparison. No protocol changes."""
import argparse
import gzip
import json
from pathlib import Path
from analyze_mrc_glb_conflict import row

def path_window(a,lo,hi):
    bins=[b for b in a['route_bins'] if lo<=b['bin']*10<hi]
    n=sum(b['packets'] for b in bins)
    return dict(start_us=lo,end_us=hi,packets=n,
        actual_S0_packets=sum(b.get('S0',0) for b in bins),
        actual_S0_wire_Gbps=sum(b.get('S0',0) for b in bins)*4160*8/((hi-lo)*1000),
        **{name:sum(b.get(key,0) for b in bins)/n if n else None for name,key in
           [('actual_S0_fraction','S0'),('EV_stable_S0_fraction','stable_S0'),
            ('actual_S1_fraction','S1'),('EV_stable_S1_fraction','stable_S1')]})

def cell(root):
    a=json.loads((root/'analysis.json').read_text())
    flows=json.loads((root/'flows.json').read_text())
    manifest=json.loads((root/'manifest.json').read_text())
    rows=[]
    for l in gzip.open(root/'port_and_final.log.gz','rt'):
        tag=l.split(' ',1)[0]
        if tag in ('AuditDataBin','ConflictPortQueue','ConflictPortQueueBin','A2aFlow','A2aNicIdle','AuditPfc'):
            rows.append((tag,row(l)))
    ports={}
    for s in range(8):
        name=f'US{s}->LS_4(0)';bs=[]
        for b in range(20):
            q=[r for tag,r in rows if tag=='ConflictPortQueueBin' and r['port']==name and r['pg']==3 and r['bin']==b]
            d=[r for tag,r in rows if tag=='AuditDataBin' and r['port']==name and r['pg']==3 and r['bin']==b]
            bs.append(dict(start_us=b*100,end_us=(b+1)*100,wire_Gbps=sum(x['bytes'] for x in d)*8/100000,
                mean_queue_bytes=sum(x['area_byte_ps'] for x in q)/100000000,
                peak_queue_bytes=max((x['peak_bytes'] for x in q),default=0),ECN=sum(x['ecn'] for x in q)))
        q=[r for tag,r in rows if tag=='ConflictPortQueue' and r['port']==name and r['pg']==3]
        ports[str(s)]=dict(capacity_Gbps=200 if s==0 else 400,bins=bs,
            peak_bytes=max((x['peak_bytes'] for x in q),default=0),ECN=sum(x['ecn'] for x in q))
    full={w['wave'] for w in a['wave_actuals'] if w['foreground_QPs_with_unsent_data']==16}
    bg={f['id'] for f in flows if f['background']}
    fcts=sorted((r['finish_ps']-r['start_ps'])/1e6 for tag,r in rows if tag=='A2aFlow' and r['flow_id'] in bg)
    common_bg={f['id'] for f in flows if f['background'] and f['wave']<20}
    early_fcts=sorted((r['finish_ps']-r['start_ps'])/1e6 for tag,r in rows if tag=='A2aFlow' and r['flow_id'] in common_bg)
    last_area=max(r['bin'] for tag,r in rows if tag=='ConflictPortQueueBin' and r['area_byte_ps']>0)
    return dict(manifest=manifest,foreground_CCT_us=a['foreground_CCT_us'],
        foreground_effective_Gbps=16*8*1048576*8/(a['foreground_CCT_us']*1000),
        foreground_QP_FCT_us=a['foreground_QP_FCT_us'],
        completed_foreground=a['completed_foreground'],completed_background=a['completed_background'],
        all_business_last_completion_us=a['all_business_last_completion_us'],simulation_stop_us=a['simulation_stop_us'],
        all16_unsent_wave_count=len(full),complete_alternating_pairs=sum(j in full and j+1 in full for j in range(0,62,2)),
        last_all16_unsent_wave_us=max(w['submit_us'] for w in a['wave_actuals'] if w['wave'] in full),
        pending_data_envelope_overlap_us=a['overlap_clock_with_new_data_us'],
        before_background=path_window(a,0,150),H_response_reference_window=path_window(a,180,1290),
        windows_30us=[dict(wave=j,background_spine=j%2,**path_window(a,150+30*j,180+30*j)) for j in range(62)],
        physical_ports=ports,path_feedback=a['path_feedback'],first_events=a['first_events'],
        counters=a['counters'],CC=a['CC'],
        ECN_induced_EV_state_changes=sum(x.get('ECN',0) for x in a['ev_bins']),
        wait_QP_sum_us={k:a[k] for k in ('cwnd_alone_QP_sum_us','PSN_QP_sum_us','PFC_QP_sum_us','NIC_busy_QP_sum_us')},
        background_mean_FCT_us=sum(fcts)/len(fcts),background_P99_FCT_us=fcts[(99*len(fcts)+99)//100-1],
        background_first20waves_mean_FCT_us=sum(early_fcts)/len(early_fcts),
        background_first20waves_P99_FCT_us=early_fcts[(99*len(early_fcts)+99)//100-1],
        foreground_source_NIC_pending_idle_sum_us=sum(r['pending_idle_ps'] for tag,r in rows if tag=='A2aNicIdle' and r['port'].startswith(('SRC0->','SRC1->','SRC2->','SRC3->')))/1e6,
        retransmissions=a['retransmissions'],diagnostics=a['metadata'],
        queue_no_positive_area_interval_us=[(last_area+1)*100,a['simulation_stop_us']],
        foreground_marked_packets_by_port={p:sum(x['marks'] for x in a['marked_packet_bins'] if x['port']==p) for p in {x['port'] for x in a['marked_packet_bins']}})

def main():
    p=argparse.ArgumentParser();p.add_argument('H',type=Path);p.add_argument('HG',type=Path);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    h=cell(args.H);g=cell(args.HG)
    assert h['manifest']['binary_sha256']==g['manifest']['binary_sha256']
    assert h['manifest']['input_sha256']==g['manifest']['input_sha256']
    assert all(x['completed_foreground']==16 and x['completed_background']==496 for x in (h,g))
    assert all(x['diagnostics']['ConflictQaConfig']['no_cut']==0 for x in (h,g))
    end=min(x['last_all16_unsent_wave_us'] for x in (h,g))
    for x,root in ((h,args.H),(g,args.HG)):
        x['common_response']=path_window(json.loads((root/'analysis.json').read_text()),180,end)
    result=dict(H=h,HG=g,HG_CCT_relative_to_H=g['foreground_CCT_us']/h['foreground_CCT_us']-1,
        interpretation_limits=['30us source-up bins vs100us physical queue bins; not exact queue-clear timestamps',
          'Unsent-data envelope is not simultaneous serialization; cross-QP waits are not application wall time',
          'GLB state ages and decision-level quality are not exported in these aggregates; stale-state attribution unproven',
          'Single seed, fixed input, no general performance inference'])
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:{z:x[z] for z in ('foreground_CCT_us','foreground_effective_Gbps','complete_alternating_pairs','common_response','wait_QP_sum_us','background_mean_FCT_us','counters')} for k,x in [('H',h),('HG',g)]},indent=2))
if __name__=='__main__':main()
