"""Validate original-input cells and matched time/cohort summaries, read-only protocol."""
import argparse,csv,gzip,json,shutil,re,math
from collections import defaultdict
from pathlib import Path
from analyze_a2a_qa_factorial import percentile
from analyze_mrc_glb_conflict import row
from run_final_sync_a2a import validate_metadata
from run_mrc_glb_conflict import sha

def compare(root):
    cells={};manifests={};reference=None
    for label in ('H','HG15','HG100'):
        d=root/'W3'/label;m=json.loads((d/'manifest.json').read_text());assert m['completed']
        for name,h in m['artifact_sha256'].items():assert sha(d/name)==h
        bg=json.loads((d/'background_mapping.json').read_text());meta={};links=[]
        for line in gzip.open(d/'aggregate.log.gz','rt'):
            tag=line.lstrip('.').split(' ',1)[0]
            if tag in ('ConflictConfig','GlbQualityConfig','GlbFeedbackConfig'):meta[tag]=row(line)
            elif tag=='ConflictLink':links.append(row(line))
        validate_metadata(meta,m['mode'],m['interval_us'],m['lease_us'],bg,reference)
        reference=bg;assert len(links)==64 and all(x['bitrate']==400000000000 and x['member']==0 for x in links)
        a=json.load(gzip.open(d/'analysis.json.gz','rt'));assert a['metrics']['buffer']['overflows']==0
        assert a['metadata']['ConflictCompletion']['all_done']==a['metadata']['ConflictCompletion']['all_submitted']==68224
        cells[label]=a;manifests[label]=m
    assert len({m['input_sha256'] for m in manifests.values()})==len({m['binary_sha256'] for m in manifests.values()})==1
    end_bin=int(min(a['metrics']['cct_us'] for a in cells.values())//100);end_us=end_bin*100
    output={};rounds=[]
    for label,a in cells.items():
        bg=[f for f in a['flows'].values() if f['background'] and f['start_ps']<end_us*1e6]
        fcts=[(f['finish_ps']-f['start_ps'])/1e6 for f in bg]
        common=dict(start_us=0,end_us=end_us,background_same_submitted_cohort=len(bg),
            background_mean_lifetime_FCT_us=sum(fcts)/len(fcts),background_P99_lifetime_FCT_us=percentile(fcts,.99),
            background_completed_by_cut=sum(f['finish_ps']<=end_us*1e6 for f in bg),
            fabric_blocked_us=sum(b['blocked_ps'] for b in a['pfcbins'] if b['kind']=='fabric' and b['bin']<end_bin)/1e6,
            pending_idle_NIC_us=sum(b['ps'] for b in a['idlebins'] if b['bin']<end_bin)/1e6,
            independent_cwnd_QP_us=sum(b['ps'] for b in a['waitbins'] if b['bin']<end_bin and b['mask']==1)/1e6,
            pfc_by_direction={direction:{'episodes':sum(b['xoff'] for b in a['pfcbins'] if b['direction']==direction and b['bin']<end_bin),
                'paused_us':sum(b['paused_ps'] for b in a['pfcbins'] if b['direction']==direction and b['bin']<end_bin)/1e6,
                'blocked_us':sum(b['blocked_ps'] for b in a['pfcbins'] if b['direction']==direction and b['bin']<end_bin)/1e6}
                for direction in ('nic-leaf','leaf-nic','leaf-spine','spine-leaf')})
        paths=defaultdict(lambda:[0]*8)
        for b in a['data']:
            match=re.fullmatch(r'US(\d+)->LS_(\d+)\(0\)',b['port'])
            if match and b['bin']<end_bin and b['pg']==3:paths[b['bin'],int(match[2])][int(match[1])]+=b['bytes']
        rates=sum(sum(v) for v in paths.values())*8/(end_us*1000)
        cvs=[math.sqrt(sum((x-sum(v)/8)**2 for x in v)/8)/(sum(v)/8) for v in paths.values() if sum(v)]
        common.update(spine_to_leaf_wire_data_Gbps=rates,data_only_unused_fabric_upper_Gbps=25600-rates,
            destination_leaf_8path_100us_CV_mean=sum(cvs)/len(cvs),destination_leaf_8path_100us_CV_P99=percentile(cvs,.99))
        metrics=a['metrics'];metrics['Penalty_vs_H_us']=metrics['cct_us']-cells['H']['metrics']['cct_us']
        reference_flows=cells['H']['flows'];fg=[f for f in a['flows'].values() if not f['background']]
        new=[f for f in fg if f['masks'][1]>0 and reference_flows[str(f['flow_id'])]['masks'][1]==0]
        removed=[f for f in fg if f['masks'][1]==0 and reference_flows[str(f['flow_id'])]['masks'][1]>0]
        delta=lambda f:(f['finish_ps']-f['start_ps']-reference_flows[str(f['flow_id'])]['finish_ps']+reference_flows[str(f['flow_id'])]['start_ps'])/1e6
        paired=dict(new_independent_cwnd_QPs=len(new),removed_independent_cwnd_QPs=len(removed),
            new_independent_cwnd_QPs_with_worse_FCT=sum(delta(f)>0 for f in new),
            QPs_with_more_MD=sum(f['md']>reference_flows[str(f['flow_id'])]['md'] for f in fg),
            QPs_with_more_QA=sum(f['qa']>reference_flows[str(f['flow_id'])]['qa'] for f in fg),
            QPs_with_more_independent_cwnd_time=sum(f['masks'][1]>reference_flows[str(f['flow_id'])]['masks'][1] for f in fg),
            QPs_with_worse_FCT=sum(delta(f)>0 for f in fg))
        critical=[dict(round=x['round'],flow=x['flow'],critical_lane=x['critical_lane'],last_qa=x.get('last_qa')) for x in a['critical']]
        output[label]=dict(metrics=metrics,rounds=a['rounds'],common=common,paired_vs_H=paired,critical=critical,limitations=a['limitations'])
        rounds.extend(dict(label=label,**r) for r in a['rounds'])
        with gzip.open(root/'W3'/label/'qp_metrics.csv.gz','wt') as f:
            fields=('flow_id','src','dst','background','start_ps','finish_ps','size','qa','md','cut_bytes','masks')
            w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(a['flows'].values())
    (root/'a2a_comparison.json').write_text(json.dumps(output,indent=2)+'\n')
    with (root/'a2a_rounds.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rounds[0]),lineterminator='\n');w.writeheader();w.writerows(rounds)
    original=Path(next(iter(manifests.values()))['input_path'])
    assert sha(original)==next(iter(manifests.values()))['input_sha256']
    archive=root/'original_a2a_traffic.cm.gz'
    if not archive.exists():
        with original.open('rb') as src,gzip.open(archive,'wb') as dst:shutil.copyfileobj(src,dst)
    print(json.dumps({l:a['metrics'] for l,a in output.items()},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args();compare(args.root)
