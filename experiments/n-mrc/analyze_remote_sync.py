"""Read-only causal reduction. Historical SKIPs and recovered cuts are not attributed."""
import argparse,csv,gzip,json,bisect
from collections import Counter
from pathlib import Path
from run_remote_sync import ROOT,STATIC,HIST,BINPUT,sha
from analyze_mrc_glb_conflict import row


def is_complete(path):
    try:return json.loads((path/'manifest.json').read_text()).get('completed',False)
    except (FileNotFoundError,json.JSONDecodeError):return False


def same_episode_stale(fb):
    s=fb.get('skip');p=fb.get('profile')
    return bool(fb.get('category')=='A_stale_low' and fb.get('remapped') and fb.get('healthy_ev') and fb.get('hot') and s and p
        and p['hot_start_ps']<=s['origin']['time_ps']<=s['time_ps']<fb['send_ps']<=fb['lookup_ps']
        and s['origin']['actual']==s['origin']['stable'])


def matching_adoption(x,arrival,t0,end):
    return bool(arrival and arrival.get('accepted',0)>0 and t0<=x['time_ps']<end
        and x['time_ps']>=arrival['received_ps'] and x['profile']['remote_version']==arrival['version']
        and x['profile']['remote_generated_ps']>=t0)


def replacement_probability_bounds(old_level,new_level,old_probability):
    if old_level==new_level:return (old_probability,old_probability)
    possibilities=[]
    for n0 in range(9):
        for n1 in range(9-n0):
            for n2 in range(9-n0-n1):
                hist=[n0,n1,n2,8-n0-n1-n2]
                if not hist[old_level]:continue
                p=min(1.,max(0.,(4-sum(hist[:old_level]))/hist[old_level]))/4
                if abs(p-old_probability)>1e-8:continue
                hist[old_level]-=1;hist[new_level]+=1
                possibilities.append(min(1.,max(0.,(4-sum(hist[:new_level]))/hist[new_level]))/4)
    assert possibilities,'expected uniform Top4 probability not compatible with eight available candidates'
    return min(possibilities),max(possibilities)


def replacement_audit(a,fb):
    # Diagnostic arithmetic, NOT a protocol intervention or closed-loop replay.
    samples=[x for x in a['remote_samples'] if x['spine']==fb['actual']]
    i=bisect.bisect_right([x['time_ps'] for x in samples],fb['lookup_ps'])-1
    if i<0:return None
    current=samples[i];old=fb['profile']
    score=.35*old['local_q']+.1*old['local_util']+.35*current['remote_q']+.1*current['remote_util']+.1*current['remote_busy']
    level=sum(score>=x for x in (.05,.1,.2))
    bounds=replacement_probability_bounds(old['level'],level,fb['probability'])
    return dict(latest_actual_producer_sample=current,sample_age_ps=fb['lookup_ps']-current['time_ps'],
        original_score=old['score'],original_level=old['level'],original_probability=fb['probability'],
        same_local_with_current_remote_score=score,replacement_level=level,
        replacement_probability_min=bounds[0],replacement_probability_max=bounds[1],
        guaranteed_probability_reduction=bounds[1]<fb['probability']-1e-8,
        semantics='Only replace target remote factors with latest existing1us producer sample, hold local and other candidates fixed. Bounds enumerate all eight-candidate histograms consistent with archived original probability; no new RNG or simulation.')


def linked_wait(seg):
    cut=seg.get('last_cut');state=seg.get('state')
    return bool(cut and state and cut['ts_ps']<=seg['start_ps']
        and state.get('cwnd_after',state['cwnd_before'])<cut['cwnd_before']
        and cut['feedback'].get('remapped') and cut['feedback'].get('healthy_ev') and cut['feedback'].get('hot'))


def choices(a,fid,spine,start,end):
    xs=[b for b in a['decision_bins'] if b['flow_id']==fid and b['spine']==spine and start<=b['bin']*10<end]
    n=sum(x['decisions'] for x in xs)
    return dict(packets=n,stable_fraction=sum(x.get('stable',0) for x in xs)/n if n else None,
        actual_fraction=sum(x.get('actual',0) for x in xs)/n if n else None,
        expected_probability=sum(x.get('expected_p_sum',0) for x in xs)/n if n else None)


def service_window(rows,start,end,slow):
    fg=[0.]*8;bg=[0.]*8
    for r in rows:
        if start<=r['bin']<end and r['port'].startswith('US'):
            spine=int(r['port'].split('->')[0][2:]);(bg if r['background'] else fg)[spine]+=r['bytes']
    scale=8/((end-start)*1000)
    return dict(start_us=start,end_us=end,foreground_wire_bytes=fg,background_wire_bytes=bg,
        foreground_wire_Gbps=sum(fg)*scale,S0_foreground_fraction=fg[0]/sum(fg) if sum(fg) else None,
        S0_fg_Gbps=fg[0]*scale,S0_bg_Gbps=bg[0]*scale,S1_fg_Gbps=fg[1]*scale,S1_bg_Gbps=bg[1]*scale,
        S0_data_only_spare_upper_Gbps=(200 if slow else 400)-(fg[0]+bg[0])*scale,
        S2_S7_data_only_spare_upper_Gbps=2400-sum(fg[2:]+bg[2:])*scale)


def proof_timeline(a,fb):
    spine=fb['actual'];t0=fb['profile']['hot_start_ps']
    end=next((x['time_ps'] for x in a['queue_crossings'] if x['port']==f'US{spine}->LS_4(0)' and x['time_ps']>t0 and x['before']>=102400>x['after']),10**18)
    sample=next((x for x in a['remote_samples'] if x['spine']==spine and x['time_ps']>=t0 and x['remote_q']*20971520>=102400),None)
    service=next((x for x in a['gcn'] if x['tag']=='DualGcnService' and x['port']==f'US{spine}->LS_0(0)' and sample and x['generated_ps']>=sample['time_ps']),None)
    arrival=next((x for x in a['gcn'] if x['tag']=='GLB_GCN' and x['sender']==spine and service and x['generated_ps']==service['generated_ps']),None)
    effect=next((x for x in a['probability_and_state_changes'] if x['spine']==spine and x['flow_id']==fb['flow_id']
        and matching_adoption(x,arrival,t0,end) and x['p']<fb['probability']),None)
    return dict(t0_ps=t0,tM_ps=fb['skip']['origin']['time_ps'],tM_consumed_SKIP_ps=fb['skip']['time_ps'],
        tG_sample_ps=sample['time_ps'] if sample else None,tG_send=service,tG_recv=arrival,
        first_same_version_query_probability_below_the_remap_query=effect,
        reduction_semantics='Observed probability, not random choice; temporal association only: local and competing path factors can also change.')


def timeline(a,start,spine):
    port=f'US{spine}->LS_4(0)';xs=sorted([x for x in a['queue_crossings'] if x['port']==port],key=lambda x:x['time_ps'])
    begin=start*1000000;stop=(start+30)*1000000
    before=[x for x in xs if x['time_ps']<begin];pre=before[-1]['after']>=102400 if before else False
    cross=next((x for x in xs if begin<=x['time_ps']<stop and x['before']<102400<=x['after']),None)
    t0=None if pre else cross['time_ps'] if cross else None
    if t0 is None:return dict(submit_us=start,spine=spine,preexisting_backlog=pre,t0_ps=None)
    sample=next((x for x in a['remote_samples'] if x['spine']==spine and x['time_ps']>=t0 and x['remote_q']*20971520>=102400),None)
    gcns=[x for x in a['gcn'] if x['tag']=='DualGcnService' and x['port']==f'US{spine}->LS_0(0)' and sample and x['generated_ps']>=sample['time_ps']]
    g=gcns[0] if gcns else None
    arrival=next((x for x in a['gcn'] if x['tag']=='GLB_GCN' and x['sender']==spine and g and x['generated_ps']==g['generated_ps']),None)
    ev=[x for x in a['consumed_skip_chains'] if x['stable']==spine==x['actual'] and x['origin']['time_ps']>=t0 and x['time_ps']<stop]
    changes=sorted([x for x in a['probability_and_state_changes'] if x['spine']==spine],key=lambda x:x['time_ps'])
    effects=[]
    for fid in a['qp']:
        fs=[x for x in changes if x['flow_id']==int(fid)];precs=[x for x in fs if x['time_ps']<t0]
        baseline=precs[-1]['p'] if precs else None
        for x in fs:
            end=next((z['time_ps'] for z in xs if z['time_ps']>t0 and z['before']>=102400>z['after']),10**18)
            if baseline is not None and matching_adoption(x,arrival,t0,end) and x['p']<baseline:
                effects.append(x);break
    return dict(submit_us=start,spine=spine,preexisting_backlog=False,t0_ps=t0,
        tM_ps=min((x['origin']['time_ps'] for x in ev),default=None),tM_effect_consumed_SKIP_ps=min((x['time_ps'] for x in ev),default=None),
        tG_sample_ps=sample['time_ps'] if sample else None,tG_send=g,tG_recv=arrival,
        first_observed_same_version_probability_reduction=min(effects,key=lambda x:x['time_ps']) if effects else None,
        limitation='Temporal association only: local/competing factors can change. Per-query expected probability reduction is not a sustained all-QP traffic reduction; see30us flow-share windows. Preexisting backlog is not assigned a new onset.')


def analyze(path):
    with gzip.open(path/'analysis.json.gz','rt') as f:a=json.load(f)
    manifest=json.loads((path/'manifest.json').read_text());assert manifest['completed']
    assert sha(path/'input.cm')==manifest['input_sha256']==manifest['historical_input_sha256']
    services=[];idle=[];qs=[];idle_bins=[];availability=None
    with gzip.open(path/'port_and_final.log.gz','rt') as f:
        for line in f:
            tag=line.split(' ',1)[0]
            if tag=='DualService':services.append(row(line))
            elif tag=='A2aNicIdle':idle.append(row(line))
            elif tag=='A2aNicIdleBin':idle_bins.append(row(line))
            elif tag=='DualQueue':qs.append(row(line))
            elif tag=='GLB_AUDIT_QUEUE_SELECTION':availability=row(line)
    if manifest['mode']=='HG':
        assert availability and availability['available_paths']==8*availability['data_decisions'], 'probability bounds require actual eight-candidate availability'
    qp=a['qp'];tot=sum((Counter(q) for q in qp.values()),Counter());strong=[x for x in a['marked_or_high_delay_hot_remaps'] if same_episode_stale(x)]
    all_stale=[x for x in a['marked_or_high_delay_hot_remaps'] if x['category']=='A_stale_low']
    for x in all_stale:x['replacement_audit']=replacement_audit(a,x)
    for x in strong:
        center=int(x['skip']['time_ps']//10000000)*10
        x['before_choice']=choices(a,x['flow_id'],x['actual'],center-20,center)
        x['after_choice']=choices(a,x['flow_id'],x['actual'],center+10,center+30)
        pre=x['before_choice']['stable_fraction'];post=x['after_choice']['stable_fraction']
        x['observed_EV_share_decrease']=pre is not None and post is not None and post<pre
    strongest=[x for x in strong if x['observed_EV_share_decrease']]
    selection_causal=[x for x in strong if x.get('replacement_audit') and x['replacement_audit']['guaranteed_probability_reduction']]
    selection_keys={(x['flow_id'],x['psn'],x['attempt'],x['send_ps']) for x in selection_causal}
    for x in strongest+selection_causal:x['causal_timeline']=proof_timeline(a,x)
    linked=[s for s in a['independent_cwnd_segments'] if linked_wait(s)]
    stale_linked=[s for s in linked if same_episode_stale(s['last_cut']['feedback'])]
    def selected_feedback(fb):
        return (fb.get('flow_id'),fb.get('psn'),fb.get('attempt'),fb.get('send_ps')) in selection_keys
    selection_waits=[s for s in stale_linked if selected_feedback(s['last_cut']['feedback'])]
    ages=[(int(bound),n) for hist in a['lookup_age_hist'].values() for bound,n in hist.items()]
    total_ages=sum(n for _,n in ages);age_dist=Counter()
    for bound,n in ages:age_dist[bound]+=n
    running=0;p99_bound=0
    for bound,n in sorted(age_dist.items()):
        running+=n
        if running>=.99*total_ages:p99_bound=bound;break
    state_counts=Counter()
    for b in a['decision_bins']:
        for k in ('A_stale_low','B_known_hot','C_expired','low_current_sample','healthy_now','fresh','decisions'):state_counts[k]+=b.get(k,0)
    summary=dict(stage=manifest['stage'],interval_us=manifest['interval_us'],lease_us=manifest['lease_us'],mode=manifest['mode'],
        CCT_us=a['foreground_CCT_us'],foreground_Gbps=a['foreground_Gbps'],foreground_completed=a['foreground_completed'],background_completed=a['background_completed'],
        background_mean_FCT_us=a['background_mean_FCT_us'],background_P99_FCT_us=a['background_P99_FCT_us'],
        N1=len(a['N']['N1']),N2=len(a['N']['N2']),N3_linked_cut=len(a['N']['N3']),N4_any_independent=len(a['N']['N4']),
        MD=tot['MD'],QA=tot['QA'],actual_window_cuts=len(a['cuts']),MD_QPs=sum(q.get('MD',0)>0 for q in qp.values()),
        QA_QPs=sum(q.get('QA',0)>0 for q in qp.values()),cut_bytes=tot['cut_bytes'],FI=tot['FI'],FI_active_interruptions=tot['FI_active_interruptions'],
        growth_bytes=tot['growth_bytes'],independent_cwnd_QP_us=tot['independent_cwnd_us'],PSN_QP_us=tot['PSN_us'],PFC_QP_us=tot['PFC_us'],NIC_busy_QP_us=tot['NIC_busy_us'],
        source_pending_idle_NIC_us=sum(x['pending_idle_ps'] for x in idle if any(x['port'].startswith(f'SRC{i}->') for i in range(4)))/1e6,
        source_pending_idle_common200_700_NIC_us=sum(x['ps'] for x in idle_bins if 2<=x['bin']<7 and any(x['port'].startswith(f'SRC{i}->') for i in range(4)))/1e6,
        actual_A_stale_low_remaps=tot['A_stale_low_remap'],actual_B_known_hot_remaps=tot['B_known_hot_remap'],actual_C_expired_remaps=tot['C_expired_remap'],
        all_stale_with_current_remote_quantized_level_increase=sum(x.get('replacement_audit') is not None and x['replacement_audit']['replacement_level']>x['profile']['level'] for x in all_stale),
        same_episode_post_skip_stale_feedback=len(strong),same_episode_stale_feedback_QPs=len({x['flow_id'] for x in strong}),
        stricter_EV_share_decrease_stale_feedback=len(strongest),stricter_EV_share_decrease_QPs=len({x['flow_id'] for x in strongest}),
        stricter_stale_feedback_ECN=sum(x['target_mark'] for x in strongest),
        current_remote_would_reduce_probability_same_episode=len(selection_causal),
        current_remote_would_reduce_probability_QPs=len({x['flow_id'] for x in selection_causal}),
        EV_share_decrease_and_probability_causal_intersection=sum(x['observed_EV_share_decrease'] for x in selection_causal),
        linked_unrecovered_remap_cut_wait_QP_us=sum(x['end_ps']-x['start_ps'] for x in linked)/1e6,
        strict_stale_cut_wait_QP_us=sum(x['end_ps']-x['start_ps'] for x in stale_linked)/1e6,
        strict_remote_factor_selection_cut_wait_QP_us=sum(x['end_ps']-x['start_ps'] for x in selection_waits)/1e6,
        S0S1_lookup_age_p99_hist_upper_us=p99_bound/1e6,
        S0S1_lookup_age_max_us=max((b.get('age_max_ps',0) for b in a['decision_bins']),default=0)/1e6,
        PFC=a['metadata']['SharedBufferDiag']['pfc_pause'],RTO=a['metadata']['RoceDiag']['rtos'],retransmissions=a['retransmissions'],
        bitmap_overflows=a['metadata']['RoceDiag']['ooo_bitmap_overflows'],shared_overflows=a['metadata']['SharedBufferDiag']['overflows'])
    proof_cuts=[c for c in a['cuts'] if same_episode_stale(c.get('feedback',{}))]
    evidence=dict(summary=summary,per_QP=qp,sets=a['N'],state_counts=dict(state_counts),age_hist_upper_ps=dict(age_dist),
        same_episode_stale_feedback_examples=strong[:80],stronger_share_decrease_examples=strongest[:80],strict_stale_cut_examples=proof_cuts[:40],
        remote_factor_selection_causal_examples=selection_causal[:80],
        remote_factor_selection_cut_examples=[c for c in a['cuts'] if selected_feedback(c.get('feedback',{}))],
        strict_unrecovered_stale_wait_examples=stale_linked[:30],
        physical_windows=[service_window(services,start,end,manifest['stage']=='16') for start,end in [(0,750),(180,750)]],
        wave_timelines=[timeline(a,150+30*w,w%2 if manifest['stage']=='16' else 0) for w in range(62 if manifest['stage']=='16' else 4)],
        wave_physical=[service_window(services,150+30*w,180+30*w,manifest['stage']=='16') for w in range(62 if manifest['stage']=='16' else 4)],
        peak_wire_queue_by_spine={s:max((q['peak'] for q in qs if q['port']==f'US{s}->LS_4(0)'),default=0) for s in range(8)},
        link_attribution_limits='Wait association closes at recovery to cut.cwnd_before and requires matching ACK provenance; not a single-event counterfactual. N4 is raw observed population, not extra population.')
    provenance=dict(original_run_manifest=manifest,topology_sha256=sha(Path(manifest['command'][manifest['command'].index('-topo')+1])),
        physical_mapping_sha256=sha(STATIC/'mapping.json'),historical_manifest_sha256=sha((HIST if manifest['stage']=='16' else BINPUT)/'manifest.json'),
        analysis_file_sha256=sha(path/'analysis.json.gz'))
    return evidence,provenance


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();root=args.root
    cells={};provenance={};comparisons={}
    for stage in ('16','32'):
        for interval in (15,30,60,100):
            for mode in ('H-shadow','HG'):
                path=root/('stage'+stage)/str(interval)/mode
                if not is_complete(path):continue
                k=f'{stage}/{interval}/{mode}';cells[k],provenance[k]=analyze(path)
            h=cells.get(f'{stage}/{interval}/H-shadow');g=cells.get(f'{stage}/{interval}/HG')
            if not h or not g:continue
            assert provenance[f'{stage}/{interval}/H-shadow']['original_run_manifest']['input_sha256']==provenance[f'{stage}/{interval}/HG']['original_run_manifest']['input_sha256']
            qh=h['per_QP'];qg=g['per_QP'];n4=set(g['sets']['N4']);extra=set(g['sets']['N4'])-set(h['sets']['N4'])
            comparisons[f'{stage}/{interval}']=dict(Penalty_us=g['summary']['CCT_us']-h['summary']['CCT_us'],
                N4_extra_vs_shadow=sorted(extra),N4_with_worse_FCT_vs_shadow=sorted(f for f in n4 if qg[str(f)]['FCT_us']>qh[str(f)]['FCT_us']),
                QPs_with_more_MD=sorted(int(f) for f,q in qg.items() if q.get('MD',0)>qh[f].get('MD',0)),
                QPs_with_more_total_cuts=sorted(int(f) for f,q in qg.items() if q.get('window_cuts',0)>qh[f].get('window_cuts',0)),
                QPs_with_more_independent_cwnd_time=sorted(int(f) for f,q in qg.items() if q.get('independent_cwnd_us',0)>qh[f].get('independent_cwnd_us',0)))
        if f'{stage}/100' in comparisons and f'{stage}/15' in comparisons:
            comparisons[f'{stage}/100']['ExtraPenalty_vs15_us']=comparisons[f'{stage}/100']['Penalty_us']-comparisons[f'{stage}/15']['Penalty_us']
    binaries={p['original_run_manifest']['binary_sha256'] for p in provenance.values()};assert len(binaries)==1
    output=dict(cells=cells,paired_comparisons=comparisons,methodology=[
        'All queue/feedback/CC/wait counters exhaustive; finite event samples are examples, not denominators.',
        'Same-episode A proof rejects skips whose origin ACK predates current physical100KiB congestion epoch; requires skip before original send.',
        'Observed20us before/after EV-share comparison is descriptive, not an independently randomized path counterfactual.',
        'A_stale_low requires cachedq<100KiB,actualwire>=400KiB; a valid lease is not proof of semantically current state.',
        'N1/N2/N3 association sets are not net extra QPs. Paired net N4 population and FCT differences are separate.',
        'S2..S7 residual capacity is a data-only upper bound; source demand/NIC/PSN/CC constraints must also be considered.',
        'Feedback minimum interval and lease jointly vary; no separate interval-vs-lease causal effect is estimated.'
    ])
    with gzip.open(root/'comparison.json.gz','wt') as f:json.dump(output,f,separators=(',',':'))
    with (root/'results.csv').open('w') as f:
        rows=[x['summary'] for x in cells.values()];w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
    (root/'archive_manifest.json').write_text(json.dumps(dict(cells=provenance,binary_sha256=next(iter(binaries)),paired_comparisons=comparisons,
        analysis_script_sha256=sha(Path(__file__)),
        result_sha256=sha(root/'results.csv'),comparison_sha256=sha(root/'comparison.json.gz')),indent=2)+'\n')
    print(json.dumps([c['summary'] for c in cells.values()],indent=2));print(json.dumps(comparisons,indent=2))


if __name__=='__main__':main()
