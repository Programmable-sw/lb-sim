"""Isolated single-QP diagnostic; no production source/binary modifications."""
import csv, difflib, gzip, hashlib, json, os, shlex, shutil, subprocess, time
from pathlib import Path

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
OUT=BASE/'results/single-flow-dequeue-alpha16-20261119'
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,x): p.write_text(json.dumps(x,indent=2)+'\n')
def events(d):
    with gzip.open(d/'trace.jsonl.gz','rt') as f:
        for line in f: yield json.loads(line)

def prepare():
    OUT.mkdir(exist_ok=True)
    if (OUT/'BUILD.json').exists(): return
    snap=OUT/'source_snapshot'
    shutil.copytree(BASE/'src',snap,dirs_exist_ok=True)
    changes=[]
    def edit(name,replacements):
        p=snap/name; before=p.read_text(); after=before
        for a,b in replacements:
            assert a in after,(name,a)
            after=after.replace(a,b)
        # Mechanical, exact-match instrumentation/alpha substitutions only.
        p.write_text(after)
        changes.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='production/'+name,tofile='diagnostic/'+name))
    edit('main.cpp',[
        ('free/8','free/16'),('free_shared/8','free_shared/16'),('shared_used()))/8','shared_used()))/16'),
        (' void at_leaf(shared_ptr<SimPacket>p){',' void at_leaf(shared_ptr<SimPacket>p){sf_arrival(p);'),
        ('unordered_consume(p);e.rx_bytes-=p->memory;','sf_consume(p);unordered_consume(p);e.rx_bytes-=p->memory;'),
        (' void run(){',' void run(){sf_enabled=getenv("SINGLE_FLOW_OBSERVER_OFF")==nullptr;if(sf_enabled)schedule(timeFromUs(.25),[this](){sf_sample();});'),
    ])
    # Reuse the already-validated OS1 topology wiring (three configuration
    # lines), not the old enqueue-ECN implementation or its protocol code.
    archived=(BASE/'results/os1-64-baseline-20261119/source_snapshot/main.cpp').read_text().splitlines()
    for prefix in (' void set_topology(', ' if((s!="minimal"', ' uint32_t configured_nics='):
        old_line=next(x for x in (snap/'main.cpp').read_text().splitlines() if x.startswith(prefix))
        os1_line=next(x for x in archived if x.startswith(prefix))
        edit('main.cpp',[(old_line,os1_line)])
    edit('light_hybrid_observer.h',[
        ('// Included inside Experiment. Every member is passive observer state.','// Included inside Experiment. Every member is passive observer state.\n#include "single_flow_observer.inc"'),
        ('void light_observe_hop(shared_ptr<SimPacket>p,const string&hop,simtime_picosec enqueued){','void light_observe_hop(shared_ptr<SimPacket>p,const string&hop,simtime_picosec enqueued){sf_hop(p,hop);'),
        ('void emit_light_summary(){','void emit_light_summary(){sf_emit();'),
    ])
    edit('artifact_events.inc',[(' if(bytes||echo){',' if(bytes||echo){sf_feedback(p->ecn);')])
    shutil.copy2(BASE/'single_flow_observer.inc',snap/'single_flow_observer.inc')
    (OUT/'SOURCE_DIFF.patch').write_text(''.join(changes))
    cmd=['g++','-std=c++11','-O2','-I'+str(snap),'-I'+str(ROOT/'sim'),'-I'+str(ROOT/'sim/datacenter'),str(snap/'main.cpp'),str(ROOT/'sim/libhtsim.a'),'-o',str(OUT/'htsim_pretrim')]
    subprocess.run(cmd,check=True)
    save(OUT/'BUILD.json',dict(command=cmd,binary_sha256=sha(OUT/'htsim_pretrim'),library_sha256=sha(ROOT/'sim/libhtsim.a'),source_sha256={p.name:sha(p) for p in snap.iterdir() if p.is_file()},production_source_sha256={p.name:sha(p) for p in (BASE/'src').iterdir() if p.is_file()}))

def task(name,mib,fault,observer=True):
    d=OUT/name;d.mkdir(exist_ok=True)
    if (d/'CHECK.json').exists():return json.loads((d/'CHECK.json').read_text())
    with (d/'TRAFFIC.csv').open('w') as f:
        f.write('flow,role,communication_group,src,dst,spine,payload_bytes,start_us,qp_wire_pacing_gbps\n')
        f.write(f'single-long,background,single,0,56,0,{mib*1048576},20,400\n')
    argv=json.loads((BASE/'results/os1-single200-alpha16-20261119/permutation-B0/TASK.json').read_text())['argv']
    def setarg(k,v):
        if k in argv:argv[argv.index(k)+1]=str(v)
        else:argv.extend([k,str(v)])
    def remove(k):
        if k in argv:i=argv.index(k);del argv[i:i+2]
    for k in ('--a2a-cc','--hybrid-common-cc'):remove(k)
    argv[0]=str(OUT/'htsim_pretrim')
    for k,v in {'--protocol':'dcqcn','--lb':'ecmp','--lb-implementation':'legacy','--hybrid-qp':'off','--window-cc':'dctcp_variant','--traffic-csv':d/'TRAFFIC.csv','--fault-start-us':500,'--pause-us':20000,'--study-end-us':10000,'--rx-mode':'pause' if fault else 'normal','--group':name}.items():setarg(k,v)
    env=os.environ.copy()
    if not observer:env['SINGLE_FLOW_OBSERVER_OFF']='1'
    save(d/'TASK.json',dict(argv=argv,observer=observer,binary_sha256=sha(argv[0]),traffic_sha256=sha(d/'TRAFFIC.csv')))
    (d/'REPRODUCE.txt').write_text(('SINGLE_FLOW_OBSERVER_OFF=1 ' if not observer else '')+shlex.join(argv)+'\n')
    start=time.monotonic()
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out,(d/'stderr.txt').open('w') as err:
        p=subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,stdout=subprocess.PIPE,stderr=err,text=True,env=env,cwd=ROOT)
        for line in p.stdout:out.write(line)
        code=p.wait()
    assert code==0,(code,(d/'stderr.txt').read_text())
    es={}; rates=[]; paths=[]
    for e in events(d):
        if e['event'] in ('summary','budget_status','flow_complete','resolved_config','window_cc_profile'):es[e['event']]=e
        if e['event']=='sf_rate_bin':rates.append(e)
        if e['event']=='light_qp_link_summary':paths.append(e)
    s=es['summary'];b=es['budget_status']
    assert b['run_valid'] and b['reliable_delivery'] and b['receiver_delivery_valid'],b
    assert s['offered_bytes']==s['delivered_unique_bytes']==mib*1048576,s
    for k in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final','outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations','trimmed_packets'):
        assert s[k]==0,(k,s[k])
    assert es['resolved_config']['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
    assert es['resolved_config']['dynamic_xoff_formula']=='8192+shared_free/16'
    expected={'nic0-leaf0','leaf0-spine0','spine0-leaf7','leaf7-nic56'}
    assert {x['link'] for x in paths}==expected,paths
    result=dict(wall_seconds=time.monotonic()-start,checks=es,paths=paths)
    if rates:
        for k in ('source_payload_bytes','arrival_payload_bytes','egress_payload_bytes','consume_payload_bytes'):
            assert abs(sum(e[k] for e in rates)-s['offered_bytes'])<.1,(k,sum(e[k] for e in rates))
        result['prefault_source_wire_gbps_100_300']=sum(e['source_wire_bytes'] for e in rates if 100<=e['start_us']<300)*8/200/1000
    save(d/'CHECK.json',result)
    print('DONE',name,'FCT',es['flow_complete'],'PFC',s['fabric_pfc_events'],'seconds',round(result['wall_seconds'],2),flush=True)
    return result

def main():
    prepare()
    a=task('warmup',16,False)
    assert a['prefault_source_wire_gbps_100_300']>=380,a
    b=task('main',128,True)
    c=task('main-observer-off',128,True,False)
    for k in ('flow_complete','summary','budget_status'):
        left={x:y for x,y in b['checks'][k].items() if x!='group'}
        right={x:y for x,y in c['checks'][k].items() if x!='group'}
        assert left==right,k
    assert b['paths']==c['paths']
    save(OUT/'EQUIVALENCE.json',dict(exact_flow_summary_budget_and_paths=True,observer_on='main',observer_off='main-observer-off'))
    print('ALL VERIFIED',flush=True)

if __name__=='__main__':main()
