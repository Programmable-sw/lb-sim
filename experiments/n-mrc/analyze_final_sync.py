"""Read-only phase, feedback and CC comparison; no simulated counterfactual."""
import argparse,bisect,csv,gzip,json,re
from collections import Counter,defaultdict
from pathlib import Path
from run_mrc_glb_conflict import sha
from run_alternating_groups import phase_paths
from run_remote_sync import probability
from analyze_mrc_glb_conflict import row
from analyze_remote_sync import same_episode_stale,choices,proof_timeline,linked_wait

def prior_share_windows(fb,span):
    skip=fb['skip']['time_ps'];pre=skip//10000000*10;post=(skip+9999999)//10000000*10
    if (post+span)*1000000>fb['send_ps']:return None
    return pre-span,pre,post,post+span

def reduce_cell(root):
    a=json.load(gzip.open(root/'analysis.json.gz','rt'));m=json.loads((root/'manifest.json').read_text())
    assert m['completed']
    for name,h in m['artifact_sha256'].items():assert sha(root/name)==h,name
    q=defaultdict(Counter);svc=defaultdict(Counter);idle=[];sourceidle=[];configs={}
    for line in gzip.open(root/'port_and_final.log.gz','rt'):
        tag=line.split(' ',1)[0]
        if tag not in ('DualService','DualQueue','ConflictNsccConfig','AuditPfc','A2aNicIdle'):continue
        r=row(line)
        if tag=='ConflictNsccConfig':configs=r
        elif tag=='AuditPfc':idle.append(r)
        elif tag=='A2aNicIdle' and r['port'].startswith(tuple(f'SRC{i}->' for i in range(4))):sourceidle.append(r)
        elif tag in ('DualService','DualQueue'):
            match=re.fullmatch(r'US(\d+)->LS_4\(0\)',r['port'])
            if not match:continue
            s=int(match[1]);p=int(r['bin'])//80
            if tag=='DualService':svc[p,s][r['background']]+=r['bytes']
            else:q[p,s]['peak']=max(q[p,s]['peak'],r['peak']);q[p,s]['area']+=r['area'];q[p,s]['ecn']+=r['ecn']
    rows=[]
    for p in range(16):
        for s in range(8):
            bg=[r for r in a['background_arrival_1us'] if r['spine']==s and p*80<=r['bin']<(p+1)*80]
            cb=[b for b in a['source_choices_10us'] if p*8<=b['bin']<(p+1)*8]
            total=sum(b['packets'] for b in cb)
            ds=[b for b in a['decision_bins'] if b['spine']==s and p*8<=b['bin']<(p+1)*8]
            n=sum(b['decisions'] for b in ds)
            rows.append(dict(phase=p,start_us=80*p,spine=s,planned_hot=s in phase_paths(p),
                background_arrival_Gbps=sum(b['bytes'] for b in bg)*8/80000,
                own_phase_background_Gbps=sum(b['bytes'] for b in bg if b['phase']==p)*8/80000,
                foreground_service_Gbps=svc[p,s][0]*8/80000,background_service_Gbps=svc[p,s][1]*8/80000,
                spare_Gbps=400-sum(svc[p,s].values())*8/80000,
                foreground_source_share=sum(b.get('S'+str(s),0) for b in cb)/total if total else None,
                stable_EV_share=sum(b.get('stable_S'+str(s),0) for b in cb)/total if total else None,
                expected_Top4_probability=sum(b['expected_p_sum'] for b in ds)/n if n else None,
                state_age_mean_us=sum(b['age_ps_sum'] for b in ds)/n/1e6 if n else None,
                stale_low_queries=sum(b.get('A_stale_low',0) for b in ds),
                expired_hot_queries=sum(b.get('C_expired',0) for b in ds),
                known_hot_queries=sum(b.get('B_known_hot',0) for b in ds),
                queue_peak_wire_B=q[p,s]['peak'],queue_mean_wire_B=q[p,s]['area']/80000000,physical_ECN=q[p,s]['ecn']))
    burst=[]
    for p in range(16):
        for s in phase_paths(p):
            info=dict(phase=p,spine=s)
            for label,key in [('source','background_source_1us'),('arrival','background_arrival_1us')]:
                bs=[b for b in a[key] if b['phase']==p and b['spine']==s]
                span=max(b['bin'] for b in bs)-min(b['bin'] for b in bs)+1
                info[label+'_first_bin_us']=min(b['bin'] for b in bs);info[label+'_last_bin_us']=max(b['bin'] for b in bs)
                info[label+'_span_us']=span;info[label+'_span_mean_wire_Gbps']=sum(b['bytes'] for b in bs)*8/(span*1000)
                info[label+'_tail_beyond_phase_wire_bytes']=sum(b['bytes'] for b in bs if b['bin']>=(p+1)*80)
            burst.append(info)
    with (root/'background_bursts.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(burst[0]),lineterminator='\n');w.writeheader();w.writerows(burst)
    strict=[];selection=[];examples=[];short_selection=[];selection_after_skip=[]
    samples={s:[x for x in a['remote_samples'] if x['spine']==s] for s in range(4)}
    times={s:[x['time_ps'] for x in xs] for s,xs in samples.items()}
    for fb in a['linked_feedback_full_candidates']:
        if not same_episode_stale(fb):continue
        windows=prior_share_windows(fb,20)
        pre=choices(a,fb['flow_id'],fb['actual'],windows[0],windows[1])['stable_fraction'] if windows else None
        post=choices(a,fb['flow_id'],fb['actual'],windows[2],windows[3])['stable_fraction'] if windows else None
        observed=pre is not None and post is not None and post<pre
        s=fb['actual'];i=bisect.bisect_right(times[s],fb['lookup_ps'])-1
        if i<0:continue
        sample=samples[s][i];cs={int(s):dict(c) for s,c in fb['candidates'].items()}
        oldp=probability(cs,s);c=cs[s]
        score=.35*c['local_q']+.1*c['local_util']+.35*sample['remote_q']+.1*sample['remote_util']+.1*sample['remote_busy']
        cs[s]['level']=sum(score>=t for t in (.05,.1,.2));newp=probability(cs,s)
        detail=dict(feedback=fb,before_EV_share=pre,after_EV_share=post,observed_share_decrease=observed,
            original_probability=oldp,current_sample_probability=newp,current_sample=sample,new_score=score)
        strict.append(detail)
        if newp<oldp:
            selection_after_skip.append(detail)
            if observed:selection.append(detail)
            short=prior_share_windows(fb,10)
            if short:
                pre10=choices(a,fb['flow_id'],fb['actual'],short[0],short[1])['stable_fraction']
                post10=choices(a,fb['flow_id'],fb['actual'],short[2],short[3])['stable_fraction']
                if pre10 is not None and post10 is not None and post10<pre10:short_selection.append(detail)
        if len(examples)<20:examples.append(dict(detail,timeline=proof_timeline(a,fb)))
    tot=sum((Counter(qp) for qp in a['qp'].values()),Counter())
    healthy_skipped=[e for e in a['consumed_skip_chains'] if e['origin']['remapped'] and e['origin']['healthy_ev'] and e['origin']['target_mark']]
    summary=dict(label=m['label'],CCT_us=a['foreground_CCT_us'],goodput_Gbps=a['foreground_Gbps'],
        foreground_completed=a['foreground_completed'],background_completed=a['background_completed'],
        background_mean_FCT_us=a['background_mean_FCT_us'],background_P99_FCT_us=a['background_P99_FCT_us'],
        ACKs=tot['ACKs'],ECN=tot['ECN'],ECN_QPs=sum(q['ECN']>0 for q in a['qp'].values()),
        high_delay_QPs=sum(q['delay_ge_target']>0 for q in a['qp'].values()),high_delay_ACKs=tot['delay_ge_target'],
        max_EWMA_us=max(q['EWMA_max_us'] for q in a['qp'].values()),MD=tot['MD'],QA=tot['QA'],
        window_cuts=len(a['cuts']),N4=len(a['N']['N4']),independent_cwnd_QP_us=tot['independent_cwnd_us'],
        PSN_QP_us=tot['PSN_us'],PFC_QP_us=tot['PFC_us'],NIC_busy_QP_us=tot['NIC_busy_us'],
        independent_PSN_QP_us=sum(int(f['masks'].strip(',').split(',')[2]) for f in a['all_flow_completion'].values() if not f['background'])/1e6,
        PSN_wait_QPs=sum(q['PSN_us']>0 for q in a['qp'].values()),
        source_pending_idle_NIC_us=sum(r['pending_idle_ps'] for r in sourceidle)/1e6,
        source_pending_idle_per_NIC=sourceidle,
        FI=tot['FI'],FI_interruptions=tot['FI_active_interruptions'],FI_credit_resets=tot['FI_credit_resets'],growth_bytes=tot['growth_bytes'],
        linked_N1_QPs=len(a['N']['N1']),linked_N2_QPs=len(a['N']['N2']),linked_N3_QPs=len(a['N']['N3']),
        healthy_stable_EV_SKIP_after_real_remap_ECN=len(healthy_skipped),
        healthy_stable_EV_SKIP_QPs=len({e['flow_id'] for e in healthy_skipped}),
        stale_low_remap_packets=tot['A_stale_low_remap'],known_hot_remap_packets=tot['B_known_hot_remap'],expired_hot_remap_packets=tot['C_expired_remap'],
        same_episode_post_SKIP_stale_feedback=len(strict),same_episode_QPs=len({x['feedback']['flow_id'] for x in strict}),
        observed_EV_share_drop_and_probability_causal_packets=len(selection),
        observed_EV_share_drop_and_probability_causal_QPs=len({x['feedback']['flow_id'] for x in selection}),
        post_SKIP_remote_selection_causal_packets=len(selection_after_skip),
        post_SKIP_remote_selection_causal_QPs=len({x['feedback']['flow_id'] for x in selection_after_skip}),
        prior_10us_share_drop_selection_causal_packets=len(short_selection),
        prior_10us_share_drop_selection_causal_QPs=len({x['feedback']['flow_id'] for x in short_selection}),
        actual_linked_remap_cut_wait_QP_us=sum(s['end_ps']-s['start_ps'] for s in a['independent_cwnd_segments'] if linked_wait(s))/1e6,
        PFC=a['metadata']['SharedBufferDiag']['pfc_pause'],RTO=a['metadata']['RoceDiag']['rtos'],
        retransmissions=a['retransmissions'],bitmap_overflows=a['metadata']['RoceDiag']['ooo_bitmap_overflows'],
        shared_overflows=a['metadata']['SharedBufferDiag']['overflows'],
        fabric_blocked_us=sum(r['blocked_ps'] for r in idle if r['kind']=='fabric')/1e6,
        nscc_actual=configs,limits=['N1/N2/N3 here are linked healthy-EV remap into wire queue>=400KiB subsets, not all packets/QPs using nominal hotspot paths.',
            'N2/N3 association is not automatically extra relative to H. N4 is raw independentlycwnd-limitedQP count.',
            'H has no GLB state; its linked-remap population is inapplicable rather than evidence of no congestion.',
            '20us/10us postSKIP share windows must end before packet send; report both, not future observations. They are descriptive, not a closed-loop counterfactual. Latest producer sample replacement only tests selection causality.',
            'Wire queue is distinct from shared MMU accounting. No receive-throughput inference from source shares.'])
    with (root/'phase_results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
    (root/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    with gzip.open(root/'causal_examples.json.gz','wt') as f:json.dump(examples,f,separators=(',',':'))
    with gzip.open(root/'selection_causal_examples.json.gz','wt') as f:
        json.dump([dict(x,timeline=proof_timeline(a,x['feedback'])) for x in selection_after_skip[:40]],f,separators=(',',':'))
    qprows=[dict(flow_id=f,**q) for f,q in a['qp'].items()]
    with (root/'qp_metrics.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=sorted(set().union(*(r.keys() for r in qprows))),lineterminator='\n');w.writeheader();w.writerows(qprows)
    return summary,m

def main(root):
    allresults={}
    for workload in ('W1','W2'):
        summaries=[];manifests=[]
        for d in sorted((root/workload).iterdir()):
            if not (d/'manifest.json').exists() or not json.loads((d/'manifest.json').read_text()).get('completed'):continue
            s,m=reduce_cell(d);summaries.append(s);manifests.append(m)
        assert len({m['input_sha256'] for m in manifests})<=1 and len({m['binary_sha256'] for m in manifests})<=1
        by={s['label']:s for s in summaries}
        if 'H' in by:
            for s in summaries:s['Penalty_vs_H_us']=s['CCT_us']-by['H']['CCT_us']
        allresults[workload]=by
    (root/'micro_comparison.json').write_text(json.dumps(allresults,indent=2)+'\n')
    print(json.dumps({w:{l:{k:s[k] for k in ('CCT_us','Penalty_vs_H_us','N4','observed_EV_share_drop_and_probability_causal_packets')} for l,s in ss.items()} for w,ss in allresults.items()},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();main(a.root)
