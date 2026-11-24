"""Two independent 32-NIC A2As (p=8), plus Websearch 50% B0 screening."""
import shutil
from pathlib import Path
import run_sustained_rho as run

PARENT = run.OUT
OUT = run.BASE / 'results/a2a32-p8-web50-20261119'


def a2a_rows():
    rows = []
    for job, offsets in [('A2A-A', range(4)), ('A2A-B', range(4, 8))]:
        ns = [16*leaf+offset for leaf in range(8) for offset in offsets]
        for shift in range(1, 32):
            for i, src in enumerate(ns):
                dst = ns[(i+shift) % 32]
                rows.append(dict(flow=f'{job}-r{shift-1}-{src}-{dst}', role='healthy',
                    communication_group=job, src=src, dst=dst, spine=run.ecmp(41, src, dst),
                    payload_bytes=1048576, start_us=50, qp_wire_pacing_gbps=400,
                    app_stage=(shift-1)//8))
    return rows


def main():
    OUT.mkdir(exist_ok=True)
    run.OUT = OUT
    if not (OUT/'FROZEN.json').exists():
        shutil.copy2(PARENT/'htsim_pretrim', OUT/'htsim_pretrim')
        identity = run.read(PARENT/'BUILD_IDENTITY.json')
        assert run.sha(OUT/'htsim_pretrim') == identity['binary_sha256']
        run.save(OUT/'BUILD_IDENTITY.json', dict(identity, source_archive=str(PARENT/'source_snapshot')))
        rows = a2a_rows()
        a = [run.make_task('a2a', name, rho, rows)
             for name, rho in [('B0', None), ('R05', .05), ('R25', .25)]]
        assert len({t['traffic_sha256'] for t in a}) == 1
        web = [dict(r, role='healthy') for r in run.generate(run.CDF.read(run.CDF_DIR/'WebSearch.txt'),
            seed=41, hosts=128, load=.5, start_us=50, duration_us=1500, name='WebSearch')]
        w = run.make_task('websearch', 'B0', None, web, 'websearch50-B0')
        tasks = [a[0], w, a[1], a[2]]
        run.save(OUT/'FROZEN.json', dict(tasks=tasks, parallelism=8, a2a_nodes_per_job=32,
            payload_per_qp=1048576, application_ceiling_gbps=400,
            websearch30_reference=str(PARENT/'websearch-B0'), source_archive=str(PARENT/'source_snapshot')))
        (OUT/'REPRODUCE.txt').write_text('\n'.join(t['command'] for t in tasks)+'\n')
        for source in (Path(__file__), run.BASE/'run_sustained_rho.py'):
            shutil.copy2(source, OUT/source.name)
    tasks = run.read(OUT/'FROZEN.json')['tasks']
    results = []
    try:
        for t in tasks:
            run.save(OUT/'PROGRESS.json', dict(completed=len(results), total=4,
                status='running', current=Path(t['directory']).name))
            r = run.observe(t, run.io.run(t))
            r['offered_load_fraction'] = .5 if t['workload']=='websearch' else None
            results.append(r)
            run.io.write_csv(OUT/'RESULTS.csv', results)
            print('DONE', Path(t['directory']).name, 'NIC', r['nic_pfc_nics'],
                  'Fabric', r['fabric_pause_link_us'], 'last_ACK', r['last_complete_us'], flush=True)
        run.save(OUT/'PROGRESS.json', dict(completed=4, total=4, status='complete'))
    except Exception as error:
        run.save(OUT/'PROGRESS.json', dict(completed=len(results), total=4,
            status='stopped', error=str(error)))
        raise


if __name__ == '__main__':
    main()
