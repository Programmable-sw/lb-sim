"""Read-only simulator baseline audit: frozen ECMP versus OPS, fault/no fault."""
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'experiments/pretrim/results'
OUT = BASE / 'a2a-ops-nofault-audit-20261128'
REFS = {
    '1to1': BASE / 'single-qp-four-ideal-gates-20261127/b0',
    '4a2a': BASE / 'a2a4-pair1qp-four-gates-20261127/b0',
    '16a2a': BASE / 'a2a16-pair1qp-four-gates-20261127/b0',
}

def read(p):
    return json.loads(p.read_text())

def save(p, obj):
    p.write_text(json.dumps(obj, indent=2)+'\n')

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def collect(d, scale, lb, fault, reused=False):
    checks, flows, xoffs, cfg, paths = {}, [], [], [], {}
    peak_pg = peak_tx = 0
    with gzip.open(d/'trace.jsonl.gz', 'rt') as f:
        for line in f:
            e = json.loads(line)
            k = e['event']
            if k in ('summary', 'budget_status', 'pause_summary', 'resolved_config'):
                checks[k] = e
            if k == 'flow_complete': flows.append(e)
            if k == 'switch_mmu_xoff': xoffs.append(e)
            if k in ('window_cc_profile', 'hybrid_qp_config', 'artifact_qp_initial_config'):
                cfg.append(e)
            if k in ('protocol_path_select', 'ops_entropy_select'):
                paths.setdefault(e['flow'], set()).add(e['path'])
            if k == 'sf_state':
                peak_pg = max(peak_pg, e['pg_bytes'])
                peak_tx = max(peak_tx, e['egress_bytes'])
    s, b, p, c = (checks[k] for k in ('summary','budget_status','pause_summary','resolved_config'))
    for k in ('run_valid','reliable_delivery','receiver_delivery_valid','final_drained'):
        assert b[k], (d,k)
    assert s['offered_bytes'] == s['delivered_unique_bytes']
    assert s['incomplete_flows'] == s['trimmed_packets'] == s['mmu_budget_violations'] == 0
    assert c['lb'] == lb and c['rx_mode'] == ('pause' if fault else 'normal')
    assert c['dynamic_xoff_formula'] == '8192+shared_free/16'
    assert c['ecn_queue_sample'] == 'post_dequeue_data_memory_bytes'
    assert len(flows) == {'1to1':1,'4a2a':12,'16a2a':240}[scale]
    dispatch = [e for e in cfg if e['event'] == 'hybrid_qp_config']
    assert len(dispatch) == len(flows)
    assert all(e['lb'] == lb and e['cc'] == 'dctcp_variant' for e in dispatch)
    if lb == 'ops':
        assert len(paths) == len(flows) and all(len(v) == 8 for v in paths.values())
    if paths:
        assert all(len(v) == 1 for v in paths.values()) if lb == 'ecmp' else any(len(v) > 1 for v in paths.values())
    traffic = {r['flow']:r for r in csv.DictReader((d/'TRAFFIC.csv').open())}
    target = [e['fct_us'] for e in flows if int(traffic[e['flow']]['dst']) == 56]
    result = dict(scale=scale,lb=lb,fault=fault,reused=reused,jct_us=max(e['time_us'] for e in flows),
        target_mean_fct_us=sum(target)/len(target),fabric_pause_link_us=p['fabric_pause_link_us'],
        fabric_links=p['fabric_affected_links'],nic_pause_link_us=p['nic_last_hop_pause_link_us'],
        source_pause_link_us=p['source_nic_pause_link_us'],first_fabric_xoff_us=s['fabric_first_xoff_us'],
        target_leaf_max_pg_kib=peak_pg/1024,target_tx_peak_kib=peak_tx/1024,
        trim=s['trimmed_packets'],rto=s['rto_events'],retransmit_bytes=s['retransmit_bytes'],
        reliable=True,resource_valid=True,drained=True,directory=str(d),
        logged_path_flows=len(paths),max_logged_paths_per_qp=max(map(len,paths.values()),default=0))
    return result, dict(checks=checks,flows=flows,xoffs=xoffs,cc_and_dispatch=cfg,
                        paths={k:sorted(v) for k,v in paths.items()})

def run(item):
    scale, lb, fault = item
    ref = REFS[scale]
    d = OUT / f'{scale}-{lb}-{"fault" if fault else "nofault"}'
    if (d/'RESULT.json').exists():
        task = read(d/'TASK.json')
        assert sha(task['argv'][0]) == task['binary_sha256']
        result, detail = collect(d,scale,lb,fault)
        save(d/'CHECK.json',detail); save(d/'RESULT.json',result)
        return result
    d.mkdir(parents=True, exist_ok=False)
    (d/'TRAFFIC.csv').write_bytes((ref/'TRAFFIC.csv').read_bytes())
    task = read(ref/'TASK.json')
    argv = task['argv'][:]
    assert sha(argv[0]) == task['binary_sha256']
    for flag, value in {'--lb':lb,'--rx-mode':'pause' if fault else 'normal','--traffic-csv':str(d/'TRAFFIC.csv')}.items():
        argv[argv.index(flag)+1] = value
    save(d/'TASK.json',dict(argv=argv,binary_sha256=sha(argv[0]),traffic_sha256=sha(d/'TRAFFIC.csv'),reference=str(ref)))
    (d/'REPRODUCE.txt').write_text(shlex.join(argv)+'\n')
    env = os.environ.copy(); env.pop('SINGLE_FLOW_OBSERVER_OFF',None)
    with gzip.open(d/'trace.jsonl.gz','wt',compresslevel=1) as out, (d/'stderr.txt').open('w') as err:
        proc = subprocess.Popen(['/usr/bin/time','-o',str(d/'RESOURCE.txt'),'-f','wall_s=%e\nuser_s=%U\nmax_rss_kib=%M']+argv,
                                cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=err,text=True)
        for line in proc.stdout: out.write(line)
        code = proc.wait()
    save(d/'PROCESS_STATUS.json',dict(exit_code=code))
    assert code == 0, (d/'stderr.txt').read_text()
    result, detail = collect(d,scale,lb,fault)
    save(d/'CHECK.json',detail); save(d/'RESULT.json',result)
    print(json.dumps(result),flush=True)
    return result

def main():
    OUT.mkdir(exist_ok=True)
    jobs = [(scale,lb,fault) for scale in REFS for lb,fault in [('ecmp',False),('ops',False),('ops',True)]]
    with ThreadPoolExecutor(max_workers=2) as pool: results = list(pool.map(run,jobs))
    for scale,ref in REFS.items(): results.append(collect(ref,scale,'ecmp',True,True)[0])
    results.sort(key=lambda r:(r['scale'],r['lb'],r['fault']))
    with (OUT/'RESULTS.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    save(OUT/'STATUS.json',dict(completed_new=9,reused=3,all_checks_pass=True))

if __name__ == '__main__': main()
