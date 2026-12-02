"""Offline derivation only: never invokes a simulator or alters original logs."""
import argparse
import json
import re
from pathlib import Path
from run_glb_quality_calibration import summary,egress_bytes
from analyze_glb_weight_audit import read,glb,selections,feedback,delays,percentile

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args()
    results={}
    for scene in ('a2a','hotspot','pulse_recovery'):
        profiles=['A_baseline','B_thresholds','C_queue_reference']
        if (args.root/scene/'D_combined').is_dir():profiles.append('D_combined')
        for profile in profiles:
            log=args.root/scene/profile/'logout.log';text=log.read_text();data=read(log)
            n=64 if scene=='hotspot' else 240
            row=summary(text,n)
            packets=re.search(r'^New:\s+(\d+)\s+Rtx:\s+(\d+)$',text,re.M)
            assert packets,'missing retransmission counter'
            row['retransmissions']=int(packets[2])
            done={int(fid):float(t) for t,fid in re.findall(r'finished at ([0-9.]+).* flowid (\d+)',text)}
            fct=[done[fid]-(done[fid-4] if scene!='hotspot' and (fid-1)%15>=4 else 0)
                 for fid in range(1,n+1)]
            row.update(main_mean_fct_us=sum(fct)/len(fct),main_p99_fct_us=percentile(fct,.99))
            results[f'{scene}/{profile}']=dict(metrics=row,
                queue_selection=data['GLB_AUDIT_QUEUE_SELECTION'][0] if data['GLB_AUDIT_QUEUE_SELECTION'] else {},
                distribution=data['GLB_AUDIT_DISTRIBUTION'][0],quantiles=data['GLB_AUDIT_QUANTILES'],
                paths=glb(data['GLB_AUDIT_PATH']),selection=selections(data['GLB_AUDIT_SELECT']),
                actual_egress_bytes=egress_bytes(data),control_delays=delays(data['AuditDelay']),
                feedback=feedback(data['GLB_AUDIT_FEEDBACK']),lookup_age=feedback(data['GLB_AUDIT_LOOKUP_AGE']),
                recovery=glb([r for r in data['GLB_AUDIT_PATH'] if r['bin']>=4])
                    if scene=='pulse_recovery' else {})
    (args.root/'analysis.json').write_text(json.dumps(results,indent=2)+'\n')
    for cell,r in results.items():
        d=r['distribution'];s=r['selection'];q=r['paths'];n=q['observations']
        print(cell,json.dumps(dict(metrics=r['metrics'],grade_pct=[round(v/n*100,3) for v in q['levels']],
            all_same=d['all_same']/d['decisions'],level_changes=q['level_changes'],
            quality_top4_changes=s['membership_quality_changes'],tie_top4_changes=s['membership_tie_changes'],
            leaf_spine_cv=r['actual_egress_bytes']['by_direction']['leaf-spine']['port_cv'],
            feedback=r['feedback'],recovery_score=r['recovery'].get('score_mean'))))

if __name__=='__main__':main()
