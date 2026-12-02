"""Chakra -> real ASTRA -> current RDMA/htsim acceptance, no static replay.

Run with the ASTRA Chakra virtualenv, after building. Each case directory is
immutable after creation. Failed/timeout runs are recorded and stop the batch.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import time

def save(path, value):
    path.write_text(json.dumps(value, indent=2)+'\n')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def generate(path, ranks, pair_bytes, rounds):
    from extern.graph_frontend.chakra.schema.protobuf.et_def_pb2 import GlobalMetadata, COMM_COLL_NODE, ALL_TO_ALL, AttributeProto, Node
    from extern.graph_frontend.chakra.src.third_party.utils.protolib import encodeMessage
    path.mkdir()
    for rank in range(ranks):
        with (path/f'a2a.{rank}.et').open('wb') as f:
            encodeMessage(f, GlobalMetadata(version='0.0.4'))
            for step in range(rounds):
                node=Node();node.id=step;node.name=f'a2a-round-{step}';node.type=COMM_COLL_NODE
                node.attr.append(AttributeProto(name='is_cpu_op',bool_val=False))
                node.attr.append(AttributeProto(name='comm_type',int64_val=ALL_TO_ALL))
                node.attr.append(AttributeProto(name='comm_size',int64_val=ranks*pair_bytes))
                if step: node.data_deps.append(step-1)
                encodeMessage(f,node)

def analyze(d, ranks, pair_bytes, rounds, expected_messages=None):
    events=[]
    retained={'astra_submit','astra_rank_complete','astra_result','budget_status',
              'summary','pause_summary','resolved_config','astra_send_complete','astra_host_complete'}
    with (d/'stdout.log').open() as f:
        for line in f:
            if line.startswith('{'):
                event=json.loads(line)
                if event.get('event') in retained: events.append(event)
    submits=[e for e in events if e.get('event')=='astra_submit']
    ranks_done=[e for e in events if e.get('event')=='astra_rank_complete']
    checks={e['event']:e for e in events if e.get('event') in ('astra_result','budget_status','summary','pause_summary','resolved_config')}
    expected=ranks*(ranks-1)*rounds if expected_messages is None else expected_messages
    assert len(submits)==expected,(len(submits),expected)
    assert len(ranks_done)==ranks and len({e['rank'] for e in ranks_done})==ranks
    assert checks['astra_result']['valid']
    for k in ('run_valid','reliable_delivery','receiver_delivery_valid','final_drained'):
        assert checks['budget_status'][k],k
    s=checks['summary'];assert s['offered_bytes']==s['delivered_unique_bytes']==expected*pair_bytes
    assert s['incomplete_flows']==0
    assert all(e['bytes']==pair_bytes for e in submits)
    by_id={e['message']:dict(e) for e in submits}
    for kind,column in [('astra_send_complete','ack_complete_us'),('astra_host_complete','host_complete_us')]:
        done=[e for e in events if e.get('event')==kind]
        assert len(done)==expected and len({e['message'] for e in done})==expected
        for e in done:
            r=by_id[e['message']];assert e['time_us']>=r['time_us'];r[column]=e['time_us']
    # Native direct8 should not submit all 63 peers immediately. Count active
    # unACKed network messages; receive callbacks may replenish ASTRA earlier,
    # so record, rather than falsely assert a universal per-NIC window of 8.
    active={};peak={};initial={}
    for e in events:
        if e.get('event') not in ('astra_submit','astra_send_complete'):continue
        src=e['src_rank'];active.setdefault(src,0);peak.setdefault(src,0)
        if e['event']=='astra_submit':active[src]+=1;initial.setdefault(src,e['time_us'])
        else:active[src]-=1
        assert active[src]>=0;peak[src]=max(peak[src],active[src])
    assert not any(active.values())
    if ranks>9: assert max(e['time_us'] for e in submits)>min(e['time_us'] for e in submits)
    rows=list(by_id.values())
    with (d/'MESSAGES.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    save(d/'CHECKS.json',checks)
    return dict(ranks=ranks,rounds=rounds,pair_bytes=pair_bytes,messages=expected,
        payload_bytes=expected*pair_bytes,jct_us=max(e['time_us'] for e in ranks_done),
        first_submit_us=min(e['time_us'] for e in submits),last_submit_us=max(e['time_us'] for e in submits),
        max_active_unacked_messages_per_rank=max(peak.values()),
        trim=s['trimmed_packets'],rto=s['rto_events'],retransmit_bytes=s['retransmit_bytes'],
        fabric_pause_link_us=checks['pause_summary']['fabric_pause_link_us'],valid=True)

def run(out, binary, name, ranks, pair_bytes, rounds, timeout, trim_policy=None, margin_kib=None):
    d=out/name;d.mkdir(exist_ok=False)
    # Keep the exact executed binary even if development rebuilds the target.
    shutil.copy2(binary,d/'AstraSim_RDMA_HTSim');binary=d/'AstraSim_RDMA_HTSim'
    generate(d/'workload',ranks,pair_bytes,rounds)
    system={'scheduling-policy':'LIFO','endpoint-delay':10,
        'active-chunks-per-dimension':1,'preferred-dataset-splits':1,
        'all-to-all-implementation':['direct8'],'all-reduce-implementation':['ring'],
        'all-gather-implementation':['ring'],'reduce-scatter-implementation':['ring'],
        'collective-optimization':'localBWAware','local-mem-bw':1600,
        'boost-mode':0,'roofline-enabled':0,'peak-perf':900}
    save(d/'system.json',system);save(d/'memory.json',{'memory-type':'NO_MEMORY_EXPANSION'})
    mapping=','.join(map(str,([0,16,32,56] if ranks==4 else range(ranks))))
    argv=[str(binary),'--ranks',str(ranks),'--rank-map',mapping,
          '--workload',str(d/'workload/a2a'),'--system',str(d/'system.json'),
          '--memory',str(d/'memory.json'),'--lb','ops']
    if trim_policy is not None:
        argv += ['--trim-policy', trim_policy]
    if margin_kib is not None:
        argv += ['--trim-ingress-margin-kib', str(margin_kib)]
    save(d/'TASK.json',dict(argv=argv,binary_sha256=sha(binary),
        trace_sha256={p.name:sha(p) for p in (d/'workload').iterdir()},
        ranks=ranks,pair_bytes=pair_bytes,rounds=rounds))
    start=time.monotonic()
    with (d/'stdout.log').open('w') as stdout,(d/'stderr.log').open('w') as stderr:
        proc=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f',
            'wall_s=%e\nuser_s=%U\nsystem_s=%S\nmax_rss_kib=%M']+argv,cwd=d,stdout=stdout,stderr=stderr,start_new_session=True)
        try: code=proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            import signal
            os.killpg(proc.pid,signal.SIGTERM);proc.wait();code=124
    save(d/'PROCESS.json',dict(exit_code=code,wall_s=time.monotonic()-start))
    if code: raise RuntimeError(f'{name}: exit {code}; see {d}')
    try: result=analyze(d,ranks,pair_bytes,rounds)
    except Exception as e:
        save(d/'VALIDATION_FAILURE.json',{'error':repr(e)})
        raise
    save(d/'RESULT.json',result)
    print(json.dumps(result),flush=True);return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True)
    p.add_argument('--astra-root',type=Path,default=Path('/home/user/workspace/astra-sim'))
    p.add_argument('--binary',type=Path,help='current AstraSim_RDMA_HTSim (default: OUT/build/AstraSim_RDMA_HTSim)')
    p.add_argument('--trim-policy', choices=('off','fixed','rho','ingress','tx-margin'))
    p.add_argument('--trim-ingress-margin-kib', type=int, metavar='KIB')
    p.add_argument('--case',choices=['four','repeat','small64','full64'],required=True)
    p.add_argument('--attempt',default='')
    p.add_argument('--timeout',type=int,default=300);a=p.parse_args()
    sys.path.insert(0,str(a.astra_root));out=a.out.resolve()
    cases={'four':('a2a4-1MiB',4,1048576,1),'repeat':('a2a4-two-rounds',4,65537,2),
           'small64':('a2a64-16KiB',64,16384,1),'full64':('a2a64-1MiB',64,1048576,1)}
    name,ranks,pair_bytes,rounds=cases[a.case]
    if a.trim_ingress_margin_kib is not None:
        if a.trim_policy not in ('ingress', 'tx-margin') or a.trim_ingress_margin_kib < 0:
            p.error('--trim-ingress-margin-kib requires a nonnegative margin and --trim-policy ingress or tx-margin')
    if a.trim_policy is not None:
        name+='-'+a.trim_policy
    if a.trim_ingress_margin_kib is not None:
        name+=f'-{a.trim_ingress_margin_kib}kib'
    if a.attempt: name+='-'+a.attempt
    binary=(a.binary or out/'build/AstraSim_RDMA_HTSim').resolve(strict=True)
    out.mkdir(parents=True,exist_ok=True)
    run(out,binary,name,ranks,pair_bytes,rounds,a.timeout,a.trim_policy,a.trim_ingress_margin_kib)

if __name__=='__main__':main()
