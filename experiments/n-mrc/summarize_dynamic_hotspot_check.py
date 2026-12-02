"""Read-only derivation from frozen H aggregates, no simulation or parameter changes."""
import argparse
import gzip
import json
import math
from pathlib import Path
from analyze_mrc_glb_conflict import row

def window_stats(a,lo,hi):
    bs=[b for b in a['route_bins'] if lo<=b['bin']*10<hi]
    n=sum(b['packets'] for b in bs)
    qp={}
    for f in sorted({x['flow_id'] for x in a['qp_route_bins']}):
        qb=[b for b in a['qp_route_bins'] if b['flow_id']==f and lo<=b['bin']*10<hi]
        qn=sum(b['packets'] for b in qb)
        qp[str(f)]=sum(b.get('S0',0) for b in qb)/qn if qn else None
    return dict(start_us=lo,end_us=hi,packets=n,
        S0_fraction=sum(b.get('S0',0) for b in bs)/n if n else None,
        S1_fraction=sum(b.get('S1',0) for b in bs)/n if n else None,
        source_leaf_foreground_wire_Gbps=n*4160*8/((hi-lo)*1000),per_QP_S0_fraction=qp)

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();root=args.root
    a=json.loads((root/'analysis.json').read_text());rows=[]
    for l in gzip.open(root/'port_and_final.log.gz','rt'):
        tag=l.split(' ',1)[0]
        if tag in ('AuditDataBin','ConflictPortQueue','ConflictPortQueueBin','AuditPfc','A2aNicIdle'):
            rows.append((tag,row(l)))
    waves=a['wave_actuals'];all_active=[w for w in waves if w['foreground_QPs_with_unsent_data']==16]
    response_start=math.ceil(a['first_events']['target_mark_to_skip_consumed_ps']/10000000)*10
    response_end=max(w['submit_us'] for w in all_active)
    before=window_stats(a,0,150);after=window_stats(a,response_start,response_end)
    wire_bytes=62*8*32*4160
    # Physical aggregates use100us bins, not the10us source/EV buckets.
    ports={}
    for s in range(8):
        name=f'US{s}->LS_4(0)'
        q=[r for tag,r in rows if tag=='ConflictPortQueue' and r['port']==name and r['pg']==3]
        bins=[]
        for b in range(5):
            qb=[r for tag,r in rows if tag=='ConflictPortQueueBin' and r['port']==name and r['pg']==3 and r['bin']==b]
            db=[r for tag,r in rows if tag=='AuditDataBin' and r['port']==name and r['pg']==3 and r['bin']==b]
            bins.append(dict(start_us=b*100,end_us=(b+1)*100,wire_Gbps=sum(x['bytes'] for x in db)*8/100000,
                mean_queue_bytes=sum(x['area_byte_ps'] for x in qb)/100000000,
                peak_queue_bytes=max((x['peak_bytes'] for x in qb),default=0),ECN_marks=sum(x['ecn'] for x in qb)))
        ports[str(s)]=dict(peak_bytes=max((x['peak_bytes'] for x in q),default=0),ECN_marks=sum(x['ecn'] for x in q),bins=bins)
    last_area=max(r['bin'] for tag,r in rows if tag=='ConflictPortQueueBin' and r['area_byte_ps']>0)
    assert a['completed_foreground']==16 and a['completed_background']==496
    assert a['counters']['background_actual_path_verified_packets']==15872 and a['counters']['ACK_joined']==12288
    assert max(w['submit_us'] for w in waves)==1980 and a['simulation_stop_us']>2000
    assert all(w['source_wire_average_Gbps']==3200 for w in waves)
    assert a['metadata']['SharedBufferDiag']['pfc_active']==0
    result=dict(before_background=before,after_first_skip_same16_pending_QPs=after,
        response_window_definition='First complete10us bin after observed first target-induced skip; ends at last verified all16-unsent wave time.',
        all16_QPs_reduce_S0_fraction=all(after['per_QP_S0_fraction'][f]<before['per_QP_S0_fraction'][f] for f in before['per_QP_S0_fraction']),
        relative_S0_share_reduction=1-after['S0_fraction']/before['S0_fraction'],
        full_unsent16_QP_wave_count=len(all_active),full_unsent16_QP_wave_submissions_us=[w['submit_us'] for w in all_active],
        pending_data_envelope_overlap_us=a['overlap_clock_with_new_data_us'],
        envelope_intersecting_wave_count=a['background_waves_overlapping_new_data'],
        overlap_definition='Business unsent-data envelope, includes QA/PSN/NIC idle gaps; not literal concurrent packet serialization.',
        actual_background_NIC_burst_us=[min(w['actual_NIC_send_end_us']-w['actual_NIC_send_start_us'] for w in waves),
            max(w['actual_NIC_send_end_us']-w['actual_NIC_send_start_us'] for w in waves)],
        actual_background_source_burst_Gbps=3200,
        background_source_full_0_2ms_average_wire_Gbps=wire_bytes*8/2000000,
        target_arrival_first_last_span_us=[min(w['target_queue_arrival_end_us']-w['target_queue_arrival_start_us'] for w in waves),
            max(w['target_queue_arrival_end_us']-w['target_queue_arrival_start_us'] for w in waves)],
        source_NIC_pending_idle_sum_us=sum(r['pending_idle_ps'] for tag,r in rows if tag=='A2aNicIdle' and r['port'].startswith(('SRC0->','SRC1->','SRC2->','SRC3->')))/1e6,
        physical_ports=ports,last_positive_queue_area_bin=last_area,
        conservative_no_positive_occupancy_area_interval_us=[(last_area+1)*100,a['simulation_stop_us']],
        drain_definition='Inferred empty interval from queue occupancy area; exact queue-clear timestamp is not exported.',
        next_action='Report H mechanism only. Recommend a longer unchanged-background H duration check before any sustained HG/16MiB/A2A comparison.')
    (root/'mechanism_summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='physical_ports'},indent=2))
if __name__=='__main__':main()
