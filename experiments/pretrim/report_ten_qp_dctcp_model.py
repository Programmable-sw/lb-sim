"""Aggregate ten-QP downgrade events and plot the same local three panels."""
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import run_single_flow_model as m
from run_ten_qp_dctcp_model import OUT,OLD

def main():
    st=[];rt=[];timeline=[];pg=[];feedback=[];peak=None
    for e in m.events(OUT/'main'):
        k=e['event']
        if k=='sf_state':st.append(e)
        elif k=='sf_rate_bin':rt.append(e)
        elif k=='light_mmu_ingress_summary':pg.append(e)
        elif k=='switch_admission' and e.get('stage')=='destLeaf':
            if peak is None or e['queue_bytes']+e['memory_bytes']>peak['queue_bytes']+peak['memory_bytes']:peak=e
        elif k in ('host_consume_rate','nic_pfc_xoff','nic_pfc_xon','NIC_PFC_RX','switch_mmu_xoff','switch_mmu_xon','PFC_RX','PFC_TX','flow_complete'):timeline.append(e)
        elif k in ('artifact_ack_feedback','artifact_cwnd_block') and 100<=e['time_us']<=529:feedback.append(e)
    st=pd.DataFrame(st).drop(columns='event');rt=pd.DataFrame(rt).drop(columns='event').sort_values('start_us')
    assert (st.pg_bytes==st.egress_bytes).all()
    assert (st.xoff_bytes==8192+st.shared_free_bytes//16).all()
    for key in ('source_wire','arrival_wire','egress_wire','consume_memory','source_payload'):rt[key+'_gbps']=rt[key+'_bytes']*.008
    st['margin_bytes']=st.xoff_bytes-st.pg_bytes
    st.to_csv(OUT/'STATE_025US.csv',index=False);rt.to_csv(OUT/'RATE_1US.csv',index=False)
    pd.DataFrame(timeline).to_csv(OUT/'EVENTS.csv',index=False)
    pd.DataFrame(feedback).to_csv(OUT/'TRANSITION_QP_FEEDBACK.csv',index=False)
    pd.DataFrame(pg).to_csv(OUT/'PG_EXACT_SUMMARIES.csv',index=False)
    intervals=[];begin=None
    for e in timeline:
        if e['event']=='NIC_PFC_RX' and e['port']=='leaf7-nic56':
            if e['xoff'] and begin is None:begin=e['time_us']
            elif not e['xoff'] and begin is not None:intervals.append((begin,e['time_us']));begin=None
    assert begin is None
    pd.DataFrame(intervals,columns=['start_us','end_us']).to_csv(OUT/'NIC_PAUSE_INTERVALS.csv',index=False)
    c=m.read(OUT/'main/CHECK.json')['checks']
    assert abs(sum(b-a for a,b in intervals)-c['pause_summary']['nic_last_hop_pause_link_us'])<1e-4
    exact=next(e for e in pg if e['switch']=='leaf7' and e['ingress']==8)
    assert exact['peak_bytes']==peak['queue_bytes']+peak['memory_bytes']
    phases=[]
    for a,b in [(79,129),(129,179),(179,229),(229,329),(329,529),(529,1029),(1029,1529)]:
        r=rt[(rt.start_us>=a)&(rt.start_us<b)];s=st[(st.time_us>=a)&(st.time_us<b)]
        phases.append(dict(start_us=a,end_us=b,source_gbps=r.source_wire_gbps.mean(),A_gbps=r.arrival_wire_gbps.mean(),B_gbps=r.egress_wire_gbps.mean(),C_gbps=r.consume_memory_gbps.mean(),tx_peak_bytes=int(s.egress_bytes.max()),sum_cwnd_mean_bytes=s.cwnd_bytes.mean()))
    pd.DataFrame(phases).to_csv(OUT/'PHASES.csv',index=False)
    res=dict(fault_us=129,first_nic_pause=intervals[0],exact_pg=exact,peak_admission=peak,
        first_leaf_xoff=next((e for e in timeline if e['event']=='switch_mmu_xoff' and e.get('switch')=='leaf7'),None),
        pre_fault_state=st[st.time_us<129].iloc[-1].to_dict(),phases=phases,pause_summary=c['pause_summary'],summary=c['summary'])
    m.save(OUT/'MODEL_RESULT.json',res)
    old=pd.read_csv(OLD/'STATE_025US.csv')
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    fig,axs=plt.subplots(3,1,figsize=(12,9),sharex=True,constrained_layout=True)
    for key,label in [('arrival_wire','A：到达ToR'),('egress_wire','B：ToR→NIC'),('consume_memory','C：Host实际消费')]:
        axs[0].plot(rt.end_us,rt[key+'_gbps'].rolling(5).mean(),label=label+'（5μs均值）',lw=1)
    axs[0].set_ylabel('速率 Gbps');axs[0].set_ylim(0,450)
    wx=axs[0].twinx();wx.plot(st.time_us,st.cwnd_bytes/1024,'--',color='black',lw=1,label='10QP总cwnd（右轴）')
    wx.plot(st.time_us,st.outstanding_accounted_bytes/1024,':',color='purple',lw=1,label='总未确认记账量（右轴）')
    wx.set_ylabel('合计窗口 / 未确认量 KiB');wx.legend(loc='upper right',fontsize=8)
    wx.set_ylim(0,float(st[st.time_us.between(100,529)].cwnd_bytes.max()/1024)*1.15)
    axs[1].plot(st.time_us,st.egress_bytes/1024,label='10QP ToR TX')
    axs[1].plot(old.time_us,old.egress_bytes/1024,'--',label='此前1QP ToR TX',alpha=.65)
    axs[1].plot(st.time_us,st.rx_bytes/1024,label='10QP NIC RX',alpha=.8)
    axs[1].set_ylabel('缓存 KiB')
    axs[2].plot(st.time_us,st.pg_bytes/1024,label='10QP Ingress PG')
    axs[2].plot(st.time_us,st.xoff_bytes/1024,color='red',label='动态XOFF')
    axs[2].set_ylabel('PG / XOFF KiB');axs[2].set_xlabel('仿真时间 μs')
    for i,ax in enumerate(axs):
        ax.axvline(129,color='black',ls=':',label='NIC降为200G')
        for a,b in intervals:
            if a<529 and b>100:ax.axvspan(a,b,color='orange',alpha=.12)
        ax.set_xlim(100,529);ax.grid(alpha=.2);ax.legend(fontsize=8,ncol=2,loc='upper left' if i==0 else 'best')
    fig.suptitle('10QP同时启动：DCTCP_variant，NIC0→NIC56，共享400G链路\nOS1 / 64NIC / α=1/16；橙色阴影=实际末跳PFC暂停；无Trimming')
    fig.savefig(OUT/'TEN_QP_TRANSIENT.png',dpi=160);plt.close(fig)
    print(json.dumps(res,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
