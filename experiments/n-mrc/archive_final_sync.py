"""Final hash/completion audit; preserve every raw input and historical run."""
import argparse,gzip,hashlib,json,subprocess
from pathlib import Path
from run_mrc_glb_conflict import ROOT,BINARY,sha
from run_dynamic_hotspot_check import STATIC

def archive(root,verify_only=False):
    if verify_only:
        m=json.loads((root/'archive_manifest.json').read_text())
        assert len(m['cells'])==15 and m['binary_sha256']==sha(BINARY)
        for file,h in m['artifact_sha256'].items():assert sha(root/file)==h,file
        print('PASS read-only archive hash verification:15cells,all'+str(len(m['artifact_sha256']))+'artifacts')
        return
    ms=[];backgrounds=[]
    for w in ('W1','W2','W3'):
        for d in sorted((root/w).iterdir()):
            if not d.is_dir():continue
            m=json.loads((d/'manifest.json').read_text());assert m.get('completed'),d
            for file,h in m['artifact_sha256'].items():assert sha(d/file)==h,(d,file)
            assert m['binary_sha256']==sha(BINARY)
            if w!='W3':
                fs=json.loads((d/'flows.json').read_text());backgrounds.append([f for f in fs if f['background']])
                a=json.load(gzip.open(d/'analysis.json.gz','rt'))
                assert a['metadata']['SharedBufferDiag']['overflows']==0
                assert a['counters']['ACK_joined']==32768 and a['counters'].get('ACK_unmatched',0)==0
                assert a['foreground_completed']==(16 if w=='W1' else 32) and a['background_completed']==384
            ms.append(dict(workload=w,label=d.name,path=str(d.relative_to(root)),input_sha256=m['input_sha256'],binary_sha256=m['binary_sha256'],source_commit=m['source_commit']))
    assert all(b==backgrounds[0] for b in backgrounds)
    assert len(ms)==15
    (root/'physical_mapping.json').write_bytes((STATIC/'mapping.json').read_bytes())
    original=root/'original_a2a_traffic.cm.gz'
    with gzip.open(original,'rb') as f:assert hashlib.sha256(f.read()).hexdigest()=='227cb7d05863a52000717376721d1e2032a0563114fd63e47d116c9dfb0a477b'
    files={str(p.relative_to(root)):sha(p) for p in sorted(root.rglob('*')) if p.is_file() and p.name not in ('archive_manifest.json','logout.dat')}
    m=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),binary_sha256=sha(BINARY),
        cells=ms,all_cells_complete=True,identical_micro_backgrounds=True,
        A2A_original_input_hash_verified=True,A2A_actual_mapping_compared_in='a2a_comparison.json',
        protocol_changes=False,quality_model='legacy four levels, thresholds0.05/0.1/0.2, whole-buffer normalization',
        diagnostic_interventions='none; QA-no-cut off; algorithms/defaults unchanged',artifact_sha256=files)
    (root/'archive_manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    print(json.dumps(dict(verified_cells=len(ms),files=len(files),binary_sha256=m['binary_sha256']),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--verify-only',action='store_true');a=p.parse_args();archive(a.root,a.verify_only)
