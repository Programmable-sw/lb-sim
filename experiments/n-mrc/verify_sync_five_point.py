"""Independent hash/completion/table/figure verification; no writes or replay."""
import argparse,csv,gzip,json,math
from pathlib import Path
from PIL import Image
from compare_sync_five_point import ARCHIVE,LABELS,PAIRS,TARGETS,sha,common_end
from extract_sync_visuals import quantile
from extract_sync_visuals import load_run
import numpy as np

def same_legacy_cv(computed,archived):return math.isclose(computed,archived,rel_tol=0,abs_tol=1e-12)

def verify(root):
    m=json.loads((root/'manifest.json').read_text());archive=json.loads((ARCHIVE/'archive_manifest.json').read_text())
    assert sha(ARCHIVE/'archive_manifest.json')==m['source_archive_manifest_sha256']
    for name,h in archive['artifact_sha256'].items():assert sha(ARCHIVE/name)==h,name
    for name,h in m['data_sha256'].items():assert sha(root/'data'/name)==h,name
    for name,h in m['figures_sha256'].items():assert sha(root/name)==h,name
    assert sha(root/'FINAL_SYNC_5POINT_COMPARISON.md')==m['report_sha256']
    rows=lambda name:list(csv.DictReader((root/'data'/f'{name}.csv').open()))
    g={r['label']:r for r in rows('global_metrics')};assert tuple(g)==LABELS
    assert m['common_window_us'][1]==common_end([float(x['CCT_ms'])*1000 for x in g.values()])
    ccts=[]
    for label in LABELS:
        d=Path(m['sources'][label]['directory']);meta=json.loads((d/'manifest.json').read_text())
        assert sha(d/'manifest.json')==m['sources'][label]['manifest_sha256']
        assert meta['binary_sha256']==m['binary_sha256'] and meta['input_sha256']==m['input_sha256'] and meta['topology_sha256']==m['topology_sha256']
        assert meta['seed']==13 and (meta['interval_us'],meta['lease_us'])==PAIRS[label]
        for name,h in meta['artifact_sha256'].items():assert sha(d/name)==h
        a=json.load(gzip.open(d/'analysis.json.gz','rt'));v=a['metrics'];flows=a['flows'];fg=[f for f in flows.values() if not f['background']]
        assert len(fg)==65024 and len(flows)==68224
        assert sum(float(r['CCT_ms']) for r in rows('round_CCT') if r['label']==label)==float(g[label]['CCT_ms']) or math.isclose(sum(float(r['CCT_ms']) for r in rows('round_CCT') if r['label']==label),float(g[label]['CCT_ms']),abs_tol=1e-10)
        for field,key in [('MD','md'),('QA','qa')]:assert int(g[label][field])==sum(f[key] for f in fg)
        waits=[f['masks'][1]/1e6 for f in fg]
        assert int(g[label]['N4'])==sum(x>0 for x in waits)
        assert math.isclose(float(g[label]['independent_cwnd_us']),sum(waits),abs_tol=1e-6)
        assert float(g[label]['wait_P99_us'])==quantile(waits,.99)
        assert not g[label]['MD_cut_bytes'] and not g[label]['FI_growth_bytes']
        for id in TARGETS:
            r=next(x for x in rows('key_QPs') if x['label']==label and int(x['flow_id'])==id);f=flows[str(id)];nxt=flows[str(id+8)]
            assert float(r['successor_start_us'])==nxt['start_ps']/1e6==f['finish_ps']/1e6
        assert v['retransmissions']==v['roce']['rtos']==v['roce']['ooo_bitmap_overflows']==v['buffer']['overflows']==0
        for rnd in range(4):
            r=a['rounds'][rnd];assert r['completed']==16256 and r['barrier_roots']==1024
            fs=[flows[str(i)] for i in range(rnd*16256+1,(rnd+1)*16256+1)]
            for f in fs:
                i=(f['flow_id']-1)%127
                assert f['start_ps']==(r['start_ps'] if i<8 else flows[str(f['flow_id']-8)]['finish_ps'])
        # Independently recalculate scoped columns from raw physical-port arrays.
        raw=load_run(d.parents[1],label);end=m['common_window_us'][1];b=end//100
        q=raw['arrays']['area'][:,:,:b]/(100*1e6*1024);u=raw['arrays']['bytes'][:,:,:b]*8/(100*1000*400)
        cv=[];sp=[]
        for leaf in range(8):
            for bin in range(b):
                z=u[leaf,:,bin];mean=sum(z)/8
                if mean:cv.append(math.sqrt(sum((val-mean)**2 for val in z)/8)/mean)
                zq=q[leaf,:,bin];sp.append(max(zq)-min(zq))
        expected={'CV_mean':sum(cv)/len(cv),'CV_P99':sorted(cv)[int((len(cv)-1)*.99)],
            'data_util':float(u.sum()/u.size),'data_Gbps':raw['arrays']['bytes'][:,:,:b].sum()*8/(end*1000),
            'queue_mean_KiB':float(q.sum()/q.size),'queue_bin_mean_P95_KiB':quantile(q.flatten().tolist(),.95),
            'queue_peak_KiB':raw['arrays']['peak'][:,:,:b].max()/1024,'spread_mean_KiB':sum(sp)/len(sp),'spread_P95_KiB':quantile(sp,.95),
            'ecn_actions':int(raw['arrays']['ecn'][:,:,:b].sum()),
            'independent_cwnd_us':sum(x['ps'] for x in a['waitbins'] if x['bin']<b and x['mask']==1)/1e6}
        pf=[x for x in a['pfcbins'] if x['bin']<b and x['kind']=='fabric']
        expected.update(fabric_xoff=sum(x['xoff'] for x in pf),fabric_blocked_us=sum(x['blocked_ps'] for x in pf)/1e6,fabric_paused_us=sum(x['paused_ps'] for x in pf)/1e6)
        age=[x for x in raw['age'] if x['bin']<b];valid=[x for x in age if x['count']==x['accepted']]
        if valid:expected['age_mean_us']=sum(x['generated_age_ps_sum'] for x in valid)/sum(x['count'] for x in valid)/1e6
        expected['age_expired']=sum(x['count']-x['accepted'] for x in age)
        for key,value in expected.items():assert math.isclose(float(g[label]['common_'+key]),value,rel_tol=1e-11,abs_tol=1e-9),(label,key,value)
        if valid:
            hist=[sum(int(x['age_hist'].strip(',').split(',')[i]) for x in valid) for i in range(8)]
            target=math.ceil(sum(hist)*.95);total=0;edges=[0,1,5,10,15,30,100,1000,float('inf')]
            for i,count in enumerate(hist):
                total+=count
                if total>=target:
                    assert float(g[label]['common_age_P95_lower_us'])==edges[i]
                    assert float(g[label]['common_age_P95_upper_us'])==min(edges[i+1],max(x['generated_age_ps_max']/1e6 for x in valid))
                    break
        for field,key in [('FCT_mean_us','mean_fct_us'),('FCT_P99_us','p99_fct_us'),('FCT_max_us','max_fct_us'),
            ('QA_cut_bytes','qa_cut_bytes'),('PSN_us','psn_us'),('NIC_busy_us','nic_busy_us'),('pending_idle_NIC_us','actual_pending_nic_idle_us'),
            ('background_mean_FCT_us','background_mean_fct_us'),('background_P99_FCT_us','background_p99_fct_us')]:
            assert float(g[label][field])==v[key]
        for cr in a['critical']:
            r=next(x for x in rows('critical_lanes') if x['label']==label and int(x['round'])==cr['round'] and int(x['last_id'])==cr['flow']['flow_id'])
            assert int(r['root_id'])==cr['critical_lane'][0]['flow_id'] and int(r['last_id'])==cr['flow']['flow_id']
        report=(root/'FINAL_SYNC_5POINT_COMPARISON.md').read_text()
        assert f"{float(g[label]['CCT_ms']):,.6f}" in report
        print('Verified source, lifecycle, reliability, P8/barriers and key QPs: '+label)
    # Old figures/data remain immutable, independent of the extended plot CLI.
    original=ARCHIVE/'a2a_comparison.json';old=json.loads(original.read_text())
    for label in ('H','HG15','HG100'):
        assert float(g[label]['CCT_ms'])==old[label]['metrics']['cct_us']/1000
        if m['common_window_us'][1]==11100:
            assert math.isclose(float(g[label]['common_CV_mean']),old[label]['common']['destination_leaf_8path_100us_CV_mean'],abs_tol=1e-12)
            assert same_legacy_cv(float(g[label]['common_CV_P99']),old[label]['common']['destination_leaf_8path_100us_CV_P99'])
    pngs=list(root.glob('*.png'));assert len(pngs)==7
    for p in pngs:
        with Image.open(p) as im:assert im.size==(1920,1080)
        assert p.with_suffix('.svg').is_file() and p.with_suffix('.pdf').is_file()
    for r in rows('drain_validation'):
        assert int(r['spine_leaf_PG3_tail_area_byte_ps'])==int(r['spine_leaf_tail_bytes'])==int(r['pfc_active'])==0
        assert int(r['all_observed_PG_tail_area_byte_ps'])==int(r['all_observed_PG_tail_peak_bytes'])==0
        assert int(r['gcn_packets'])==int(r['gcn_deliveries'])
    print('Verified 167 original archive files, five complete runs, original three-cell metrics, 7 PNG/SVG/PDF sets and data-drain evidence.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();verify(a.root)
