"""Fixed scene3 only. Verify old normal traces before two QA interventions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from run_mrc_glb_conflict import ROOT,BINARY,sha,run_cell

OLD=ROOT/'experiments/n-mrc/output/mrc_glb_conflict_seed13_frozenfib_20261015'
def stream_digest(path):
    h=hashlib.sha256();n=0
    with path.open() as f:
        for line in f:
            line=line.lstrip('.')
            if line.startswith(('ConflictQa ','ConflictQaConfig ')):continue
            if line.startswith('Logging to '):line='Logging to <output-path>\n'
            h.update(line.encode());n+=1
    return dict(sha256=h.hexdigest(),lines=n)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    p.add_argument('--single-events',action='store_true')
    args=p.parse_args();out=args.output.resolve()
    if not args.single_events:out.mkdir(parents=True,exist_ok=False)
    old=json.loads((OLD/'manifest.json').read_text());mapping=json.loads((OLD/'mapping.json').read_text())
    cm=OLD/'scene3.cm';assert sha(cm)==old['inputs_sha256']['3']
    assert sha(OLD/'mapping.json')==old['mapping_sha256']
    os.environ['HTSIM_CONFLICT_QA_AUDIT']='1'
    if args.single_events:
        manifest=json.loads((out/'manifest.json').read_text());assert sha(BINARY)==manifest['binary_sha256']
        frozen=next(c['command'] for c in old['cells'] if c['scene']==3 and c['mode']=='HG')
        for timestamp in (147289280,931016000):
            phaseout=out/f'single-{timestamp}';phaseout.mkdir();shutil.copyfile(OLD/'mapping.json',phaseout/'mapping.json')
            result=run_cell(phaseout,frozen+['-mrc_qa_no_cut_event','3',str(timestamp)],cm,mapping['mappings']['3'],3,'HG')
            result['phase']=f'single-{timestamp}';manifest['cells'].append(result)
            (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
            print(f'PASS single event {timestamp}, all QPs complete',flush=True)
        assert sha(BINARY)==manifest['binary_sha256']
        return
    manifest=dict(base_commit='702a946',source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        binary_sha256=sha(BINARY),input_sha256=sha(cm),mapping_sha256=sha(OLD/'mapping.json'),
        qa_audit_environment={'HTSIM_CONFLICT_QA_AUDIT':'1'},cells=[],replay={})
    for phase in ('normal','no-cut'):
        phaseout=out/phase;phaseout.mkdir();shutil.copyfile(OLD/'mapping.json',phaseout/'mapping.json')
        for mode in ('H-shadow','HG'):
            frozen=next(c['command'] for c in old['cells'] if c['scene']==3 and c['mode']==mode)
            assert sha(Path(frozen[frozen.index('-topo')+1]))==old['topology_sha256']
            command=frozen+(['-mrc_qa_no_cut'] if phase=='no-cut' else [])
            result=run_cell(phaseout,command,cm,mapping['mappings']['3'],3,mode)
            result['phase']=phase;manifest['cells'].append(result)
            if phase=='normal':
                before=stream_digest(OLD/'scene3'/mode/'logout.log')
                after=stream_digest(phaseout/'scene3'/mode/'logout.log')
                manifest['replay'][mode]=dict(old=before,new=after)
                assert before==after,f'normal protocol stream changed: {mode}'
            assert sha(BINARY)==manifest['binary_sha256']
            (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
            print(f'PASS {phase}/{mode}, all {result["completed"]} QPs complete',flush=True)

if __name__=='__main__':main()
