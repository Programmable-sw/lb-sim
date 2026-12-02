"""Isolated rho0.25 diagnostic and matched four-panel plots; no old result writes."""
import gzip
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import run_single_flow_model as m

BASE=Path(__file__).resolve().parent
REF=BASE/'results/headroom-xon-fix-20261124'
OUT=BASE/'results/ten-qp-rho025-four-panels-20261124'
TOTAL=10*128*1048576

def equivalent(a,b):
    for key in ('summary','budget_status','pause_summary','unordered_summary'):
        assert {k:v for k,v in a['checks'][key].items() if k!='group'}=={k:v for k,v in b['checks'][key].items() if k!='group'},key
    assert a['flows']==b['flows']
    assert a['paths']==b['paths']

def build():
    if (OUT/'BUILD.json').exists():
        assert m.sha(OUT/'htsim_pretrim')==m.read(OUT/'BUILD.json')['binary_sha256']
        return
    cmd=[s.replace(str(REF),str(OUT)) for s in m.read(REF/'BUILD.json')['command']]
    subprocess.run(cmd,check=True)
    changes=[p.name for p in (OUT/'source_snapshot').iterdir() if p.is_file() and m.sha(p)!=m.sha(REF/'source_snapshot'/p.name)]
    assert set(changes)=={'main.cpp','ingress_margin_threshold.h','light_hybrid_observer.h'},changes
    m.save(OUT/'BUILD.json',dict(command=cmd,binary_sha256=m.sha(OUT/'htsim_pretrim'),reference=str(REF),changed_files=changes,
        source_files={p.name:m.sha(p) for p in (OUT/'source_snapshot').iterdir() if p.is_file()}))

def run(name,trim,observer):
    d=OUT/name;d.mkdir(exist_ok=True)
    if (d/'CHECK.json').exists():return m.read(d/'CHECK.json')
    assert not (d/'TASK.json').exists(),'Inspect partial run instead of overwriting'
    shutil.copy2(REF/'dctcp/main/TRAFFIC.csv',d/'TRAFFIC.csv')
    argv=m.read(REF/'dctcp/main/TASK.json')['argv'][:];argv[0]=str(OUT/'htsim_pretrim')
    argv[argv.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
    if trim:
        argv[argv.index('--trim-threshold')+1]='100'
        argv+=['--trim-ingress-rho','0.25']
    m.save(d/'TASK.json',dict(argv=argv,binary_sha256=m.sha(argv[0]),traffic_sha256=m.sha(d/'TRAFFIC.csv'),observer=observer,
        threshold='floor(max(min_PG_margin,0)*0.25*16/17); no qj; preadmission; actual PFC gate' if trim else 'off'))
    (d/'REPRODUCE.txt').write_text(('' if observer else 'SINGLE_FLOW_OBSERVER_OFF=1 ')+shlex.join(argv)+'\n')
    env=os.environ.copy()
    if not observer:env['SINGLE_FLOW_OBSERVER_OFF']='1'
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,
            cwd=m.ROOT,env=env,stdout=subprocess.PIPE,stderr=err,text=True)
        for line in p.stdout:out.write(line)
        code=p.wait()
    m.save(d/'PROCESS_STATUS.json',dict(exit_code=code));assert code==0
    es={};flows=[];paths=[];integrals={k:0 for k in ['source_payload_bytes','arrival_payload_bytes','egress_payload_bytes','consume_payload_bytes']};decisions=0;paused={}
    for e in m.events(d):
        k=e['event']
        if k in ('summary','budget_status','resolved_config','pause_summary','unordered_summary'):es[k]=e
        elif k=='flow_complete':flows.append(e)
        elif k=='light_qp_link_summary':paths.append(e)
        elif k=='sf_rate_bin':
            for key in integrals:integrals[key]+=e[key]
        elif k=='NIC_PFC_RX':paused[e['port']]=e['xoff']
        elif k=='leaf_pfc_expire':paused[e['port']]=False
        elif k=='ingress_margin_trim':
            assert e['paused'] and e['alpha_denominator']==16 and e['rho_ppm']==250000
            assert paused.get(e['port'],False)
            assert e['threshold_bytes']==max(0,e['min_margin'])*4//17
            assert e['queue_bytes']+e['packet_bytes']>e['threshold_bytes']
            decisions+=1
    s,b=es['summary'],es['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid']
    assert len(flows)==10 and s['offered_bytes']==s['delivered_unique_bytes']==TOTAL
    for k in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final','outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations'):
        assert s[k]==0,(k,s[k])
    assert es['resolved_config']['dynamic_xoff_formula']=='8192+shared_free/16'
    assert es['resolved_config']['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
    assert decisions==s['trimmed_packets'] and (decisions>0 if trim else decisions==0)
    if observer:
        assert abs(integrals['consume_payload_bytes']-TOTAL)<1
        assert integrals['source_payload_bytes']>=TOTAL-1
        assert abs(integrals['arrival_payload_bytes']-integrals['source_payload_bytes'])<1
    result=dict(checks=es,flows=flows,paths=paths,payload_integrals=integrals,verified_trim_decisions=decisions)
    m.save(d/'CHECK.json',result);print('PASS',name,decisions,max(f['time_us'] for f in flows),flush=True)
    return result

def extract(source,dest):
    dest.mkdir(exist_ok=True)
    states=[];rates=[];events=[];trims=[];pauses=[];begin=None
    for e in m.events(source):
        k=e['event'];t=e.get('time_us',0)
        if k=='sf_state' and 90<=t<=1500:states.append(e)
        elif k=='sf_rate_bin' and 90<=e['start_us']<1500:rates.append(e)
        elif k in ('switch_mmu_xoff','switch_mmu_xon') and e['switch']=='leaf7' and e['ingress']==8 and 100<=t<=1500:events.append(e)
        elif k=='ingress_margin_trim' and t<=1500:trims.append(e)
        elif k=='NIC_PFC_RX' and e['port']=='leaf7-nic56':
            if e['xoff'] and begin is None:begin=t
            elif not e['xoff'] and begin is not None:
                if begin<1500 and t>100:pauses.append((begin,t))
                begin=None
    st=pd.DataFrame(states).drop(columns='event')
    rt=pd.DataFrame(rates).drop(columns='event').set_index('start_us').reindex(range(90,1500),fill_value=0)
    rt.index.name='start_us';rt=rt.reset_index();rt['end_us']=rt.start_us+1
    for k in ('source_wire','arrival_wire','egress_wire','consume_memory','consume_payload'):
        rt[k+'_gbps']=rt[k+'_bytes']*.008
        rt[k+'_gbps_5us']=rt[k+'_gbps'].rolling(5).mean()
    rt['host_capacity_gbps']=rt.start_us.map(lambda t:400 if t<129 else 200)
    assert (st.xoff_bytes==8192+st.shared_free_bytes//16).all()
    st.to_csv(dest/'STATE_025US.csv',index=False);rt.to_csv(dest/'RATE_1US.csv',index=False)
    pd.DataFrame(events).to_csv(dest/'PG_EVENTS.csv',index=False)
    pd.DataFrame(trims).to_csv(dest/'TRIM_EVENTS.csv',index=False)
    pd.DataFrame(pauses,columns=['start_us','end_us']).to_csv(dest/'NIC_PAUSE_INTERVALS.csv',index=False)
    return st,rt,events,pauses

def figures(include_cwnd=False):
    cases=[('DCQCN','dcqcn',REF/'dcqcn/main'),('DCTCP_variant','dctcp',REF/'dctcp/main'),
        ('DCTCP_variant + Trimming (ρ=0.25)','dctcp_rho025',OUT/'trim-main')]
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    if include_cwnd:
        # Plot-only extension: read frozen CSVs, never launch simulations.
        cases=cases[1:]
        data=[]
        for title,key,source in cases:
            d=OUT/key
            st=pd.read_csv(d/'STATE_025US.csv');rt=pd.read_csv(d/'RATE_1US.csv')
            events=pd.read_csv(d/'PG_EVENTS.csv').to_dict('records') if (d/'PG_EVENTS.csv').stat().st_size>1 else []
            pauses=list(pd.read_csv(d/'NIC_PAUSE_INTERVALS.csv').itertuples(index=False,name=None))
            data.append((title,key,source,st,rt,events,pauses))
    else:
        data=[(title,key,source,*extract(source,OUT/key)) for title,key,source in cases]
    ymax=max(1300,max(max(st.egress_bytes.max(),st.xoff_bytes.max())/1024*1.08 for _,_,_,st,_,_,_ in data))
    summaries=[]
    for title,key,source,st,rt,events,pauses in data:
        fig,ax=plt.subplots(5 if include_cwnd else 4,1,figsize=(14,13 if include_cwnd else 11),sharex=True,constrained_layout=True)
        ax[0].plot(rt.end_us,rt.source_wire_gbps_5us,color='purple',lw=1.0,label='源NIC总发送（10QP）')
        ax[0].plot(rt.end_us,rt.arrival_wire_gbps_5us,color='tab:blue',lw=.8,alpha=.75,label='到达目的Leaf')
        ax[0].set_ylim(0,450);ax[0].set_ylabel('Gbps');ax[0].set_title('① 实际发送与到达速率（5μs滑动平均）',loc='left')
        ax[1].plot(st.time_us,st.pg_bytes/1024,label='Ingress PG占用')
        ax[1].plot(st.time_us,st.xoff_bytes/1024,color='red',label='动态XOFF')
        ax[1].plot(st.time_us,st.xon_bytes/1024,color='green',ls='--',label='动态XON')
        for e in events:
            off=e['event']=='switch_mmu_xoff'
            ax[1].scatter(e['time_us'],e['occupancy']/1024,color='red' if off else 'green',marker='v' if off else '^',s=12,zorder=4)
        ax[1].set_ylim(-20,ymax);ax[1].set_ylabel('KiB');ax[1].set_title('② 目的Leaf ingress PG与门限（标记为实际XOFF/XON）',loc='left')
        ax[2].plot(st.time_us,st.egress_bytes/1024,color='tab:blue',label='Leaf→NIC56数据队列')
        ax[2].set_ylim(-20,ymax);ax[2].set_ylabel('KiB');ax[2].set_title('③ 目的Leaf TX积压',loc='left')
        ax[3].plot(rt.end_us,rt.consume_memory_gbps_5us,color='green',label='Host实际消费（含RX记账字节）')
        ax[3].plot(rt.end_us,rt.host_capacity_gbps,color='black',ls='--',label='配置消费能力')
        ax[3].set_ylim(0,450);ax[3].set_ylabel('Gbps');ax[3].set_title('④ 目的NIC host消费（5μs滑动平均）',loc='left')
        if include_cwnd:
            ax[4].plot(st.time_us,st.cwnd_bytes/1048576,color='tab:purple',label='10QP cwnd之和')
            ax[4].plot(st.time_us,st.outstanding_accounted_bytes/1048576,color='tab:orange',ls='--',label='10QP未确认在途记账量之和')
            ax[4].set_ylim(0,4.5);ax[4].set_ylabel('MiB')
            ax[4].set_title('⑤ 拥塞窗口与未确认在途量（每QP独立限窗，窗口不可互借）',loc='left')
            st[['time_us','cwnd_bytes','outstanding_accounted_bytes']].to_csv(OUT/key/'CWND.csv',index=False)
        ax[-1].set_xlabel('仿真时间 μs')
        for a in ax:
            a.axvline(129,color='black',ls=':',lw=1)
            a.set_xlim(100,1500);a.grid(alpha=.2);a.legend(loc='upper right',ncol=2,fontsize=9)
        for a,b in pauses:ax[2].axvspan(a,b,color='orange',alpha=.15)
        fig.suptitle(title+'\n10QP共享400G，OS1/64NIC，α=1/16；129μs起Host消费400→200G；橙色=末跳PFC暂停',fontsize=14)
        fig.savefig(OUT/key/('FIVE_PANELS_CWND.png' if include_cwnd else 'FOUR_PANELS.png'),dpi=160);plt.close(fig)
        if include_cwnd:
            continue
        c=m.read(source/'CHECK.json');s=c['checks']['summary'];p=c['checks']['pause_summary']
        summaries.append(dict(case=key,last_ack_us=max(f['time_us'] for f in c['flows']),fabric_pause_link_us=p['fabric_pause_link_us'],
            trim_packets=s['trimmed_packets'],pg_peak_100_1500_bytes=int(st.pg_bytes.max()),
            source_rate_100_1500_gbps=float(rt[rt.start_us>=100].source_wire_gbps.mean()),
            host_consumption_100_1500_gbps=float(rt[rt.start_us>=100].consume_memory_gbps.mean())))
    if include_cwnd:
        return
    pd.DataFrame(summaries).to_csv(OUT/'SUMMARY.csv',index=False)
    (OUT/'README.md').write_text('''# 10QP：DCQCN / DCTCP_variant / DCTCP_variant＋ρ0.25

三图均为100–1500μs。第一栏源NIC实际总发送与目的Leaf实际到达；第二栏PG与动态XOFF/XON；第三栏出口数据队列；第四栏实际host消费。
速率采用1μs字节计数，再取5μs后向平均；没有事件的bin补零。线速按wire字节计，host按RX memory记账；CSV同时提供payload消费率。源发送含重传。
10QP同源NIC0→NIC56、同Spine0，128MiB/QP，0μs启动；400G链路；129μs起消费降至200G，整个通信期间不恢复。
No Trim结果复用Headroom/XON修正后的冻结实验。裁剪组使用隔离构建，其他参数不变，正常NACK降窗，不启用额外FC。
水线实时在入队前计算：K=floor(max(min_i(XOFF-I_i),0)×0.25×16/17)，不加qj；仅真实下游PFC暂停时判断qj+packet>K。所有活动数据PG均使用优先级3。固定100KiB参数仅用于启用裁剪，被ρ水线覆盖，不参与最终判定。
独立副本补回ρ接口并使alpha与当前1/16一致。未改变主程序、历史二进制或旧数据。No Trim副本和冻结结果逐项一致性校验；裁剪组observer开/关校验。
SUMMARY.csv的Fabric PAUSE为全通信期间switch-switch链路暂停之和，不是仅绘图区间；峰值/平均速率列为100–1500μs窗口（PG峰值含90μs预读区间，故障前为零）。
每个子目录含FOUR_PANELS.png、STATE_025US.csv、RATE_1US.csv、PG_EVENTS.csv、NIC_PAUSE_INTERVALS.csv及裁剪事件（如有）。
''')

def main():
    build()
    baseline=run('baseline-parity',False,False)
    equivalent(baseline,m.read(REF/'dctcp/observer-off/CHECK.json'))
    a=run('trim-main',True,True);b=run('trim-observer-off',True,False);equivalent(a,b)
    m.save(OUT/'EQUIVALENCE.json',dict(baseline_matches_frozen=True,trim_observer_independent=True))
    figures();m.save(OUT/'STATUS.json',dict(complete=True,new_trim_points=1,validation_runs=2))

if __name__=='__main__':
    try:main()
    except Exception as e:
        m.save(OUT/'STATUS.json',dict(complete=False,error=repr(e)));raise
