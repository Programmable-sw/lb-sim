"""Archive the dequeue ECN build and regenerate validated micro-test fixtures.

Not a performance matrix. Old source, binary and fixture outputs are retained.
"""
import gzip
import json
import shutil
import subprocess
from pathlib import Path
from build import BASE, BIN, ROOT, SRC, sha

OUT=BASE/'results/dequeue-ecn-default-20261119'


def main():
    identity=json.loads((BASE/'.build/BUILD_IDENTITY.json').read_text())
    assert sha(BIN)==identity['binary_sha256']
    assert all(sha(SRC/n)==h for n,h in identity['source_files'].items())
    old_fixtures=OUT/'before/fixtures';old_fixtures.mkdir(exist_ok=True)
    records=[]
    for lb in ('ops','mprdma','reps'):
        path=BASE/'tests/fixtures'/f'{lb}.json'
        assert not (old_fixtures/path.name).exists(), 'Do not overwrite original fixtures'
        shutil.copy2(path,old_fixtures/path.name)
        fixture=json.loads(path.read_text());args=list(fixture['args'])
        args[args.index('--traffic-csv')+1]=str(BASE/'tests/fixtures/reliability.csv')
        p=subprocess.run([str(BIN)]+args,cwd=ROOT,capture_output=True,text=True,timeout=120)
        assert p.returncode==0,p.stderr
        events=[json.loads(l) for l in p.stdout.splitlines()]
        budget=next(e for e in events if e['event']=='budget_status')
        summary=next(e for e in events if e['event']=='summary')
        config=next(e for e in events if e['event']=='resolved_config')
        assert budget['run_valid'] and budget['reliable_delivery'] and budget['final_drained']
        assert summary['offered_bytes']==summary['delivered_unique_bytes']
        assert summary['incomplete_flows']==0
        assert config['ecn_queue_sample']=='post_dequeue_data_memory_bytes'
        assert len([e for e in events if e['event']=='flow_complete'])==4
        with gzip.open(OUT/f'{lb}-micro.jsonl.gz','wt') as f:f.write(p.stdout)
        fixture['expected']={kind:[e for e in events if e['event']==kind] for kind in fixture['expected']}
        fixture['ecn_semantics']='post_dequeue_data_memory_bytes; fresh seeded per-port samples'
        fixture['binary_sha256']=identity['binary_sha256']
        path.write_text(json.dumps(fixture,indent=2)+'\n')
        records.append(dict(lb=lb,argv=[str(BIN)]+args,budget=budget,summary=summary))
    after=OUT/'after';after.mkdir(exist_ok=True)
    shutil.copytree(SRC,after/'source_snapshot')
    shutil.copy2(BIN,after/BIN.name)
    shutil.copy2(BASE/'.build/BUILD_IDENTITY.json',after/'BUILD_IDENTITY.json')
    shutil.copytree(BASE/'tests/fixtures',after/'fixtures')
    (OUT/'MICRO_VALIDATION.json').write_text(json.dumps(records,indent=2)+'\n')
    (OUT/'FROZEN.json').write_text(json.dumps(dict(build=identity,
        ecn_queue_sample='post_dequeue_data_memory_bytes',
        rng='seeded_per_port_splitmix64_counter; fresh draw per dequeue',
        thresholds_changed=False,cc_changed=False,mmu_changed=False,
        performance_matrix_run=False),indent=2)+'\n')
    # Update generated source identity while preserving prior descriptive fields.
    root_identity=BASE/'SOURCE_IDENTITY.json'
    old_identity=json.loads(root_identity.read_text())
    shutil.copy2(root_identity,OUT/'before/SOURCE_IDENTITY.json')
    old_identity.update(binary_sha256=identity['binary_sha256'],source_files=identity['source_files'],
                        production_semantics_binary_sha256=identity['binary_sha256'],
                        ecn_queue_sample='post_dequeue_data_memory_bytes',
                        ecn_random_sampling='seeded_per_port_splitmix64_counter')
    old_identity['change'] += ' ECN default frozen to post-dequeue remaining data queue bytes with fresh per-port seeded sampling, sticky upstream CE and no local control/header marking; historical pre-admission builds remain archived.'
    root_identity.write_text(json.dumps(old_identity,indent=2)+'\n')
    print('FROZEN',identity['binary_sha256'],'validated_micro_protocols',len(records))


if __name__=='__main__':main()
