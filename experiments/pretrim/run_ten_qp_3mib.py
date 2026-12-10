"""Frozen mprdma_cc comparison: ten 3MiB QPs, no trim versus ingress rho .25."""
import csv
import gzip
import math
import os
import shlex
import subprocess
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import run_single_flow_model as m

REF=m.BASE/'results/ten-qp-rho025-four-panels-20261124'
OUT=m.BASE/'results/ten-qp-3mib-20261126'
TOTAL=30*1048576

def run(name,trim,rho='0.25'):
    d=OUT/name;d.mkdir(parents=True,exist_ok=True)
    if (d/'CHECK.json').exists():return
    assert not (d/'TASK.json').exists(),'Partial run must be inspected'
    ref=m.read(REF/'trim-main/TASK.json');argv=ref['argv'][:]
    assert m.sha(argv[0])==ref['binary_sha256']
    with (REF/'trim-main/TRAFFIC.csv').open() as f:
        reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
    assert len(rows)==10
    for row in rows:row['payload_bytes']=3*1048576
    with (d/'TRAFFIC.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    argv[argv.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
    if not trim:
        i=argv.index('--trim-ingress-rho');del argv[i:i+2]
        argv[argv.index('--trim-threshold')+1]='off'
    else:
        argv[argv.index('--trim-ingress-rho')+1]=rho
    m.save(d/'TASK.json',dict(argv=argv,binary_sha256=ref['binary_sha256'],traffic_sha256=m.sha(d/'TRAFFIC.csv'),reference=str(REF/'trim-main')))
    (d/'REPRODUCE.txt').write_text(shlex.join(argv)+'\n')
    env=os.environ.copy();env.pop('SINGLE_FLOW_OBSERVER_OFF',None)
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,
                           stdout=subprocess.PIPE,stderr=err,text=True,env=env,cwd=m.ROOT)
        for line in p.stdout:out.write(line)
        code=p.wait()
    m.save(d/'PROCESS_STATUS.json',dict(exit_code=code));assert code==0
    checks={};flows=[];states=[];rates=[];events=[];trims=[];last_consume=0
    for e in m.events(d):
        k=e['event']
        if k in ('summary','budget_status','pause_summary','resolved_config'):checks[k]=e
        elif k=='flow_complete':flows.append(e)
        elif k=='sf_state':states.append(e)
        elif k=='ingress_margin_trim':
            assert e['paused'] and e['alpha_denominator']==16
            assert e['rho_ppm']==int(float(rho)*1000000)
            assert e['threshold_bytes']==max(0,e['min_margin'])*16*e['rho_ppm']//17000000
            assert e['queue_bytes']+e['packet_bytes']>e['threshold_bytes']
            trims.append(e)
        elif k=='sf_rate_bin':
            rates.append(e)
            if e['consume_payload_bytes']>0:last_consume=max(last_consume,e['end_us'])
        elif k in ('switch_mmu_xoff','switch_mmu_xon','NIC_PFC_RX','host_consume_rate'):events.append(e)
    s=checks['summary'];b=checks['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid'] and b['final_drained']
    assert len(flows)==10 and s['offered_bytes']==s['delivered_unique_bytes']==TOTAL
    for key in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final',
                'outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations'):
        assert s[key]==0,(key,s[key])
    assert (s['trimmed_packets']>0) if trim else s['trimmed_packets']==0
    assert len(trims)==s['trimmed_packets']
    st=pd.DataFrame(states).drop(columns='event');rt=pd.DataFrame(rates).drop(columns='event')
    assert abs(rt.consume_payload_bytes.sum()-TOTAL)<1
    assert checks['resolved_config']['dynamic_xoff_formula']=='8192+shared_free/16'
    assert checks['resolved_config']['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
    st.to_csv(d/'STATE_025US.csv',index=False);rt.to_csv(d/'RATE_1US.csv',index=False)
    pd.DataFrame(events).to_csv(d/'EVENTS.csv',index=False)
    pd.DataFrame(trims).to_csv(d/'TRIM_EVENTS.csv',index=False)
    m.save(d/'CHECK.json',dict(checks=checks,flows=flows,last_host_consume_bin_end_us=last_consume))
    print('PASS',name,max(f['fct_us'] for f in flows),flush=True)

def figures():
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    names=['b0','rho025']
    if (OUT/'rho05/CHECK.json').exists():names.append('rho05')
    cs={n:m.read(OUT/n/'CHECK.json') for n in names}
    end=math.ceil(max(c['last_host_consume_bin_end_us'] for c in cs.values())/100)*100+100
    results=[];qp=[]
    for name in names:
        d=OUT/name;c=cs[name];s=c['checks']['summary'];b=c['checks']['budget_status'];p=c['checks']['pause_summary']
        fcts=[f['fct_us'] for f in c['flows']];finish=max(fcts)
        results.append(dict(scheme=name,mean_fct_us=sum(fcts)/10,min_fct_us=min(fcts),max_fct_us=finish,
            all_qp_completion_us=finish,last_host_consume_bin_end_us=c['last_host_consume_bin_end_us'],
            fabric_pause_link_us=p['fabric_pause_link_us'],nic_pause_link_us=p['nic_last_hop_pause_link_us'],
            trim_packets=s['trimmed_packets'],repeat_trims=s['duplicate_trims'],retransmit_mib=s['retransmit_bytes']/1048576,
            rto=s['rto_events'],reliable=b['reliable_delivery'],drained=b['final_drained'],run_valid=b['run_valid']))
        qp.extend(dict(scheme=name,flow=f['flow'],fct_us=f['fct_us'],completion_us=f['time_us']) for f in c['flows'])
        st=pd.read_csv(d/'STATE_025US.csv');rt=pd.read_csv(d/'RATE_1US.csv')
        rt=rt.set_index('start_us').reindex(range(end),fill_value=0).rename_axis('start_us').reset_index()
        rt['end_us']=rt.start_us+1
        for key in ('source_wire','arrival_wire','consume_memory'):
            rt[key+'_gbps_5us']=(rt[key+'_bytes']*.008).rolling(5,min_periods=1).mean()
        rt.to_csv(d/'PLOT_RATE_1US.csv',index=False)
        es=pd.read_csv(d/'EVENTS.csv');fig,ax=plt.subplots(5,1,figsize=(14,13),sharex=True,constrained_layout=True)
        ax[0].plot(rt.end_us,rt.source_wire_gbps_5us,color='purple',label='源NIC总发送（含重传）')
        ax[0].plot(rt.end_us,rt.arrival_wire_gbps_5us,color='tab:blue',alpha=.7,label='到达目的Leaf')
        ax[0].set(title='① 实际发送与到达速率（5μs滑动平均）',ylabel='Gbps',ylim=(0,450))
        ax[1].plot(st.time_us,st.pg_bytes/1024,label='Ingress PG占用')
        ax[1].plot(st.time_us,st.xoff_bytes/1024,color='red',label='XOFF')
        ax[1].plot(st.time_us,st.xon_bytes/1024,color='green',ls='--',label='XON')
        pg_events=es[es.event.isin(['switch_mmu_xoff','switch_mmu_xon'])]
        if not pg_events.empty:pg_events=pg_events[pg_events['switch']=='leaf7']
        for _,e in pg_events.iterrows():
            off=e.event=='switch_mmu_xoff'
            ax[1].scatter(e.time_us,e.occupancy/1024,s=12,color='red' if off else 'green',marker='v' if off else '^')
        ax[1].set(title='② 目的Leaf ingress PG与动态门限',ylabel='KiB',ylim=(-20,1300))
        ax[2].plot(st.time_us,st.egress_bytes/1024,label='Leaf→NIC56数据队列')
        ax[2].set(title='③ 目的Leaf TX积压（橙色为末跳PFC暂停）',ylabel='KiB',ylim=(-20,1300))
        begin=None
        for _,e in es[(es.event=='NIC_PFC_RX') & (es.port=='leaf7-nic56')].iterrows():
            paused=str(e.xoff).lower()=='true'
            if paused and begin is None:begin=e.time_us
            elif not paused and begin is not None:
                ax[2].axvspan(begin,e.time_us,color='orange',alpha=.15);begin=None
        ax[3].plot(rt.end_us,rt.consume_memory_gbps_5us,color='green',label='Host实际消费（RX记账字节）')
        ax[3].plot([0,129,129,end],[400,400,200,200],color='black',ls='--',label='消费能力')
        ax[3].set(title='④ 目的NIC host消费',ylabel='Gbps',ylim=(0,450))
        ax[4].plot(st.time_us,st.cwnd_bytes/1048576,color='purple',label='未完成QP的cwnd之和')
        ax[4].plot(st.time_us,st.outstanding_accounted_bytes/1048576,color='orange',ls='--',label='未确认在途量之和')
        ax[4].set(title='⑤ 总窗口与在途量（QP完成后移出窗口总和）',ylabel='MiB',ylim=(0,4.5),xlabel='仿真时间 μs')
        for a in ax:
            a.axvline(129,color='black',ls=':',lw=1)
            a.axvline(finish,color='gray',ls='--',lw=1)
            a.set_xlim(0,end);a.grid(alpha=.2);a.legend(loc='upper right',ncol=2,fontsize=9)
        title='No Trim' if name=='b0' else 'Ingress-margin ρ='+('0.5' if name=='rho05' else '0.25')
        fig.suptitle(f'mprdma_cc / {title} — 10QP × 3MiB，同源共享400G\n129μs起NIC消费400→200G；平均FCT={sum(fcts)/10:.2f}μs，全部QP完成={finish:.2f}μs（灰虚线）',fontsize=14)
        fig.savefig(d/'FIVE_PANELS.png',dpi=160);plt.close(fig)
    pd.DataFrame(results).to_csv(OUT/'RESULTS.csv',index=False)
    pd.DataFrame(qp).sort_values(['flow','scheme']).to_csv(OUT/'PER_QP_FCT.csv',index=False)
    m.save(OUT/'STATUS.json',dict(complete=True,points=len(names),total_payload_bytes_per_point=TOTAL))

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    run('b0',False);run('rho025',True);figures()
