"""Read-only analysis of the two approved weight runs; write derived artifacts."""
import argparse
from collections import Counter,defaultdict
import csv
import json
import math
from pathlib import Path

FACTORS=('local_queue','local_util','remote_queue','remote_util','remote_busy')
def fields(line):
    return dict(token.split('=',1) for token in line.split()[1:] if '=' in token)
def number(s):
    try:return int(s)
    except ValueError:
        try:return float(s)
        except ValueError:return s
def cv(values):
    values=list(values);mean=sum(values)/len(values) if values else 0
    return math.sqrt(sum((x-mean)**2 for x in values)/len(values))/mean if mean else 0
def percentile(values,q):
    values=sorted(values)
    return values[min(len(values)-1,int(q*(len(values)-1)))] if values else 0
def read(path):
    result=defaultdict(list)
    with path.open() as f:
        for line in f:
            if line.startswith(('Audit','GLB_AUDIT','SharedBufferDiag','RoceDiag','ProgressDiag','PaperGlbDiag')):
                result[line.split()[0]].append({k:number(v) for k,v in fields(line).items()})
    return result
def pfc(rows):
    result=defaultdict(Counter)
    keys=('episodes','resumes','refresh','request_ps','paused_ps','blocked_ps','idle_blocked_ps','xoff','xon')
    for row in rows:
        for group in ('all',row['kind'],row['direction']):
            for key in keys:result[group][key]+=row.get(key,0)
    return dict(result)
def glb(rows):
    out=Counter();levels=[0]*4
    for r in rows:
        out['observations']+=r['count'];out['level_changes']+=r['level_changes']
        for i,n in enumerate(str(r['levels']).strip(',').split(',')):levels[i]+=int(n)
        for f in (*FACTORS,'score'):
            out[f+'_sum']+=r[f+'_sum'];out[f+'_max']=max(out[f+'_max'],r[f+'_max'])
    n=out['observations']
    for f in (*FACTORS,'score'):out[f+'_mean']=out[f+'_sum']/n if n else 0
    out['levels']=levels
    return dict(out)
def selections(rows,path_count=8):
    out=Counter();chosen=Counter()
    for r in rows:
        for key in ('count','level_vector_changes','membership_tie_changes','membership_quality_changes'):out[key]+=r[key]
        for value in str(r['chosen_spines']).strip(',').split(','):
            if value:
                k,n=value.split(':');chosen[k]+=int(n)
    out['chosen_spines']=dict(chosen);out['chosen_cv']=cv(chosen.get(str(k),0) for k in range(path_count))
    return dict(out)
def delays(rows):
    out={}
    for metric in sorted(set(r['metric'] for r in rows)):
        rs=[r for r in rows if r['metric']==metric];n=sum(r['n'] for r in rs)
        out[metric]=dict(n=n,mean_us=sum(r['sum_ps'] for r in rs)/n/1e6,
                         max_us=max(r['max_ps'] for r in rs)/1e6)
    return out
def feedback(rows):
    n=sum(r['count'] for r in rows)
    if not n:return {}
    return dict(count=n,mean_age_us=sum(r['generated_age_ps_sum'] for r in rows)/n/1e6,
        max_age_us=max(r['generated_age_ps_max'] for r in rows)/1e6,
        accepted=sum(r['accepted'] for r in rows),
        age_ge_30us=sum(sum(map(int,str(r['age_hist']).strip(',').split(',')[5:])) for r in rows))
def main():
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);args=p.parse_args();root=args.directory
    metrics={r['preset']:r for r in csv.DictReader((root/'results.csv').open())}
    common_us=100*math.floor(min(float(r['a2a_cct_us']) for r in metrics.values())/100)
    common_bins=common_us//100;out=dict(common_window_us=common_us,runs={})
    reference_ports=None
    for preset in ('old','new'):
        data=read(root/preset/'20/glb/logout.log')
        for tag,filename in [('AuditPfc','pfc_ports'),('AuditPort','ports'),('AuditDelay','control_delays')]:
            rows=data[tag]
            with (root/f'{preset}_{filename}.csv').open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        common=lambda tag:[r for r in data[tag] if r.get('bin',0)<common_bins]
        bins=common('AuditDataBin');by_port=Counter();by_time=defaultdict(Counter)
        for r in bins:
            by_port[r['port']]+=r['bytes'];by_time[r['bin']][r['port']]+=r['bytes']
        portmeta={r['port']:r for r in data['AuditPort']}
        port_sets={direction:{k for k,v in portmeta.items() if v['direction']==direction}
                   for direction in ('leaf-spine','spine-leaf','leaf-nic','nic-leaf')}
        if reference_ports is None:reference_ports=port_sets
        else:assert port_sets==reference_ports,'unequal physical-port sets in load comparison'
        assert {d:len(v) for d,v in port_sets.items()}=={'leaf-spine':64,'spine-leaf':64,'leaf-nic':128,'nic-leaf':128}
        direction_bytes={}
        for direction in ('leaf-spine','spine-leaf','leaf-nic','nic-leaf'):
            loads=[by_port.get(k,0) for k,v in portmeta.items() if v['direction']==direction]
            names=[k for k,v in portmeta.items() if v['direction']==direction]
            time_cvs=[cv(by_time[t].get(k,0) for k in names) for t in range(common_bins)]
            bin_bytes=[sum(by_time[t].get(k,0) for k in names) for t in range(common_bins)]
            # Suppress barrier/empty-bin artifacts only in additional labeled
            # metrics; retain the unfiltered values above for transparency.
            steady=[c for c,b in zip(time_cvs,bin_bytes) if b>=.8*len(names)*5000000]
            direction_bytes[direction]=dict(bytes=sum(loads),cv=cv(loads),max_bytes=max(loads,default=0),ports=len(loads),
                timebin_cv_mean=sum(time_cvs)/len(time_cvs) if time_cvs else 0,
                timebin_cv_p95=percentile(time_cvs,.95),timebin_cv_max=max(time_cvs,default=0),
                byte_weighted_timebin_cv=sum(c*b for c,b in zip(time_cvs,bin_bytes))/sum(bin_bytes) if sum(bin_bytes) else 0,
                steady_bins=len(steady),steady_timebin_cv_mean=sum(steady)/len(steady) if steady else 0,
                data_utilization=sum(loads)/(len(names)*5000000*common_bins) if names and common_bins else 0)
        detail=dict(metrics=metrics[preset],pfc_full=pfc(data['AuditPfc']),pfc_common=pfc(common('AuditPfcBin')),
            glb_full=glb(data['GLB_AUDIT_PATH']),glb_common=glb(common('GLB_AUDIT_PATH')),
            selections_common=selections(common('GLB_AUDIT_SELECT')),control_delays=delays(data['AuditDelay']),
            control_delays_by_kind={kind:delays([r for r in data['AuditDelay'] if r['kind']==kind]) for kind in ('nic','fabric')},
            gcn_feedback=feedback(data['GLB_AUDIT_FEEDBACK']),lookup_age=feedback(data['GLB_AUDIT_LOOKUP_AGE']),
            actual_data_common=direction_bytes,
            startup_holes=sum(r['startup_holes'] for r in data['AuditPort']),
            top_pfc_ports=sorted(data['AuditPfc'],key=lambda r:r['episodes'],reverse=True)[:12])
        # Strong invariants against the independent legacy global counters.
        shared=data['SharedBufferDiag'][0]
        assert detail['pfc_full']['all']['episodes']==shared['pfc_pause']
        if detail['pfc_full']['all']['episodes']==detail['pfc_full']['all']['resumes']:
            assert detail['pfc_full']['all']['request_ps']==shared['pfc_paused_time_ps']
        else:
            assert detail['pfc_full']['all']['request_ps']>=shared['pfc_paused_time_ps']
        detail['shared']=shared
        out['runs'][preset]=detail
    (root/'audit_summary.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(out,indent=2))
if __name__=='__main__':main()
