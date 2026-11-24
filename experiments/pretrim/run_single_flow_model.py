"""Measure the single-flow, no-background ToR backlog; frozen event simulator."""
import csv
import gzip
import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
REF=BASE/'results/single-flow-dequeue-alpha16-20261119'
OUT=BASE/'results/single-flow-os1-model-20261122'

def read(p):return json.loads(p.read_text())
def save(p,x):p.write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def events(d):
    for line in gzip.open(d/'trace.jsonl.gz','rt'):yield json.loads(line)

def run(name,mib,fault_us=None,observer=True):
    d=OUT/name;d.mkdir(exist_ok=True)
    if (d/'CHECK.json').exists():return read(d/'CHECK.json')
    assert not (d/'TASK.json').exists(), 'Partial run retained: '+str(d)
    with (d/'TRAFFIC.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['flow','role','communication_group','src','dst','spine','payload_bytes','start_us','qp_wire_pacing_gbps'])
        w.writerow(['single-long','background','single',0,56,0,mib*1048576,0,400])
    argv=read(REF/'main/TASK.json')['argv'][:]
    argv[0]=str(OUT/'htsim_pretrim')
    for flag,value in {'--traffic-csv':str(d/'TRAFFIC.csv'),'--group':name,
        '--fault-start-us':fault_us if fault_us is not None else 500,
        '--rx-mode':'pause' if fault_us is not None else 'normal'}.items():
        argv[argv.index(flag)+1]=str(value)
    save(d/'TASK.json',dict(argv=argv,binary_sha256=sha(argv[0]),traffic_sha256=sha(d/'TRAFFIC.csv'),observer=observer))
    (d/'REPRODUCE.txt').write_text(('SINGLE_FLOW_OBSERVER_OFF=1 ' if not observer else '')+shlex.join(argv)+'\n')
    env=os.environ.copy()
    if not observer:env['SINGLE_FLOW_OBSERVER_OFF']='1'
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,
                           cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=err,text=True)
        for line in p.stdout:out.write(line)
        code=p.wait()
    save(d/'PROCESS_STATUS.json',dict(exit_code=code));assert code==0
    es={};paths=[];rates=[]
    for e in events(d):
        if e['event'] in ('summary','budget_status','flow_complete','resolved_config','pause_summary','window_cc_profile'):es[e['event']]=e
        if e['event']=='light_qp_link_summary':paths.append(e)
        if e['event']=='sf_rate_bin':rates.append(e)
    s,b=es['summary'],es['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid']
    assert s['offered_bytes']==s['delivered_unique_bytes']==mib*1048576
    for k in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final',
              'outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations','trimmed_packets'):
        assert s[k]==0,(k,s[k])
    assert es['resolved_config']['dynamic_xoff_formula']=='8192+shared_free/16'
    assert es['resolved_config']['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
    assert es['resolved_config']['nic_count']==64
    assert {p['link'] for p in paths}=={'nic0-leaf0','leaf0-spine0','spine0-leaf7','leaf7-nic56'}
    assert es['flow_complete']['time_us']<10000
    if rates:
        for k in ('source_payload_bytes','arrival_payload_bytes','egress_payload_bytes','consume_payload_bytes'):
            assert abs(sum(e[k] for e in rates)-mib*1048576)<.1
    result=dict(checks=es,paths=paths)
    save(d/'CHECK.json',result)
    print('DONE',name,es['flow_complete']['time_us'],flush=True)
    return result

def analyze(x,t_fault):
    d=OUT/'main';s=[];r=[];pg=[];feedback=[];timeline=[];initial=None;peak_admission=None
    for e in events(d):
        k=e['event']
        if k=='sf_state':s.append(e)
        elif k=='sf_rate_bin':r.append(e)
        elif k=='light_mmu_ingress_summary':pg.append(e)
        elif k=='artifact_qp_initial_config':initial=e
        elif k=='switch_admission' and e.get('stage')=='destLeaf':
            if peak_admission is None or e['queue_bytes']+e['memory_bytes']>peak_admission['queue_bytes']+peak_admission['memory_bytes']:
                peak_admission=e
        elif k in ('artifact_ack_feedback','artifact_cwnd_block'):feedback.append(e)
        elif k in ('host_consume_rate','nic_pfc_xoff','nic_pfc_xon','NIC_PFC_RX','leaf_pfc_expire',
                   'switch_mmu_xoff','switch_mmu_xon','flow_complete'):timeline.append(e)
    st=pd.DataFrame(s).drop(columns='event');rt=pd.DataFrame(r).drop(columns='event').sort_values('start_us')
    for key in ('source_wire','arrival_wire','egress_wire','consume_memory','source_payload'):
        rt[key+'_gbps']=rt[key+'_bytes']*.008
    st['margin_bytes']=st.xoff_bytes-st.pg_bytes
    assert (st.pg_bytes==st.egress_bytes).all()
    assert (st.xoff_bytes==8192+st.shared_free_bytes//16).all()
    B=int((st.shared_free_bytes+st.shared_used_bytes).iloc[0]);assert ((st.shared_free_bytes+st.shared_used_bytes)==B).all()
    # Reserve is packet-owned and released with that packet; remaining Shared
    # packets are not migrated into newly freed Reserve slots.
    st['resident_reserve_bytes']=st.pg_bytes-st.shared_used_bytes
    assert st.resident_reserve_bytes.between(0,8192).all()
    st.to_csv(OUT/'STATE_025US.csv',index=False);rt.to_csv(OUT/'RATE_1US.csv',index=False)
    pd.DataFrame(feedback).to_csv(OUT/'SENDER_FEEDBACK.csv',index=False)
    pd.DataFrame(timeline).to_csv(OUT/'EVENTS.csv',index=False)
    pd.DataFrame(pg).to_csv(OUT/'PG_EXACT_SUMMARIES.csv',index=False)
    intervals=[];begin=None
    for e in timeline:
        if e['event']=='NIC_PFC_RX' and e['port']=='leaf7-nic56':
            if e['xoff'] and begin is None:begin=e['time_us']
            elif not e['xoff'] and begin is not None:intervals.append((begin,e['time_us']));begin=None
    assert begin is None
    pd.DataFrame(intervals,columns=['start_us','end_us']).to_csv(OUT/'NIC_PAUSE_INTERVALS.csv',index=False)
    check=read(d/'CHECK.json');final=check['checks']['flow_complete']['time_us']
    assert abs(sum(b-a for a,b in intervals)-check['checks']['pause_summary']['nic_last_hop_pause_link_us'])<1e-4
    # Stable-average criterion is reported, not a claim of constant instantaneous rate.
    rr=rt.set_index('start_us').reindex(range(int(math.ceil(final))),fill_value=0)
    avg=rr.source_wire_gbps.rolling(100).mean()
    stable=None
    for end in range(t_fault+100,int(final)-500):
        tail=avg.loc[end:end+499]
        if len(tail)==500 and tail.between(190,210).all():stable=end;break
    phases=[]
    for label,a,b in [('before_fault',max(0,t_fault-50),t_fault),('first_50us',t_fault,t_fault+50),
                      ('next_150us',t_fault+50,t_fault+200),('late_active',int(final)-1100,int(final)-100)]:
        rates=rr.loc[a:b-1];states=st[(st.time_us>=a)&(st.time_us<b)]
        phases.append(dict(phase=label,start_us=a,end_us=b,source_wire_gbps=float(rates.source_wire_gbps.mean()),
            arrival_wire_gbps=float(rates.arrival_wire_gbps.mean()),egress_wire_gbps=float(rates.egress_wire_gbps.mean()),
            consume_memory_gbps=float(rates.consume_memory_gbps.mean()),cwnd_mean_bytes=float(states.cwnd_bytes.mean()),
            egress_peak_sampled_bytes=int(states.egress_bytes.max()),
            pause_us=sum(max(0,min(b,y)-max(a,z)) for z,y in intervals)))
    pd.DataFrame(phases).to_csv(OUT/'PHASES.csv',index=False)
    exact=next(e for e in pg if e['switch']=='leaf7' and e['ingress']==8)
    assert peak_admission['queue_bytes']+peak_admission['memory_bytes']==exact['peak_bytes']
    pd.DataFrame([peak_admission]).to_csv(OUT/'EXACT_PEAK_EVENT.csv',index=False)
    idx=st.egress_bytes.idxmax();peak=st.loc[idx].to_dict()
    after=st[st.time_us>=t_fault]
    first_block=next((e for e in feedback if e['event']=='artifact_cwnd_block' and e['time_us']>=t_fault),None)
    first_ce=next((e for e in feedback if e['event']=='artifact_ack_feedback' and e['time_us']>=t_fault and e['ce']),None)
    cw=st[st.time_us<t_fault].iloc[-1]
    result=dict(x_us=x,n_us=t_fault-x,fault_us=t_fault,criterion='first 20us mean wire rate >=399.6Gbps; x is end of that window',
        stable_mean_criterion='100us rolling mean within190..210Gbps for500us before tail',stable_mean_end_us=stable,
        buffer_shared_capacity_bytes=B,reserve_bytes=8192,alpha=1/16,
        no_background_pfc_boundary_min_bytes=(16*8192+B)/17,
        no_background_pfc_boundary_max_bytes=(17*8192+B)/17,exact_pg=exact,peak_sampled_state=peak,
        exact_peak_admission=peak_admission,
        cwnd_before_fault_bytes=int(cw.cwnd_bytes),outstanding_before_fault_bytes=int(cw.outstanding_accounted_bytes),
        initial_cwnd_bytes=initial['initial_cwnd_bytes'],first_window_block=first_block,first_ce_ack=first_ce,
        first_pause=intervals[0] if intervals else None,nic_pause_episodes=len(intervals),phases=phases,
        summary=check['checks']['summary'],pause_summary=check['checks']['pause_summary'],last_ack_us=final)
    save(OUT/'MODEL_RESULT.json',result)
    plot_transition()
    print(json.dumps({k:result[k] for k in ('x_us','n_us','fault_us','stable_mean_end_us','exact_pg','first_pause','cwnd_before_fault_bytes')},ensure_ascii=False),flush=True)

def plot_transition():
    """Replot only the measured downgrade transient; never run the simulator."""
    result=read(OUT/'MODEL_RESULT.json')
    t_fault=result['fault_us']
    lo,hi=t_fault-29,t_fault+400
    rt=pd.read_csv(OUT/'RATE_1US.csv')
    st=pd.read_csv(OUT/'STATE_025US.csv')
    intervals=pd.read_csv(OUT/'NIC_PAUSE_INTERVALS.csv').iloc[:,:2].values.tolist()
    rt[(rt.start_us>=lo)&(rt.end_us<=hi)].to_csv(OUT/'TRANSITION_RATE_1US.csv',index=False)
    st[(st.time_us>=lo)&(st.time_us<=hi)].to_csv(OUT/'TRANSITION_STATE_025US.csv',index=False)
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    for name,title,series in [
        ('01_RATES','速率变化（wire口径；消费按memory计账）',[(rt.start_us,rt.source_wire_gbps.rolling(20).mean(),'源端发送'),(rt.start_us,rt.arrival_wire_gbps.rolling(20).mean(),'到达目的ToR'),(rt.start_us,rt.egress_wire_gbps.rolling(20).mean(),'目的ToR→NIC'),(rt.start_us,rt.consume_memory_gbps.rolling(20).mean(),'Host消费')]),
        ('02_BUFFERS','缓存占用（Ingress与Egress是同一份数据，不相加）',[(st.time_us,st.egress_bytes/1024,'ToR出口TX占用'),(st.time_us,st.rx_bytes/1024,'NIC RX占用'),(st.time_us,st.shared_used_bytes/1024,'ToR Shared使用量')]),
        ('03_INGRESS','Ingress PG与动态XOFF',[(st.time_us,st.pg_bytes/1024,'Ingress PG'),(st.time_us,st.xoff_bytes/1024,'XOFF'),(st.time_us,st.xon_bytes/1024,'XON')])]:
        fig,ax=plt.subplots(figsize=(12,4.5),constrained_layout=True)
        for ax in [ax]:
            for xx,yy,label in series:ax.plot(xx,yy,label=label,lw=1)
            ax.axvline(t_fault,color='black',linestyle='--',label='消费降为200G')
            for a,b in intervals:
                if b>=lo and a<=hi:ax.axvspan(a,b,color='orange',alpha=.1)
            ax.set_xlim(lo,hi);ax.set_xlabel('仿真时间(μs)；129μs发生消费降速');ax.set_ylabel('Gbps' if name=='01_RATES' else 'KiB');ax.grid(alpha=.2);ax.legend(fontsize=8,ncol=2)
        fig.suptitle(title+'\n仅显示降速过渡段；阴影=实际NIC PFC暂停'+('；速率为20μs滑动平均' if name=='01_RATES' else ''))
        fig.savefig(OUT/(name+'.png'),dpi=150);plt.close(fig)

def main():
    OUT.mkdir(exist_ok=True)
    build=read(REF/'BUILD.json')
    assert sha(REF/'htsim_pretrim')==build['binary_sha256']
    for name,h in build['production_source_sha256'].items():assert sha(BASE/'src'/name)==h,name
    shutil.copy2(REF/'htsim_pretrim',OUT/'htsim_pretrim');shutil.copy2(REF/'BUILD.json',OUT/'BUILD_REFERENCE.json')
    save(OUT/'SOURCE_REFERENCE.json',dict(source=str(REF/'source_snapshot'),source_diff=str(REF/'SOURCE_DIFF.patch'),production_sources_unchanged=True))
    save(OUT/'PROGRESS.json',dict(status='running',phase='warmup'))
    run('warmup',16)
    r=pd.DataFrame([e for e in events(OUT/'warmup') if e['event']=='sf_rate_bin']).set_index('start_us')
    avg=(r.source_wire_bytes*.008).rolling(20).mean()
    x=int(avg[avg>=399.6].index[0])+1
    fault=x+100
    save(OUT/'FROZEN_TIMING.json',dict(x_us=x,n_us=100,fault_us=fault,start_us=0,flow_mib=128,seed=41))
    save(OUT/'PROGRESS.json',dict(status='running',phase='main',x_us=x,fault_us=fault))
    a=run('main',128,fault);b=run('observer-off',128,fault,False)
    for k in ('flow_complete','summary','budget_status','pause_summary'):
        assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in b['checks'][k].items() if x!='group'},k
    assert a['paths']==b['paths']
    save(OUT/'EQUIVALENCE.json',dict(exact_flow_summary_budget_pause_paths=True))
    analyze(x,fault)
    save(OUT/'PROGRESS.json',dict(status='complete',phase='analyzed'))

if __name__=='__main__':
    if sys.argv[1:]==['--plot-only']:plot_transition()
    else:main()
