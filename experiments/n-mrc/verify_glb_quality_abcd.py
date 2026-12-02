"""Offline reproducibility assertions and descriptive two-factor contrasts."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from analyze_glb_weight_audit import cv

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sim/tests'))
from test_egress_audit_neutrality import metrics

def evidence(text):
    old_audit=[line for line in text.splitlines() if line.startswith(('Audit','GLB_AUDIT'))
               and not line.startswith('GLB_AUDIT_QUEUE_SELECTION ')]
    return metrics(text)+old_audit

def main():
    p=argparse.ArgumentParser();p.add_argument('original',type=Path);p.add_argument('current',type=Path)
    args=p.parse_args();out={};digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    a=json.loads((args.original/'manifest.json').read_text());b=json.loads((args.current/'manifest.json').read_text())
    assert a['topology_sha256']==b['topology_sha256']
    oldcells={(r['scene'],r['profile']):r for r in a['cells']}
    for r in b['cells']:
        if r['profile']=='D_combined':continue
        old=oldcells[r['scene'],r['profile']]
        assert old['traffic_sha256']==r['traffic_sha256']
        # Only output/input pathname strings differ; all effective options must match.
        command=lambda c:[v for v in c if not v.startswith(str(args.original.resolve()))
                         and not v.startswith(str(args.current.resolve()))]
        assert command(old['command'])==command(r['command'])
        op=args.original/r['scene']/r['profile']/'logout.log'
        np=args.current/r['scene']/r['profile']/'logout.log'
        assert evidence(op.read_text())==evidence(np.read_text()),(r['scene'],r['profile'])
        out[r['scene']+'/'+r['profile']]=dict(protocol_and_original_audit_exact=True,
            original_log_sha256=digest(op),replayed_log_sha256=digest(np))
    analyses=json.loads((args.current/'analysis.json').read_text());contrasts={}
    for scene in ('a2a','hotspot','pulse_recovery'):
        rs=[analyses[scene+'/'+p] for p in ('A_baseline','B_thresholds','C_queue_reference','D_combined')]
        contrasts[scene]={k:rs[3]['metrics'][k]-rs[2]['metrics'][k]-rs[1]['metrics'][k]+rs[0]['metrics'][k]
                          for k in ('main_cct_us','pfc','retransmissions')}
        for r in rs:
            ps=r['actual_egress_bytes']['by_direction']['leaf-spine']['ports']
            r['active_source_leaf_cv']=cv(v for k,v in ps.items() if k.startswith('LS0->'))
    (args.current/'verification.json').write_text(json.dumps(dict(original_replay=out,
        descriptive_D_minus_C_minus_B_plus_A=contrasts),indent=2)+'\n')
    print('PASS 9/9 ABC original inputs/options, protocol events and pre-existing audit lines exact')
    for cell,r in analyses.items():
        q=r['queue_selection']
        print(cell,'active_source_leaf_cv',r['active_source_leaf_cv'],'queue_selection',q)
    print('Descriptive contrasts D-C-B+A:',contrasts)

if __name__=='__main__':main()
