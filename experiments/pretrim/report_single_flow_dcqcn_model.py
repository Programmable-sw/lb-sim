"""Read-only event analysis and local transient figures for DCQCN."""
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import run_single_flow_model as model
from run_single_flow_dcqcn_model import OUT,OLD

def main():
    states=[];rates=[];timeline=[];feedback=[];pg=[];peak=None;other={}
    for e in model.events(OUT/'detail'):
        k=e['event']
        if k=='sf_state':states.append(e)
        elif k=='sf_rate_bin':rates.append(e)
        elif k=='rate_change':feedback.append(e)
        elif k=='light_mmu_ingress_summary':pg.append(e)
        elif k=='switch_admission' and e.get('stage')=='destLeaf':
            if peak is None or e['queue_bytes']+e['memory_bytes']>peak['queue_bytes']+peak['memory_bytes']:peak=e
        elif k in ('host_consume_rate','nic_pfc_xoff','nic_pfc_xon','NIC_PFC_RX','leaf_pfc_expire','cnp_arrive','switch_mmu_xoff','switch_mmu_xon','flow_complete'):
            timeline.append(e)
        elif k in ('unordered_summary','dcqcn_nvidia_summary','dcqcn_pacing_summary'):other[k]=e
    st=pd.DataFrame(states).drop(columns='event');rt=pd.DataFrame(rates).drop(columns='event').sort_values('start_us')
    for key in ('source_wire','arrival_wire','egress_wire','consume_memory','source_payload'):
        rt[key+'_gbps']=rt[key+'_bytes']*.008
    assert (st.cwnd_bytes==0).all()
    assert (st.pg_bytes==st.egress_bytes).all()
    assert (st.xoff_bytes==8192+st.shared_free_bytes//16).all()
    st['margin_bytes']=st.xoff_bytes-st.pg_bytes
    st.to_csv(OUT/'STATE_025US.csv',index=False);rt.to_csv(OUT/'RATE_1US.csv',index=False)
    pd.DataFrame(timeline).to_csv(OUT/'EVENTS.csv',index=False)
    pd.DataFrame(feedback).to_csv(OUT/'CC_RATE_EVENTS.csv',index=False)
    pd.DataFrame(pg).to_csv(OUT/'PG_EXACT_SUMMARIES.csv',index=False)
    intervals=[];begin=None
    for e in timeline:
        if e['event']=='NIC_PFC_RX' and e['port']=='leaf7-nic56':
            if e['xoff'] and begin is None:begin=e['time_us']
            elif not e['xoff'] and begin is not None:intervals.append((begin,e['time_us']));begin=None
    assert begin is None
    check=model.read(OUT/'main/CHECK.json')['checks']
    assert abs(sum(b-a for a,b in intervals)-check['pause_summary']['nic_last_hop_pause_link_us'])<1e-4
    pd.DataFrame(intervals,columns=['start_us','end_us']).to_csv(OUT/'NIC_PAUSE_INTERVALS.csv',index=False)
    exact=next(e for e in pg if e['switch']=='leaf7' and e['ingress']==8)
    assert peak['queue_bytes']+peak['memory_bytes']==exact['peak_bytes']
    result=dict(fault_us=129,exact_peak_event=peak,exact_pg=exact,
        first_pause=intervals[0],first_rate_cut=next(e for e in feedback if e['new_gbps']<e['old_gbps']),
        first_rate_below_200=next((e for e in feedback if e['new_gbps']<=200),None),
        first_cnp=next(e for e in timeline if e['event']=='cnp_arrive'),
        pause_summary=check['pause_summary'],summary=check['summary'],other=other,
        source_rate_before_fault=float(rt[(rt.start_us>=79)&(rt.start_us<129)].source_wire_gbps.mean()),
        last_ack_us=check['flow_complete']['time_us'])
    phases=[]
    for a,b in [(129,179),(179,229),(229,329),(329,529),(529,1029),(1029,1529)]:
        r=rt[(rt.start_us>=a)&(rt.start_us<b)];s=st[(st.time_us>=a)&(st.time_us<b)]
        phases.append(dict(start_us=a,end_us=b,A_gbps=r.arrival_wire_gbps.mean(),B_gbps=r.egress_wire_gbps.mean(),C_gbps=r.consume_memory_gbps.mean(),source_gbps=r.source_wire_gbps.mean(),tx_peak_bytes=int(s.egress_bytes.max()),tx_mean_bytes=s.egress_bytes.mean()))
    result['phases']=phases
    pd.DataFrame(phases).to_csv(OUT/'PHASES.csv',index=False)
    cuts=sorted(set([129,529]+[t for pair in intervals for t in pair if 129<t<529]))
    cycle=[]
    for a,b in zip(cuts,cuts[1:]):
        s=st[(st.time_us>=a)&(st.time_us<b)]
        before=st[st.time_us<=a].iloc[-1];after=st[st.time_us<=b].iloc[-1]
        cycle.append(dict(start_us=a,end_us=b,duration_us=b-a,paused=any(p<=a+1e-6<q for p,q in intervals),tx_start_sample_bytes=before.egress_bytes,tx_end_sample_bytes=after.egress_bytes,tx_change_sample_bytes=after.egress_bytes-before.egress_bytes,cc_start_gbps=before.cc_rate_gbps,cc_end_gbps=after.cc_rate_gbps))
    pd.DataFrame(cycle).to_csv(OUT/'PAUSE_CYCLES.csv',index=False)
    model.save(OUT/'MODEL_RESULT.json',result)
    # Same short view as previous plots; retain the first complete congestion wave.
    model.OUT=OUT;model.plot_transition()
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    old=pd.read_csv(OLD/'STATE_025US.csv')
    fig,axs=plt.subplots(3,1,figsize=(12,9),sharex=True,constrained_layout=True)
    axs[0].step(st.time_us,st.cc_rate_gbps,where='post',label='DCQCN允许速率',color='black',ls='--')
    for k,label in [('arrival_wire','A：到达ToR'),('egress_wire','B：ToR→NIC'),('consume_memory','C：Host消费')]:
        axs[0].plot(rt.end_us,rt[k+'_gbps'].rolling(5).mean(),label=label+'（5μs均值）',lw=1)
    axs[0].set_ylabel('速率 Gbps')
    axs[1].plot(st.time_us,st.egress_bytes/1024,label='DCQCN ToR TX')
    axs[1].plot(old.time_us,old.egress_bytes/1024,label='此前DCTCP_variant ToR TX',alpha=.65)
    axs[1].plot(st.time_us,st.rx_bytes/1024,label='DCQCN NIC RX',alpha=.7)
    axs[1].set_ylabel('缓存 KiB')
    axs[2].plot(st.time_us,st.pg_bytes/1024,label='DCQCN Ingress PG')
    axs[2].plot(st.time_us,st.xoff_bytes/1024,label='动态XOFF',color='red')
    axs[2].set_ylabel('PG / XOFF KiB');axs[2].set_xlabel('仿真时间 μs')
    for ax in axs:
        ax.axvline(129,color='black',ls=':',label='NIC降为200G')
        for a,b in intervals:
            if a<529 and b>100:ax.axvspan(a,b,color='orange',alpha=.12)
        ax.set_xlim(100,529);ax.grid(alpha=.2);ax.legend(fontsize=8,ncol=2)
    fig.suptitle('相同ECN水线的单流对照：DCQCN与窗口型CC\nOS1 / 64NIC / α=1/16；阴影=实际末跳PFC暂停；无Trimming')
    fig.savefig(OUT/'04_TRANSIENT_COMPARISON.png',dpi=160);plt.close(fig)
    print(json.dumps({k:result[k] for k in ('first_pause','first_rate_cut','first_rate_below_200','exact_pg','pause_summary','phases')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
