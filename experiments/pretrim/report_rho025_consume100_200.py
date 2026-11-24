"""Six matched victim cases: B0 versus rho=.25, filling only missing 100G runs."""
import concurrent.futures
import shlex
import shutil
from pathlib import Path
from build import BASE, sha
from experiment_io import run, write_csv
from run_regular import save
from run_ingress_margin_rho import inspect
from run_dequeue_rho_matrix import read, check_task, validate_row

SOURCE = BASE / 'results/dequeue-ecn-rho-matrix-20261119'
OUT = BASE / 'results/victim-rho025-consume100-200-20261119'


def prepare():
    if (OUT / 'FROZEN.json').exists():
        return read(OUT / 'FROZEN.json')['tasks']
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ['htsim_pretrim', 'BUILD_IDENTITY.json', 'FRESH_VALIDATION.json']:
        shutil.copy2(SOURCE / name, OUT / name)
    shutil.copytree(SOURCE / 'source_snapshot', OUT / 'source_snapshot')
    tasks = []
    for prior in read(SOURCE / 'FROZEN.json')['tasks']:
        if prior['workload'] != 'victim' or prior['consume_gbps'] != 200 or prior['strategy'] not in ['B0', 'R25']:
            continue
        reuse = dict(prior, reused=True)
        check_task(reuse)
        tasks.append(reuse)
        d = OUT / ('victim-c100-d%s-%s' % (prior['pause_duration_us'], prior['strategy']))
        d.mkdir()
        shutil.copy2(Path(prior['directory']) / 'TRAFFIC.csv', d / 'TRAFFIC.csv')
        cmd = prior['argv'][:]
        cmd[0] = str(OUT / 'htsim_pretrim')
        cmd[cmd.index('--traffic-csv') + 1] = str(d / 'TRAFFIC.csv')
        cmd[cmd.index('--fault-consume-gbps') + 1] = '100'
        restored = cmd[:]
        restored[0] = prior['argv'][0]
        for flag in ['--traffic-csv', '--fault-consume-gbps']:
            restored[restored.index(flag) + 1] = prior['argv'][prior['argv'].index(flag) + 1]
        assert restored == prior['argv']
        t = dict(prior, directory=str(d), argv=cmd, command=shlex.join(cmd),
                 consume_gbps=100, reused=False, reference_directory=prior['directory'])
        check_task(t)
        save(d / 'TASK.json', t)
        tasks.append(t)
    assert len(tasks) == 12
    assert len({(t['consume_gbps'], t['pause_duration_us'], t['strategy']) for t in tasks}) == 12
    assert len({t['binary_sha256'] for t in tasks}) == 1
    save(OUT / 'FROZEN.json', dict(tasks=tasks, new=6, reused=6, seed=41, lb='ops'))
    (OUT / 'REPRODUCE.txt').write_text('\n'.join(t['command'] for t in tasks) + '\n')
    shutil.copy2(__file__, OUT / 'reproduce.py')
    return tasks


def execute(t):
    d = Path(t['directory'])
    r = read(d / 'RHO_RESULT.json') if (d / 'RHO_RESULT.json').exists() else inspect(t, run(t))
    return validate_row(t, r)


def report(rows):
    rows = sorted(rows, key=lambda r: (r['consume_gbps'], r['pause_duration_us'], r['strategy']))
    write_csv(OUT / 'ABSOLUTE_RESULTS.csv', rows)
    by = {(r['consume_gbps'], r['pause_duration_us'], r['strategy']): r for r in rows}
    lines = ['# Victim：100/200G消费受限，No Trim与ρ=0.25对照', '',
             '128 NIC / 8 Leaf / 8 Spine，受限NIC112/113；OPS，seed41，统一dctcp_variant，出队ECN。',
             '消费受限自50us开始，持续50/100/200us后恢复400G。除消费速率外，保持上一批负载、网络及协议参数。',
             'ρ=0.25为Ingress-margin水线：K=floor[0.25×max(0,min_i(XOFF_i−I_i))/(1+1/8)]，不加q_j，且只对实际NIC PAUSE出口启用。',
             '复用同构建200G的6点；新增100G的6点。已验证%d/12点。' % len(rows), '']
    compact = []
    for metric, title, unit in [
        ('a2a_b_jct_us', 'A2A-B完整通信完成时间', 'μs'),
        ('fabric_pause_link_us', 'Fabric PAUSE', 'link-μs')]:
        lines += ['## ' + title, '', '|NIC消费速率(Gbps)|持续时间(μs)|No Trim (' + unit + ')|ρ=0.25 (' + unit + ')|减少比例|',
                  '|---|---|---|---|---|']
        for c in [100, 200]:
            for dur in [50, 100, 200]:
                b = by.get((c, dur, 'B0'), {}).get(metric)
                t = by.get((c, dur, 'R25'), {}).get(metric)
                pct = 100 * (b - t) / b if b is not None and t is not None and b > 0 else None
                values = [str(c), str(dur), '待完成' if b is None else '%.2f' % b,
                          '待完成' if t is None else '%.2f' % t,
                          'NA' if pct is None else '%.2f%%' % pct]
                lines.append('|' + '|'.join(values) + '|')
        lines += ['']
    for c in [100, 200]:
        for dur in [50, 100, 200]:
            r = dict(consume_gbps=c, duration_us=dur)
            for strategy in ['B0', 'R25']:
                for metric in ['a2a_b_jct_us', 'fabric_pause_link_us']:
                    r[strategy + '_' + metric] = by.get((c, dur, strategy), {}).get(metric)
            compact.append(r)
    write_csv(OUT / 'A2AB_FABRIC_PAUSE.csv', compact)
    lines += ['## 统计口径', '',
              '- A2A-B是全部健康成员的完整Job JCT，不是逐流平均FCT。',
              '- Fabric PAUSE为各上游链路有效暂停区间合并后再求和，不含Leaf→NIC直接暂停；不是全网时间并集。',
              '- 该Fabric总量既可能包含NIC反压传播，也可能包含恢复后的Leaf Incast拥塞；本表没有把两者做因果拆分，不能全部标成NIC-origin扩散。',
              '- 只提供seed41的配对结果，不作多seed统计结论。', '']
    if len(rows) == 12:
        lines += ['全部12点通过唯一可靠交付、物理资源守恒和最终排空检查；未完成流0。',
                  'RTO总数%d；metadata拒收总数%d。' %
                  (sum(r['rto_events'] for r in rows), sum(r['metadata_rejections'] for r in rows)), '']
    (OUT / 'A2AB_FABRIC_PAUSE.md').write_text('\n'.join(lines) + '\n')


def main():
    tasks = prepare()
    rows = [execute(t) for t in tasks if t['reused']]
    report(rows)
    save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=12, status='running'))
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            jobs = {pool.submit(execute, t): t for t in tasks if not t['reused']}
            for f in concurrent.futures.as_completed(jobs):
                rows.append(f.result())
                report(rows)
                save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=12,
                     status='complete' if len(rows) == 12 else 'running'))
                print('DONE', len(rows), jobs[f]['pause_duration_us'], jobs[f]['strategy'], flush=True)
    except Exception as e:
        save(OUT / 'PROGRESS.json', dict(completed=len(rows), total=12, status='failed', error=str(e)))
        raise
    assert len(rows) == 12
    save(OUT / 'FINAL_VALIDATION.json', dict(points=12, new=6, reused=6, unique_delivery=True,
         physical_valid=True, final_drained=True, incomplete_flows=0,
         binary_sha256=sha(OUT / 'htsim_pretrim')))


if __name__ == '__main__':
    main()
