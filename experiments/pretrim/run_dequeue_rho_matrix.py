"""Frozen dequeue-ECN B0/R05/R15/R25 replay; no simulator changes."""
import concurrent.futures
import csv
import json
import os
import shlex
import shutil
from pathlib import Path

from build import BASE, sha
from experiment_io import run, write_csv
from run_regular import save
from run_ingress_margin_rho import inspect
import run_victim_rho_dequeue_ecn as validated

OUT = BASE / 'results/dequeue-ecn-rho-matrix-20261119'
SOURCE = BASE / 'results/victim-rho-dequeue-ecn-20261119'
OLD = BASE / 'results/immediate-gamma-matrix-20261110'
STRATEGIES = [('B0', None), ('R05', .05), ('R15', .15), ('R25', .25)]
METRICS = [
    ('a2a_a_jct_us', 'A2A-A完整JCT(us)，包含受阻NIC'),
    ('a2a_b_jct_us', 'A2A-B完整JCT(us)，全部健康NIC'),
    ('fabric_pause_link_us', 'Fabric PAUSE(link-us)，不含Leaf→NIC暂停'),
    ('victim_short_mean_us', '受害短流平均FCT(us)'),
    ('victim_long_mean_us', '受害长流平均FCT(us)'),
    ('blocked_long_mean_us', '受阻长流平均FCT(us)，目的NIC112/113'),
    ('blocked_short_mean_us', '受阻短流平均FCT(us)，目的NIC112/113'),
    ('trimmed_packets', 'Trim包数'), ('duplicate_trims', '重复Trim次数'),
    ('retransmit_bytes', '重传字节'), ('rto_events', 'RTO次数'),
    ('metadata_rejections', 'Metadata拒收'),
    ('leaf_xoff_count', 'Leaf ingress XOFF次数'),
    ('spine_xoff_count', 'Spine ingress XOFF次数'),
    ('makespan_us', '整体Makespan(us)'),
]


def read(p):
    return json.loads(p.read_text())


def option(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def check_task(t):
    cmd = t['argv']
    assert option(cmd, '--topology-profile') == 'leaf8x16'
    assert option(cmd, '--pause-nics') == '112,113'
    assert option(cmd, '--hybrid-common-cc') == 'dctcp_variant'
    assert option(cmd, '--pretrim-flow-control') == 'off'
    assert option(cmd, '--fault-start-us') == '50'
    assert '--trim-adaptive-gamma' not in cmd
    assert sha(Path(t['directory']) / 'TRAFFIC.csv') == t['traffic_sha256']
    if t['rho'] is None:
        assert option(cmd, '--trim-threshold') == 'off'
        assert '--trim-ingress-rho' not in cmd
    else:
        assert float(option(cmd, '--trim-ingress-rho')) == t['rho']
    assert sha(cmd[0]) == t['binary_sha256']


def prepare():
    if (OUT / 'FROZEN.json').exists():
        return read(OUT / 'FROZEN.json')['tasks']
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ['htsim_pretrim', 'BUILD_IDENTITY.json', 'VALIDATION.json', 'TEST_RESULTS.txt']:
        shutil.copy2(SOURCE / name, OUT / name)
    shutil.copytree(SOURCE / 'source_snapshot', OUT / 'source_snapshot')
    tasks = []
    for prior in read(SOURCE / 'FROZEN.json')['tasks']:
        if prior['strategy'] not in dict(STRATEGIES):
            continue
        d = OUT / Path(prior['directory']).name
        shutil.copytree(prior['directory'], d)
        t = dict(prior, directory=str(d), reused=True, reused_from=prior['directory'])
        # Original TASK/RUN retain their true historical execution paths.
        save(d / 'REUSE.json', t)
        check_task(t)
        tasks.append(t)
    assert len(tasks) == 24
    bases = [t for t in read(OLD / 'FROZEN.json')['tasks']
             if t['workload'] == 'permutation' and t['strategy'] == 'B0']
    assert len(bases) == 12
    for prior in bases:
        for strategy, rho in STRATEGIES:
            d = OUT / ('permutation-c%s-d%s-%s' %
                       (prior['consume_gbps'], prior['pause_duration_us'], strategy))
            d.mkdir()
            shutil.copy2(Path(prior['directory']) / 'TRAFFIC.csv', d / 'TRAFFIC.csv')
            cmd = prior['argv'].copy()
            cmd[0] = str(OUT / 'htsim_pretrim')
            cmd[cmd.index('--traffic-csv') + 1] = str(d / 'TRAFFIC.csv')
            if rho is not None:
                cmd[cmd.index('--trim-threshold') + 1] = '100'
                cmd += ['--trim-ingress-rho', str(rho)]
            # Verify no other parameter changed from frozen historical input.
            normalized = cmd[:]
            normalized[0] = prior['argv'][0]
            normalized[normalized.index('--traffic-csv') + 1] = option(prior['argv'], '--traffic-csv')
            if rho is not None:
                normalized = normalized[:-2]
                normalized[normalized.index('--trim-threshold') + 1] = 'off'
            assert normalized == prior['argv']
            t = dict(prior, directory=str(d), argv=cmd, command=shlex.join(cmd),
                     strategy=strategy, rho=rho, gamma=None, reused=False,
                     binary_sha256=sha(cmd[0]), trim_threshold_kib=None if rho is None else 100,
                     reference_directory=prior['directory'], nack_semantics='ordinary')
            check_task(t)
            save(d / 'TASK.json', t)
            tasks.append(t)
    assert len(tasks) == 72
    assert len({(t['workload'], t['consume_gbps'], t['pause_duration_us'], t['strategy']) for t in tasks}) == 72
    assert len({t['binary_sha256'] for t in tasks}) == 1
    snap = OUT / 'analysis_snapshot'
    snap.mkdir()
    for name in ['run_dequeue_rho_matrix.py', 'run_victim_rho_dequeue_ecn.py',
                 'run_ingress_margin_rho.py', 'experiment_io.py', 'trace_audit.py',
                 'run_regular.py', 'run_gamma005.py', 'run_adaptive_permutation.py', 'build.py']:
        shutil.copy2(BASE / name, snap / name)
    save(OUT / 'FROZEN.json', dict(tasks=tasks, points=72, reused=24, new=48,
                                  strategies=STRATEGIES, seed=41, lb='ops', workers=4))
    (OUT / 'REPRODUCE.txt').write_text('\n'.join(t['command'] for t in tasks) + '\n')
    return tasks


def validate_row(t, r):
    d = Path(t['directory'])
    assert read(d / 'PROCESS_STATUS.json')['exit_code'] == 0
    assert r['status'] == 'complete_valid'
    assert all(r[k] for k in ['unique_delivery', 'physical_valid', 'final_drained'])
    assert r['incomplete_flows'] == 0
    config = next(x for x in read(d / 'RESOLVED_CONFIG.json') if x['event'] == 'resolved_config')
    assert config['ecn_queue_sample'] == 'post_dequeue_data_memory_bytes'
    assert config['nic_count'] == 128
    native = read(d / 'NATIVE_SUMMARIES.json')
    b = native['budget_status']
    assert b['run_valid'] and b['final_drained'] and b['headroom_violations'] == 0
    assert b['admission_drops'] == 0
    assert native['summary']['delivered_unique_bytes'] == native['summary']['offered_bytes']
    r.update(reused=t['reused'], source_directory=t.get('reused_from', str(d)),
             archived_directory=str(d), ecn_queue_sample=config['ecn_queue_sample'])
    return r


def execute(t):
    d = Path(t['directory'])
    if (d / 'RHO_RESULT.json').exists():
        return validate_row(t, read(d / 'RHO_RESULT.json'))
    return validate_row(t, inspect(t, run(t)))


def report(rows):
    rows = sorted(rows, key=lambda r: (r['workload'], r['consume_gbps'], r['pause_duration_us'], r['rho'] or 0))
    write_csv(OUT / 'RESULTS.csv', rows)
    by = {(r['workload'], r['consume_gbps'], r['pause_duration_us'], r['strategy']): r for r in rows}
    lines = ['# 出队ECN：128 NIC、双受限NIC的Victim与Permutation对照', '',
             '已验证完成 %d/72 点。OPS，seed41；B0 / ρ=0.05 / 0.15 / 0.25。' % len(rows), '',
             'ρ为Ingress-margin策略，不是旧COMPARISON.md的shared-buffer γ。',
             'K=floor[ρ×max(0,min_i(XOFF_i−I_i))/(1+1/8)]，不加q_j。实际NIC PAUSE实时门控，每包入队前读取margin；q_j+packet_memory>K时裁剪。',
             'ECN在真实出队时按出队后剩余数据队列标记；NACK保持普通降窗；FC关闭。',
             '128 NIC / 8 Leaf / 8 Spine；alpha=1/8，不沿用单长流诊断中的1/16或64节点拓扑。',
             'NIC112/113自50us起降至表中消费速率，指定时长后恢复400G。所有流量输入及显式参数沿用旧实验。',
             '复用同一出队ECN+ρ构建的24点Victim，新增48点Permutation；无旧入队ECN数据混入B0。',
             'Fabric PAUSE为链路暂停时长之和，不含Leaf→NIC直接暂停，也不是全网时间并集。NA表示未完成/无对应字段，不写零。', '',
             '注：这是旧负载的精确复跑，保留其每QP应用速率和业务大小；不代表后来长流或无限制单QP压力实验。', '']
    lines += ['## 实际输入负载（CSV逐条核验）', '',
              '|负载|通信组|QP数|每QP Payload字节|应用pacing上限Gbps|开始时间us|',
              '|---|---|---|---|---|---|']
    workload_rows = []
    for w in ['victim', 'permutation']:
        d = next(OUT.glob(w + '-*-B0'))
        with (d / 'TRAFFIC.csv').open() as f:
            traffic = list(csv.DictReader(f))
        for group in sorted({x['communication_group'] for x in traffic}):
            subset = [x for x in traffic if x['communication_group'] == group]
            z = dict(workload=w, communication_group=group, qp_count=len(subset),
                     payload_bytes=sum(int(x['payload_bytes']) for x in subset),
                     source_nics=';'.join(map(str, sorted({int(x['src']) for x in subset}))),
                     destination_nics=';'.join(map(str, sorted({int(x['dst']) for x in subset}))))
            workload_rows.append(z)
            vals = [w, group, str(len(subset))]
            for field in ['payload_bytes', 'qp_wire_pacing_gbps', 'start_us']:
                vals.append('/'.join(sorted({x[field] for x in subset}, key=float)))
            lines.append('|' + '|'.join(vals) + '|')
    lines += ['', '上述pacing上限是冻结输入CSV原值，不是本轮新增限制。Victim共658 QP；Permutation共128 QP。', '']
    write_csv(OUT / 'WORKLOAD_SUMMARY.csv', workload_rows)
    pairs = []
    for w in ['victim', 'permutation']:
        write_csv(OUT / (w.upper() + '_RESULTS.csv'), [r for r in rows if r['workload'] == w])
        metrics = METRICS if w == 'victim' else [
            ('blocked_mean_fct_us', '受阻两流平均FCT(us)'),
            ('healthy_mean_fct_us', '健康126流平均FCT(us)'),
            ('communication_time_us', '整体通信完成时间(us)'),
        ] + [x for x in METRICS if x[0] in ['fabric_pause_link_us', 'trimmed_packets', 'duplicate_trims',
                'retransmit_bytes', 'rto_events', 'metadata_rejections', 'leaf_xoff_count', 'spine_xoff_count']]
        for metric, title in metrics:
            lines += ['## ' + w + ' ' + title, '', '|消费Gbps|持续us|B0|ρ0.05|ρ0.15|ρ0.25|', '|---|---|---|---|---|---|']
            for c in ([0, 200] if w == 'victim' else [300, 200, 100, 0]):
                for dur in ([50, 100, 200] if w == 'victim' else [100, 200, 400]):
                    vals = [by.get((w, c, dur, s), {}).get(metric) for s, _ in STRATEGIES]
                    lines.append('|' + '|'.join([str(c), str(dur)] + ['NA' if v is None else '%.2f' % v for v in vals]) + '|')
            lines += ['']
        for r in rows:
            if r['workload'] != w or r['strategy'] == 'B0':
                continue
            base = by.get((w, r['consume_gbps'], r['pause_duration_us'], 'B0'))
            if base is None:
                continue
            p = {k: r[k] for k in ['workload', 'consume_gbps', 'pause_duration_us', 'strategy', 'rho']}
            for metric, _ in metrics:
                a, b = base.get(metric), r.get(metric)
                if a is not None and b is not None:
                    p[metric + '_B0'] = a
                    p[metric + '_treatment'] = b
                    p[metric + '_delta'] = b - a
                    p[metric + '_improvement_pct'] = 100 * (a - b) / a if a else None
            pairs.append(p)
    write_csv(OUT / 'PAIRED_RESULTS.csv', pairs)
    if len(rows) == 72:
        lines += ['## 完成性与数据文件', '',
                  '- 72点全部唯一可靠交付、资源守恒、最终排空；未完成流0。',
                  '- RTO总计%d；Metadata拒收总计%d。' %
                  (sum(r['rto_events'] for r in rows), sum(r['metadata_rejections'] for r in rows)),
                  '- RESULTS.csv：72点绝对结果；VICTIM_RESULTS.csv / PERMUTATION_RESULTS.csv：分负载结果。',
                  '- PAIRED_RESULTS.csv：同负载、消费率、持续时间和seed配对；delta=方案−B0，improvement_pct正值表示该指标减少。B0为0时比例留空。',
                  '- ALL_FLOWS.csv：所有逐流完成时间；每点目录保存原始Trace、PFC、PG、资源和运行退出状态。',
                  '- REPRODUCE.txt：当前归档目录的复现命令；ORIGINAL_COMMANDS.txt保留原运行路径。',
                  '- 这是seed41机制/性能复跑，不是多seed置信区间结论。', '']
    (OUT / 'COMPARISON.md').write_text('\n'.join(lines) + '\n')


def main():
    tasks = prepare()
    # Run tests and disabled-policy event-equivalence on this frozen copy too.
    validated.OUT = OUT
    if not (OUT / 'FRESH_VALIDATION.json').exists():
        original = OUT / 'VALIDATION.json'
        original.rename(OUT / 'PRIOR_VALIDATION.json')
        validated.validate(tasks)
        shutil.copy2(OUT / 'VALIDATION.json', OUT / 'FRESH_VALIDATION.json')
    rows = [execute(t) for t in tasks if t['reused']]
    report(rows)
    save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=72, reused=24, status='running'))
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {pool.submit(execute, t): t for t in tasks if not t['reused']}
            for f in concurrent.futures.as_completed(jobs):
                t = jobs[f]
                rows.append(f.result())
                report(rows)
                save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=72, reused=24,
                     status='complete' if len(rows) == 72 else 'running'))
                print('DONE', len(rows), t['workload'], t['consume_gbps'], t['pause_duration_us'], t['strategy'], flush=True)
    except Exception as e:
        save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=72, status='failed', error=str(e)))
        raise
    assert len(rows) == 72
    save(OUT / 'FINAL_VALIDATION.json', dict(points=72, reused=24, new=48,
         unique_delivery=True, physical_valid=True, final_drained=True,
         incomplete_flows=0, binary_sha256=sha(OUT / 'htsim_pretrim')))
    print('COMPLETE_VALID', len(rows), flush=True)


if __name__ == '__main__':
    main()
