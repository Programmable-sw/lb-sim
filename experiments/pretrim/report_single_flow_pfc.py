"""Export measured single-flow dynamics, not an illustrative fluid model."""
import json, math
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from run_single_flow_pfc import OUT, events, sha, save, BASE

plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False,'font.size':10,'svg.fonttype':'none'})

def main():
    check=json.loads((OUT/'main/CHECK.json').read_text())
    assert json.loads((OUT/'EQUIVALENCE.json').read_text())['exact_flow_summary_budget_and_paths']
    states=[];rates=[];evs=[];pgs=[];initial=None;pause_summary=None;sender=[];first={};ecns=[]
    for e in events(OUT/'main'):
        typ=e['event']
        if typ=='sf_state':states.append(e)
        elif typ=='sf_rate_bin':rates.append(e)
        elif typ=='light_mmu_ingress_summary':pgs.append(e)
        elif typ=='artifact_qp_initial_config':initial=e
        elif typ=='pause_summary':pause_summary=e
        elif typ=='ecn_port_summary':ecns.append(e)
        elif typ in ('artifact_ack_feedback','artifact_cwnd_block'):
            sender.append(e)
            if e['time_us']>=500 and (typ=='artifact_cwnd_block' or e.get('ce')):
                first.setdefault(typ,e)
        elif typ in ('host_consume_rate','nic_pfc_xoff','nic_pfc_xon','NIC_PFC_RX','leaf_data_pause','leaf_data_resume','leaf_pfc_expire','switch_mmu_xoff','switch_mmu_xon','PFC_TX','PFC_RX','flow_complete'):evs.append(e)
    s=pd.DataFrame(states).drop(columns='event');r=pd.DataFrame(rates).drop(columns='event').set_index('start_us')
    final=check['checks']['flow_complete']['time_us']
    last=int(math.ceil(final+25));r=r.reindex(range(last),fill_value=0);r.index.name='start_us';r['end_us']=r.index+1
    for k in ('source_wire','source_payload','arrival_wire','arrival_payload','egress_wire','egress_payload','consume_memory','consume_payload'):
        r[k+'_gbps']=r[k+'_bytes']*.008
    s['margin_bytes']=s.xoff_bytes-s.pg_bytes
    s['available_window_bytes']=np.maximum(0,s.cwnd_bytes-s.outstanding_accounted_bytes)
    s.to_csv(OUT/'STATE_025US.csv',index=False)
    r.to_csv(OUT/'RATE_1US.csv')
    pd.DataFrame(evs).to_csv(OUT/'EVENTS.csv',index=False)
    pd.DataFrame(sender).to_csv(OUT/'SENDER_FEEDBACK_EVENTS.csv',index=False)
    pd.DataFrame(ecns).to_csv(OUT/'ECN_PORT_SUMMARY.csv',index=False)
    pd.DataFrame(pgs).to_csv(OUT/'PG_EXACT_SUMMARIES.csv',index=False)
    # Exact whole-run payload integration; service rates use fractional byte
    # allocation over the serialization interval, arrivals/consume are events.
    total=128*1048576
    for k in ('source_payload','arrival_payload','egress_payload','consume_payload'):
        assert abs(r[k+'_bytes'].sum()-total)<.1,k
    assert s.pg.nunique()==1 and s.pg.iloc[0]==8
    assert np.all(s.xoff_bytes==(8192+s.shared_free_bytes//16))
    # With one data egress, PG and egress bytes must be exactly identical.
    assert np.all(s.pg_bytes==s.egress_bytes)
    assert np.allclose(s.shared_used_bytes+s.shared_free_bytes,18048*1024)
    # Find real PAUSE intervals, not the host-consumption downgrade interval.
    intervals=[];begin=None
    for e in evs:
        if e['event']=='NIC_PFC_RX' and e.get('port')=='leaf7-nic56' and e['xoff']:
            if begin is None:begin=e['time_us']
        elif e['event']=='NIC_PFC_RX' and e.get('port')=='leaf7-nic56' and not e['xoff'] and begin is not None:
            intervals.append((begin,e['time_us']));begin=None
    assert begin is None,'unfinished data-port PAUSE'
    assert abs(sum(y-x for x,y in intervals)-pause_summary['nic_last_hop_pause_link_us'])<1e-5
    pd.DataFrame(intervals,columns=['pause_start_us','pause_end_us']).to_csv(OUT/'LEAF_NIC_PAUSE_INTERVALS.csv',index=False)
    timeline=[dict(event='NIC消费降为200G',time_us=500)]
    for typ,label in [('nic_pfc_xoff','NIC首次XOFF'),('nic_pfc_xon','NIC首次XON')]:
        ee=next((e for e in evs if e['event']==typ and e.get('nic')==56),None)
        if ee:timeline.append(dict(event=label,time_us=ee['time_us']))
    if intervals:
        timeline.extend([dict(event='Leaf实际暂停出口',time_us=intervals[0][0]),dict(event='Leaf实际恢复出口',time_us=intervals[0][1])])
    for k,label in [('artifact_cwnd_block','首次记录窗口阻止新发'),('artifact_ack_feedback','首次收到CE ACK')]:
        if k in first:timeline.append(dict(event=label,time_us=first[k]['time_us']))
    timeline=sorted(timeline,key=lambda e:e['time_us'])
    pd.DataFrame(timeline).to_csv(OUT/'FIRST_EPISODE.csv',index=False)
    first_pause=intervals[0][0] if intervals else None
    phase_windows=[('预热',100,450),('降级后最初50us',500,550),('降级后50–200us',550,700),('后期持续传输',max(1000,int(final)-1100),int(final)-100)]
    rows=[]
    for name,a,b in phase_windows:
        rr=r.loc[a:b-1];ss=s[(s.time_us>=a)&(s.time_us<b)]
        rows.append(dict(phase=name,start_us=a,end_us=b,source_wire_gbps=rr.source_wire_gbps.mean(),leaf_arrival_wire_gbps=rr.arrival_wire_gbps.mean(),leaf_egress_wire_gbps=rr.egress_wire_gbps.mean(),host_memory_gbps=rr.consume_memory_gbps.mean(),ce_ack_fraction=rr.ce_ack_count.sum()/max(1,rr.ack_count.sum()),cwnd_mean_KiB=ss.cwnd_bytes.mean()/1024,outstanding_mean_KiB=ss.outstanding_accounted_bytes.mean()/1024,egress_peak_sampled_KiB=ss.egress_bytes.max()/1024,pg_min_margin_sampled_KiB=ss.margin_bytes.min()/1024,pause_us=sum(max(0,min(b,y)-max(a,x)) for x,y in intervals)))
    phase=pd.DataFrame(rows);phase.to_csv(OUT/'PHASE_SUMMARY.csv',index=False)
    # Three figures, all with identical overview/transition/late-cycle windows.
    late_start=max(1000,int(final)-1100)
    ranges=[(0,final+20),(480,700),(late_start,late_start+120)]
    subtitles=['全过程（含最终业务结束）','消费降级与首次反压','后期持续发送，不含业务收尾']
    def frame(title):
        fig,axs=plt.subplots(3,1,figsize=(12,10.2),constrained_layout=True)
        fig.suptitle(title+'\n单QP 128MiB · 固定路径 · 400G链路 · 500μs起消费200G · B0 · α=1/16',fontsize=14)
        for ax,(lo,hi),st in zip(axs,ranges,subtitles):
            ax.set_xlim(lo,hi);ax.set_title(st,loc='left',fontsize=10);ax.set_xlabel('时间（μs）');ax.grid(alpha=.2)
            if lo<=500<=hi:ax.axvline(500,color='black',ls='--',lw=1,label='消费降为200G')
            for x,y in intervals:
                if y>=lo and x<=hi:ax.axvspan(x,y,color='#e4a11b',alpha=.13,lw=0)
        return fig,axs
    fig,axs=frame('① 实际速率：淡黄色区间为Leaf→NIC实际PAUSE')
    colors=['#1676af','#bd5e1b','#198567','#824d9a']
    keys=['source_wire_gbps','arrival_wire_gbps','egress_wire_gbps','consume_memory_gbps']
    labels=['源NIC发出（wire）','到达目标Leaf（wire）','Leaf→NIC发送（wire）','Host实际消费（memory）']
    for ix,(ax,(lo,hi)) in enumerate(zip(axs,ranges)):
        for k,c,label in zip(keys,colors,labels):
            series=r[k].rolling(20,min_periods=20).mean() if ix==0 else r[k]
            ax.plot(r.index+.5,series,color=c,label=label,lw=1.3,alpha=.9)
        ax.axhline(400,color='#777',ls=':',lw=.8);ax.axhline(200,color='#777',ls=':',lw=.8)
        ax.set_ylabel('Gbps');ax.set_ylim(-10,430);ax.legend(loc='upper right',ncol=2,fontsize=8)
    axs[0].text(.01,.04,'全程：后向20μs均值；局部：1μs分箱（消费/到达为包完成计数）',transform=axs[0].transAxes,fontsize=9)
    for ext in ('png','svg'):fig.savefig(OUT/('01_RATES.'+ext),dpi=170)
    plt.close(fig)
    fig,axs=frame('② 实际Buffer占用：NIC RX与交换机缓存分开计账')
    for ax in axs:
        for k,c,label in [('rx_bytes','#824d9a','NIC RX'),('egress_bytes','#bd5e1b','Leaf目标egress'),('shared_used_bytes','#198567','Leaf Shared使用量')]:
            ax.plot(s.time_us,s[k]/1024,label=label,color=c,lw=1.3)
        ax.axhline(384,color='#b13b3b',ls='--',label='NIC RX XOFF=384KiB',lw=1)
        ax.axhline(256,color='#707070',ls=':',label='NIC RX XON=256KiB',lw=1)
        ax.set_ylabel('KiB');ax.legend(loc='upper right',ncol=2,fontsize=8)
    for ext in ('png','svg'):fig.savefig(OUT/('02_BUFFERS.'+ext),dpi=170)
    plt.close(fig)
    fig,axs=frame('③ Leaf7 ingress 8 / PG3：占用与真实动态PFC水线')
    for ax in axs:
        ax.plot(s.time_us,s.pg_bytes/1024,color='#1676af',label='Ingress PG占用',lw=1.3)
        ax.plot(s.time_us,s.xoff_bytes/1024,color='#b13b3b',label='XOFF = 8KiB + Shared free/16',lw=1.5)
        ax.plot(s.time_us,s.xon_bytes/1024,color='#777',ls='--',label='XON = max(8KiB, XOFF−32KiB)',lw=1)
        ax.set_ylim(0,1200);ax.set_ylabel('KiB');ax.legend(loc='center right',fontsize=8)
    for ext in ('png','svg'):fig.savefig(OUT/('03_INGRESS_XOFF.'+ext),dpi=170)
    plt.close(fig)
    # Supplementary window plot supports interpretation without conflating rate/cwnd.
    fig,ax=plt.subplots(figsize=(12,3.8),constrained_layout=True)
    ax.plot(s.time_us,s.cwnd_bytes/1024,label='cwnd');ax.plot(s.time_us,s.outstanding_accounted_bytes/1024,label='outstanding (wire)',alpha=.75)
    ax.axvline(500,color='black',ls='--');ax.set(xlabel='时间（μs）',ylabel='KiB',title='辅助证据：ACK驱动窗口与在途量');ax.legend();ax.grid(alpha=.2)
    fig.savefig(OUT/'04_WINDOW_SUPPORT.png',dpi=160);plt.close(fig)
    exact_pg=next(x for x in pgs if x['switch']=='leaf7' and x['ingress']==8)
    metrics=dict(final_ack_us=final,first_leaf_nic_pause_us=first_pause,nic_pause_intervals=len(intervals),leaf_nic_pause_total_us=sum(y-x for x,y in intervals),exact_pg=exact_pg,phase_summary=rows,summary=check['checks']['summary'],config=check['checks']['resolved_config'])
    assert 'pretrim::NETWORK_BDP_BYTES*3/2' in (OUT/'source_snapshot/artifact_events.inc').read_text()
    profile=dict(initial_cwnd_bytes=initial['initial_cwnd_bytes'],max_window_bytes=check['checks']['resolved_config']['initial_network_bdp_bytes']*3//2,max_window_basis='frozen artifact_init source, not legacy hard-coded summary fields')
    metrics['window_profile']=profile
    metrics['first_episode']=timeline
    metrics['last_host_consume_bin_us']=int(r.index[r.consume_payload_bytes>0].max())
    assert metrics['last_host_consume_bin_us']<10000
    # With no other Shared occupants, I = reserve + (B-I+reserve)/16.
    metrics['single_pg_xoff_boundary_bytes']=8192+(18048*1024)/17
    save(OUT/'ANALYSIS.json',metrics)
    report=['# 单条长流：NIC消费400→200G与出队ECN/PFC时序','',
      '真实离散事件仿真，不是手绘示意或流体模型。只有NIC0→NIC56一条128MiB QP，固定经过Leaf0→Spine0→Leaf7，目标Ingress=8、PG=3。其他端口没有业务。',
      '20μs开始，500μs消费降为200G，整个业务余程均保持200G。配置study-end=10ms，原调度器仍执行了20.5ms的空闲消费恢复事件；最终ACK在约5ms，数据在该恢复事件之前已排空。图仅覆盖实际传输和排空，未用恢复400G帮助完成。',
      '保持当前初始BDP窗口、1.5BDP最大窗口、原生ACK/CE算术；没有为了绘制加速阶段而缩小初始窗口。400G为物理上限，不是强制的实际速率。',
      '独立构建只将Ingress α从1/8替换为1/16并增加被动观测，生产源码及默认二进制未改动。沿用当前UET ECN配置，实际数值见ANALYSIS.json。',
      '', '## 校验', '',
      '128MiB唯一交付、物理资源守恒、最终排空通过；观测开启/关闭的完成事件、summary、budget和实际路径统计完全相同。源端、Leaf到达、Leaf发送、Host消费的Payload字节积分均等于128MiB。',
      '注意旧summary中的cc名称/initial_window_packets为遗留固定字符串，不作为本次CC参数证据；实际QP配置为dctcp_variant，初始窗口以artifact_qp_initial_config和状态采样为准。summary.fabric_pause_total_us包含NIC最后一跳暂停；真正Fabric指标采用pause_summary.fabric_pause_link_us。',
      f"最终ACK：{final:.6f}μs；NIC→Leaf实际PAUSE区间：{len(intervals)}；Fabric XOFF：{check['checks']['summary']['fabric_pfc_events']}。",
      f"目标PG精确峰值：{exact_pg['peak_bytes']/1024:.3f}KiB；逐MMU检查的精确最小margin：{exact_pg['min_margin_bytes']/1024:.3f}KiB。",
      '', '## 首次事件链与稳定性判断', '',pd.DataFrame(timeline).to_markdown(index=False),
      '本次实际记录中，窗口阻塞先于首次CE ACK；不是提前假定此顺序。此后每个ACK同时释放未确认量并按CE更新cwnd，窗口/ACK-clock与ECN共同作用。后期平均吞吐接近200G，但瞬时发送仍存在突发和停止；149次NIC暂停说明并未收敛为无PFC的平滑恒速。',
      '原生初始窗口为1BDP，因此启动后很快达到线速，没有持续几百微秒的低速爬升。为保持原生配置，未人为制造该爬升过程。',
      '', '## 单流窗口与首次Fabric XOFF的可达性', '',
      f"实际初始窗口{profile['initial_cwnd_bytes']}B，最大窗口{profile['max_window_bytes']}B（{profile['max_window_bytes']/1024:.3f}KiB）。没有修改这些参数。",
      '本例只有一个活动data PG；其前8KiB计入Reserve，其余使用Shared。令PG占用I，Shared容量B=18048KiB，则F=B−max(0,I−8KiB)，首次XOFF边界满足I=8KiB+F/16。',
      f"解得I=8KiB+B/17={metrics['single_pg_xoff_boundary_bytes']/1024:.3f}KiB，大于原生最大窗口。无重传/重复包时，尚在Leaf排队的数据不可能已被ACK，因此单流可驻留数据受最大窗口约束；本例不应期待仅靠延长消费受限时间触发Fabric XOFF。该判断不适用于多个QP、其他PG消耗Shared或不同窗口配置。",
      '', '## 分阶段实测', '',phase.round(4).to_markdown(index=False),
      '', '## 图与数据口径', '',
      '- 01_RATES.png：wire发送/到达速率和host memory消费速率。全程用后向20μs均值；局部1μs分箱。源端/出口按真实序列化区间分配字节，入Leaf及host消费按实际包完成事件计数。Payload速率也保存在CSV，不能把wire 400G等同Payload goodput 400G。',
      '- 02_BUFFERS.png：NIC RX、目标egress和Shared used；egress使用部分Reserve，因此egress与Shared不是可以相加的独立占用。NIC RX是另一个物理资源。',
      '- 03_INGRESS_XOFF.png：真实PG计数与每个采样时刻的动态XOFF/XON。只有一条路径，PG与目标egress占用逐采样相等；没有用egress总量假装多Ingress汇总。',
      '- STATE_025US.csv：0.25μs状态采样、cwnd与未确认量；图上的峰值是采样值，精确PG峰值另存PG_EXACT_SUMMARIES.csv。RATE_1US.csv：完整1μs速率与CE ACK计数；EVENTS.csv：实际PFC/消费事件。',
      '- 04_WINDOW_SUPPORT.png：辅助窗口图。未确认量贴近cwnd表示窗口压力；不把它直接等同于精确互斥阻塞时间。',
      '', '## 复现', '',
      '`python3 experiments/pretrim/run_single_flow_pfc.py`',
      '`python3 experiments/pretrim/report_single_flow_pfc.py`（绘图依赖numpy、matplotlib、pandas==2.0.3、tabulate；本次使用独立/tmp/csg-single-flow-plot-20261119环境，不修改系统Python）',
      '各运行的TASK.json、REPRODUCE.txt、trace.jsonl.gz和RESOURCE.txt分别保存。BUILD.json与SOURCE_DIFF.patch记录独立构建来源。',
    ]
    (OUT/'REPORT.md').write_text('\n'.join(report)+'\n')
    save(OUT/'OUTPUT_MANIFEST.json',{p.name:sha(p) for p in OUT.iterdir() if p.is_file() and p.name!='OUTPUT_MANIFEST.json'})
    print(json.dumps(metrics,indent=2,ensure_ascii=False))

if __name__=='__main__':main()
