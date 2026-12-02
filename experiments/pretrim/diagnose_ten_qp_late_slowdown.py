"""Two frozen-binary diagnostics: normal RX and slowdown after window growth."""
import concurrent.futures
import gzip
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
import pandas as pd
import run_single_flow_model as m

REF=m.BASE/'results/headroom-xon-fix-20261124/dctcp/main'
OUT=m.BASE/'results/ten-qp-late-slowdown-20261126'
TOTAL=10*128*1048576

def run(name,normal):
    d=OUT/name
    d.mkdir(parents=True,exist_ok=True)
    if (d/'CHECK.json').exists():return
    assert not (d/'TASK.json').exists(),'Retain partial run'
    task=m.read(REF/'TASK.json');argv=task['argv'][:]
    assert m.sha(argv[0])==task['binary_sha256']
    shutil.copy2(REF/'TRAFFIC.csv',d/'TRAFFIC.csv')
    changes={'--traffic-csv':str(d/'TRAFFIC.csv'),'--fault-start-us':'10000',
             '--rx-mode':'normal' if normal else 'pause'}
    for flag,value in changes.items():argv[argv.index(flag)+1]=value
    m.save(d/'TASK.json',dict(argv=argv,binary_sha256=task['binary_sha256'],changes=changes,reference=str(REF)))
    (d/'REPRODUCE.txt').write_text(shlex.join(argv)+'\n')
    env=os.environ.copy();env.pop('SINGLE_FLOW_OBSERVER_OFF',None)
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,
                           stdout=subprocess.PIPE,stderr=err,text=True,env=env,cwd=m.ROOT)
        for line in p.stdout:out.write(line)
        code=p.wait()
    m.save(d/'PROCESS_STATUS.json',dict(exit_code=code));assert code==0
    checks={};flows=[];states=[];rates=[];events=[]
    for e in m.events(d):
        k=e['event']
        if k in ('summary','budget_status','pause_summary','resolved_config'):checks[k]=e
        elif k=='flow_complete':flows.append(e)
        elif k=='sf_state':states.append(e)
        elif k=='sf_rate_bin':rates.append(e)
        elif k in ('switch_mmu_xoff','switch_mmu_xon','NIC_PFC_RX','host_consume_rate'):events.append(e)
    s=checks['summary'];b=checks['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid']
    assert len(flows)==10 and s['offered_bytes']==s['delivered_unique_bytes']==TOTAL
    for key in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final',
                'outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final',
                'mmu_budget_violations','trimmed_packets'):
        assert s[key]==0,(key,s[key])
    st=pd.DataFrame(states).drop(columns='event');rt=pd.DataFrame(rates).drop(columns='event')
    assert abs(rt.consume_payload_bytes.sum()-TOTAL)<1
    st.to_csv(d/'STATE_025US.csv',index=False);rt.to_csv(d/'RATE_1US.csv',index=False)
    pd.DataFrame(events).to_csv(d/'EVENTS.csv',index=False)
    m.save(d/'CHECK.json',dict(checks=checks,flows=flows))
    print('PASS',name,flush=True)

def report():
    rows=[]
    for name in ('normal','late200'):
        d=OUT/name;s=pd.read_csv(d/'STATE_025US.csv');r=pd.read_csv(d/'RATE_1US.csv')
        for a,b in [(0,100),(1000,2000),(5000,6000),(9000,10000),(10000,10200),(10200,10500),(11000,12000),(14000,15000)]:
            x=s[(s.time_us>=a)&(s.time_us<b)];y=r[(r.start_us>=a)&(r.start_us<b)]
            rows.append(dict(case=name,start_us=a,end_us=b,cwnd_mean_bytes=x.cwnd_bytes.mean(),
                cwnd_min_bytes=x.cwnd_bytes.min(),cwnd_max_bytes=x.cwnd_bytes.max(),
                outstanding_mean_bytes=x.outstanding_accounted_bytes.mean(),
                source_gbps=y.source_wire_bytes.sum()*.008/(b-a),host_gbps=y.consume_memory_bytes.sum()*.008/(b-a),
                ce_ack_count=y.ce_ack_count.sum(),ack_count=y.ack_count.sum(),pg_peak_bytes=x.pg_bytes.max(),
                pg_paused_fraction=x.pg_paused.mean(),nic_paused_fraction=x.egress_paused.mean()))
    pd.DataFrame(rows).to_csv(OUT/'WINDOWS.csv',index=False)
    # Ensure both runs have the same pre-fault trajectory.
    a=pd.read_csv(OUT/'normal/STATE_025US.csv');b=pd.read_csv(OUT/'late200/STATE_025US.csv')
    pd.testing.assert_frame_equal(a[a.time_us<10000],b[b.time_us<10000])
    m.save(OUT/'STATUS.json',dict(complete=True,pre_fault_exact=True))

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda x:run(*x),[('normal',True),('late200',False)]))
    report()
