"""Read-only reduction of the eight archived runs. Never launches a simulator."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
from analyze_mrc_glb_conflict import row


def after_skip_feedback(rows):
    return [r for r in rows if r.get('last_bad_skip_ps') is not None
            and r['last_bad_skip_ps'] < r['send_ps']]


def summarize_service(rows, start, end):
    fg = [0.] * 8
    bg = [0.] * 8
    for r in rows:
        if not start <= r['bin'] < end or not r['port'].startswith('US'):
            continue
        spine = int(r['port'].split('->')[0][2:])
        (bg if r['background'] else fg)[spine] += r['bytes']
    scale = 8 / ((end-start)*1000)
    total = sum(fg)
    return dict(start_us=start, end_us=end, S0_fg_bytes=fg[0], S0_bg_bytes=bg[0],
                S0_fg_Gbps=fg[0]*scale, S0_bg_Gbps=bg[0]*scale,
                S0_data_only_spare_upper_Gbps=400-(fg[0]+bg[0])*scale,
                healthy_data_only_spare_upper_Gbps=2800-sum(fg[1:]+bg[1:])*scale,
                all_fabric_foreground_Gbps=total*scale,
                foreground_S0_fraction=fg[0]/total if total else None,
                foreground_bytes_by_spine=fg, background_bytes_by_spine=bg)


def first(rows, predicate):
    return next((x for x in rows if predicate(x)), None)


def timeline(a, phase):
    # Exact first packet-scale backlog edge where retained; otherwise a bounded 1us observation.
    onset = first(a['queue_edges'], lambda x: x['kind']=='DualQueueEdge'
                  and x['port']=='US0->LS_4(0)' and x['time_ps']>=phase*1e6
                  and x['before']<=4160 and x['after']>4160)
    t = onset['time_ps'] if onset else phase*1e6
    sample = first(a['remote_samples'], lambda x: x['time_ps']>=t and x['remote_q']>102400/20971520)
    services = [x for x in a['gcn'] if x['kind']=='DualGcnService' and x['generated_ps']>=t]
    service = first(services, lambda x: any(s['time_ps']==x['generated_ps']
                    and s['remote_q']>102400/20971520 for s in a['remote_samples']))
    arrival = first(a['gcn'], lambda x: x['kind']=='GLB_GCN' and service is not None
                    and x['generated_ps']==service['generated_ps'])
    excluded = first(a['expected_probability_changes'], lambda x: arrival is not None
                     and x['time_ps']>=arrival['received_ps'] and x['p0']==0
                     and x['S0']['remote_generated_ps']>=service['generated_ps'])
    skips = [s for s in a['bad_EV_skip_consumed'] if s['feedback']['time_ps']>=t]
    ecn_acks = [s['feedback'] for s in skips]
    return dict(first_backlog_edge=onset, first_remote_sample_above_Kmin=sample,
                first_congested_GCN_service=service, corresponding_GCN_arrival=arrival,
                first_observed_zero_S0_probability=excluded,
                earliest_ECN_feedback_leading_to_consumed_bad_EV_skip=min(ecn_acks,key=lambda x:x['time_ps']) if ecn_acks else None,
                first_consumed_bad_EV_skip=skips[0] if skips else None)


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();root=args.root
    result={};table=[];inventory={};binary=set()
    for cell in ('A1','A2','A3','B'):
        inputs=[]
        for mode in ('H-shadow','HG'):
            path=root/cell/mode
            a=json.loads((path/'analysis.json').read_text());m=json.loads((path/'manifest.json').read_text())
            assert m['completed'] and m['all_links_Gbps']==400
            assert hashlib.sha256((path/'input.cm').read_bytes()).hexdigest()==m['input_sha256']
            binary.add(m['binary_sha256']);inputs.append(m['input_sha256'])
            services=[];queues=[];nscc=[];ports=[];idle=[]
            with gzip.open(path/'port_and_final.log.gz','rt') as f:
                for line in f:
                    tag=line.split(' ',1)[0]
                    if tag=='DualService':services.append(row(line))
                    elif tag=='DualQueue':queues.append(row(line))
                    elif tag=='ConflictNsccConfig':nscc.append(row(line))
                    elif tag=='A2aNicIdle':idle.append(row(line))
                    elif tag.startswith(('ConflictPort','Audit','Fabric')):ports.append(row(line))
            qp=list(a['qp'].values());phase=m['phase_us'];after=after_skip_feedback(a['marked_remap_feedback'])
            summary=dict(cell=cell,mode=mode,CCT_us=a['foreground_CCT_us'],Gbps=a['foreground_effective_Gbps'],
                foreground_completed=a['foreground_completed'],background_completed=a['background_completed'],
                background_mean_FCT_us=a['background_mean_FCT_us'],background_P99_FCT_us=a['background_P99_FCT_us'],
                CC_limited_QPs=sum(q.get('independent_cwnd_us',0)>0 for q in qp),
                independent_cwnd_QP_us=sum(q.get('independent_cwnd_us',0) for q in qp),
                window_cuts=len(a['cuts']),QA=sum(q.get('QA',0) for q in qp),MD=sum(q.get('MD',0) for q in qp),
                FI=sum(q.get('FI',0) for q in qp),FI_interruptions=sum(q.get('FI_interruptions',0) for q in qp),
                actual_net_growth_bytes=sum(q.get('growth_bytes',0) for q in qp),
                PSN_QP_us=sum(q.get('PSN_us',0) for q in qp),PFC_QP_us=sum(q.get('PFC_us',0) for q in qp),
                NIC_busy_QP_us=sum(q.get('NIC_busy_us',0) for q in qp),
                source_pending_idle_NIC_us=sum(x['pending_idle_ps'] for x in idle
                    if any(x['port'].startswith(f'SRC{i}->') for i in range(4)))/1e6,
                marked_healthy_EV_remaps=len(a['marked_remap_feedback']),marked_remaps_after_earlier_skip=len(after),
                marked_after_skip_snapshot_before_experiment_hotspot=sum(x['S0']['remote_generated_ps']<phase*1e6 for x in after),
                PFC=a['metadata']['SharedBufferDiag']['pfc_pause'],retransmissions=a['retransmissions'])
            windows=[summarize_service(services,0,500),summarize_service(services,phase,phase+150)]
            windows += [summarize_service(services,phase+30*w,phase+30*(w+1)) for w in range(4)]
            choice_windows=[]
            for start,end in [(phase-30,phase)]+[(phase+30*w,phase+30*(w+1)) for w in range(4)]:
                bs=[b for b in a['source_route_1us'] if start<=b['bin']<end]
                n=sum(b['packets'] for b in bs)
                choice_windows.append(dict(start_us=start,end_us=end,packets=n,
                    stable_EV_S0_fraction=sum(b.get('stableS0',0) for b in bs)/n,
                    actual_S0_fraction=sum(b.get('S0',0) for b in bs)/n,
                    expected_GLB_S0_probability=sum(b.get('p0_sum',0) for b in bs)/n))
            queue_windows=[]
            for start,end in [(phase+30*w,phase+30*(w+1)) for w in range(4)]:
                for spine in range(8):
                    qs=[q for q in queues if q['port']==f'US{spine}->LS_4(0)' and start<=q['bin']<end]
                    queue_windows.append(dict(start_us=start,end_us=end,spine=spine,
                        mean_wire_queue_bytes=sum(q['area'] for q in qs)/((end-start)*1e6),
                        peak_wire_queue_bytes=max((q['peak'] for q in qs),default=0),ECN=sum(q['ecn'] for q in qs)))
            result[cell+'/'+mode]=dict(summary=summary,timeline=timeline(a,phase),physical_windows=windows,
                queue_windows=queue_windows,source_choice_windows=choice_windows,NSCC=nscc[0],source_NIC_idle=idle,
                post_skip_marked_remap_examples=after,per_QP=a['qp'],
                caution='after_FI_interrupt_cwnd_ps is lifetime-after-first-interruption, NOT isolated FI recovery cost; ignored here')
            table.append(summary)
            inventory[cell+'/'+mode]={k:m[k] for k in ('source_commit','binary_sha256','input_sha256','mapping_sha256','stdout_sha256','wall_seconds')}
            inventory[cell+'/'+mode]['retained_file_sha256']={name:hashlib.sha256((path/name).read_bytes()).hexdigest()
                for name in ('flows.json','analysis.json','port_and_final.log.gz','events.jsonl.gz')}
        assert inputs[0]==inputs[1],cell
    assert len(binary)==1
    output=root/'comparison.json';output.write_text(json.dumps(result,indent=2)+'\n')
    with (root/'results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(table[0]),lineterminator='\n');w.writeheader();w.writerows(table)
    (root/'archive_manifest.json').write_text(json.dumps(dict(cells=inventory,
        binary_sha256=next(iter(binary)),complete_runs=8,
        parser_failure='preflight_parser_failure_A1_H-shadow: stopped on first packet; not a scientific run',
        observation_limits=[
            'Generic events.jsonl cap4000 first-N can fill before disturbance; not evidence for absence.',
            'Full foreground ACK joins, window/wait counters, marked remap feedback and SKIP-origin chains retained.',
            'Candidate freshness retained for probability changes and marked remap feedback, NOT every decision.',
            'Cannot exclude unmarked stale remaps or prove a complete per-packet stale-remap absence.',
            'Wire-queue edges capped256; later onset inferred only within1us bins where necessary.',
            'Data-only residual capacity is an upper bound: control serialization is not subtracted.',
            'No counterfactual: no actual window cuts or independent-cwnd waits observed.'
        ]),indent=2)+'\n')
    print(json.dumps(table,indent=2))


if __name__=='__main__':main()
