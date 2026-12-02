"""Read existing traces only; compare frozen hot spines, not FIB indices."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
from analyze_mrc_glb_conflict import row

def summarize(log, scene):
    periods={name:Counter() for name in ('full','common_0_1ms','burst_100_200us')}
    submitted={}
    for line in (log.parents[2]/f'scene{scene}.cm').read_text().splitlines():
        m=re.search(r'id (\d+) start (\d+) size (\d+)',line)
        if m:submitted[int(m[1])]=(int(m[2])/1e6,int(m[3]))
    finishes=[]
    for line in log.open():
        line=line.lstrip('.')
        if line.startswith('Flow '):
            m=re.search(r'finished at ([0-9.]+).* flowid (\d+)',line)
            if m:
                fid=int(m[2]);start,size=submitted[fid]
                finishes.append(dict(flow_id=fid,submit_us=start,finish_us=float(m[1]),
                    fct_us=float(m[1])-start,payload_bytes=size,foreground=int(fid<=4)))
        if not line.startswith('ConflictRoute '):continue
        r=row(line)
        if r['background'] or r['kind']!='data' or r['location']!='source-up':continue
        t=r['time_ps']/1e6
        # Scene2 alternates submitted hot spines. This is an input-aligned
        # window label, NOT proof that the queue remains congested throughout.
        hot={0,1} if scene==3 else {min(17,max(0,int((t-100)//50)))%2} if scene==2 else {0}
        for name,counts in periods.items():
            if name=='common_0_1ms' and t>=1000:continue
            if name=='burst_100_200us' and not 100<=t<200:continue
            counts['packets']+=1
            counts['stable_hot']+=r['stable_spine'] in hot
            counts['actual_hot']+=r['actual_spine'] in hot
            counts['healthy_to_hot']+=r['stable_spine'] not in hot and r['actual_spine'] in hot
            counts['hot_to_healthy']+=r['stable_spine'] in hot and r['actual_spine'] not in hot
    assert len(finishes)==len(submitted)
    return {name:dict(c,actual_hot_fraction=c['actual_hot']/c['packets'],stable_hot_fraction=c['stable_hot']/c['packets']) for name,c in periods.items()},finishes

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args()
    result={};fcts=[]
    for scene in (1,2,3):
        for mode in ('H','HG','H-shadow'):
            log=args.root/f'scene{scene}'/mode/'logout.log'
            if log.exists():
                result[f'{scene}/{mode}'],flows=summarize(log,scene)
                fcts.extend(dict(scene=scene,mode=mode,**f) for f in flows)
    (args.root/'path_summary.json').write_text(json.dumps(result,indent=2)+'\n')
    with (args.root/'all_qp_fct.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(fcts[0]),lineterminator='\n');writer.writeheader();writer.writerows(fcts)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
