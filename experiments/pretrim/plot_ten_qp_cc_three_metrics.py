"""Two matched three-panel figures, with no cwnd or cross-CC overlays."""
from pathlib import Path
import argparse
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import run_single_flow_model as m

BASE=Path(__file__).resolve().parent/'results'
CASES=[('DCQCN',BASE/'ten-qp-dcqcn-model-20261123'),('DCTCP_variant',BASE/'ten-qp-dctcp-model-20261122')]

def load(d, end_us=529, annotate_xon=False):
    assert (d/'main/CHECK.json').exists()
    if (d/'STATE_025US.csv').exists() and not annotate_xon:
        return pd.read_csv(d/'STATE_025US.csv'),pd.read_csv(d/'RATE_1US.csv'),pd.read_csv(d/'NIC_PAUSE_INTERVALS.csv').values.tolist(),[]
    states=[];rates=[];pauses=[];begin=None;pg_events=[]
    for e in m.events(d/'main'):
        k=e['event']
        if k=='sf_state' and 90<=e['time_us']<=end_us:states.append(e)
        elif k=='sf_rate_bin' and 90<=e['start_us']<end_us:rates.append(e)
        elif k in ('switch_mmu_xoff','switch_mmu_xon') and e['switch']=='leaf7' and e['ingress']==8 and 100<=e['time_us']<=end_us:
            pg_events.append(e)
        elif k=='NIC_PFC_RX' and e['port']=='leaf7-nic56':
            if e['xoff'] and begin is None:begin=e['time_us']
            elif not e['xoff'] and begin is not None:pauses.append((begin,e['time_us']));begin=None
    assert begin is None
    st=pd.DataFrame(states).drop(columns='event');rt=pd.DataFrame(rates).drop(columns='event').sort_values('start_us')
    for k in ('source_wire','arrival_wire','egress_wire','consume_memory'):rt[k+'_gbps']=rt[k+'_bytes']*.008
    prefix='XON_' if annotate_xon else 'TRANSITION_'
    st.to_csv(d/(prefix+'STATE_025US.csv'),index=False)
    rt.to_csv(d/(prefix+'RATE_1US.csv'),index=False)
    if annotate_xon:pd.DataFrame(pg_events).to_csv(d/'XON_PG_EVENTS.csv',index=False)
    pd.DataFrame(pauses,columns=['start_us','end_us']).to_csv(d/'NIC_PAUSE_INTERVALS.csv',index=False)
    return st,rt,pauses,pg_events

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--xon',action='store_true')
    parser.add_argument('--end-us',type=float,default=529)
    args=parser.parse_args();end=args.end_us
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    data=[(name,d,*load(d,end,args.xon)) for name,d in CASES]
    ymax=max(1300,max(max(s[s.time_us.between(100,end)].egress_bytes.max(),s[s.time_us.between(100,end)].xoff_bytes.max())/1024*1.08 for _,_,s,_,_,_ in data))
    for name,d,st,rt,pauses,pg_events in data:
        fig,axs=plt.subplots(3,1,figsize=(11,8.5),sharex=True,constrained_layout=True)
        for k,label in [('arrival_wire','A：到达目的ToR'),('egress_wire','B：ToR→NIC'),('consume_memory','C：Host实际消费')]:
            axs[0].plot(rt.end_us,rt[k+'_gbps'].rolling(5).mean(),label=label,lw=1.2)
        axs[0].plot(rt.end_us,rt['source_wire_gbps'].rolling(5).mean(),
                    label='源NIC实际总发送（10QP）',color='purple',ls='--',lw=1.4)
        axs[0].set_ylabel('速率 Gbps');axs[0].set_ylim(0,450)
        axs[0].set_title('① 速率变化（5μs滑动平均）',loc='left',fontsize=11)
        axs[1].plot(st.time_us,st.egress_bytes/1024,label='目的ToR TX')
        axs[1].plot(st.time_us,st.rx_bytes/1024,label='目的NIC RX',color='green')
        axs[1].set_ylabel('缓存占用 KiB');axs[1].set_ylim(-20,ymax)
        axs[1].set_title('② 缓存变化',loc='left',fontsize=11)
        axs[2].plot(st.time_us,st.pg_bytes/1024,label='目的ToR Ingress PG')
        axs[2].plot(st.time_us,st.xoff_bytes/1024,label='动态XOFF',color='red')
        if args.xon:
            axs[2].plot(st.time_us,st.xon_bytes/1024,label='动态XON',color='green',ls='--')
            for index,e in enumerate(pg_events):
                off=e['event']=='switch_mmu_xoff';color='red' if off else 'green'
                t=e['time_us'];q=e['occupancy']/1024
                axs[2].scatter([t],[q],color=color,marker='v' if off else '^',s=30,zorder=5)
                # Dense corrected PFC cycles: retain every marker/line, but
                # label only the first pair rather than overlap all timestamps.
                if len(pg_events)<=14 or index<2:
                    axs[2].annotate(('XOFF' if off else 'XON')+f' {t:.2f}',(t,q),xytext=(0,12 if not off else -26),textcoords='offset points',ha='center',fontsize=7,color=color)
                for ax in axs:ax.axvline(t,color=color,ls=':',lw=.7,alpha=.6)
        axs[2].set_ylabel('PG / XOFF KiB');axs[2].set_ylim(-20,ymax)
        axs[2].set_title('③ Ingress PG与PFC门限',loc='left',fontsize=11)
        axs[2].set_xlabel('仿真时间 μs')
        for ax in axs:
            ax.axvline(129,color='black',ls=':',label='NIC消费400→200G')
            for a,b in pauses:
                if a<end and b>100:ax.axvspan(a,b,color='orange',alpha=.12)
            ax.set_xlim(100,end);ax.grid(alpha=.2);ax.legend(fontsize=8,ncol=2,loc='upper right')
        fig.suptitle(name+' · 10QP同时启动，共享400G链路\nOS1 / 64NIC / α=1/16；无Trimming；橙色阴影=实际末跳PFC暂停',fontsize=13)
        target=d/('THREE_METRICS_XON.png' if args.xon else 'THREE_METRICS.png')
        fig.savefig(target,dpi=160);plt.close(fig);print(target,flush=True)

if __name__=='__main__':main()
