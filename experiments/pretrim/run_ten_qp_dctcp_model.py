"""Ten simultaneous QPs on the frozen single-flow path; passive aggregation."""
import csv
import difflib
import gzip
import json
import os
import shlex
import subprocess
from pathlib import Path
import run_single_flow_model as m

BASE=Path(__file__).resolve().parent
REF=BASE/'results/single-flow-dcqcn-model-20261122'
OLD=BASE/'results/single-flow-os1-model-20261122'
OUT=BASE/'results/ten-qp-dctcp-model-20261122'
TOTAL=10*128*1048576

def run(name,observer):
    d=OUT/name;d.mkdir(exist_ok=True)
    if (d/'CHECK.json').exists():return m.read(d/'CHECK.json')
    assert not (d/'TASK.json').exists(),'Retain partial run: '+str(d)
    with (d/'TRAFFIC.csv').open('w') as f:
        w=csv.writer(f)
        w.writerow(['flow','role','communication_group','src','dst','spine','payload_bytes','start_us','qp_wire_pacing_gbps'])
        for i in range(10):w.writerow(['long-%02d'%i,'background','ten-qp',0,56,0,128*1048576,0,400])
    argv=m.read(OLD/'main/TASK.json')['argv'];argv[0]=str(OUT/'htsim_pretrim')
    for flag,v in {'--traffic-csv':d/'TRAFFIC.csv','--group':name,'--study-end-us':100000,'--pause-us':200000}.items():argv[argv.index(flag)+1]=str(v)
    m.save(d/'TASK.json',dict(argv=argv,binary_sha256=m.sha(argv[0]),traffic_sha256=m.sha(d/'TRAFFIC.csv'),observer=observer))
    (d/'REPRODUCE.txt').write_text(('' if observer else 'SINGLE_FLOW_OBSERVER_OFF=1 ')+shlex.join(argv)+'\n')
    env=os.environ.copy()
    if not observer:env['SINGLE_FLOW_OBSERVER_OFF']='1'
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,cwd=m.ROOT,env=env,stdout=subprocess.PIPE,stderr=err,text=True)
        for line in p.stdout:out.write(line)
        code=p.wait()
    m.save(d/'PROCESS_STATUS.json',dict(exit_code=code));assert code==0
    es={};flows=[];paths=[];integrals={k:0 for k in ['source_payload_bytes','arrival_payload_bytes','egress_payload_bytes','consume_payload_bytes']}
    for e in m.events(d):
        k=e['event']
        if k in ('summary','budget_status','resolved_config','pause_summary','unordered_summary'):es[k]=e
        elif k=='flow_complete':flows.append(e)
        elif k=='light_qp_link_summary':paths.append(e)
        elif k=='sf_rate_bin':
            for field in integrals:integrals[field]+=e[field]
    s,b=es['summary'],es['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid']
    assert len(flows)==10 and s['offered_bytes']==s['delivered_unique_bytes']==TOTAL
    assert max(e['time_us'] for e in flows)<100000
    for k in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final','outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations','trimmed_packets'):assert s[k]==0,(k,s[k])
    assert es['resolved_config']['dynamic_xoff_formula']=='8192+shared_free/16'
    assert es['resolved_config']['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
    assert {e['link'] for e in paths}=={'nic0-leaf0','leaf0-spine0','spine0-leaf7','leaf7-nic56'}
    if observer:
        for value in integrals.values():assert abs(value-TOTAL)<1
    check=dict(checks=es,flows=flows,paths=paths,payload_integrals=integrals)
    m.save(d/'CHECK.json',check);print('DONE',name,max(e['time_us'] for e in flows),flush=True)
    return check

def main():
    snap=OUT/'source_snapshot';binary=OUT/'htsim_pretrim'
    if not binary.exists():
        cmd=[s.replace(str(REF),str(OUT)) for s in m.read(REF/'BUILD.json')['command']]
        subprocess.run(cmd,check=True)
        changes={}
        for p in snap.iterdir():
            before=REF/'source_snapshot'/p.name
            if p.is_file() and m.sha(p)!=m.sha(before):changes[p.name]=''.join(difflib.unified_diff(before.read_text().splitlines(True),p.read_text().splitlines(True)))
        assert set(changes)=={'single_flow_observer.inc'}
        m.save(OUT/'BUILD.json',dict(command=cmd,binary_sha256=m.sha(binary),observer_only_changes=changes))
    m.save(OUT/'FROZEN.json',dict(qps=10,src=0,dst=56,spine=0,start_us=0,bytes_per_qp=128*1048576,shared_physical_link_gbps=400,per_qp_pacing_ceiling_gbps=400,cc='dctcp_variant',fault_us=129,consume_gbps=200,restore_scheduled_us=200129,study_end_us=100000,reference=str(OLD)))
    a=run('main',True);b=run('observer-off',False)
    for k in ('summary','budget_status','pause_summary','unordered_summary'):
        assert {x:y for x,y in a['checks'][k].items() if x!='group'}=={x:y for x,y in b['checks'][k].items() if x!='group'},k
    assert a['flows']==b['flows'] and a['paths']==b['paths']
    m.save(OUT/'EQUIVALENCE.json',dict(exact_flows_summary_budget_pause_paths=True))
    print('VERIFIED',flush=True)

if __name__=='__main__':main()
