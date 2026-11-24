"""OS=1, 64 NIC, no-trim fault-only workload and coverage screening."""
import csv
import gzip
import json
import shlex
import shutil
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import run_sustained_rho as old

OUT = old.BASE/'results/os1-64-baseline-20261119'
PARENT = old.OUT
FAULT_NICS = (56, 57)


def inputs(kind):
    if kind=='a2a':
        rows=[]
        for job, offsets in [('A2A-A',range(4)),('A2A-B',range(4,8))]:
            ns=[8*l+o for l in range(8) for o in offsets]
            for shift in range(1,32):
                for i,s in enumerate(ns):
                    d=ns[(i+shift)%32]
                    rows.append(dict(flow=f'{job}-r{shift-1}-{s}-{d}',role='healthy',
                        communication_group=job,src=s,dst=d,spine=old.ecmp(41,s,d),
                        payload_bytes=1048576,start_us=50,qp_wire_pacing_gbps=400,
                        app_stage=(shift-1)//8))
        return rows
    if kind=='permutation':
        # One-to-one cross-Leaf permutation; each source and destination appears once.
        return [dict(flow=f'Permutation-{s}',role='healthy',communication_group='Permutation',
            src=s,dst=(s+8)%64,spine=old.ecmp(41,s,(s+8)%64),payload_bytes=1048576,
            start_us=50,qp_wire_pacing_gbps=400) for s in range(64)]
    assert kind in ('web30','web50')
    return [dict(r,role='healthy') for r in old.generate(old.CDF.read(old.CDF_DIR/'WebSearch.txt'),
        seed=41,hosts=64,load=.3 if kind=='web30' else .5,start_us=50,duration_us=1500,name='WebSearch')]


def make_task(kind, rows, label=None, normal=False):
    d=OUT/(label or kind+'-B0');d.mkdir(exist_ok=True)
    with (d/'TRAFFIC.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=old.FIELDS+(['app_stage'] if 'app_stage' in rows[0] else []))
        w.writeheader();w.writerows(rows)
    t=old.read(PARENT/'websearch-B0/TASK.json')
    cmd=list(t['argv']);cmd[0]=str(OUT/'htsim_pretrim')
    options={'--topology-profile':'leaf8x8','--traffic-csv':str(d/'TRAFFIC.csv'),
        '--group':d.name,'--pause-nics':'56,57','--fault-consume-gbps':'0',
        '--pause-us':'1000','--fault-start-us':'50','--trim-threshold':'off',
        '--rx-mode':'normal' if normal else 'pause'}
    for flag,value in options.items():cmd[cmd.index(flag)+1]=value
    t.update(directory=str(d),argv=cmd,command=shlex.join(cmd),workload=kind,case=kind,
        normal=normal,consume_gbps=0,pause_duration_us=1000,strategy='B0',rho=None,
        binary_sha256=old.sha(cmd[0]),traffic_sha256=old.sha(d/'TRAFFIC.csv'),reused=False)
    old.save(d/'TASK.json',t)
    return t


def prepare():
    if (OUT/'FROZEN.json').exists():return old.read(OUT/'FROZEN.json')
    tasks=[make_task(k,inputs(k)) for k in ('a2a','permutation','web30','web50')]
    pilot=make_task('permutation',[dict(r,payload_bytes=4096) for r in inputs('permutation')],
        'topology-pilot',True)
    ref=old.read(PARENT/'stage-pilot/TASK.json')
    d=OUT/'legacy-regression';d.mkdir(exist_ok=True)
    shutil.copy2(PARENT/'stage-pilot/TRAFFIC.csv',d/'TRAFFIC.csv')
    cmd=list(ref['argv']);cmd[0]=str(OUT/'htsim_pretrim')
    cmd[cmd.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
    regression=dict(ref,directory=str(d),argv=cmd,command=shlex.join(cmd),
        binary_sha256=old.sha(cmd[0]),traffic_sha256=old.sha(d/'TRAFFIC.csv'))
    old.save(d/'TASK.json',regression)
    old.save(OUT/'BUILD_IDENTITY.json',dict(binary_sha256=old.sha(OUT/'htsim_pretrim'),
        parent_binary_sha256=old.sha(PARENT/'htsim_pretrim'),library_sha256=old.sha(old.ROOT/'sim/libhtsim.a'),
        source_sha256={p.name:old.sha(p) for p in (OUT/'source_snapshot').iterdir() if p.is_file()}))
    diff=subprocess.run(['diff','-ru',str(PARENT/'source_snapshot'),str(OUT/'source_snapshot')],capture_output=True,text=True)
    assert diff.returncode==1
    (OUT/'SOURCE_DIFF.patch').write_text(diff.stdout)
    data=dict(tasks=tasks,pilot=pilot,regression=regression,fault_nics=FAULT_NICS,
        fault_interval_us=[50,1050],fault_consume_gbps=0,seed=41,lb='OPS',trim=False)
    old.save(OUT/'FROZEN.json',data)
    (OUT/'REPRODUCE.txt').write_text('\n'.join(t['command'] for t in [pilot,regression]+tasks)+'\n')
    snapshot=OUT/'analysis_snapshot';snapshot.mkdir(exist_ok=True)
    for name in ('run_os1_64_baselines.py','run_sustained_rho.py','experiment_io.py','run_regular.py',
                 'trace_audit.py','metrics.py','build.py','traffic.py','workload_generator.py'):
        shutil.copy2(old.BASE/name,snapshot/name)
    return data


def examine(t,r):
    d=Path(t['directory'])
    samples=[];xoffs=[];config=None;links=set();nics=[]
    for line in gzip.open(d/'trace.jsonl.gz','rt'):
        if not any(k in line for k in ('sustained_supply','switch_mmu_xoff','resolved_config','light_qp_link_summary','nic_pfc_xoff')):continue
        e=json.loads(line)
        if e['event']=='sustained_supply':samples.append(e)
        elif e['event']=='switch_mmu_xoff':xoffs.append(e)
        elif e['event']=='nic_pfc_xoff':nics.append(e)
        elif e['event']=='resolved_config':config=e
        elif e['event']=='light_qp_link_summary':links.add(e['link'])
    assert config and [config[k] for k in ('nic_count','leaf_count','spine_count','nics_per_leaf')]==[64,8,8,8]
    expected={link for n in range(64) for link in (f'nic{n}-leaf{n//8}',f'leaf{n//8}-nic{n}')}
    expected.update(link for l in range(8) for s in range(8) for link in (f'leaf{l}-spine{s}',f'spine{s}-leaf{l}'))
    assert len(expected)==256 and links<=expected, links-expected
    if Path(t['directory']).name=='topology-pilot':
        assert all(f'nic{n}-leaf{n//8}' in links and f'leaf{n//8}-nic{n}' in links for n in range(64))
    old.save(d/'PATH_VALIDATION.json',dict(configured_directed_links=len(expected),
        observed_data_links=sorted(links),all_observed_links_legal=True))
    assert r['trimmed_packets']==0
    old.io.write_csv(d/'SUPPLY_TIMELINE.csv',samples)
    old.io.write_csv(d/'FABRIC_XOFF.csv',xoffs)
    with (d/'FLOWS.csv').open() as f:flows=list(csv.DictReader(f))
    r.update(workload=t['workload'],last_complete_us=max(float(f['complete_us']) for f in flows),
        first_nic_xoff_us=min((e['time_us'] for e in nics),default=None),
        first_leaf_xoff_us=min((e['time_us'] for e in xoffs if e['switch'].startswith('leaf')),default=None),
        first_leaf7_xoff_us=min((e['time_us'] for e in xoffs if e['switch']=='leaf7'),default=None),
        leaf_xoff_count=sum(e['switch'].startswith('leaf') for e in xoffs),
        spine_xoff_count=sum(e['switch'].startswith('spine') for e in xoffs))
    for label,subset in [('blocked',[f for f in flows if int(f['dst']) in FAULT_NICS]),
                         ('healthy',[f for f in flows if int(f['dst']) not in FAULT_NICS])]:
        r[label+'_mean_fct_us']=statistics.mean(float(f['fct_us']) for f in subset) if subset else None
        r[label+'_last_ack_us']=max((float(f['complete_us']) for f in subset),default=None)
    for nic in FAULT_NICS:
        ss=[s for s in samples if s['nic']==nic and 50<=s['time_us']<1050]
        assert len(ss)==100
        for field in ('pending_ack_bytes','active_unsent_bytes','rx_bytes'):
            r[f'nic{nic}_{field}_positive_samples']=sum(s[field]>0 for s in ss)
        r[f'nic{nic}_rx_peak_sampled_bytes']=max(s['rx_bytes'] for s in ss)
        r[f'nic{nic}_pfc_samples']=sum(s['nic_pfc'] for s in ss)
        r[f'nic{nic}_last_active_unsent_sample_us']=max((s['time_us'] for s in samples
            if s['nic']==nic and s['active_unsent_bytes']>0),default=None)
    old.save(d/'RESULT.json',r)
    return r


def report(results):
    old.io.write_csv(OUT/'RESULTS.csv',results)
    keys=['workload','last_complete_us','healthy_last_ack_us','blocked_last_ack_us','nic_pfc_nics',
          'leaf_xoff_count','spine_xoff_count','fabric_pause_link_us','first_nic_xoff_us','first_leaf7_xoff_us']
    lines=['# OS=1 / 64 NIC / B0故障基线','',f'完成{len(results)}/4。OPS，seed41；NIC56/57在50–1050us停止消费；全部关闭裁剪。',
        '8 Leaf × 8 NIC，8 Spine，400G。每Leaf上下行均3.2Tbps；20MiB总缓存，按真实16端口预留，未扩大总缓存。',
        'A2A两组各32节点，1MiB/有向QP，每节点31MiB/每组992MiB，P=8（8/8/8/7）。Permutation64条1MiB跨Leaf流。Websearch30%/50%输入持续50–1550us。',
        '', '|'+ '|'.join(keys)+'|','|'+'---|'*len(keys)]
    for r in sorted(results,key=lambda x:x['workload']):
        lines.append('|'+ '|'.join('NA' if r.get(k) is None else str(r[k]) for k in keys)+'|')
    lines+=['','## 故障期间覆盖','',
        '以下为50–1050us每10us采样的次数（共100次）；pending包括未来阶段/未来到达的已生成业务，不能作为持续注入证据。active_unsent只计已开始且仍有原始Payload待发的QP。等待ACK或PFC导致的晚完成，也不等于持续注入。',
        '', '|负载|NIC|pending>0采样|active_unsent>0采样|RX>0采样|PFC采样|最后active_unsent采样us（至1600）|',
        '|---|---|---|---|---|---|---|']
    for r in sorted(results,key=lambda x:x['workload']):
        for n in FAULT_NICS:
            fields=[f'nic{n}_{f}_positive_samples' for f in ('pending_ack_bytes','active_unsent_bytes','rx_bytes')]
            fields += [f'nic{n}_pfc_samples',f'nic{n}_last_active_unsent_sample_us']
            lines.append('|'+ '|'.join([r['workload'],str(n)]+[str(r.get(k)) for k in fields])+'|')
    lines+=['','不以全网最后ACK晚于1050us单独判定供给覆盖；详细分段供给见各点SUPPLY_TIMELINE.csv。Fabric XOFF须结合FIRST NIC PFC及实际链路区分普通Incast与NIC反压扩散；本表不自动将所有Fabric PAUSE归因于NIC。']
    (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')


def main():
    data=prepare();results=[]
    def progress(phase,status='running',**kw):old.save(OUT/'PROGRESS.json',dict(completed=len(results),total=4,phase=phase,status=status,**kw))
    try:
        progress('topology_and_regression')
        old.io.run(data['regression'])
        assert (OUT/'legacy-regression/FLOWS.csv').read_bytes()==(PARENT/'stage-pilot/FLOWS.csv').read_bytes()
        examine(data['pilot'],old.io.run(data['pilot']))
        old.save(OUT/'CORRECTNESS.json',dict(legacy_flow_regression_exact=True,os1_64_delivery_valid=True,configured_directed_links=256))
        progress('four_B0_runs')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures={pool.submit(old.io.run,t):t for t in data['tasks']}
            for f in as_completed(futures):
                t=futures[f];r=examine(t,f.result());results.append(r);report(results);progress('four_B0_runs')
                print('DONE',t['workload'],'NIC',r['nic_pfc_nics'],'Fabric',r['fabric_pause_link_us'],flush=True)
        progress('complete','complete')
    except Exception as error:
        progress('stopped','stopped',error=str(error));raise


if __name__=='__main__':main()
