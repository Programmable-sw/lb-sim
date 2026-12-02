"""Replay the retained No Trim and rho controls using their frozen OS1 workload.

Pass a fresh output directory. The source snapshot and reference traces are read-only.
"""
import argparse
import csv
import difflib
import gzip
import math
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import run_single_flow_model as m

BUILD = m.BASE / 'results/a2a4-pair1qp-four-gates-20261127'
OUT = m.BASE / 'results/a2a16-pair1qp-control-replay'
REF = m.BASE / 'results/ten-qp-3mib-20261126/b0'
SRC = BUILD / 'source_snapshot'
BIN = BUILD / 'htsim_pretrim'
TOTAL = 480 * 1048576
NODES = tuple(8*leaf+offset for leaf in range(8) for offset in (0,1))
TARGET_TOTAL = 30 * 1048576
CASES = {'b0': [], 'rho025': ['--trim-ingress-rho', '.25']}
TITLES = {'b0': 'No Trim', 'rho025': '理想模式：ρ=0.25 出口门控'}

def spine_for(src, dst):
    mask = (1 << 64) - 1
    x = ((41 * 0x9e3779b97f4a7c15) ^ ((src+1) * 0xbf58476d1ce4e5b9) ^ ((dst+1) * 0x94d049bb133111eb)) & mask
    x ^= x >> 30
    x = (x * 0xbf58476d1ce4e5b9) & mask
    x ^= x >> 27
    return (x ^ (x >> 31)) % 8


def provenance():
    OUT.mkdir(exist_ok=True)
    ref = m.BASE/'results/single-source-four-ideal-gates-20261127/source_snapshot'
    # Only passive observer changes are permitted relative to the frozen build.
    for p in SRC.iterdir():
        if p.is_file() and p.name != 'single_flow_observer.inc':
            assert p.read_bytes() == (ref/p.name).read_bytes(), p
    m.save(OUT/'BUILD.json', dict(binary_sha256=m.sha(BIN),
        source_files={p.name:m.sha(p) for p in SRC.iterdir() if p.is_file()},
        reference_source=str(ref), semantics='Only observer scoped to traffic destined to NIC56; network/CC unchanged'))


def run(name):
    if name not in CASES:
        raise ValueError(f"Unknown control: {name}")
    d = OUT/name
    d.mkdir(exist_ok=True)
    if (d/'CHECK.json').exists():
        assert m.read(d/'TASK.json')['binary_sha256'] == m.sha(BIN)
        return
    assert not (d/'TASK.json').exists(), 'Inspect partial run: '+str(d)
    with (REF/'TRAFFIC.csv').open() as f:
        reader = csv.DictReader(f); fields = reader.fieldnames; row = next(reader)
    with (d/'TRAFFIC.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for src in NODES:
            for dst in NODES:
                if src == dst: continue
                item = dict(row, flow=f'a2a-{src}-{dst}', communication_group='a2a16',
                    src=src, dst=dst, spine=spine_for(src,dst), payload_bytes=2*1048576)
                writer.writerow(item)
    argv = m.read(REF/'TASK.json')['argv'][:]
    argv[0] = str(BIN)
    argv[argv.index('--traffic-csv')+1] = str(d/'TRAFFIC.csv')
    argv[argv.index('--trim-threshold')+1] = 'off' if name == 'b0' else '100'
    argv += ['--trim-execution-model', 'ideal'] + CASES[name]
    m.save(d/'TASK.json', dict(argv=argv, binary_sha256=m.sha(BIN),
        traffic_sha256=m.sha(d/'TRAFFIC.csv')))
    (d/'REPRODUCE.txt').write_text(shlex.join(argv)+'\n')
    env = os.environ.copy()
    env.pop('SINGLE_FLOW_OBSERVER_OFF', None)
    with gzip.open(d/'trace.jsonl.gz', 'wt', compresslevel=1) as out, (d/'stderr.txt').open('w') as err:
        p = subprocess.Popen(['/usr/bin/time', '-o', str(d/'RESOURCE.txt'), '-f',
            'wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv, cwd=m.ROOT,
            stdout=subprocess.PIPE, stderr=err, text=True, env=env)
        for line in p.stdout:
            out.write(line)
        code = p.wait()
    m.save(d/'PROCESS_STATUS.json', dict(exit_code=code))
    assert code == 0, (d/'stderr.txt').read_text()
    analyze(name)


def analyze(name):
    d = OUT/name
    checks, flows, states, rates, events, decisions, samples = {}, [], [], [], [], [], []
    all_decisions = []
    paused = False
    sample = None
    intervals = []
    start = None
    for e in m.events(d):
        k = e['event']
        if k in ('summary', 'budget_status', 'pause_summary', 'resolved_config', 'trim_execution_config'):
            checks[k] = e
        elif k == 'flow_complete': flows.append(e)
        elif k == 'sf_state': states.append(e)
        elif k == 'sf_rate_bin': rates.append(e)
        if k in ('switch_mmu_xoff', 'switch_mmu_xon', 'NIC_PFC_RX', 'leaf_pfc_expire', 'host_consume_rate'):
            events.append(e)
        if k in ('NIC_PFC_RX', 'leaf_pfc_expire') and e['port'] == 'leaf7-nic56':
            value = e.get('xoff', False)
            if value and not paused: start = e['time_us']
            if not value and paused:
                intervals.append((start, e['time_us']))
                start = None
            paused = value
        if k == 'trim_execution_decision': all_decisions.append(e)
        if k.startswith('trim_execution_') and 'port' in e and e['port'] != 'leaf7-nic56': continue
        if k == 'trim_execution_sample':
            assert e['port'] == 'leaf7-nic56'
            assert e['observed_paused'] == e['actual_paused'] == paused
            assert e['sample_us'] == e['time_us']
            if sample: assert sample['observed_paused'] != e['observed_paused']
            if name == 'rho025' and paused:
                assert e['limit_bytes'] == max(0, e['xoff_bytes']-e['max_pg_bytes'])*16*250000//17000000
            sample = e
            samples.append(e)
        if k == 'trim_execution_decision':
            assert e['actual_paused'] == e['observed_paused'] == paused
            assert paused
            if name == 'rho025':
                assert e['limit_bytes'] == sample['limit_bytes']
                assert e['trim'] == (e['queue_bytes']+e['packet_bytes'] > e['limit_bytes'])
            decisions.append(e)
    s, b = checks['summary'], checks['budget_status']
    for key in ('run_valid', 'reliable_delivery', 'receiver_delivery_valid', 'final_drained'):
        assert b[key], (name, key)
    assert len(flows) == 240 and s['offered_bytes'] == s['delivered_unique_bytes'] == TOTAL
    for key in ('incomplete_flows','physical_bytes_final','rx_queue_bytes_final','control_queue_bytes_final',
                'outstanding_psns_final','pending_retransmissions_final','inflight_retransmissions_final','mmu_budget_violations'):
        assert s[key] == 0, (name, key, s[key])
    assert checks['resolved_config']['nic_count'] == 64
    assert checks['resolved_config']['dynamic_xoff_formula'] == '8192+shared_free/16'
    assert checks['resolved_config']['ecn_queue_sample'] == 'post_dequeue_data_memory_bytes'
    assert checks['trim_execution_config']['model'] == 'ideal'
    assert not paused and start is None
    assert sum(y-x for x,y in intervals) <= checks['pause_summary']['nic_last_hop_pause_link_us'] + .001
    assert sum(e['trim'] for e in all_decisions) == s['trimmed_packets']
    st, rt = pd.DataFrame(states), pd.DataFrame(rates)
    assert (st.xoff_bytes == 8192+st.shared_free_bytes//16).all()
    assert abs(rt.consume_payload_bytes.sum()-TARGET_TOTAL) < .01
    assert abs(rt.source_payload_bytes.sum()-rt.arrival_payload_bytes.sum()) < .01
    st.to_csv(d/'STATE_025US.csv', index=False)
    rt.to_csv(d/'RATE_1US.csv', index=False)
    pd.DataFrame(events).to_csv(d/'EVENTS.csv', index=False)
    pd.DataFrame(all_decisions).to_csv(d/'ALL_TRIM_DECISIONS.csv', index=False)
    pd.DataFrame(decisions, columns=list(decisions[0]) if decisions else ['time_us','trim','queue_bytes']).to_csv(d/'TRIM_DECISIONS.csv', index=False)
    pd.DataFrame(samples).to_csv(d/'PAUSE_OBSERVATIONS.csv', index=False)
    pd.DataFrame(intervals, columns=['start_us','end_us']).to_csv(d/'NIC_PAUSE_INTERVALS.csv', index=False)
    m.save(d/'CHECK.json', dict(checks=checks, flows=flows, samples=samples,
        verified_trim_decisions=len(decisions), baseline_parity=False,
        post_unpause_trims=sum(e['trim'] and not e['actual_paused'] for e in decisions)))
    print('PASS', name, 'mean FCT', sum(e['fct_us'] for e in flows)/240,
          'trim', s['trimmed_packets'], flush=True)


def figures():
    plt.rcParams.update({'font.family':'Noto Sans CJK JP', 'axes.unicode_minus':False})
    records, qp = [], []
    allc = {n:m.read(OUT/n/'CHECK.json') for n in CASES}
    end = math.ceil(max(f['time_us'] for c in allc.values() for f in c['flows'])/100)*100+50
    pgmax = max(pd.read_csv(OUT/n/'STATE_025US.csv').pg_bytes.max() for n in CASES)/1024
    txmax = max(pd.read_csv(OUT/n/'STATE_025US.csv').egress_bytes.max() for n in CASES)/1024
    ratemax = max((pd.read_csv(OUT/n/'RATE_1US.csv').source_wire_bytes*.008).rolling(5,min_periods=1).mean().max() for n in CASES)
    ymax = max(pd.read_csv(OUT/n/'STATE_025US.csv').cwnd_bytes.max() for n in CASES)/1048576*1.08
    for name, c in allc.items():
        d = OUT/name
        s, p = c['checks']['summary'], c['checks']['pause_summary']
        fcts = [f['fct_us'] for f in c['flows']]
        st = pd.read_csv(d/'STATE_025US.csv')
        rt = pd.read_csv(d/'RATE_1US.csv').set_index('start_us').reindex(range(end), fill_value=0)
        rt.index.name = 'start_us'
        rt = rt.reset_index(); rt['end_us'] = rt.start_us+1
        for key in ('source_wire','arrival_wire','egress_wire','consume_memory'):
            rt[key+'_gbps_5us'] = (rt[key+'_bytes']*.008).rolling(5,min_periods=1).mean()
        rt.to_csv(d/'PLOT_RATE_1US.csv',index=False)
        fig, ax = plt.subplots(5,1,figsize=(14,13),sharex=True,constrained_layout=True)
        ax[0].plot(rt.end_us,rt.source_wire_gbps_5us,color='purple',label='发往NIC56的15源总发送（含重传）')
        ax[0].plot(rt.end_us,rt.arrival_wire_gbps_5us,alpha=.7,label='到达目的Leaf')
        ax[0].set(title='① 实际速率：1μs计数、5μs后向平均',ylabel='Gbps',ylim=(0,max(450,ratemax*1.08)))
        ax[1].plot(st.time_us,st.pg_bytes/1024,label='Leaf7同优先级最大Ingress PG')
        ax[1].plot(st.time_us,st.xoff_bytes/1024,color='red',label='PFC XOFF (A)')
        ax[1].plot(st.time_us,st.xon_bytes/1024,color='green',ls='--',label='PFC XON (B)')
        ax[1].set(title='② 目的Leaf ingress PG与动态门限',ylabel='KiB',ylim=(-20,max(1300,pgmax*1.08)))
        ax[2].plot(st.time_us,st.egress_bytes/1024,label='Leaf→NIC56 TX积压')
        intervals = pd.read_csv(d/'NIC_PAUSE_INTERVALS.csv')
        for a,b in intervals.itertuples(index=False,name=None): ax[2].axvspan(a,b,color='orange',alpha=.15)
        if name == 'rho025':
            pts = []
            for e in c['samples']:
                pts.append((e['time_us'], e['limit_bytes']/1024 if e['observed_paused'] else np.nan))
            ax[2].step([x for x,y in pts],[y for x,y in pts],where='post',color='red',label='该PAUSE内固定的ρ水线 K')
        if name != 'b0':
            decisions = pd.read_csv(d/'TRIM_DECISIONS.csv')
            tr = decisions[decisions.trim]
            ax[2].scatter(tr.time_us,tr.queue_bytes/1024,color='crimson',marker='|',s=12,label='真实裁剪时刻',zorder=4)
        ax[2].set(title='③ TX队列；橙色背景=末跳PFC暂停',ylabel='KiB',ylim=(-20,max(1300,txmax*1.08)))
        ax[3].plot(rt.end_us,rt.consume_memory_gbps_5us,color='green',label='Host实际消费（RX记账）')
        ax[3].plot([0,129,129,end],[400,400,200,200],color='black',ls='--',label='消费能力')
        ax[3].set(title='④ 目的NIC host消费',ylabel='Gbps',ylim=(0,450))
        ax[4].plot(st.time_us,st.cwnd_bytes/1048576,color='purple',label='发往NIC56的未完成QP总cwnd')
        ax[4].plot(st.time_us,st.outstanding_accounted_bytes/1048576,color='orange',ls='--',label='未确认在途记账量')
        ax[4].set(title='⑤ 窗口与在途量（QP完成后移出窗口总和）',ylabel='MiB',ylim=(0,ymax),xlabel='仿真时间 μs')
        for a in ax:
            a.axvline(129,color='black',ls=':',lw=1)
            a.axvline(max(fcts),color='gray',ls='--',lw=1)
            a.set_xlim(0,end);a.grid(alpha=.2);a.legend(loc='upper right',ncol=2,fontsize=9)
        fig.suptitle(f'{TITLES[name]} / DCTCP-v / 16节点A2A：每对1QP×2MiB\nOS1/64NIC，α=1/16；129μs起消费400→200G；平均FCT={np.mean(fcts):.2f}μs，全部完成={max(fcts):.2f}μs',fontsize=14)
        fig.savefig(d/'FIVE_PANELS.png',dpi=160);plt.close(fig)
        record=dict(scheme=name,mean_fct_us=np.mean(fcts),all_qp_completion_us=max(fcts),
            fabric_pause_link_us=p['fabric_pause_link_us'],nic_pause_link_us=p['nic_last_hop_pause_link_us'],
            trim_packets=s['trimmed_packets'],repeat_trims=s['duplicate_trims'],
            retransmit_mib=s['retransmit_bytes']/1048576,rto=s['rto_events'],
            pg_peak_sampled_kib=st.pg_bytes.max()/1024,tx_peak_sampled_kib=st.egress_bytes.max()/1024)
        blocked = [f['fct_us'] for f in c['flows'] if f['flow'].endswith('-56')]
        healthy = [f['fct_us'] for f in c['flows'] if not f['flow'].endswith('-56')]
        record['blocked_mean_fct_us'] = np.mean(blocked)
        record['healthy_mean_fct_us'] = np.mean(healthy)
        record['healthy_completion_us'] = max(healthy)
        record['post_unpause_trims'] = c['post_unpause_trims']
        if name != 'b0':
            record['first_trim_us']=tr.time_us.min();record['last_trim_us']=tr.time_us.max()
        records.append(record)
        qp.extend(dict(scheme=name,flow=f['flow'],fct_us=f['fct_us'],completion_us=f['time_us']) for f in c['flows'])
    pd.DataFrame(records).to_csv(OUT/'RESULTS.csv',index=False)
    pd.DataFrame(qp).to_csv(OUT/'PER_QP_FCT.csv',index=False)
    m.save(OUT/'STATUS.json',dict(complete=True,points=len(CASES),same_network_as_10qp=True,
        reliable_delivery=True,resource_conservation=True,final_drained=True))
    print(pd.DataFrame(records).to_string(index=False),flush=True)



def comparison():
    plt.rcParams.update({'font.family':'Noto Sans CJK JP', 'axes.unicode_minus':False})
    rows = pd.read_csv(OUT/'RESULTS.csv')
    fig, axes = plt.subplots(5, 1, figsize=(14, 13), sharex=True, constrained_layout=True)
    colors = ['#555555', '#2878b5']
    labels = list(TITLES.values())
    for (name, _), color, label in zip(CASES.items(), colors, labels):
        st = pd.read_csv(OUT/name/'STATE_025US.csv')
        rt = pd.read_csv(OUT/name/'PLOT_RATE_1US.csv')
        axes[0].plot(rt.end_us, rt.source_wire_gbps_5us, color=color, label=label, lw=1)
        axes[1].plot(st.time_us, st.pg_bytes/1024, color=color, label=label)
        axes[1].plot(st.time_us, st.xoff_bytes/1024, color=color, ls=':', alpha=.5, lw=.7)
        axes[2].plot(st.time_us, st.egress_bytes/1024, color=color, label=label)
        axes[3].plot(rt.end_us, rt.consume_memory_gbps_5us, color=color, label=label, lw=1)
        axes[4].plot(st.time_us, st.cwnd_bytes/1048576, color=color, label=label)
    for ax, title, unit in zip(axes,
            ['源NIC总发送（1μs计数，5μs平均）', 'Ingress PG；同色虚线为各组动态XOFF',
             '目的Leaf TX积压', 'Host实际消费', '未完成QP总cwnd'],
            ['Gbps','KiB','KiB','Gbps','MiB']):
        ax.set_title(title); ax.set_ylabel(unit); ax.axvline(129, color='black', ls=':', lw=1)
        ax.set_xlim(0, math.ceil(rows.all_qp_completion_us.max()/100)*100+50); ax.grid(alpha=.2); ax.legend(ncol=2, fontsize=9)
    axes[-1].set_xlabel('仿真时间 μs')
    fig.suptitle('No Trim 和 ρ 出口门控对照：16节点A2A：每对1QP × 2MiB，129μs起NIC消费400→200G', fontsize=14)
    fig.savefig(OUT/'CONTROLS_OVERVIEW.png', dpi=160); plt.close(fig)
    lines = ['# 16节点同时A2A，每对节点1条有向QP', '',
        '节点：'+', '.join(map(str,NODES))+'；每Leaf2节点。全互联240QP，每QP2MiB，每源总30MiB，总480MiB；全部0μs启动。',
        '每源同时15QP，沿用seed41的原per-flow ECMP哈希，实际Spine见各组TRAFFIC.csv。不是逐包OPS，也不是分轮执行。',
        'OS1/64NIC，400G，α_ingress=1/16；DCTCP_variant、ECN出队标记；仅NIC56在129μs起消费400→200G，持续到完成。',
        '|方案|A2A JCT μs|受阻15流平均FCT μs|健康225流平均FCT μs|健康225流全部完成 μs|Fabric PAUSE link-μs|Trim|重传MiB|',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r, label in zip(rows.to_dict('records'), labels):
        lines.append(f"|{label}|{r['all_qp_completion_us']:.2f}|{r['blocked_mean_fct_us']:.2f}|{r['healthy_mean_fct_us']:.2f}|{r['healthy_completion_us']:.2f}|{r['fabric_pause_link_us']:.2f}|{r['trim_packets']}|{r['retransmit_mib']:.3f}|")
    for name, label in TITLES.items():
        lines += ['', '## '+label, '', f'![{label}]({name}/FIVE_PANELS.png)']
    lines += ['', '[汇总数据](RESULTS.csv) · [逐 QP FCT](PER_QP_FCT.csv)']
    (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True, help='new directory for the control replay')
    OUT = parser.parse_args().out.resolve()
    OUT.mkdir(parents=True, exist_ok=False)
    provenance()
    for name in CASES: run(name)
    figures()
    comparison()
