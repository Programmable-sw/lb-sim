"""Read archived evidence only; never starts a simulator or rewrites run outputs."""
import argparse,csv,gzip,hashlib,json,math,re,subprocess
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from analyze_mrc_glb_conflict import row

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/'experiments/n-mrc/output/final_sync_seed13_20261019'
LABELS=('H','HG15','HG100');PS_US=1000000;BIN_US=100;KI=1024

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def weighted_mean(areas,duration):return sum(areas)/duration
def quantile(values,p):
    v=sorted(values)
    return v[max(0,min(len(v)-1,math.ceil(len(v)*p)-1))] if v else None
def contained_bins(start,end,width=100):return range(math.ceil(start/width),math.floor(end/width))
def group_balance(values):
    v=np.asarray(values,dtype=float);mean=float(v.mean())
    return float(v.max()-v.min()),float(v.std()/mean) if mean>0 else None
def hist_quantile_interval(counts,edges,p):
    target=math.ceil(sum(counts)*p);total=0
    for i,n in enumerate(counts):
        total+=n
        if total>=target:return edges[i],edges[i+1]
    return None,None
def age_group(r):return 'fresh' if r['count']==r['accepted'] else 'expired' if r['accepted']==0 else 'mixed'
def write_csv(p,rows):
    if not rows:return
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator='\n');w.writeheader();w.writerows(rows)

def load_run(source,label):
    d=source/'W3'/label;m=json.loads((d/'manifest.json').read_text());assert m['completed']
    assert sha(d/'aggregate.log.gz')==m['artifact_sha256']['aggregate.log.gz']
    a=json.load(gzip.open(d/'analysis.json.gz','rt'))
    end=a['metadata']['ConflictCompletion']['time_ps']/PS_US;nb=math.ceil(end/BIN_US)
    arrays={name:np.zeros((8,8,nb)) for name in ('area','peak','ecn','bytes')}
    ports={};age=[];glb={};levels=Counter();pathscore=[];gcn=[]
    pat=re.compile(r'US(\d+)->LS_(\d+)\(0\)')
    for line in gzip.open(d/'aggregate.log.gz','rt'):
        tag=line.lstrip('.').split(' ',1)[0]
        if tag not in ('ConflictPortQueueBin','AuditDataBin','AuditPort','GLB_AUDIT_LOOKUP_AGE','GLB_AUDIT_DISTRIBUTION',
                       'GLB_AUDIT_QUEUE_SELECTION','GLB_AUDIT_PATH','GLB_AUDIT_QUANTILES','NsccDiag','GLB_AUDIT_GENERATED'):continue
        r=row(line)
        if tag in ('ConflictPortQueueBin','AuditDataBin','AuditPort'):
            match=pat.fullmatch(r['port'])
            if not match:continue
            s,l=map(int,match.groups())
            if tag=='AuditPort':ports[l,s]=r;continue
            if r['pg']!=3:continue
            b=int(r['bin'])
            if tag=='AuditDataBin':arrays['bytes'][l,s,b]+=r['bytes']
            else:
                arrays['area'][l,s,b]+=r['area_byte_ps'];arrays['peak'][l,s,b]=max(arrays['peak'][l,s,b],r['peak_bytes']);arrays['ecn'][l,s,b]+=r['ecn']
        elif tag=='GLB_AUDIT_LOOKUP_AGE':age.append(r)
        elif tag=='GLB_AUDIT_PATH':
            hist=[int(v) for v in r['levels'].strip(',').split(',')]
            for i,n in enumerate(hist):levels[i]+=n
            pathscore.append({k:r[k] for k in ('src','dst','spine','bin','count','score_sum','level_changes','remote_queue_sum','remote_util_sum')})
        elif tag=='GLB_AUDIT_GENERATED':gcn.append(r)
        else:glb[tag]=r
    return dict(label=label,analysis=a,end_us=end,arrays=arrays,ports=ports,age=age,glb=glb,levels=levels,pathscore=pathscore,gcn=gcn,manifest=m)

def extract(source,out,refresh=False):
    assert source.resolve()!=out.resolve() and source.resolve() not in out.resolve().parents,'Keep visualization outside immutable archive'
    if refresh and out.exists():
        previous=json.loads((out/'manifest.json').read_text())
        assert previous['source_archive_manifest_sha256']==sha(source/'archive_manifest.json'),'Refresh only this generated view of the same immutable archive'
    out.mkdir(parents=True,exist_ok=refresh);data=out/'data';data.mkdir(exist_ok=refresh)
    archive=json.loads((source/'archive_manifest.json').read_text())
    for name,h in archive['artifact_sha256'].items():assert sha(source/name)==h,name
    compare=json.loads((source/'a2a_comparison.json').read_text())
    allpaths=[];scopes=[];binsrows=[];cc=[];qps=[];age_summary=[];age_hist=[];grades=[];critical=[];micro=[];timeline=[];score=[];gcnrows=[]
    runs=[]
    for label in LABELS:
        run=load_run(source,label);runs.append(run);a=run['analysis'];arr=run['arrays'];n=arr['area'].shape[-1]
        windows=[('full_run',0,run['end_us']),('common',0,11100)]
        for rnd in a['rounds']:windows.append(('round'+str(rnd['round']),rnd['start_ps']/PS_US,rnd['finish_ps']/PS_US))
        for scope,start,end in windows:
            bs=list(contained_bins(start,end));assert bs
            duration=len(bs)*BIN_US;mean=arr['area'][:,:,bs]/(BIN_US*PS_US);util=arr['bytes'][:,:,bs]*8/(BIN_US*1000*400)
            spreads=[];cvs=[]
            for i,b in enumerate(bs):
                for l in range(8):
                    spread,_=group_balance(mean[l,:,i]);_,cv=group_balance(util[l,:,i]);spreads.append(spread/KI)
                    if cv is not None:cvs.append(cv)
                    binsrows.append(dict(label=label,scope=scope,leaf=l,bin=b,start_us=b*100,relative_us=b*100-start,
                        Q_spread_of_bin_means_KiB=spread/KI,CV_data_util=cv))
            qvalues=(mean/KI).flatten().tolist()
            scopes.append(dict(label=label,scope=scope,requested_start_us=start,requested_end_us=end,
                observed_start_us=bs[0]*100,observed_end_us=(bs[-1]+1)*100,trimmed_left_us=bs[0]*100-start,trimmed_right_us=end-(bs[-1]+1)*100,
                mean_egress_KiB=float(mean.mean()/KI),P95_of_100us_mean_KiB=quantile(qvalues,.95),
                instantaneous_P95_KiB=None,peak_egress_KiB=float(arr['peak'][:,:,bs].max()/KI),
                mean_Q_spread_of_bin_means_KiB=sum(spreads)/len(spreads),mean_CV_data_util=sum(cvs)/len(cvs),
                active_leaf_bins_for_CV=len(cvs),mean_data_util=float(util.mean()),
                wire_data_Gbps=float(arr['bytes'][:,:,bs].sum()*8/(duration*1000)),
                ecn_mark_actions=int(arr['ecn'][:,:,bs].sum()),time_above_Kmin_us=None,time_above_Kmax_us=None))
            for l in range(8):
                for s in range(8):
                    q=mean[l,s];pk=run['ports'][l,s]
                    allpaths.append(dict(label=label,scope=scope,leaf=l,spine=s,physical_port=f'US{s}->LS_{l}(0)',pg=3,
                        duration_us=duration,mean_egress_KiB=float(q.mean()/KI),P95_of_100us_mean_KiB=quantile((q/KI).tolist(),.95),
                        instantaneous_P95_KiB=None,max_egress_KiB=float(arr['peak'][l,s,bs].max()/KI),
                        data_util=float(util[l,s].mean()),wire_bytes=int(arr['bytes'][l,s,bs].sum()),
                        ecn_mark_actions=int(arr['ecn'][l,s,bs].sum()),
                        ecn_mark_fraction=arr['ecn'][l,s,bs].sum()/pk['data_packets'] if scope=='full_run' and pk['data_packets'] else None,
                        time_above_Kmin_us=None,time_above_Kmax_us=None))
        fore=[f for f in a['flows'].values() if not f['background']];wait=[f['masks'][1]/PS_US for f in fore];limited=[v for v in wait if v>0]
        metrics=compare[label]['metrics'];nscc=run['glb']['NsccDiag']
        cc.append(dict(label=label,CCT_ms=metrics['cct_us']/1000,MD=metrics['MD'],QA=metrics['QA'],
            MD_cut_bytes=None,QA_cut_bytes=metrics['qa_cut_bytes'],FI_global=nscc['fast'],FI_growth_bytes=None,FI_interruptions=None,
            N4=metrics['N4'],independent_cwnd_QP_ms=sum(wait)/1000,
            wait_P50_us=quantile(wait,.5),wait_P95_us=quantile(wait,.95),wait_P99_us=quantile(wait,.99),wait_max_us=max(wait),
            limited_wait_P50_us=quantile(limited,.5),limited_wait_P95_us=quantile(limited,.95),limited_wait_P99_us=quantile(limited,.99),
            independent_cwnd_episode_count=None,maximum_single_cut_ratio=None,
            PSN_QP_ms=metrics['psn_us']/1000,PFC_QP_ms=metrics['source_pfc_us']/1000,NIC_busy_QP_ms=metrics['nic_busy_us']/1000,
            QPs_with_MD=metrics['QP_with_MD'],QPs_with_QA=metrics['QP_with_QA']))
        for f in fore:
            qps.append(dict(label=label,flow_id=f['flow_id'],round=(f['flow_id']-1)//16256+1,QA=f['qa'],MD=f['md'],
                QA_cut_bytes=f['cut_bytes'],independent_cwnd_us=f['masks'][1]/PS_US,FCT_us=(f['finish_ps']-f['start_ps'])/PS_US))
        for cr in a['critical']:
            for i,f in enumerate(cr['critical_lane']):
                qa=f.get('last_qa')
                critical.append(dict(label=label,round=cr['round'],lane_position=i,flow_id=f['flow_id'],src=f['src'],dst=f['dst'],
                    start_us=f['start_ps']/PS_US,finish_us=f['finish_ps']/PS_US,FCT_us=(f['finish_ps']-f['start_ps'])/PS_US,
                    independent_cwnd_us=f['cwnd_alone_us'],QA=f['qa'],MD=f['md'],is_last_QP=i==len(cr['critical_lane'])-1,
                    last_QA_us=qa['time_ps']/PS_US if qa else None,last_QA_cwnd_before=qa['before'] if qa else None,
                    last_QA_cwnd_after=qa['after'] if qa else None,first_cwnd_idle_us=qa['first_cwnd_idle_ps']/PS_US if qa and qa['first_cwnd_idle_ps'] else None))
        for scope,start,end in windows:
            bs=set(contained_bins(start,end));hist=np.zeros(8,dtype=np.int64);total=fresh=excluded=0;agesum=0;maxage=0
            for r in run['age']:
                if r['bin'] not in bs:continue
                total+=r['count'];fresh+=r['accepted']
                if age_group(r)!='fresh':excluded+=r['accepted'];continue
                hist+=np.array([int(v) for v in r['age_hist'].strip(',').split(',')]);agesum+=r['generated_age_ps_sum'];maxage=max(maxage,r['generated_age_ps_max']/PS_US)
            if hist.sum():
                edges=[0,1,5,10,15,30,100,1000,float('inf')]
                p95=hist_quantile_interval(hist.tolist(),edges,.95);p99=hist_quantile_interval(hist.tolist(),edges,.99)
                age_summary.append(dict(label=label,scope=scope,query_count=total,fresh_count=fresh,expired_count=total-fresh,
                    fresh_distribution_coverage=(fresh-excluded)/fresh if fresh else 0,
                    age_mean_us=agesum/int(hist.sum())/PS_US,age_P95_lower_us=p95[0],age_P95_upper_us=min(p95[1],maxage),
                    age_P99_lower_us=p99[0],age_P99_upper_us=min(p99[1],maxage),age_max_us=maxage,
                    QueueError_mean_KiB=None,QueueError_P95_KiB=None,QueueError_P99_KiB=None))
                for i,c in enumerate(hist):age_hist.append(dict(label=label,scope=scope,lower_us=edges[i],upper_us=edges[i+1],count=int(c),fraction=float(c/hist.sum())))
        dist=run['glb']['GLB_AUDIT_DISTRIBUTION'];count=sum(run['levels'].values())
        grades.append(dict(label=label,queries=count,all_candidates_same_fraction=dist['all_same']/dist['decisions'] if dist['decisions'] else None,
            **{f'level{i}_fraction':run['levels'][i]/count if count else None for i in range(4)}))
        score.extend(dict(label=label,**r) for r in run['pathscore']);gcnrows.extend(dict(label=label,**r) for r in run['gcn'])
    hot=next(r for r in runs if r['label']=='HG100')['arrays']['area'][:,:,:111].sum(axis=(1,2))
    selected=int(hot.argmax())
    heat=[]
    for run in runs:
        for s in range(8):
            for b in range(111):heat.append(dict(label=run['label'],leaf=selected,spine=s,start_ms=b/10,
                mean_egress_KiB=run['arrays']['area'][selected,s,b]/(100*PS_US*KI)))
    for label in ('HG15','HG100'):
        d=source/'W1'/label;a=json.load(gzip.open(d/'analysis.json.gz','rt'));s=json.loads((d/'summary.json').read_text())
        counts=Counter();qsets=defaultdict(set)
        for fb in a['marked_or_high_delay_hot_remaps']:
            p=fb['profile'];kind=('C_expired' if p and not p['fresh'] else 'A_stale_low' if fb['category']=='A_stale_low' else
                'B_current_episode_state' if p and p['remote_generated_ps']>=p['hot_start_ps'] and p['remote_q']*(20<<20)>=102400 else 'other_known_or_ambiguous')
            counts[kind]+=1;qsets[kind].add(fb['flow_id'])
        for kind in ('A_stale_low','B_current_episode_state','C_expired','other_known_or_ambiguous'):
            micro.append(dict(workload='W1',label=label,category=kind,feedback_packets=counts[kind],QPs=len(qsets[kind]),
                population='healthyEV-remapped-to-wireQ>=400KiB with targetECN or delay>=5us feedback; not A2A'))
        micro.append(dict(workload='W1',label=label,category='post_SKIP_counterfactual_selection',feedback_packets=s['post_SKIP_remote_selection_causal_packets'],
            QPs=s['post_SKIP_remote_selection_causal_QPs'],population='sameepisode consumedSKIP and latest real producer sample reduces expected Top4p'))
    for path in (source/'W1/HG100/selection_causal_examples.json.gz',):
        example=json.load(gzip.open(path,'rt'))[0];fb=example['feedback'];t=example['timeline']
        for event,time in [('实际队列越100KiB',t['t0_ps']),('收到真实ECN',t['tM_ps']),('消费SKIP',t['tM_consumed_SKIP_ps']),
                           ('错误重映射查询',fb['lookup_ps']),('远端采样',t['tG_sample_ps']),('GCN实际发送',t['tG_send']['start_ps']),
                           ('GCN到达',t['tG_recv']['received_ps']),('首次降低选择概率',t['first_same_version_query_probability_below_the_remap_query']['time_ps'])]:
            timeline.append(dict(workload='W1',flow_id=fb['flow_id'],physical_spine=fb['actual'],event=event,time_us=time/PS_US))
    cct=[dict(label=l,CCT_ms=compare[l]['metrics']['cct_us']/1000,change_pct=compare[l]['metrics']['Penalty_vs_H_us']/compare['H']['metrics']['cct_us']*100) for l in LABELS]
    rounds=[dict(label=l,round=r['round'],CCT_ms=r['cct_us']/1000) for l in LABELS for r in compare[l]['rounds']]
    for name,rs in [('cct',cct),('round_cct',rounds),('scope_metrics',scopes),('physical_paths',allpaths),('leaf_balance_bins',binsrows),
        ('cc_metrics',cc),('qp_metrics',qps),('age_summary',age_summary),('age_histogram',age_hist),('quality_levels',grades),
        ('critical_lanes',critical),('hot_leaf_heatmap',heat),('W1_remap_evidence',micro),('W1_timeline',timeline),
        ('cached_quality_bins',score),('GCN_generated_aggregates',gcnrows)]:write_csv(data/(name+'.csv'),rs)
    missing=[('instantaneous_queue_P95','无占用值驻留直方图，100us均值P95不能替代'),('time_above_Kmin_Kmax','只有积分和峰值，无法还原精确越线时长'),
        ('instantaneous_Q_spread','只有非同步事件积分；可计算100us均值spread'),('A2A_QueueError','无同查询时刻缓存与真实remote数据队列联合记录'),
        ('A2A_A_B_C_error_remaps_per_QP','GLB聚合使用缓存判断hot，不能作为真实旧状态误选；W1条件样本可分组'),
        ('per_QP_MD_cut_bytes_FI_growth_interruptions_max_cut_ratio','A2aFlow只保存QA下降量及MD次数；lastQA不是每次动作'),
        ('continuous_cwnd_and_QP_send_rate','只有lastQA前后窗口与完成/wait聚合，不能连成连续轨迹'),
        ('cwnd_wait_episode_count','masks保存累计时间，不含全部状态转换次数'),('exact_round_boundary_queue','只保留100us积分，逐轮使用完整箱并报告裁剪'),
        ('GCN_individual_A2A_timeline','GCN生成/到达有分箱统计，发送仅有延迟聚合；W1保留有限真实时间线')]
    write_csv(data/'missing_fields.csv',[dict(metric=k,status='无法从现有日志确认',reason=v) for k,v in missing])
    manifest=dict(source_archive_commit='375e5b8',source_validation_commit='dc4d220',source_archive_manifest_sha256=sha(source/'archive_manifest.json'),
        source_aggregate_sha256={r['label']:sha(source/'W3'/r['label']/'aggregate.log.gz') for r in runs},
        representative_leaf=selected,selection_rule='HG100共同0..11100us八路径时间加权平均egressPG3队列最高Leaf；三组相同物理组',
        common_window_us=[0,11100],full_run_window_us=[0,41000],queue_semantics='PG3egress wire queue incl packet in service; not ingressPG/MMU',
        queue_P95_semantics='onlyP95of100usmeans available; instantaneous P95 unknown',
        age_semantics='valid-cache candidate lookups weighted byquerycount; expiredexcluded; quantile intervals fromnativehist',
        new_simulations=0,protocol_changes=False,plot_data_sha256={p.name:sha(p) for p in data.glob('*.csv')})
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(dict(representative_leaf=selected,scope_metrics=[r for r in scopes if r['scope']=='common'],age=age_summary,cc=cc),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=SOURCE);p.add_argument('--output',type=Path,required=True);p.add_argument('--refresh',action='store_true');a=p.parse_args();extract(a.source,a.output,a.refresh)
