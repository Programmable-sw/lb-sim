"""Sustained, predeclared inputs and baseline-first rho tests; no CC changes."""
import argparse
import csv
import gzip
import json
import shlex
import shutil
import statistics
import subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from build import BASE, ROOT, sha
import experiment_io as io
from run_regular import save, analyze as base_analyze
from run_ingress_margin_rho import inspect
from traffic import members, ecmp, FIELDS
from workload_generator import CDF, CDF_DIR, generate

OUT=BASE/'results/sustained-rho-1ms-20261119'
PRIOR=BASE/'results/ingress-margin-1ms-three-workloads-20261119'

def read(p):return json.loads(p.read_text())

def workload_rows(kind, parallelism=1):
    assert isinstance(parallelism, int) and parallelism > 0
    if kind=='a2a':
        rows=[]
        for job,ns in members().items():
            for stage in range(len(ns)-1):
                for i,s in enumerate(ns):
                    d=ns[(i+stage+1)%len(ns)]
                    rows.append(dict(flow=f'{job}-r{stage}-{s}-{d}',role='healthy',communication_group=job,
                        src=s,dst=d,spine=ecmp(41,s,d),payload_bytes=4*1024**2,start_us=50,
                        qp_wire_pacing_gbps=100,app_stage=stage//parallelism))
        return rows
    if kind=='permutation':
        with (PRIOR/'permutation-B0/TRAFFIC.csv').open() as f:rows=list(csv.DictReader(f))
        return [dict(r,payload_bytes=64*1024**2) for r in rows]
    assert kind=='websearch'
    return [dict(r,role='healthy') for r in generate(CDF.read(CDF_DIR/'WebSearch.txt'),seed=41,
        hosts=128,load=.3,start_us=50,duration_us=1500,name='WebSearch')]

def staged_analyze(d,rows):
    releases={}
    staged=any('app_stage' in r for r in rows)
    if staged:
        for line in gzip.open(d/'trace.jsonl.gz','rt'):
            if 'application_stage_release' in line:
                e=json.loads(line)
                if e['event']=='application_stage_release':
                    assert e['flow'] not in releases
                    releases[e['flow']]=e['time_us']
        assert len(releases)==len(rows), 'missing application stage release observations'
        rows=[dict(r,planned_start_us=r['start_us'],start_us=releases[r['flow']]) for r in rows]
    result=base_analyze(d,rows)
    if releases:
        with (d/'FLOWS.csv').open() as f:fs=list(csv.DictReader(f))
        stages=[]
        for group in sorted({r['communication_group'] for r in fs}):
            previous=None
            for stage in sorted({int(r['app_stage']) for r in fs if r['communication_group']==group}):
                selected=[r for r in fs if r['communication_group']==group and int(r['app_stage'])==stage]
                starts={float(r['start_us']) for r in selected}
                assert len(starts)==1 and all(r['flow'] in releases for r in selected)
                start=next(iter(starts));end=max(float(r['complete_us']) for r in selected)
                if previous is not None:assert abs(start-previous)<1e-6,(group,stage,start,previous)
                stages.append(dict(group=group,stage=stage,start_us=start,complete_us=end,duration_us=end-start))
                previous=end
        io.write_csv(d/'APPLICATION_STAGES.csv',stages)
    return result

io.analyze=staged_analyze

def make_task(kind,strategy,rho,rows,label=None):
    prior=read(PRIOR/f'{kind}-B0/TASK.json')
    d=OUT/(label or f'{kind}-{strategy}');d.mkdir(exist_ok=True)
    with (d/'TRAFFIC.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS+(['app_stage'] if 'app_stage' in rows[0] else []));w.writeheader();w.writerows(rows)
    cmd=list(prior['argv']);cmd[0]=str(OUT/'htsim_pretrim')
    for flag,value in {'--traffic-csv':str(d/'TRAFFIC.csv'),'--group':d.name,'--trim-threshold':'off' if rho is None else '100'}.items():cmd[cmd.index(flag)+1]=value
    if rho is not None:cmd+=['--trim-ingress-rho',str(rho)]
    t=dict(prior,directory=str(d),argv=cmd,command=shlex.join(cmd),strategy=strategy,rho=rho,gamma=None,
        binary_sha256=sha(cmd[0]),traffic_sha256=sha(d/'TRAFFIC.csv'),reused=False,trim_threshold_kib=None if rho is None else 100)
    save(d/'TASK.json',t);return t

def prepare():
    if (OUT/'FROZEN.json').exists():return read(OUT/'FROZEN.json')
    assert sha(ROOT/'sim/libhtsim.a')=='68c3e1e852019853b43b047b32bf5b735cde8653402dc30063dc1a7c2ea0e241'
    tasks=[];inventory=[]
    for kind in ('a2a','permutation','websearch'):
        rows=workload_rows(kind)
        for strategy,rho in [('B0',None),('R05',.05),('R25',.25)]:tasks.append(make_task(kind,strategy,rho,rows))
        inventory.append(dict(workload=kind,flows=len(rows),payload_bytes=sum(int(r['payload_bytes']) for r in rows),
            traffic_sha256=tasks[-1]['traffic_sha256']))
    a=[]
    for job,ns in [('A2A-A',[0,16,112]),('A2A-B',[4,20,116])]:
        for stage in (0,1):
            for i,s in enumerate(ns):
                dst=ns[(i+stage+1)%3]
                a.append(dict(flow=f'{job}-r{stage}-{s}-{dst}',role='healthy',communication_group=job,src=s,dst=dst,
                    spine=ecmp(41,s,dst),payload_bytes=16384,start_us=50,qp_wire_pacing_gbps=100,app_stage=stage))
    pilot=make_task('a2a','B0',None,a,'stage-pilot')
    with (PRIOR/'websearch-B0/TRAFFIC.csv').open() as f:old=list(csv.DictReader(f))
    regression=make_task('websearch','B0',None,old,'legacy-regression')
    for kind in ('a2a','permutation','websearch'):
        ts=[t for t in tasks if t['workload']==kind]
        assert len({t['traffic_sha256'] for t in ts})==1
        def config(t):
            c=t['argv'][1:]
            return {c[i]:c[i+1] for i in range(0,len(c),2) if c[i] not in ('--group','--traffic-csv','--trim-threshold','--trim-ingress-rho')}
        assert all(config(t)==config(ts[0]) for t in ts)
    identity=dict(binary_sha256=sha(OUT/'htsim_pretrim'),parent_binary_sha256=read(PRIOR/'BUILD_IDENTITY.json')['binary_sha256'],
        library_sha256=sha(ROOT/'sim/libhtsim.a'),source_sha256={p.name:sha(p) for p in (OUT/'source_snapshot').iterdir() if p.is_file()})
    save(OUT/'BUILD_IDENTITY.json',identity)
    diff=subprocess.run(['diff','-ru',str(PRIOR/'source_snapshot'),str(OUT/'source_snapshot')],capture_output=True,text=True)
    assert diff.returncode==1;(OUT/'SOURCE_DIFF.patch').write_text(diff.stdout)
    io.write_csv(OUT/'WORKLOADS.csv',inventory)
    data=dict(tasks=tasks,pilot=pilot,regression=regression,workers=3)
    save(OUT/'FROZEN.json',data)
    (OUT/'REPRODUCE.txt').write_text('\n'.join(t['command'] for t in [pilot,regression]+tasks)+'\n')
    snap=OUT/'analysis_snapshot';snap.mkdir(exist_ok=True)
    for name in ('run_sustained_rho.py','experiment_io.py','run_regular.py','trace_audit.py','metrics.py','build.py',
                 'traffic.py','workload_generator.py','run_ingress_margin_rho.py','run_gamma005.py',
                 'run_adaptive_permutation.py','run_adaptive_threshold.py'):
        shutil.copy2(BASE/name,snap/name)
    return data

def observe(t,r):
    r=inspect(t,r);d=Path(t['directory'])
    with (d/'FLOWS.csv').open() as f:fs=list(csv.DictReader(f))
    for kind,subset in [('blocked',[f for f in fs if int(f['dst']) in (112,113)]),('healthy',[f for f in fs if int(f['dst']) not in (112,113)])]:
        r[kind+'_mean_fct_us']=statistics.mean(float(f['fct_us']) for f in subset)
        r[kind+'_last_ack_us']=max(float(f['complete_us']) for f in subset)
    samples=[]
    for line in gzip.open(d/'trace.jsonl.gz','rt'):
        if 'sustained_supply' in line:
            e=json.loads(line)
            if e['event']=='sustained_supply':samples.append(e)
    io.write_csv(d/'SUPPLY_TIMELINE.csv',samples)
    for nic in (112,113):
        window=[s for s in samples if s['nic']==nic and 50<=s['time_us']<1050]
        assert len(window)==100
        for field in ('pending_ack_bytes','active_unsent_bytes'):
            r[f'nic{nic}_{field}_positive_samples']=sum(s[field]>0 for s in window)
        r[f'nic{nic}_sampled_rx_peak_bytes']=max(s['rx_bytes'] for s in window)
        r[f'nic{nic}_pfc_samples']=sum(s['nic_pfc'] for s in window)
    r['retransmit_mib']=r['retransmit_bytes']/1048576
    save(d/'RESULT.json',r);return r

def report(rows):
    io.write_csv(OUT/'RESULTS.csv',rows)
    keys=['a2a_a_jct_us','a2a_b_jct_us','healthy_mean_fct_us','blocked_mean_fct_us','fabric_pause_link_us','trimmed_packets','retransmit_mib','last_complete_us']
    lines=['# 持续输入、200G消费降速1ms','',f'完成{len(rows)}/9；OPS/seed41；B0供给与正确性先验收。',
        '阶段QP的FCT从实际阶段释放计算；完整A2A作业JCT从首阶段50us计算。所有输入和算法预先冻结。', '',
        '|负载|策略|'+'|'.join(keys)+'|','|---|---|'+'---|'*len(keys)]
    for r in sorted(rows,key=lambda r:(r['workload'],r['strategy'])):
        vals=[r.get(k) if not k.startswith('a2a_') or r['workload']=='a2a' else None for k in keys]
        lines.append('|'+ '|'.join([r['workload'],r['strategy']]+['NA' if v is None else f'{v:.3f}' for v in vals])+'|')
    lines+=['','每10us记录SUPPLY_TIMELINE.csv；active_unsent=已释放且仍有原始Payload待发送。它为0可能表示等待ACK/重传或应用barrier，并不自动表示没有网络压力。Websearch保持随机输入，不补造持续incast。']
    (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')

def main():
    p=argparse.ArgumentParser();p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
    data=prepare()
    if a.prepare_only:return
    rows=[]
    def progress(phase,status='running',**kw):save(OUT/'PROGRESS.json',dict(completed=len(rows),total=9,phase=phase,status=status,**kw))
    try:
        progress('stage_and_regression_tests')
        io.run(data['pilot'])
        io.run(data['regression'])
        assert (Path(data['regression']['directory'])/'FLOWS.csv').read_bytes()==(PRIOR/'websearch-B0/FLOWS.csv').read_bytes()
        save(OUT/'REGRESSION.json',dict(exact_legacy_flows=True,stage_pilot_valid=True))
        for phase,selected in [('B0_supply_screen',[t for t in data['tasks'] if t['strategy']=='B0']),
                               ('rho_comparisons',[t for t in data['tasks'] if t['strategy']!='B0'])]:
            progress(phase)
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures={pool.submit(io.run,t):t for t in selected}
                for f in as_completed(futures):
                    t=futures[f];rows.append(observe(t,f.result()));report(rows);progress(phase)
                    print('DONE',t['workload'],t['strategy'],len(rows),flush=True)
            if phase=='B0_supply_screen':
                # Deterministic long-input coverage gate; stochastic websearch gaps are reported, not patched.
                for r in rows:
                    assert r['last_complete_us']>1050,(r['workload'],'application ended during fault')
                    if r['workload']=='permutation':
                        assert all(r[f'nic{n}_pending_ack_bytes_positive_samples']==100 for n in (112,113))
                io.write_csv(OUT/'B0_SUPPLY_CHECK.csv',rows)
                print('B0 supply checks passed; starting six paired rho points',flush=True)
        progress('complete','complete')
    except Exception as e:
        progress('stopped','stopped',error=str(e));raise

if __name__=='__main__':main()
