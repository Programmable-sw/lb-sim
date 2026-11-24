"""Frozen 128-host victim replay: dequeue ECN, original rho policy, six new B0 controls."""
import concurrent.futures
import csv
import gzip
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path
from build import BASE, ROOT, sha
from experiment_io import run, write_csv
from run_regular import save
from run_ingress_margin_rho import inspect, METRICS

OUT=BASE/'results/victim-rho-dequeue-ecn-20261119'
OLD=BASE/'results/ingress-margin-rho-20261118'
LATEST=BASE/'results/dequeue-ecn-default-20261119/after'


def read(p):return json.loads(p.read_text())


def prepare():
    if (OUT/'FROZEN.json').exists():return read(OUT/'FROZEN.json')['tasks']
    src=OUT/'source_snapshot';binary=OUT/'htsim_pretrim'
    identity=dict(binary_sha256=sha(binary),library_sha256=sha(ROOT/'sim/libhtsim.a'),
                  ecn_reference_binary_sha256=sha(LATEST/'htsim_pretrim'),
                  source_files={str(p.relative_to(src)):sha(p)for p in src.rglob('*')if p.is_file()},
                  ecn_queue_sample='post_dequeue_data_memory_bytes',rho_semantics='real_time_pause_gated_absolute_threshold')
    save(OUT/'BUILD_IDENTITY.json',identity)
    priors=[t for t in read(OLD/'FROZEN.json')['tasks']if t['workload']=='victim']
    priors += [t for t in read(BASE/'results/immediate-gamma-matrix-20261110/FROZEN.json')['tasks']if t['workload']=='victim' and t['strategy']=='B0']
    assert len(priors)==36
    tasks=[]
    for prior in priors:
        strategy=prior['strategy'];c=prior['consume_gbps'];duration=prior['pause_duration_us']
        d=OUT/f'victim-c{c}-d{duration}-{strategy}';d.mkdir()
        shutil.copy2(Path(prior['directory'])/'TRAFFIC.csv',d/'TRAFFIC.csv')
        assert sha(d/'TRAFFIC.csv')==prior['traffic_sha256']
        cmd=prior['argv'].copy();cmd[0]=str(binary);cmd[cmd.index('--traffic-csv')+1]=str(d/'TRAFFIC.csv')
        t=dict(prior,directory=str(d),argv=cmd,command=shlex.join(cmd),binary_sha256=identity['binary_sha256'],
               reference_directory=prior['directory'],nack_semantics='ordinary',rho=prior.get('rho'),gamma=None,
               ecn_queue_sample=identity['ecn_queue_sample'])
        # All CLI options other than binary/traffic path are exactly preserved.
        assert cmd[1:cmd.index('--traffic-csv')]==prior['argv'][1:prior['argv'].index('--traffic-csv')]
        assert cmd[cmd.index('--traffic-csv')+2:]==prior['argv'][prior['argv'].index('--traffic-csv')+2:]
        save(d/'TASK.json',t);tasks.append(t)
    tasks.sort(key=lambda t:(t['pause_duration_us']!=200,t['consume_gbps'],t['pause_duration_us'],t['rho']is not None,t['rho']or 0))
    save(OUT/'FROZEN.json',dict(tasks=tasks,hosts=128,points=36,rhos=[.05,.1,.15,.2,.25],seed=41,lb='ops',workers=4,
                              scope='30 original victim rho points plus six matched dequeue-ECN B0 controls'))
    snap=OUT/'analysis_snapshot';snap.mkdir()
    for name in ['run_victim_rho_dequeue_ecn.py','experiment_io.py','trace_audit.py','run_regular.py','run_ingress_margin_rho.py','run_gamma005.py','run_adaptive_permutation.py','build.py']:
        shutil.copy2(BASE/name,snap/name)
    return tasks


def validate(tasks):
    if (OUT/'VALIDATION.json').exists():return
    os.environ['TEST_BINARY']=str(OUT/'htsim_pretrim');suite=unittest.TestSuite()
    for name in ['test_dequeue_ecn','test_ingress_margin_integration']:
        spec=importlib.util.spec_from_file_location(name,BASE/'tests'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        if hasattr(m,'BIN'):m.BIN=OUT/'htsim_pretrim'
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(m))
    with (OUT/'TEST_RESULTS.txt').open('w')as f:result=unittest.TextTestRunner(stream=f,verbosity=2).run(suite)
    assert result.wasSuccessful(), 'Read TEST_RESULTS.txt'
    # Disabled rho must leave the new official ECN default unchanged, event for event.
    t=next(t for t in tasks if t['strategy']=='B0' and t['consume_gbps']==0 and t['pause_duration_us']==200)
    hashes=[]
    for binary in [LATEST/'htsim_pretrim',OUT/'htsim_pretrim']:
        cmd=t['argv'].copy();cmd[0]=str(binary);h=hashlib.sha256();n=0
        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        for l in p.stdout:h.update(l.encode());n+=1
        assert p.wait()==0,p.stderr.read();hashes.append(dict(binary=str(binary),digest=h.hexdigest(),events=n))
    assert hashes[0]['digest']==hashes[1]['digest'],hashes
    save(OUT/'VALIDATION.json',dict(tests_run=result.testsRun,tests_passed=True,disabled_policy_events_identical=hashes))


def report(rows):
    rows=sorted(rows,key=lambda r:(r['consume_gbps'],r['pause_duration_us'],r['rho']is not None,r['rho']or 0))
    write_csv(OUT/'RESULTS.csv',rows)
    old={};paired=[]
    for r in rows:
        p=Path(r['reference_directory'])
        z=read(p/('RHO_RESULT.json'if (p/'RHO_RESULT.json').exists()else'PILOT_RESULT.json'))
        key=(r['consume_gbps'],r['pause_duration_us'],r['strategy']);old[key]=z
        pair={k:r[k]for k in ['consume_gbps','pause_duration_us','strategy','rho']}
        for metric in METRICS:
            if r.get(metric)is not None and z.get(metric)is not None:
                pair[metric+'_old']=z[metric];pair[metric+'_new']=r[metric];pair[metric+'_delta']=r[metric]-z[metric]
        paired.append(pair)
    write_csv(OUT/'OLD_VS_NEW.csv',paired)
    by={(r['consume_gbps'],r['pause_duration_us'],r['strategy']):r for r in rows}
    strategies=['B0','R05','R10','R15','R20','R25']
    lines=['# 出队ECN：128主机victim与ρ水线复跑','',f'完成并验证 {len(rows)}/36 点；OPS，seed41。消费0/200Gbps，持续50/100/200us，ρ=.05/.10/.15/.20/.25，另含6个同构建B0。',
           '', 'K=floor(ρ×max(0,min(XOFF−PG占用))/(1+1/8))。实时PAUSE门控、逐包读取margin、绝对水线不加q；沿用旧CSV与显式参数。',
           'ECN改为出口实际开始发送时、出队后的剩余数据队列标记；每次出队使用新随机样本。旧结果不覆盖。','']
    titles=[('a2a_a_jct_us','A2A-A JCT (us)'),('a2a_b_jct_us','A2A-B JCT (us)'),('victim_long_mean_us','受害长流平均FCT (us)'),('victim_short_mean_us','受害短流平均FCT (us)'),('blocked_long_mean_us','受阻长流平均FCT (us)'),('blocked_short_mean_us','受阻短流平均FCT (us)'),('fabric_pause_link_us','Fabric PFC暂停 (link-us)'),('trimmed_packets','Trim次数'),('duplicate_trims','重复Trim次数'),('retransmit_bytes','重传字节')]
    for metric,title in titles:
        lines+=['## '+title,'','|消费Gbps|持续us|B0|ρ.05|ρ.10|ρ.15|ρ.20|ρ.25|','|---|---|---|---|---|---|---|---|']
        for c in [0,200]:
            for dur in [50,100,200]:
                vals=[by.get((c,dur,s),{}).get(metric)for s in strategies]
                lines.append('|'+ '|'.join([str(c),str(dur)]+['待完成'if v is None else f'{v:.2f}'for v in vals])+'|')
        lines.append('')
    lines+=['## 同策略旧ECN→新ECN','', '|消费|持续|策略|受阻长流FCT 旧→新|受阻短流FCT 旧→新|Fabric暂停 旧→新|','|---|---|---|---|---|---|']
    for r in rows:
        z=old[(r['consume_gbps'],r['pause_duration_us'],r['strategy'])]
        v=[]
        for k in ['blocked_long_mean_us','blocked_short_mean_us','fabric_pause_link_us']:
            v.append(f'{z[k]:.2f} → {r[k]:.2f}' if k in z and k in r else 'NA')
        lines.append('|'+ '|'.join([str(r['consume_gbps']),str(r['pause_duration_us']),r['strategy']]+v)+'|')
    (OUT/'COMPARISON.md').write_text('\n'.join(lines)+'\n')


def execute(t):
    d=Path(t['directory'])
    if (d/'RHO_RESULT.json').exists():return read(d/'RHO_RESULT.json')
    r=inspect(t,run(t));r['reference_directory']=t['reference_directory']
    configs=read(d/'RESOLVED_CONFIG.json');c=next(e for e in configs if e['event']=='resolved_config')
    assert c['ecn_queue_sample']=='post_dequeue_data_memory_bytes' and c['nic_count']==128
    n=read(d/'NATIVE_SUMMARIES.json');s=n['summary'];b=n['budget_status']
    assert b['run_valid'] and b['final_drained'] and b['headroom_violations']==0 and b['admission_drops']==0
    assert s['control_drops']==0 and s['control_process_dropped']==0
    r['ecn_queue_sample']=c['ecn_queue_sample'];save(d/'RHO_RESULT.json',r);return r


def main():
    tasks=prepare();validate(tasks);rows=[]
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4)as pool:
            futures={pool.submit(execute,t):t for t in tasks}
            for future in concurrent.futures.as_completed(futures):
                t=futures[future];r=future.result();rows.append(r);report(rows)
                save(OUT/'PROGRESS.json',dict(completed=len(rows),total=len(tasks),status='complete'if len(rows)==len(tasks)else'running'))
                print('DONE',len(rows),t['strategy'],t['consume_gbps'],t['pause_duration_us'],flush=True)
    except Exception as e:
        save(OUT/'PROGRESS.json',dict(completed=len(rows),total=len(tasks),status='failed',error=str(e)));raise
    assert len(rows)==36
    print('COMPLETE_VALID',len(rows),flush=True)

if __name__=='__main__':main()
